"""
Room-level routing for notifications that arrive from a shared space.

A Google Chat space notifies on every message, and most of that traffic is
deployment/test output or review requests aimed at the whole team. The room
decides which view a notification belongs to: the app's primary channel, or
one of the room groups declared in config.json.

Like the attention bands in jev.py, this is derived at read time from the room
name carried in the notification summary, so retuning config.json re-routes
history with no migration and no re-scoring.

Google Chat summary shapes seen in practice:

  "HRE PRO Code Review"                  a reaction on a room message
  "Aisyah Bellia (HRE PRO Code Review)"  a message in that room
  "Codepipeline (App) (Notification)"    a bot in that room
  "Thread in: HRE PRO Code Review"       a thread reply
"""

import re

_THREAD_PREFIX = re.compile(r"^Thread\s+in:\s*", re.IGNORECASE)

# Discord wraps each summary segment in bidi isolates; they carry no meaning
# here and would become part of the room key the dashboard groups by.
_BIDI_ISOLATES = re.compile(r"[\u2068\u2069]")

# The room is the last parenthesised segment. `[^()]*` keeps the match anchored
# to the final group, so "Codepipeline (App) (Notification)" splits into the bot
# name and the room rather than swallowing both.
_TRAILING_ROOM = re.compile(r"^(?P<sender>.*?)\s*\((?P<room>[^()]*)\)\s*$")


def _normalize(value: str) -> str:
    return " ".join((value or "").split()).lower()


def _clean(summary: str) -> str:
    text = _BIDI_ISOLATES.sub("", summary or "")
    return _THREAD_PREFIX.sub("", text.strip()).strip()


def room_of(summary: str) -> str:
    """The room a notification came from, or the bare summary when there is none."""
    text = _clean(summary)
    match = _TRAILING_ROOM.match(text)
    if match:
        return match.group("room").strip()
    return text


def sender_of(summary: str) -> str:
    """The person or bot that posted, or an empty string when the summary names only a room."""
    text = _clean(summary)
    match = _TRAILING_ROOM.match(text)
    if match:
        return match.group("sender").strip()
    return ""


def room_group(app, summary: str) -> dict | None:
    """The configured room group this notification belongs to, or None for primary."""
    groups = getattr(app, "roomGroups", None) or []
    room = _normalize(room_of(summary))
    for group in groups:
        for name in group.get("rooms", []):
            needle = _normalize(name)
            if needle and needle in room:
                return group
    return None


def is_noise(app, summary: str) -> bool:
    """True when the notification belongs to a configured non-primary room."""
    return room_group(app, summary) is not None
