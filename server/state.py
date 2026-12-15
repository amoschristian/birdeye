import time
from pydantic import BaseModel, Field


SNAPSHOT_FRESH_SECONDS = 60


class TabState(BaseModel):
    tab_id: int
    window_id: int
    app_id: str
    app_name: str
    unread: int
    title: str = ""
    last_message: str | None = None
    last_time: float
    # Extension chat_state snapshot (browser apps). unread is derived from the
    # title count when present, otherwise from the conversation unread counts.
    unread_title: int | None = None
    conversations: list[dict] = Field(default_factory=list)
    chat_updated_at: float | None = None


_tabs: dict[str, TabState] = {}


def _clean_conversations(raw) -> list[dict]:
    if not isinstance(raw, list):
        return []
    conversations: list[dict] = []
    for item in raw[:50]:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()[:120]
        if not name:
            continue
        unread = item.get("unread")
        if (
            isinstance(unread, bool)
            or not isinstance(unread, (int, float))
            or unread < 0
        ):
            unread = None
        else:
            unread = int(unread)
        entry = {"name": name, "unread": unread}
        snippet = item.get("snippet")
        if isinstance(snippet, str) and snippet.strip():
            entry["snippet"] = snippet.strip()[:200]
        sender = item.get("sender")
        if isinstance(sender, str) and sender.strip():
            entry["sender"] = sender.strip()[:80]
        ts = item.get("ts")
        if isinstance(ts, (int, float)) and not isinstance(ts, bool):
            entry["ts"] = float(ts)
        conversations.append(entry)
    return conversations


def _sum_conversation_unread(conversations: list[dict]) -> int:
    total = 0
    for conversation in conversations:
        unread = conversation.get("unread")
        if isinstance(unread, int) and not isinstance(unread, bool) and unread > 0:
            total += unread
    return total


def update_tab(data: dict) -> TabState:
    key = f"{data['appId']}:{data['tabId']}"
    now = time.time()

    existing = _tabs.get(key)
    if existing:
        existing.unread = data.get("unread", existing.unread)
        # "title" in an update is the tab title; in a notification it is the
        # notification text, which is not what identifies the browser window.
        if data.get("type") != "notification":
            existing.title = data.get("title", existing.title)
        existing.last_time = now
        if data.get("type") == "notification":
            existing.last_message = data.get("body", data.get("title", existing.last_message))
            existing.window_id = data.get("windowId", existing.window_id)
        return existing

    # Clean up stale entries for the same tab with a different appId
    # (happens when extension reloads with a changed provider id)
    tab_id = data["tabId"]
    stale_keys = [k for k, v in _tabs.items() if v.tab_id == tab_id and k != key]
    for sk in stale_keys:
        del _tabs[sk]

    tab = TabState(
        tab_id=tab_id,
        window_id=data.get("windowId", 0),
        app_id=data["appId"],
        app_name=data.get("appName", ""),
        unread=data.get("unread", 0),
        title="" if data.get("type") == "notification" else data.get("title", ""),
        last_message=data.get("body", data.get("title", "")),
        last_time=now,
    )
    _tabs[key] = tab
    return tab


def update_chat_state(data: dict) -> TabState:
    """Store an extension chat snapshot for one browser tab."""
    key = f"{data['appId']}:{data['tabId']}"
    now = time.time()

    raw_title_unread = data.get("unreadTitle")
    if (
        isinstance(raw_title_unread, bool)
        or not isinstance(raw_title_unread, (int, float))
        or raw_title_unread < 0
    ):
        unread_title = None
    else:
        unread_title = int(raw_title_unread)

    conversations = _clean_conversations(data.get("conversations"))
    unread = (
        unread_title
        if unread_title is not None
        else _sum_conversation_unread(conversations)
    )
    try:
        window_id = int(data.get("windowId") or 0)
    except (TypeError, ValueError):
        window_id = 0
    latest_snippet = next(
        (c.get("snippet") for c in conversations if c.get("snippet")), None
    )

    existing = _tabs.get(key)
    if existing:
        existing.unread = unread
        existing.unread_title = unread_title
        existing.conversations = conversations
        existing.chat_updated_at = now
        existing.title = str(data.get("title") or existing.title)[:300]
        existing.window_id = window_id or existing.window_id
        if data.get("appName"):
            existing.app_name = data["appName"]
        if latest_snippet:
            existing.last_message = latest_snippet
        existing.last_time = now
        return existing

    tab_id = data["tabId"]
    stale_keys = [k for k, v in _tabs.items() if v.tab_id == tab_id and k != key]
    for sk in stale_keys:
        del _tabs[sk]

    tab = TabState(
        tab_id=tab_id,
        window_id=window_id,
        app_id=data["appId"],
        app_name=data.get("appName", ""),
        unread=unread,
        title=str(data.get("title") or "")[:300],
        last_message=latest_snippet or "",
        last_time=now,
        unread_title=unread_title,
        conversations=conversations,
        chat_updated_at=now,
    )
    _tabs[key] = tab
    return tab


def fresh_chat_tabs(
    app_id: str, max_age: float = SNAPSHOT_FRESH_SECONDS, now: float | None = None
) -> list[TabState]:
    current = time.time() if now is None else now
    return [
        tab
        for tab in _tabs.values()
        if tab.app_id == app_id
        and tab.chat_updated_at is not None
        and current - tab.chat_updated_at <= max_age
    ]


def has_fresh_snapshot(app_id: str, max_age: float = SNAPSHOT_FRESH_SECONDS) -> bool:
    return bool(fresh_chat_tabs(app_id, max_age=max_age))


def snapshot_unread(tab: TabState) -> int:
    if tab.unread_title is not None:
        return max(0, int(tab.unread_title))
    if tab.conversations:
        return max(0, _sum_conversation_unread(tab.conversations))
    return max(0, int(tab.unread or 0))


def remove_tab(app_id: str, tab_id: int):
    _tabs.pop(f"{app_id}:{tab_id}", None)


def get_all() -> list[TabState]:
    return list(_tabs.values())
