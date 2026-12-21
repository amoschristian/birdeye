"""Jira mention poller — comments that @mention the user, on any ticket.

The Jira notification inbox (Direct/Watching) has no public REST API, so
this reconstructs the Direct feed from its source material: one JQL search
for issues with a comment mentioning the current user, then per-issue
comment fetches. JQL is candidate generation only — a comment becomes an
assistant signal only when its ADF body contains a mention node with the
user's accountId, was not written by the user, and has not been seen
before. The comment text (plus thread context) is what Jev judges; see
assistant.judge_jira_burst.

Credentials are the same Atlassian account token Hera uses
(JIRA_CLOUD_ID / JIRA_EMAIL / JIRA_API_TOKEN in server/.env). Failures
never raise out of the loop.
"""

import asyncio
import datetime
import json
import logging
import math
import os
from pathlib import Path
from typing import Awaitable, Callable
from urllib.parse import urlparse

import httpx

import assistant
from db import db

logger = logging.getLogger(__name__)

HTTP_TIMEOUT_SECONDS = 30.0
CONFIG_PATH = Path(__file__).resolve().parent / "config.json"
SEEDED_KEY = "jira_seeded"


def load_jira_config() -> dict:
    """Read the `jira` section from config.json, like hera_client's loader."""
    try:
        with open(CONFIG_PATH) as handle:
            raw = json.load(handle)
    except (FileNotFoundError, json.JSONDecodeError) as error:
        logger.warning(f"jira: cannot read config ({error})")
        return {}
    section = raw.get("jira") if isinstance(raw, dict) else None
    return section if isinstance(section, dict) else {}


def adf_to_text(node) -> str:
    """Flatten an ADF body to plain text; mentions keep their display text."""
    parts: list[str] = []

    def walk(value):
        if isinstance(value, dict):
            kind = value.get("type")
            if kind == "text":
                parts.append(str(value.get("text") or ""))
            elif kind == "mention":
                parts.append(str((value.get("attrs") or {}).get("text") or ""))
            elif kind == "hardBreak":
                parts.append(" ")
            for child in value.values():
                if child is not value:
                    walk(child)
            if kind in ("paragraph", "heading", "listItem"):
                parts.append("\n")
        elif isinstance(value, list):
            for child in value:
                walk(child)

    walk(node or {})
    return " ".join("".join(parts).split())


def adf_mention_ids(node) -> set[str]:
    """Account ids @mentioned anywhere in an ADF body."""
    found: set[str] = set()

    def walk(value):
        if isinstance(value, dict):
            if value.get("type") == "mention":
                account_id = (value.get("attrs") or {}).get("id")
                if account_id:
                    found.add(str(account_id))
            for child in value.values():
                if child is not value:
                    walk(child)
        elif isinstance(value, list):
            for child in value:
                walk(child)

    walk(node or {})
    return found


def _parse_dt(value: str) -> datetime.datetime | None:
    try:
        parsed = datetime.datetime.fromisoformat(value or "")
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=datetime.timezone.utc)
    return parsed


class JiraClient:
    """Owns the Jira poll loop; hands mentioning bursts to the assistant."""

    def __init__(self):
        self._task: asyncio.Task | None = None
        self._on_update: Callable[[], Awaitable[None]] | None = None
        self._my_account_id: str | None = None
        self._warned_disabled = False

    def set_on_update(self, callback: Callable[[], Awaitable[None]]) -> None:
        self._on_update = callback

    def _credentials(self) -> tuple[str, str, str] | None:
        cloud_id = os.environ.get("JIRA_CLOUD_ID") or ""
        email = os.environ.get("JIRA_EMAIL") or ""
        token = os.environ.get("JIRA_API_TOKEN") or ""
        if not (cloud_id and email and token):
            return None
        base = f"https://api.atlassian.com/ex/jira/{cloud_id}"
        return base, email, token

    async def start(self) -> None:
        cfg = load_jira_config()
        if not cfg.get("enabled"):
            logger.info("jira: disabled (no jira config)")
            return
        if self._credentials() is None:
            logger.info("jira: disabled (JIRA_CLOUD_ID/JIRA_EMAIL/JIRA_API_TOKEN not set)")
            return
        interval = int(cfg.get("intervalSeconds") or 120)
        self._task = asyncio.create_task(self._loop_forever(interval))
        logger.info(f"jira: polling mentions every {interval}s")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    async def _loop_forever(self, interval: int) -> None:
        while True:
            try:
                await self._poll(interval)
            except asyncio.CancelledError:
                raise
            except Exception as error:  # never let the loop die
                logger.warning(f"jira: poll failed ({type(error).__name__}): {error}")
            await asyncio.sleep(max(30, interval))

    async def _poll(self, interval: int) -> None:
        creds = self._credentials()
        if creds is None:
            return
        base, email, token = creds
        auth = (email, token)
        window_minutes = max(15, math.ceil(interval / 60) * 2)
        jql = (
            f"comment ~ currentUser() AND updated >= -{window_minutes}m "
            "ORDER BY updated DESC"
        )
        async with httpx.AsyncClient(timeout=HTTP_TIMEOUT_SECONDS, auth=auth) as client:
            if self._my_account_id is None:
                me = await client.get(f"{base}/rest/api/3/myself")
                me.raise_for_status()
                self._my_account_id = str(me.json().get("accountId") or "")
                if not self._my_account_id:
                    logger.warning("jira: /myself returned no accountId; cannot filter mentions")
                    return

            search_res = await client.post(
                f"{base}/rest/api/3/search/jql",
                json={
                    "jql": jql,
                    "fields": ["summary", "status", "priority", "duedate"],
                    "maxResults": 50,
                },
            )
            search_res.raise_for_status()
            issues = search_res.json().get("issues") or []

            seeding = db.get_poller_state(SEEDED_KEY) is None
            judged_any = False
            for issue in issues:
                key = str(issue.get("key") or "")
                if not key:
                    continue
                fields = issue.get("fields") or {}
                host = urlparse(str(issue.get("self") or "")).netloc
                url = f"https://{host}/browse/{key}" if host else ""
                judged_any |= await self._judge_issue(
                    client, base, key,
                    summary=str(fields.get("summary") or ""),
                    url=url, seeding=seeding,
                )
            if seeding:
                db.set_poller_state(SEEDED_KEY, "1")
                logger.info(f"jira: seeded seen-comments from {len(issues)} issue(s); judging from next poll")
            if judged_any and self._on_update is not None:
                try:
                    await self._on_update()
                except Exception as error:
                    logger.debug(f"jira: update callback failed: {error}")

    async def _judge_issue(self, client: httpx.AsyncClient, base: str, key: str,
                           *, summary: str, url: str, seeding: bool) -> bool:
        """Fetch an issue's recent comments; judge the new mentioning ones."""
        res = await client.get(
            f"{base}/rest/api/3/issue/{key}/comment",
            params={"orderBy": "-created", "maxResults": 20},
        )
        res.raise_for_status()
        comments = res.json().get("comments") or []
        chronological = list(reversed(comments))

        fresh = []
        for comment in chronological:
            comment_id = str(comment.get("id") or "")
            author_id = str((comment.get("author") or {}).get("accountId") or "")
            if not comment_id or db.has_jira_comment_seen(comment_id):
                continue
            # Record before judging: an overlap poll must never re-judge.
            db.record_jira_comment_seen(comment_id, key)
            if seeding or author_id == self._my_account_id:
                continue
            if self._my_account_id in adf_mention_ids(comment.get("body")):
                fresh.append(comment)

        if not fresh:
            return False

        def render(comment: dict) -> dict:
            return {
                "id": str(comment.get("id") or ""),
                "author": str((comment.get("author") or {}).get("displayName") or "?"),
                "text": adf_to_text(comment.get("body"))[:500],
                "created": str(comment.get("created") or ""),
            }

        first_fresh_at = chronological.index(fresh[0]) if fresh[0] in chronological else 0
        prior = [f"{c['author']}: {c['text']}" for c in
                 (render(c) for c in chronological[:first_fresh_at])][-3:]
        await assistant.judge_jira_burst(
            issue_key=key,
            summary=summary,
            url=url,
            comments=[render(c) for c in fresh],
            prior_lines=prior,
            mentions_me=True,
        )
        return True


jira_client = JiraClient()
