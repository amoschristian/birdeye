"""
Jev attention ranking — server-side decision model for notifications.

Jev (jev-1.14) reads a piece of state and answers typed questions
with calibrated probabilities. We ask two:

  needs_me  (noul)  — does this require a reply, decision, or action from the
                      user personally?
  urgency   (score) — 0..2, how time-sensitive is it?

Those two probabilities are the only facts we persist. The band, the
"Important" chip and the sort score are derived from them at read time, so
the thresholds below can be retuned without re-calling the model or
migrating a single row.

One transport: OpenCode Go's SystemOne endpoint with OPENCODE_API_KEY
(`jev-1.14`) — the Go subscription, no subprocess, ~1s. Decision models draw
from the Go allowance at list price ($0.042/M input tokens); at ~480 tokens
per notification that is a rounding error against coding usage.

Every failure path (no key, offline, timeout, malformed answer) leaves
the row unclassified, which falls back to the rule the panel used before the
model existed. A notification is never held back waiting for this.
"""

import asyncio
import datetime
import json
import logging
import os
import time
from dataclasses import dataclass

import httpx

import room_scope
from config_loader import config
from db import db, Notification
from notif_importance import has_direct_mention, has_handle_mention, is_dm_notification

logger = logging.getLogger(__name__)

OPENCODE_GO_ENDPOINT = "https://opencode.ai/inference/go/systemone/v1/systemone"
OPENCODE_GO_TIMEOUT_SECONDS = 8.0
OPENCODE_GO_MODEL = "jev-1.14"
MAX_MESSAGE_CHARS = 1000

# ── Policy ────────────────────────────────────────────────────────
# Nothing persisted depends on these values; change them and every stored
# decision re-ranks on the next read.

PIN_NEEDS_ME = 0.85       # the model thinks this needs the user
PIN_URGENCY = 1.6         # on the 0..2 score: someone is waiting now
UNCERTAIN_NEEDS_ME = 0.4  # below this the model is saying no, not hesitating

# A DM or a mention of one of the user's handles is addressed to them, and no
# model reading of a single fragment gets to bury that. The floor only lifts a
# row's band and its sort score; the model's probabilities stay as stored, so
# within the addressed rows the ranking is still the model's.
ADDRESSED_FLOOR_SCORE = 0.5

# The same sender and room alerting repeatedly does not need a second
# decision. The notification title carries both on Discord and Google Chat.
DEDUPE_WINDOW_SECONDS = 120

_pending: set[asyncio.Task] = set()
_recent: dict[str, float] = {}
_warned_disabled = False


@dataclass(frozen=True)
class Attention:
    score: float
    band: str
    important: bool


def opencode_go_api_key() -> str | None:
    """The OpenCode Go API key (personal or service-account) for SystemOne."""
    return os.environ.get("OPENCODE_API_KEY") or None


def enabled() -> bool:
    return opencode_go_api_key() is not None


def start(notification: Notification, app=None) -> None:
    """Classify in the background. Never blocks the caller."""
    global _warned_disabled
    # A deploy/test room is answered by its room, not by the model: spending a
    # model call per pipeline alert would buy a ranking nothing reads.
    if room_scope.is_noise(app or config.get(notification.app_id), notification.summary):
        return
    if not enabled():
        if not _warned_disabled:
            logger.info("Jev disabled: no OPENCODE_API_KEY")
            _warned_disabled = True
        return
    task = asyncio.create_task(classify_and_apply(notification, app))
    _pending.add(task)
    task.add_done_callback(_pending.discard)


# ── Request ───────────────────────────────────────────────────────


def _questions() -> dict:
    return {
        "needs_me": {
            "type": "noul",
            "instructions": (
                "Does `message` require a reply, decision, or action from the "
                "recipient personally? A broadcast that only informs them does "
                "not need them. `title` names the sender and the room it came "
                "from; `mentions_me` says whether the recipient was named."
            ),
        },
        "urgency": {
            "type": "score",
            "instructions": "How time-sensitive is `message` for the recipient?",
            "criteria": [
                "No time pressure; can be handled whenever",
                "Should be handled today; nothing breaks if it waits",
                "A deadline or blocker is named; someone is waiting now",
            ],
        },
    }


def _state(notification: Notification, app, now: datetime.datetime) -> dict:
    return {
        "app": notification.app_name,
        "band": app.group if app is not None else "unknown",
        "title": notification.summary[:200],
        "message": (notification.body or "")[:MAX_MESSAGE_CHARS],
        "is_dm": is_dm_notification(notification.app_id, notification.summary),
        "mentions_me": has_direct_mention(notification.summary, notification.body),
        "now": now.strftime("%Y-%m-%d %H:%M %A %Z"),
    }


async def _ask(state: dict) -> tuple[float | None, float | None, str | None]:
    """Return (needs_me, urgency, model) or Nones when the call did not land."""
    body = await _ask_opencode_go(state)
    if body is None:
        return None, None, None

    answers = body.get("answers") or {}
    needs_me = _number(answers.get("needs_me"), "noul")
    urgency = _number(answers.get("urgency"), "score")
    model = body.get("model") or OPENCODE_GO_MODEL
    return needs_me, urgency, model


def _assistant_questions() -> dict:
    """Typed intent questions for the todo assistant (see assistant.py).

    `needs_check` — someone wants the recipient to verify or look into
    something. `needs_solution` — someone wants an answer, fix, root cause,
    or decision from the recipient. Urgency reuses the notification scale.
    """
    urgency = _questions()["urgency"]
    return {
        "needs_check": {
            "type": "noul",
            "instructions": (
                "Does `message` ask the recipient personally to check, verify, "
                "review, or look into something — a ticket, pull request, fix, "
                "number, or claim? The recipient is the panel owner named in "
                "`mentions_me`."
            ),
        },
        "needs_solution": {
            "type": "noul",
            "instructions": (
                "Does `message` ask the recipient personally for a solution, "
                "root cause, decision, fix, or answer they must come up with? "
                "A question addressed to them ('do you think this is a bug?', "
                "'can you provide the list?') counts; a status update that "
                "only informs them does not."
            ),
        },
        "urgency": urgency,
    }


async def classify_assistant(state: dict) -> tuple[float | None, float | None, float | None, str | None]:
    """Ask the intent questions for one assistant burst.

    Returns (needs_check, needs_solution, urgency, model); Nones when the
    call did not land (no key, offline, malformed) — the burst is then
    simply not judged, never held up.
    """
    try:
        body = await _ask_opencode_go(state, _assistant_questions())
    except Exception as error:
        logger.info(f"Jev assistant skipped ({type(error).__name__}): {error}")
        return None, None, None, None
    if body is None:
        return None, None, None, None
    answers = body.get("answers") or {}
    return (
        _number(answers.get("needs_check"), "noul"),
        _number(answers.get("needs_solution"), "noul"),
        _number(answers.get("urgency"), "score"),
        body.get("model") or OPENCODE_GO_MODEL,
    )


async def _ask_opencode_go(state: dict, questions: dict | None = None) -> dict | None:
    """OpenCode Go SystemOne: the Go allowance, over plain HTTP, no subprocess."""
    api_key = opencode_go_api_key()
    if not api_key:
        return None
    request = {
        "model": OPENCODE_GO_MODEL,
        "state": state,
        "questions": questions or _questions(),
    }
    async with httpx.AsyncClient(timeout=OPENCODE_GO_TIMEOUT_SECONDS) as client:
        response = await client.post(
            OPENCODE_GO_ENDPOINT,
            headers={"Authorization": f"Bearer {api_key}", "User-Agent": "birdeye-jev/1.0"},
            json=request,
        )
        response.raise_for_status()
        return response.json()


def _number(answer: object, field: str) -> float | None:
    if not isinstance(answer, dict):
        return None
    value = answer.get(field)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


# ── Flow ──────────────────────────────────────────────────────────


async def classify_and_apply(notification: Notification, app=None) -> None:
    if not enabled():
        return

    if _seen_recently(notification):
        logger.debug(f"Jev skipped (recent duplicate): app={notification.app_id}")
        return

    state = _state(notification, app, datetime.datetime.now().astimezone())
    try:
        needs_me, urgency, model = await _ask(state)
    except Exception as error:
        logger.info(f"Jev skipped ({type(error).__name__}): {error}")
        return

    if needs_me is None or urgency is None:
        logger.info(f"Jev returned no usable answer: app={notification.app_id}")
        return

    updated = db.set_notification_decision(notification.id, needs_me, urgency, model)
    if updated is None:
        return

    attention = attention_of(updated)
    db.log_decision(
        notification_id=updated.id,
        app_id=updated.app_id,
        needs_me=needs_me,
        urgency=urgency,
        model=model,
        band=attention.band,
        pin_needs_me=PIN_NEEDS_ME,
        pin_urgency=PIN_URGENCY,
    )
    _remember(notification)

    logger.info(
        f"Jev → app={updated.app_id} needs_me={needs_me:.2f} "
        f"urgency={urgency:.2f} band={attention.band}"
    )

    from ws import broadcast_state
    await broadcast_state()


def _seen_recently(notification: Notification) -> bool:
    key = f"{notification.app_id}|{notification.summary.lower()}"
    now = time.time()
    for stale_key, seen_at in list(_recent.items()):
        if now - seen_at > DEDUPE_WINDOW_SECONDS:
            del _recent[stale_key]
    return key in _recent


def _remember(notification: Notification) -> None:
    key = f"{notification.app_id}|{notification.summary.lower()}"
    _recent[key] = time.time()


# ── Policy: probabilities → what the panel shows ───────────────────


def addressed_to_me(notification: Notification) -> bool:
    """A 1:1 DM, or one of the user's own handles named in the text."""
    return is_dm_notification(
        notification.app_id, notification.summary
    ) or has_handle_mention(notification.summary, notification.body)


def attention_of(notification: Notification) -> Attention:
    # Room scope outranks attention: a pipeline alert is unanswered by design,
    # so it never earns a band that competes with a person waiting on a reply.
    if room_scope.is_noise(config.get(notification.app_id), notification.summary):
        return Attention(score=0.0, band="quiet", important=False)

    attention = _derived_attention(notification)
    if attention.band == "pinned" or not addressed_to_me(notification):
        return attention
    return Attention(
        score=max(attention.score, ADDRESSED_FLOOR_SCORE),
        band="pinned",
        important=True,
    )


def _derived_attention(notification: Notification) -> Attention:
    needs_me = notification.needs_me
    urgency = notification.urgency

    # Unclassified: no decision (yet, or ever). Keep the rule the panel used
    # before the model existed so the fallback is byte-for-byte today's board.
    if needs_me is None or urgency is None:
        return Attention(
            score=1.0 if notification.is_important else 0.0,
            band="unclassified",
            important=notification.is_important,
        )

    score = needs_me * (urgency / 2.0)

    if needs_me >= PIN_NEEDS_ME and urgency >= PIN_URGENCY:
        return Attention(score=score, band="pinned", important=True)
    if needs_me >= PIN_NEEDS_ME:
        return Attention(score=score, band="top", important=False)
    if needs_me >= UNCERTAIN_NEEDS_ME:
        # The model is torn. Defer to the old rule rather than invent a band.
        return Attention(
            score=1.0 if notification.is_important else 0.0,
            band="unclassified",
            important=notification.is_important,
        )
    if urgency >= PIN_URGENCY:
        return Attention(score=score, band="current", important=False)
    return Attention(score=score, band="quiet", important=False)


def notification_payload(notification: Notification) -> dict:
    """Wire shape: the row plus what the panel needs, all derived here."""
    payload = dict(notification.__dict__)
    group = room_scope.room_group(config.get(notification.app_id), notification.summary)
    payload["room"] = room_scope.room_of(notification.summary)
    payload["room_scope"] = group["key"] if group else None
    attention = attention_of(notification)
    payload["is_important"] = attention.important
    payload["attention_score"] = round(attention.score, 4)
    payload["attention_band"] = attention.band
    return payload
