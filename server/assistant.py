"""
Todo assistant — turns chat bursts and Jira mention comments into tracked
todos the panel can curate.

Jev only judges: each burst is sent once, with its context, and answered
with three typed probabilities (needs_check / needs_solution / urgency).
Everything else is deterministic — ticket keys are regex-extracted, kinds
and dedupe keys are derived, and a burst creates or refreshes at most one
todo. Jev-flagged asks land as pending proposals, never straight on the
list: the panel owner accepts one (→ open) or dismisses it (→ dismissed,
and it stays dismissed on a re-ask). A done one reopens — as a fresh
pending proposal — when the same ticket is asked about again. Todos typed
on the panel itself skip the gate and go straight to open.

Chat bursts settle per conversation: every new message resets a 30s idle
timer (capped at 120s so a busy room still gets judged). Judging is
deferred, never the alert path — previews, unread counts, and notification
rows behave exactly as before.
"""

import asyncio
import datetime
import logging
import re
import time
import uuid

import httpx

import jev
import room_scope
from config_loader import config
from db import db, conversation_key, snippet_hash
from notif_importance import has_handle_mention

logger = logging.getLogger(__name__)

DEBOUNCE_SECONDS = 30.0
MAX_BURST_SECONDS = 120.0
CONTEXT_PRIOR = 3
# Popup/TTS raw-score gate: MUST match the proposal finder in
# dashboard/src/cockpit/CockpitApp.tsx and announce_pending in server/tts.py
# (max(needs_check, needs_solution) * urgency / 2 >= 0.35). One threshold,
# one place: the old max>=0.75 gate created rows that never popped
# (raw<0.35) and missed rows that would have popped (raw>=0.35, max<0.75).
PROPOSAL_MIN_RAW_SCORE = 0.35
MAX_STATE_CHARS = 2500

_TICKET_RE = re.compile(r"\b((?:PRODUCT|PAYROLL|SUPPORT)-\d+)\b", re.IGNORECASE)

# Title summarizer: a chat model, not Jev (Jev returns only typed answers
# and cannot reword anything). Minimal reasoning is plenty for compressing
# a burst into one line, and the verbatim title is the fallback for every
# failure path — a todo is never lost to a summarizer error.
SUMMARY_ENDPOINT = "https://opencode.ai/zen/go/v1/chat/completions"
SUMMARY_MODEL = "muse-ember-1.1"
SUMMARY_TIMEOUT_SECONDS = 10.0
_SUMMARY_PROMPT = (
    "Write a short todo title for the panel owner from the chat messages "
    "below: one imperative line, at most 12 words, naming the ticket key "
    "verbatim if one is mentioned. Use only facts in the messages; do not "
    "invent details. Reply with the title only, no quotes, no preamble.\n\n"
)


async def summarize_title(text: str, fallback: str, ticket_keys: list[str]) -> str:
    """One-line title for a chat burst, or the verbatim fallback on any failure."""
    api_key = jev.opencode_go_api_key()
    if not api_key or not text.strip():
        return fallback
    try:
        async with httpx.AsyncClient(timeout=SUMMARY_TIMEOUT_SECONDS) as client:
            response = await client.post(
                SUMMARY_ENDPOINT,
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                    "User-Agent": "opencode/1.0",
                    "x-opencode-session": str(uuid.uuid4()),
                },
                json={
                    "model": SUMMARY_MODEL,
                    "reasoning_effort": "minimal",
                    "temperature": 0.3,
                    "max_tokens": 256,
                    "messages": [{"role": "user", "content": _SUMMARY_PROMPT + text[:1500]}],
                },
            )
            response.raise_for_status()
            content = response.json()["choices"][0]["message"].get("content") or ""
    except Exception as error:
        logger.info(f"assistant: title summary failed ({type(error).__name__}), using verbatim")
        return fallback

    title = " ".join(content.strip().strip('"').splitlines()).strip()
    title = " ".join(title.split())
    if not (8 <= len(title) <= 90):
        return fallback
    if ticket_keys and ticket_keys[0] not in title:
        return fallback
    return title

_pending: dict[str, asyncio.Task] = {}
_started: dict[str, float] = {}


def extract_ticket_keys(text: str) -> list[str]:
    """Ticket keys mentioned in text, uppercased, order-stable, deduped."""
    seen: list[str] = []
    for match in _TICKET_RE.findall(text or ""):
        key = match.upper()
        if key not in seen:
            seen.append(key)
    return seen


def todo_payload(todo: dict) -> dict:
    """Wire shape: the row plus its derived priority score and band."""
    payload = dict(todo)
    score, band = db.todo_score(todo)
    payload["attention_score"] = round(score, 4)
    payload["attention_band"] = band
    return payload


def _burst_key(app_id: str, conversation: str) -> str:
    return f"{app_id}|{conversation_key(conversation)}"


def schedule_chat_burst(app_id: str, conversation: str) -> None:
    """(Re)arm the settle timer for one conversation. Never blocks."""
    app = config.get(app_id)
    if app is None:
        return
    if room_scope.is_noise(app, conversation):
        # Consumed without judging, so noise traffic cannot accumulate as
        # forever-unclassified events ahead of real conversations.
        ids = [
            event["id"]
            for event in db.get_unclassified_for_conversation(
                app_id, conversation_key(conversation)
            )
        ]
        db.mark_chat_events_classified(ids)
        return
    key = _burst_key(app_id, conversation)
    now = time.monotonic()
    _started.setdefault(key, now)
    pending = _pending.get(key)
    if pending is not None and not pending.done():
        pending.cancel()
    elapsed = now - _started[key]
    delay = DEBOUNCE_SECONDS
    if elapsed + delay > MAX_BURST_SECONDS:
        delay = max(1.0, MAX_BURST_SECONDS - elapsed)
    task = asyncio.create_task(_run_burst(key, app_id, conversation, delay))
    _pending[key] = task


async def _run_burst(key: str, app_id: str, conversation: str, delay: float) -> None:
    try:
        await asyncio.sleep(delay)
    except asyncio.CancelledError:
        return
    _pending.pop(key, None)
    _started.pop(key, None)
    await judge_chat_burst(app_id, conversation)


ROLLOUT_KEY = "assistant_rollout_at"


def rehydrate() -> None:
    """Re-schedule bursts for unjudged events after a restart.

    Only the first run (rollout) may discard unjudged history: events older
    than the rollout epoch were never going to be judged. Every later start
    reschedules *all* pending conversations, however old — a pending burst
    lost to a long outage is still an ask someone is waiting on.
    """
    now = time.time()
    epoch_raw = db.get_poller_state(ROLLOUT_KEY)
    if epoch_raw is None:
        db.set_poller_state(ROLLOUT_KEY, str(now))
        epoch = now
    else:
        try:
            epoch = float(epoch_raw)
        except ValueError:
            epoch = now
    consumed = db.mark_unclassified_before(epoch)
    if consumed:
        logger.info(f"assistant: consumed {consumed} pre-rollout backlog event(s)")
    conversations = db.get_unclassified_conversation_keys(since_received_at=epoch)
    for app_id, conversation in conversations:
        schedule_chat_burst(app_id, conversation)
    if conversations:
        logger.info(f"assistant: re-scheduled {len(conversations)} burst(s) from before restart")


async def snooze_watcher() -> None:
    """Broadcast when snoozes expire, so dashboards unhide todos on time
    instead of whenever some unrelated event happens to refresh them."""
    while True:
        await asyncio.sleep(60)
        try:
            if db.expire_snoozed_todos() > 0:
                from ws import broadcast_todos
                await broadcast_todos()
        except asyncio.CancelledError:
            raise
        except Exception as error:
            logger.warning(f"assistant: snooze watcher failed ({type(error).__name__}): {error}")


def _forward_fill_senders(events: list[dict], app) -> None:
    """Grouped-message continuations arrive with no sender. They belong to
    whoever spoke just before them in the same burst, so carry that author
    (and the mine flag, when that author is the user) forward."""
    prev_sender = ""
    for event in events:
        sender = (event.get("sender") or "").strip()
        if not sender and prev_sender:
            event["sender"] = prev_sender
            if app is not None and app.is_self_sender(prev_sender):
                event["mine"] = True
            sender = prev_sender
        if sender:
            prev_sender = sender


def _sender_label(event: dict, conversation: str = "") -> str:
    """Who wrote this line. The tracker sometimes captures a message with
    no sender; in a DM the conversation names the other person, which is
    the best available label — in a channel there is none, so say so."""
    sender = (event.get("sender") or "").strip()
    if sender:
        return sender
    name = (conversation or "").strip().lstrip("@#").strip()
    if (conversation or "").strip().startswith("@") and name:
        return name
    return "unknown"


def _format_lines(events: list[dict], conversation: str = "") -> str:
    lines = []
    prev_snippet = None
    for event in events:
        snippet = event.get("snippet") or ""
        sender = _sender_label(event, conversation)
        if snippet and snippet == prev_snippet:
            # Duplicate capture of the previous line (see ws ingest dedupe);
            # keep whichever copy named the sender.
            if lines and ": " in lines[-1] and lines[-1].split(": ", 1)[0].endswith("unknown") and event.get("sender"):
                prefix = "[me] " if event.get("mine") else ""
                lines[-1] = f"{prefix}{sender}: {snippet}"
            continue
        prev_snippet = snippet
        prefix = "[me] " if event.get("mine") else ""
        lines.append(f"{prefix}{sender}: {snippet}")
    return "\n".join(lines)


async def judge_chat_burst(app_id: str, conversation: str) -> None:
    events = db.get_unclassified_for_conversation(
        app_id, conversation_key(conversation)
    )
    if not events:
        return
    # Events the user has already seen in the open conversation (read_at set
    # when a snapshot showed it read) are consumed without judging: a todo
    # popup for a conversation they are actively chatting in is noise.
    unread = [event for event in events if not event.get("read_at")]
    try:
        if unread:
            await _judge_chat_events(app_id, conversation, unread)
    finally:
        # Consumed either way: re-judging the same burst on every restart or
        # new message would burn model calls for no new signal. A failed
        # call is logged by jev.classify_assistant.
        db.mark_chat_events_classified([event["id"] for event in events])


async def _judge_chat_events(app_id: str, conversation: str, events: list[dict]) -> None:
    app = config.get(app_id)
    if app is not None and room_scope.is_noise(app, conversation):
        return
    if all(event.get("mine") or event.get("kind") == "reaction" for event in events):
        return
    _forward_fill_senders(events, app)

    burst_text = "\n".join(event.get("snippet") or "" for event in events)
    ticket_keys = extract_ticket_keys(burst_text)
    mentions_me = has_handle_mention(conversation, burst_text) or any(
        not event.get("mine")
        and conversation_key(event.get("conversation")) == conversation_key(event.get("sender"))
        and bool(conversation_key(event.get("sender")))
        for event in events
    )

    prior = db.get_classified_context(
        app_id, conversation_key(conversation), events[0]["event_ts"], CONTEXT_PRIOR,
    )
    context = _format_lines(prior, conversation)
    message = _format_lines(events, conversation)
    state = {
        "source": "chat",
        "app": app.name if app else app_id,
        "conversation": conversation,
        "prior_messages": context[-1000:],
        "message": message[-MAX_STATE_CHARS:],
        "ticket_keys": ",".join(ticket_keys),
        "mentions_me": mentions_me,
        "now": datetime.datetime.now().astimezone().strftime("%Y-%m-%d %H:%M %A %Z"),
    }
    needs_check, needs_solution, urgency, model = await jev.classify_assistant(state)
    if needs_check is None or needs_solution is None or urgency is None:
        logger.info(f"assistant: no judgement for chat burst app={app_id} conv={conversation!r}")
        return

    last = events[-1]
    first_ask = next(
        (e for e in reversed(events) if not e.get("mine") and e.get("kind") != "reaction"),
        last,
    )
    title = f"{first_ask.get('sender') or ''}: {first_ask.get('snippet') or ''}".strip(" :")
    dedupe_prefix = (
        f"ticket|{ticket_keys[0]}" if ticket_keys else
        f"chat|{app_id}|{conversation_key(conversation)}|{snippet_hash(message)}"
    )
    await _apply_decision(
        dedupe_prefix=dedupe_prefix,
        title=title or conversation,
        # The full burst, not the last line: the title already carries the
        # ask, so the snippet's job is the context around it.
        snippet=message[:500],
        source_type="chat",
        source_ref=",".join(str(e["id"]) for e in events[-5:]),
        app_id=app_id,
        conversation=conversation,
        sender=first_ask.get("sender") or "",
        ticket_key=ticket_keys[0] if ticket_keys else "",
        url="",
        mentions_me=mentions_me,
        needs_check=needs_check,
        needs_solution=needs_solution,
        urgency=urgency,
        model=model,
        summarize_text=message,
        ticket_keys=ticket_keys,
    )


async def judge_jira_burst(
    *, issue_key: str, summary: str, url: str,
    comments: list[dict], prior_lines: list[str], mentions_me: bool = True,
) -> None:
    """Judge one issue's new mentioning comments as a single burst.

    `comments` are {author, text, created} dicts, oldest first; `prior_lines`
    are the thread's preceding comments rendered the same way.
    """
    message = "\n".join(f"{c['author']}: {c['text']}" for c in comments)
    state = {
        "source": "jira_comment",
        "ticket": issue_key,
        "title": summary,
        "prior_messages": "\n".join(prior_lines[-CONTEXT_PRIOR:])[-1000:],
        "message": message[-MAX_STATE_CHARS:],
        "ticket_keys": issue_key,
        "mentions_me": mentions_me,
        "now": datetime.datetime.now().astimezone().strftime("%Y-%m-%d %H:%M %A %Z"),
    }
    needs_check, needs_solution, urgency, model = await jev.classify_assistant(state)
    if needs_check is None or needs_solution is None or urgency is None:
        logger.info(f"assistant: no judgement for jira burst {issue_key}")
        return
    last = comments[-1]
    await _apply_decision(
        dedupe_prefix=f"ticket|{issue_key}",
        title=summary or issue_key,
        snippet=(last["text"] or "")[:500],
        source_type="jira_comment",
        source_ref=f"{issue_key}:{last.get('id', '')}",
        app_id="jira",
        conversation=issue_key,
        sender=last["author"],
        ticket_key=issue_key,
        url=url,
        mentions_me=mentions_me,
        needs_check=needs_check,
        needs_solution=needs_solution,
        urgency=urgency,
        model=model,
    )


async def add_manual_todo(title: str, kind: str) -> dict | None:
    """A todo the user typed in on the panel. No Jev verdict — the human is
    the judge here, so probabilities stay null and score derives to quiet;
    it sorts by recency among the unranked until a real ask outranks it."""
    text = " ".join(str(title or "").split())[:200]
    if not text or kind not in ("check", "solve"):
        return None
    ticket_keys = extract_ticket_keys(text)
    todo = db.upsert_todo(
        kind=kind,
        title=text,
        snippet=text,
        source_type="manual",
        source_ref="",
        app_id="manual",
        conversation="",
        sender="",
        ticket_key=ticket_keys[0] if ticket_keys else "",
        url="",
        needs_check=None,
        needs_solution=None,
        urgency=None,
        jev_model=None,
        mentions_me=False,
        dedupe_key=f"manual|{kind}|{snippet_hash(text.lower())}",
    )
    if todo is None:
        return None
    # Re-adding what was dismissed is an explicit change of mind.
    if todo["state"] == "dismissed":
        db.set_todo_state(todo["id"], "open")
        todo = {**todo, "state": "open"}
    logger.info(f"assistant: manual todo #{todo['id']} ({kind}) {text[:60]!r}")
    from ws import broadcast_todos
    await broadcast_todos()
    return todo


async def _apply_decision(*, dedupe_prefix: str, title: str, snippet: str,
                          source_type: str, source_ref: str, app_id: str,
                          conversation: str, sender: str, ticket_key: str,
                          url: str, mentions_me: bool, needs_check: float,
                          needs_solution: float, urgency: float,
                          model: str | None, summarize_text: str | None = None,
                          ticket_keys: list[str] | None = None) -> None:
    needs_check = needs_check or 0
    needs_solution = needs_solution or 0
    urgency = urgency or 0
    raw = max(needs_check, needs_solution) * urgency / 2
    if raw < PROPOSAL_MIN_RAW_SCORE:
        logger.info(
            f"assistant: no todo ({source_type} {ticket_key or conversation!r} "
            f"check={needs_check:.2f} solve={needs_solution:.2f} urgency={urgency:.2f} raw={raw:.2f})"
        )
        return
    kind = "solve" if needs_solution >= needs_check else "check"
    # Chat titles are verbatim sender lines; a one-line summary reads better
    # in a list. Jira keeps the ticket summary — already a proper title.
    if source_type == "chat" and summarize_text:
        title = await summarize_title(summarize_text, title, ticket_keys or [])
    todo = db.upsert_todo(
        kind=kind,
        title=title,
        snippet=snippet,
        source_type=source_type,
        source_ref=source_ref,
        app_id=app_id,
        conversation=conversation,
        sender=sender,
        ticket_key=ticket_key,
        url=url,
        needs_check=needs_check,
        needs_solution=needs_solution,
        urgency=urgency,
        jev_model=model,
        mentions_me=mentions_me,
        dedupe_key=f"{dedupe_prefix}|{kind}",
        state="pending",
    )
    if todo is None:
        return
    logger.info(
        f"assistant: todo #{todo['id']} ({kind}) {ticket_key or conversation!r} "
        f"check={needs_check:.2f} solve={needs_solution:.2f} urgency={urgency:.2f}"
    )
    from ws import broadcast_todos
    await broadcast_todos()
