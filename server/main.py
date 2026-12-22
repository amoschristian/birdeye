import asyncio
import logging
import re
import signal
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from config_loader import config
import db
from monitor import system_monitor
import notif_banner
from dbus_listener import DBusListener
from spotify import spotify_listener
from cal_listener import calendar_listener
import jev
from notif_importance import classify_importance
import state
from argus_client import argus_client
from olympus_client import olympus_client
from hera_client import hera_client
from jira_client import jira_client
import assistant
import tts
from ws import router as ws_router, compute_unread

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(name)s: %(message)s")
logger = logging.getLogger(__name__)

listener = DBusListener()
_shutting_down = False


def resolve_notification_app(notif: dict):
    """Map a D-Bus notification to a configured app, or None when it is not one.

    Only evidence counts: the app's own name or window class, the origin domain
    a browser puts on the first body line, a configured keyword, or the sender
    appearing in a tracked tab's title. There is deliberately no
    "most recently active browser app" fallback: that is what filed WhatsApp Web
    and personal-Discord notifications under whichever work app was busiest.
    """
    from dbus_listener import _is_browser_notification
    import state as tab_state

    app_name = notif.get("app_name", "")
    summary = notif.get("summary", "")
    body = notif.get("body", "")
    desktop_entry = notif.get("desktop_entry", "")

    for app in config.apps.values():
        if app.name.lower() == app_name.lower():
            return app
        if app.windowClass and app.windowClass.lower().replace(" ", "") in app_name.lower().replace(" ", ""):
            return app

    # Chromium puts the notification origin on the first line of the body.
    origin_line = body.split("\n")[0].strip() if body else ""
    for app in config.apps.values():
        if app.domain and app.domain in origin_line:
            logger.info(f"D-Bus browser notif attributed to {app.id} via origin domain")
            return app

    combined = f"{summary} {body}".lower()
    for app in config.apps.values():
        if any(keyword.lower() in combined for keyword in app.matchKeywords):
            return app

    # Last piece of real evidence: the sender is named in a tracked tab's title.
    if _is_browser_notification(app_name, desktop_entry) and summary:
        summary_lower = summary.lower()
        for tab in tab_state.get_all():
            app = next((a for a in config.apps.values() if a.id == tab.app_id), None)
            if app and tab.title and summary_lower in tab.title.lower():
                logger.info(f"D-Bus browser notif attributed to {app.id} via title match")
                return app

    return None


_ISO_MARKS = re.compile(r"[\u2068\u2069]")
_ORIGIN_LINE = re.compile(r"^(?:[a-z0-9-]+\.)+[a-z]{2,6}$")
_THREAD_PREFIX = re.compile(r"^Thread\s+in:\s*", re.I)
_REACTION_TEXT = re.compile(r"\b(?:reacted|reaction)\b", re.I)


def _clean_chat_text(value) -> str:
    return " ".join(_ISO_MARKS.sub("", str(value or "")).split()).strip()


def _strip_origin_line(body: str) -> str:
    lines = str(body or "").split("\n")
    if len(lines) < 2:
        return str(body or "").strip()
    if not _ORIGIN_LINE.match(lines[0].strip()):
        return str(body or "").strip()
    return "\n".join(lines[1:]).strip()


def parse_chat_notification(app, notif: dict) -> tuple[str, str, str, str]:
    """Derive (conversation, sender, snippet, kind) from a browser D-Bus notif."""
    summary = _clean_chat_text(notif.get("summary", ""))
    body = _strip_origin_line(notif.get("body", ""))
    snippet = _clean_chat_text(body) or summary
    snippet = snippet[:200]

    sender = ""
    conversation = ""
    if app.id == "discord-work":
        match = re.match(r"^(.+?)\s*\(\s*#?([^,()]+)(?:,\s*[^)]*)?\)\s*$", summary)
        if match:
            sender = _clean_chat_text(match.group(1))
            conversation = _clean_chat_text(match.group(2))
        else:
            conversation = summary
            sender = summary
    else:
        raw = _THREAD_PREFIX.sub("", summary)
        match = re.match(r"^(.+?)\s*\(([^()]*)\)\s*$", raw)
        if match:
            sender = _clean_chat_text(match.group(1))
            conversation = _clean_chat_text(match.group(2))
        elif _THREAD_PREFIX.match(summary):
            conversation = _clean_chat_text(raw)
        else:
            conversation = _clean_chat_text(raw)
            sender = _clean_chat_text(raw)

    combined = f"{notif.get('summary', '')}\n{notif.get('body', '')}"
    kind = "reaction" if _REACTION_TEXT.search(combined) else "message"
    return conversation or summary, sender, snippet, kind


def record_dbus_chat_event(app, notif: dict):
    """Store a browser notification as a queued chat event, deduped.

    Skips when a matching event (same app, sender, snippet) already exists
    within ±10 minutes — typically the extension's DOM observer got there
    first. The dedupe key includes an hour bucket for notifications that
    arrive without a matching extension event.
    """
    conversation, sender, snippet, kind = parse_chat_notification(app, notif)
    if not snippet:
        return None
    try:
        timestamp = float(notif.get("timestamp") or time.time())
    except (TypeError, ValueError):
        timestamp = time.time()
    event_ts_ms = timestamp * 1000.0
    digest = db.snippet_hash(snippet)
    if db.db.has_similar_chat_event(app.id, sender, digest, event_ts_ms):
        return None
    key = db.dbus_chat_event_key(app.id, conversation, sender, snippet, event_ts_ms)
    return db.db.insert_chat_event(
        app_id=app.id,
        conversation=conversation,
        sender=sender,
        snippet=snippet,
        event_ts=event_ts_ms,
        kind=kind,
        mine=app.is_self_sender(sender),
        dedupe_key=key,
    )


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup and shutdown lifecycle."""
    global _shutting_down

    # ── Startup ────────────────────────────────────────────────────
    logger.info("Starting Birdeye server...")

    # Load config
    config.load()
    logger.info(f"Loaded {len(config.apps)} app(s)")

    # Suppress native notification banners
    notif_banner.suppress_native_banners()

    # Start D-Bus listener (non-blocking)
    listener.set_loop(asyncio.get_event_loop())
    listener.start()

    # Bridge D-Bus notifications into our event loop
    async def _bridge_dbus():
        async for notif in listener.notifications():
            if _shutting_down:
                break
            app = resolve_notification_app(notif)
            if app is None:
                logger.info(
                    f"D-Bus notif ignored, no configured app: "
                    f"{notif.get('app_name', '')} \"{notif.get('summary', '')[:40]}\""
                )
                continue

            app_id = app.id
            app_name_display = app.name

            # Browser notifications always feed the persisted chat-event queue.
            chat_event = (
                record_dbus_chat_event(app, notif)
                if app.type == "browser"
                else None
            )

            # Extension snapshot is primary for browser apps: when it is fresh,
            # D-Bus browser notifications no longer create notification rows.
            fresh_snapshot = (
                app.type == "browser" and state.has_fresh_snapshot(app.id)
            )
            if fresh_snapshot:
                logger.info(
                    f"D-Bus browser notif logged (fresh extension snapshot): "
                    f"app={app_id} summary=\"{notif.get('summary', '')[:40]}\" "
                    f"chat_event={'yes' if chat_event else 'no'}"
                )
                if chat_event:
                    from ws import broadcast_state
                    await broadcast_state()
                    assistant.schedule_chat_burst(app.id, chat_event["conversation"])
                continue

            # Persist to SQLite (native apps, or browser fallback when stale)
            summary = notif.get("summary", "")
            body = notif.get("body", "")
            is_important = classify_importance(app_id, app_name_display, summary, body)
            notification = db.db.create_notification(
                app_id=app_id,
                app_name=app_name_display,
                summary=summary,
                body=body,
                notif_id=notif.get("notif_id"),
                x_shell_sender=notif.get("x_shell_sender", ""),
                is_important=is_important,
            )
            logger.info(f"D-Bus → app_id={app_id} app_name={app_name_display} "
                       f"summary=\"{summary[:40]}\" "
                       f"body=\"{body[:40]}\" "
                       f"notif_id={notif.get('notif_id')} "
                       f"important={is_important} "
                       f"saved={'yes' if notification else 'no'}")
            if notification:
                # Broadcast to dashboards
                from ws import broadcast_notification
                await broadcast_notification(notification)
                jev.start(notification, app)
            if chat_event:
                from ws import broadcast_state
                await broadcast_state()
                assistant.schedule_chat_burst(app.id, chat_event["conversation"])

    bridge_task = asyncio.create_task(_bridge_dbus())

    # Start system resource monitor
    await system_monitor.start()

    # Start Spotify MPRIS listener
    await spotify_listener.start()

    # Bridge monitor broadcasts to dashboards
    async def _bridge_monitor():
        while not _shutting_down:
            await asyncio.sleep(2)
            from ws import broadcast_monitor
            await broadcast_monitor()

    monitor_bridge_task = asyncio.create_task(_bridge_monitor())

    # Bridge spotify broadcasts to dashboards
    async def _bridge_spotify():
        while not _shutting_down:
            update = await spotify_listener.wait_for_update()
            if update:
                from ws import broadcast_spotify
                await broadcast_spotify()

    spotify_bridge_task = asyncio.create_task(_bridge_spotify())

    # Start calendar listener
    await calendar_listener.start()

    # Bridge calendar broadcasts to dashboards (re-scan + broadcast every 60s)
    async def _bridge_calendar():
        while not _shutting_down:
            await asyncio.sleep(60)
            await calendar_listener._poll()
            from ws import broadcast_calendar
            await broadcast_calendar()

    calendar_bridge_task = asyncio.create_task(_bridge_calendar())

    # Poll Argus for payroll pull requests (mirrors into payroll_changes, broadcasts via ws.py)
    await argus_client.start()

    # Poll Olympus for active payroll errors (broadcasts via ws.py)
    await olympus_client.start()

    # Poll Hera for current sprint signals (broadcasts via ws.py)
    await hera_client.start()

    # Poll Jira for comments mentioning the user; judge chat bursts that
    # were pending when the server last stopped.
    await jira_client.start()
    assistant.rehydrate()
    snooze_task = asyncio.create_task(assistant.snooze_watcher())

    # Send initial calendar state to new dashboards
    from ws import broadcast_calendar
    await broadcast_calendar()

    yield  # ── Server running ──

    # ── Shutdown ───────────────────────────────────────────────────
    _shutting_down = True
    logger.info("Shutting down Birdeye server...")

    bridge_task.cancel()
    try:
        await bridge_task
    except asyncio.CancelledError:
        pass

    monitor_bridge_task.cancel()
    try:
        await monitor_bridge_task
    except asyncio.CancelledError:
        pass

    spotify_bridge_task.cancel()
    try:
        await spotify_bridge_task
    except asyncio.CancelledError:
        pass

    calendar_bridge_task.cancel()
    try:
        await calendar_bridge_task
    except asyncio.CancelledError:
        pass

    await argus_client.stop()
    await olympus_client.stop()
    await hera_client.stop()
    await jira_client.stop()
    snooze_task.cancel()

    await system_monitor.stop()
    await spotify_listener.stop()
    await calendar_listener.stop()

    listener.stop()
    notif_banner.restore_native_banners()
    logger.info("Shutdown complete")


app = FastAPI(title="Birdeye", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(ws_router)


@app.get("/api/apps")
async def get_apps():
    """Return enabled app configs (for dashboard to render app buttons)."""
    return config.to_dict()


@app.get("/api/state")
async def get_state():
    """Return current tab state (for backward compat)."""
    return [t.model_dump() for t in state.get_all()]


@app.get("/api/notifications")
async def get_notifications(limit: int = 200):
    """Return recent notifications in the same wire shape as the WebSocket."""
    return [jev.notification_payload(n) for n in db.db.get_all(limit=limit)]


@app.get("/api/chat-events")
async def get_chat_events(limit: int = 100):
    """Return queued chat events, newest message time first."""
    clamped = max(1, min(int(limit), 500))
    return db.db.get_chat_events(limit=clamped)


@app.get("/api/unread")
async def get_unread():
    """Return server-computed unread counts by app and configured room group."""
    return compute_unread()


@app.get("/api/todos/{todo_id}/speech")
async def get_todo_speech(todo_id: int):
    """Return the todo title spoken by local Piper TTS (cached on disk)."""
    todo = next((t for t in db.db.get_todos() if t.get("id") == todo_id), None)
    if todo is None or todo.get("state") not in ("pending", "open"):
        return JSONResponse({"ok": False, "error": "not_found"}, status_code=404)
    title = (todo.get("title") or "").strip()[:200]
    if not title:
        return JSONResponse({"ok": False, "error": "not_found"}, status_code=404)
    path = await asyncio.to_thread(tts.synthesize, title)
    if path is None:
        return JSONResponse({"ok": False, "error": "tts_unavailable"}, status_code=503)
    return FileResponse(path, media_type="audio/wav", headers={"Cache-Control": "max-age=300"})


@app.post("/api/control")
async def control(request: Request):
    body = await request.json()
    action = body.get("action")

    if action == "focus":
        tab_id = body.get("tabId")
        window_id = body.get("windowId")
        return {"ok": True, "action": "focus", "tabId": tab_id, "windowId": window_id}

    return JSONResponse({"ok": False, "error": "unknown_action"}, status_code=400)


# The cockpit is the only dashboard now; keep old bookmarks working.
@app.get("/cockpit.html")
async def cockpit_redirect():
    return RedirectResponse(url="/")


# Serve dashboard static files
STATIC_DIR = Path(__file__).resolve().parent.parent / "dashboard" / "dist"
if STATIC_DIR.is_dir():
    app.mount("/", StaticFiles(directory=str(STATIC_DIR), html=True), name="static")
else:
    logger.warning(f"Dashboard dist not found at {STATIC_DIR}")
