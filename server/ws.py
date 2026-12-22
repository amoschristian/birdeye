import asyncio
import hashlib
import json
import logging
import time
from datetime import datetime, timedelta
from fastapi import APIRouter, WebSocket, WebSocketDisconnect

import room_scope
import state
import wm
from db import db, conversation_key, extension_chat_event_key, snippet_hash
from config_loader import config
from monitor import system_monitor
from spotify import spotify_listener
from cal_listener import calendar_listener
import jev
import assistant
import tts
from argus_client import argus_client
from olympus_client import olympus_client
from hera_client import hera_client
from notif_importance import classify_importance

logger = logging.getLogger(__name__)

router = APIRouter()

_extension_conns: set[WebSocket] = set()
_dashboard_conns: set[WebSocket] = set()


# ── Broadcast helpers ──────────────────────────────────────────────


async def _send(conn: WebSocket, payload: dict):
    """Safely send JSON to a single connection."""
    try:
        await conn.send_json(payload)
    except Exception:
        pass


async def _broadcast(conns: set[WebSocket], payload: dict):
    """Broadcast a dict to all connections in a set, removing dead ones."""
    dead: list[WebSocket] = []
    for conn in conns:
        try:
            await conn.send_json(payload)
        except Exception:
            dead.append(conn)
    for conn in dead:
        conns.discard(conn)


def compute_unread() -> dict:
    """Server-side unread counts.

    Browser apps with a fresh extension chat snapshot use the snapshot as the
    source of truth (title count authoritative, else conversation sum), while
    notification rows remain the fallback for native apps and stale/missing
    extension snapshots. Room-scoped unread is split out from primary unread so
    configured noise rooms never inflate a channel card.
    """
    row_counts = db.get_unread_counts_per_app()
    unread_by_app: dict[str, int] = {}
    primary_unread_by_app: dict[str, int] = {}
    unread_by_room: dict[str, int] = {}

    for app in config.get_enabled():
        app_id = app.id
        fresh = state.fresh_chat_tabs(app_id) if app.type == "browser" else []
        if fresh:
            tab = max(fresh, key=lambda t: t.chat_updated_at or 0)
            # Per conversation: the queued unread events, floored by the snapshot
            # (the snapshot still counts messages from before the extension baseline).
            per_conversation: dict[str, tuple[str, int]] = {}
            for conversation in tab.conversations:
                name = str(conversation.get("name") or "").strip()
                unread = conversation.get("unread")
                if not name or isinstance(unread, bool) or not isinstance(unread, int):
                    continue
                key = conversation_key(name)
                raw, count = per_conversation.get(key, (name, 0))
                per_conversation[key] = (raw, max(count, unread))
            for key, (raw, queued) in db.unread_chat_events_by_conversation(app_id).items():
                raw_prev, count = per_conversation.get(key, (raw, 0))
                per_conversation[key] = (raw_prev, max(count, queued))
            total = 0
            noise_total = 0
            for raw, count in per_conversation.values():
                if count <= 0:
                    continue
                total += count
                group = room_scope.room_group(app, raw)
                if group:
                    key = f"{app_id}:{group.get('key', '')}"
                    unread_by_room[key] = unread_by_room.get(key, 0) + count
                    noise_total += count
            # The title count is Discord's own number; never report fewer than it.
            total = max(total, state.snapshot_unread(tab))
            unread_by_app[app_id] = total
            primary_unread_by_app[app_id] = max(0, total - noise_total)
        else:
            total = int(row_counts.get(app_id, 0))
            unread_by_app[app_id] = total
            noise_total = 0
            if total:
                for notification in db.get_unread_for_app(app_id):
                    group = room_scope.room_group(app, notification.summary)
                    if group:
                        key = f"{app_id}:{group.get('key', '')}"
                        unread_by_room[key] = unread_by_room.get(key, 0) + 1
                        noise_total += 1
            primary_unread_by_app[app_id] = max(0, total - noise_total)

    return {
        "unreadByApp": unread_by_app,
        "primaryUnreadByApp": primary_unread_by_app,
        "unreadByRoom": unread_by_room,
    }


def _conversation_dedupe_key(app_id: str, conversation: str, sender: str, snippet: str) -> str:
    digest = hashlib.sha1(f"{sender or ''}\n{snippet}".encode("utf-8")).hexdigest()
    normalized = " ".join(str(conversation or "").split()).lower()
    return f"{app_id}|{normalized}|{digest}"


def _synthetic_summary(conversation: str, sender: str) -> str:
    conv = str(conversation or "").strip()
    send = str(sender or "").strip()
    if send and conv and send.lower() != conv.lower():
        return f"{send} ({conv})"
    return send or conv


def _ingest_chat_snippets(app_cfg, data: dict):
    """Create rows only for conversation snippets with unread and a new dedupe key."""
    created = []
    seen_keys = set()
    for item in data.get("conversations") or []:
        if not isinstance(item, dict):
            continue
        raw_unread = item.get("unread")
        if (
            isinstance(raw_unread, bool)
            or not isinstance(raw_unread, (int, float))
            or raw_unread <= 0
        ):
            continue
        snippet = str(item.get("snippet") or "").strip()
        conversation = str(item.get("name") or "").strip()
        if not snippet or not conversation:
            continue
        sender = str(item.get("sender") or "").strip()
        # The newest snippet in an unread conversation can be the owner's own
        # reply; that is not a notification and must not create a row (or a Jev call).
        if app_cfg.is_self_sender(sender):
            continue
        key = _conversation_dedupe_key(app_cfg.id, conversation, sender, snippet)
        if key in seen_keys:
            continue
        seen_keys.add(key)
        summary = _synthetic_summary(conversation, sender)
        is_important = classify_importance(
            app_cfg.id, app_cfg.name, summary, snippet
        )
        notification = db.create_notification(
            app_id=app_cfg.id,
            app_name=app_cfg.name,
            summary=summary,
            body=snippet,
            is_important=is_important,
            dedupe_key=key,
        )
        if notification:
            created.append(notification)
    return created


def _coerce_event_ts_ms(raw) -> float | None:
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        return None
    value = float(raw)
    if value <= 0:
        return None
    # Extension contract is milliseconds; tolerate second-precision senders.
    if value < 1e12:
        value *= 1000.0
    return value


def _clean_event_text(raw, max_len: int) -> str:
    return " ".join(str(raw or "").split()).strip()[:max_len]


def _ingest_chat_events(app_cfg, events: list):
    inserted = []
    for item in events[:50]:
        if not isinstance(item, dict):
            continue
        snippet = _clean_event_text(item.get("snippet"), 200)
        if not snippet:
            continue
        sender = _clean_event_text(item.get("sender"), 80)
        conversation = _clean_event_text(item.get("conversation"), 120) or sender or "Chat"
        event_ts = _coerce_event_ts_ms(item.get("ts", item.get("event_ts")))
        if event_ts is None:
            continue
        kind = "reaction" if item.get("kind") == "reaction" else "message"
        key = extension_chat_event_key(
            app_cfg.id, conversation, sender, event_ts, snippet
        )
        mine = bool(item.get("mine")) or app_cfg.is_self_sender(sender)
        # One message captured twice through two tracker parse paths lands
        # ~1s apart, sometimes with an empty sender on one copy; its
        # dedupe keys differ, so collapse it here by snippet+time instead.
        # Keep the richer copy's identity on the stored row.
        if len(snippet) >= 12:
            existing = db.find_identical_snippet_recent(
                app_cfg.id,
                conversation_key(conversation),
                snippet_hash(snippet),
                event_ts,
            )
            if existing is not None:
                if (not (existing["sender"] or "").strip() and sender) or (mine and not existing["mine"]):
                    db.update_chat_event_identity(existing["id"], sender, mine or existing["mine"])
                continue
        row = db.insert_chat_event(
            app_id=app_cfg.id,
            conversation=conversation,
            sender=sender,
            snippet=snippet,
            event_ts=event_ts,
            kind=kind,
            mine=mine,
            dedupe_key=key,
        )
        if row:
            inserted.append(row)
    return inserted


async def broadcast_state():
    """Send full state snapshot to all dashboard connections."""
    tabs_list = [t.model_dump() for t in state.get_all()]
    notif_list = [jev.notification_payload(n) for n in db.get_all()]
    apps_list = config.to_dict()
    payload = {
        "type": "state",
        "tabs": tabs_list,
        "notifications": notif_list,
        "apps": apps_list,
        "chat_events": db.get_chat_events(limit=100),
        **compute_unread(),
    }
    await _broadcast(_dashboard_conns, payload)


async def broadcast_tabs():
    """Send only tabs + apps (no notifications) — for extension update/remove events."""
    if not _dashboard_conns:
        return
    tabs_list = [t.model_dump() for t in state.get_all()]
    apps_list = config.to_dict()
    payload = {
        "type": "tabs",
        "tabs": tabs_list,
        "apps": apps_list,
        **compute_unread(),
    }
    await _broadcast(_dashboard_conns, payload)


async def broadcast_notification(notification):
    """Broadcast a single new notification to all dashboards."""
    payload = {
        "type": "notification",
        "notification": jev.notification_payload(notification),
        **compute_unread(),
    }
    await _broadcast(_dashboard_conns, payload)


async def broadcast_notification_read(notification_id: int):
    """Echo mark-read to all dashboards."""
    payload = {
        "type": "notification_read",
        "id": notification_id,
        **compute_unread(),
    }
    await _broadcast(_dashboard_conns, payload)


async def broadcast_notification_deleted(notification_id: int):
    """Tell all dashboards a notification was removed."""
    payload = {
        "type": "notification_deleted",
        "id": notification_id,
        **compute_unread(),
    }
    await _broadcast(_dashboard_conns, payload)


async def broadcast_monitor():
    """Broadcast latest monitor snapshot to all dashboards."""
    if not _dashboard_conns:
        return
    payload = system_monitor.get_snapshot()
    await _broadcast(_dashboard_conns, payload)


async def broadcast_spotify():
    """Broadcast latest Spotify state to all dashboards."""
    if not _dashboard_conns:
        return
    payload = spotify_listener.get_state()
    await _broadcast(_dashboard_conns, payload)



async def broadcast_calendar():
    """Broadcast today + tomorrow upcoming events (max 8) to all dashboards."""
    if not _dashboard_conns:
        return
    now = datetime.now()
    tomorrow_end = now.replace(hour=23, minute=59, second=59) + timedelta(days=1)
    tomorrow_end_ts = tomorrow_end.timestamp()

    all_events = calendar_listener.get_upcoming(limit=50)
    # Filter to today + tomorrow only
    filtered = [e for e in all_events if e.get("start", 0) <= tomorrow_end_ts][:8]
    payload = {"type": "calendar", "events": filtered}
    await _broadcast(_dashboard_conns, payload)


async def broadcast_payroll_changes():
    """Broadcast the payroll board: unacknowledged changes first, then history."""
    if not _dashboard_conns:
        return
    changes = [argus_client.payload(change) for change in db.get_payroll_changes()]
    await _broadcast(_dashboard_conns, {"type": "payroll_changes", "changes": changes})


async def broadcast_olympus():
    """Broadcast the latest Olympus payroll-error status to dashboards."""
    if not _dashboard_conns:
        return
    await _broadcast(_dashboard_conns, olympus_client.payload())


async def broadcast_hera():
    """Broadcast the latest Hera sprint signals to dashboards."""
    if not _dashboard_conns:
        return
    await _broadcast(_dashboard_conns, hera_client.payload())


async def broadcast_todos():
    """Broadcast the assistant todo list (score-sorted, derived server-side)."""
    if not _dashboard_conns:
        return
    todos = db.get_todos()
    tts.announce_pending(todos)
    payload = {
        "type": "todos",
        "todos": [assistant.todo_payload(todo) for todo in todos],
    }
    await _broadcast(_dashboard_conns, payload)


# The poller calls this after every poll, so a 60s cadence reaches every open
# dashboard without a second timer in the websocket layer.
olympus_client.set_on_update(broadcast_olympus)
argus_client.set_on_update(broadcast_payroll_changes)
hera_client.set_on_update(broadcast_hera)


# ── Extension WebSocket ────────────────────────────────────────────


@router.websocket("/ws/extension")
async def ws_extension(websocket: WebSocket):
    await websocket.accept()
    _extension_conns.add(websocket)
    try:
        while True:
            data = await websocket.receive_json()
            msg_type = data.get("type")
            logger.info(
                f"Extension → {msg_type}: {data.get('appId', '?')} "
                f"unread={data.get('unread', '?')} "
                f"title={str(data.get('title') or '')[:40]}"
            )

            if msg_type == "notification":
                state.update_tab(data)
                # Persist as a notification card (browser extension notifications
                # don't go through D-Bus, so we store them directly in the DB)
                app_id = data.get("appId", "")
                app_name = data.get("appName", "")
                if config.get(app_id) is None:
                    logger.info(f"Extension notif ignored, no configured app: {app_id}")
                    continue
                summary = data.get("title", "")
                body = data.get("body", "")
                is_important = classify_importance(app_id, app_name, summary, body)
                notification = db.create_notification(
                    app_id=app_id,
                    app_name=app_name,
                    summary=summary,
                    body=body,
                    is_important=is_important,
                )
                await broadcast_state()
                # Ranking arrives later and re-broadcasts; the row is on screen
                # immediately either way.
                if notification:
                    jev.start(notification, config.get(app_id))
            elif msg_type == "update":
                # A tab for an app that is no longer configured (an un-reloaded
                # extension still reporting WhatsApp) must not become ghost state.
                if config.get(data.get("appId", "")) is None:
                    continue
                state.update_tab(data)
                await broadcast_tabs()
            elif msg_type == "chat_state":
                app_cfg = config.get(data.get("appId", ""))
                if app_cfg is None or app_cfg.type != "browser":
                    continue
                data["appName"] = app_cfg.name
                seen_at = time.time()
                state.update_chat_state(data)
                # A conversation the browser shows as read has been read: clear its queued events.
                # Sidebar lists only unread conversations; an empty list while the
                # title says unread means a failed parse, so clear nothing.
                unread_names = {
                    conversation_key(c.get("name"))
                    for c in data.get("conversations") or []
                    if isinstance(c, dict)
                    and c.get("name")
                    and isinstance(c.get("unread"), int)
                    and not isinstance(c.get("unread"), bool)
                    and c.get("unread") > 0
                }
                title_unread = data.get("unreadTitle")
                parse_ok = bool(unread_names) or not title_unread
                cleared = (
                    db.mark_chat_events_read_seen(app_cfg.id, seen_at, unread_names)
                    if parse_ok
                    else 0
                )
                created = _ingest_chat_snippets(app_cfg, data)
                for notification in created:
                    await broadcast_notification(notification)
                    jev.start(notification, app_cfg)
                if created or cleared:
                    await broadcast_state()
                else:
                    await broadcast_tabs()
            elif msg_type == "chat_events":
                app_cfg = config.get(data.get("appId", ""))
                if app_cfg is None or app_cfg.type != "browser":
                    continue
                events = data.get("events")
                if not isinstance(events, list) or not events:
                    continue
                inserted = _ingest_chat_events(app_cfg, events)
                if inserted:
                    logger.info(
                        f"Chat events: app={app_cfg.id} inserted={len(inserted)} "
                        f"of {len(events)}"
                    )
                    await broadcast_state()
                    # The assistant judges bursts, not messages: each new
                    # event re-arms that conversation's settle timer.
                    for conversation in {row["conversation"] for row in inserted}:
                        assistant.schedule_chat_burst(app_cfg.id, conversation)
            elif msg_type == "remove":
                state.remove_tab(data.get("appId", ""), data.get("tabId", 0))
                await broadcast_tabs()

            elif msg_type == "focus_ack":
                # Forward focus ack from extension to all dashboards
                payload = {
                    "type": "focus_ack",
                    "appId": data.get("appId", ""),
                    "success": data.get("success", False),
                }
                if data.get("reason"):
                    payload["reason"] = data.get("reason")
                await _broadcast(_dashboard_conns, payload)

                # The tab is active now, so the browser window title matches the
                # tab. Activating that window switches to the workspace it is on.
                title = data.get("title", "")
                if data.get("success") and title:
                    await asyncio.to_thread(
                        wm.focus_window_by_title_across_workspaces, title
                    )

            elif msg_type == "ping":
                # Keepalive — no action needed
                pass

    except WebSocketDisconnect:
        pass
    except Exception as e:
        logger.warning(f"Extension WS error: {e}")
    finally:
        _extension_conns.discard(websocket)


# ── Dashboard WebSocket ────────────────────────────────────────────


@router.websocket("/ws/dashboard")
async def ws_dashboard(websocket: WebSocket):
    await websocket.accept()
    _dashboard_conns.add(websocket)

    # Send initial state snapshot (tabs + notifications + apps + monitor + spotify + calendar + payroll)
    await broadcast_state()
    await broadcast_monitor()
    await broadcast_spotify()
    await broadcast_calendar()
    await broadcast_payroll_changes()
    await broadcast_olympus()
    await broadcast_hera()
    await broadcast_todos()

    try:
        while True:
            data = await websocket.receive_json()
            action = data.get("action")

            if action == "mark_read":
                row_id = data.get("id")
                if row_id is not None:
                    # Close GNOME notification before marking read
                    from action_invoker import close_notification_sync
                    notif = db.get_notification(row_id)
                    ok = db.mark_read(row_id)
                    if ok:
                        if notif and notif.notif_id is not None:
                            close_notification_sync(notif.notif_id)
                        db.record_decision_action(row_id, "read")
                        await broadcast_notification_read(row_id)

            elif action == "notification_delete":
                row_id = data.get("id")
                if row_id is not None:
                    notif = db.get_notification(row_id)
                    if db.delete_notification(row_id):
                        # Close the GNOME notification too, otherwise it lingers
                        # after the dashboard has dropped it.
                        if notif and notif.notif_id is not None:
                            from action_invoker import close_notification_sync
                            close_notification_sync(notif.notif_id)
                        db.record_decision_action(row_id, "dismissed")
                        await broadcast_notification_deleted(row_id)

            elif action == "mark_all_read":
                app_id = data.get("appId")
                scope = data.get("scope")
                if scope is not None:
                    # Scope is derived from the summary, so the row set is
                    # resolved here rather than in SQL. "" means the primary
                    # view: every row with no room group. Without appId it
                    # applies to every app, which is what the main board's
                    # "mark all read" clears — room traffic has its own button.
                    targets = [config.get(app_id)] if app_id else config.get_enabled()
                    ids = [
                        n.id
                        for app in targets if app is not None
                        for n in db.get_unread_for_app(app.id)
                        if (room_scope.room_group(app, n.summary) or {}).get("key", "") == scope
                    ]
                    count = db.mark_read_many(ids)
                else:
                    count = db.mark_all_read(app_id if app_id else None)
                if count > 0:
                    await broadcast_state()

            elif action == "clear_read":
                count = db.clear_read()
                if count > 0:
                    await broadcast_state()

            elif action == "chat_mark_app_read":
                app_id = data.get("appId", "")
                if app_id and db.mark_chat_events_read_app(app_id) > 0:
                    await broadcast_state()

            elif action == "chat_mark_read":
                app_id = data.get("appId", "")
                conversation = data.get("conversation")
                if (
                    isinstance(conversation, str)
                    and conversation.strip()
                    and app_id
                ):
                    count = db.mark_chat_events_read(app_id, conversation)
                    if count > 0:
                        await broadcast_state()

            elif action == "switch_workspace":
                if data.get("next"):
                    current = wm.get_current_workspace()
                    count = wm.get_workspace_count()
                    ws_num = (current + 1) % count + 1 if current is not None else 1
                else:
                    ws_num = data.get("workspace", 1)
                success = wm.switch_to_workspace(ws_num)
                await _send(websocket, {
                    "type": "workspace_ack",
                    "workspace": ws_num,
                    "success": success,
                })

            elif action == "spotify":
                command = data.get("command", "")
                if command in ("play_pause", "next", "previous", "seek", "shuffle", "loop"):
                    spotify_listener.send_command(
                        command, data.get("position_ms"), data.get("value")
                    )

            elif action == "payroll_open":
                # Opening the PR is the one thing this panel cannot render, so
                # the server hands it to the desktop browser. The URL comes from
                # Bitbucket, but the scheme is still checked: xdg-open on an
                # arbitrary string can launch more than a browser.
                url = str(data.get("url") or "")
                if url.startswith("https://bitbucket.org/"):
                    # The title is what the window manager is told to focus, so
                    # it has to be the row's own title, looked up here rather
                    # than trusted from the client.
                    title = next(
                        (change.title for change in db.get_payroll_changes(200)
                         if change.url == url),
                        None,
                    )
                    await asyncio.to_thread(wm.open_url, url, title)

            elif action == "todo_add":
                title = data.get("title")
                kind = data.get("kind")
                if isinstance(title, str) and title.strip():
                    await assistant.add_manual_todo(title, kind if isinstance(kind, str) else "check")

            elif action in ("todo_done", "todo_dismiss", "todo_snooze", "todo_accept"):
                row_id = data.get("id")
                if isinstance(row_id, int) and not isinstance(row_id, bool):
                    state_name = {
                        "todo_done": "done",
                        "todo_dismiss": "dismissed",
                        "todo_snooze": "snoozed",
                        "todo_accept": "open",
                    }[action]
                    snooze_until = time.time() + 86400 if action == "todo_snooze" else None
                    if db.set_todo_state(row_id, state_name, snooze_until):
                        await broadcast_todos()

            elif action == "olympus_ack":
                # No client input: the server acknowledges the issue keys its
                # own last poll reported, so a dashboard cannot silence an
                # issue it was never shown.
                olympus_client.ack_current()
                await broadcast_olympus()

            elif action == "olympus_open":
                # The URL comes only from server config: a client-supplied URL
                # would let any dashboard string open arbitrary pages.
                cfg = config.olympus
                if cfg is None or not cfg.url:
                    await _send(websocket, {"type": "focus_ack", "appId": "olympus", "success": False})
                else:
                    if _extension_conns:
                        # The extension activates an existing Olympus tab, or
                        # creates a window when none is open, then acks.
                        await _broadcast(_extension_conns, {
                            "type": "focus_or_open",
                            "appId": "olympus",
                            "url": cfg.url,
                        })
                    else:
                        await asyncio.to_thread(wm.open_url, cfg.url, "Olympus")
                    await _send(websocket, {"type": "focus_ack", "appId": "olympus", "success": True})

            elif action == "focus":
                app_id = data.get("appId", "")
                notif_id = data.get("notifId")  # D-Bus notification ID for deep-linking
                raw_conversation = data.get("conversation")
                conversation = (
                    raw_conversation.strip()[:120]
                    if isinstance(raw_conversation, str) and raw_conversation.strip()
                    else ""
                )
                logger.info(
                    f"Dashboard → focus: app={app_id} notif_id={notif_id} "
                    f"conversation={conversation or '-'}"
                )
                app_config = config.get(app_id)
                if app_config is None:
                    await _send(websocket, {"type": "focus_ack", "appId": app_id, "success": False})
                    continue

                # Try D-Bus action invocation first (deep-link to specific chat)
                action_invoked = False
                if notif_id is not None:
                    from action_invoker import invoke_action_sync
                    action_invoked = invoke_action_sync(notif_id, "default")
                    if action_invoked:
                        logger.info(f"Deep-linked via ActionInvoked: app={app_id} notif_id={notif_id}")

                if app_config.type == "browser":
                    # Always send extension tab focus — ActionInvoked handles deep-linking
                    # (opening the specific channel), while the extension tab focus handles
                    # switching to the correct tab and window. They complement each other.
                    tabs = [t for t in state.get_all() if t.app_id == app_id]
                    if not _extension_conns:
                        await _send(websocket, {
                            "type": "focus_ack",
                            "appId": app_id,
                            "success": False,
                            "reason": "no_extension",
                        })
                    elif not tabs:
                        await _send(websocket, {
                            "type": "focus_ack",
                            "appId": app_id,
                            "success": False,
                            "reason": "no_tab",
                        })
                    else:
                        tab = max(tabs, key=lambda t: t.last_time)
                        focus_msg = {
                            "type": "focus",
                            "appId": app_id,
                            "tabId": tab.tab_id,
                            "windowId": tab.window_id,
                            "title": tab.title,
                        }
                        if conversation:
                            focus_msg["conversation"] = conversation
                        await _broadcast(_extension_conns, focus_msg)
                        # The extension switches the tab and window and replies
                        # with focus_ack; ws_extension forwards that ack. The
                        # workspace jump happens there too.
                else:
                    # Native app: try action invocation first, then focus window
                    # and switch to its workspace so the user lands on the right desktop
                    wm_class = app_config.windowClass
                    desktop_id = app_config.desktopId
                    if wm_class:
                        success = wm.focus_window_by_class_and_switch(wm_class, desktop_id)
                    else:
                        success = False
                    await _send(websocket, {"type": "focus_ack", "appId": app_id, "success": success})

                # Close GNOME notification to keep 1:1 sync with Birdeye
                if notif_id is not None:
                    from action_invoker import close_notification_sync
                    close_notification_sync(notif_id)

    except WebSocketDisconnect:
        pass
    except Exception as e:
        logger.warning(f"Dashboard WS error: {e}")
    finally:
        _dashboard_conns.discard(websocket)
