"""Argus payroll pull requests — the only source the payroll board reads.

Argus (a separate app in ~/dev/argus, 127.0.0.1:9735) owns the Bitbucket poll,
the payroll classification (per-repo paths, keywords, then Jev), draft / merged /
declined handling, and PR self-review. Birdeye no longer talks to Bitbucket: it
polls one list endpoint and mirrors the result into `payroll_changes`, which is
what the board renders.

The poll is a single GET with a short timeout, so it cannot hold the event loop
for long. A failed poll touches nothing: the board keeps the last good list
instead of emptying itself because Argus restarted.
"""

import asyncio
import logging
from typing import Awaitable, Callable

import httpx

from config_loader import config
from db import db

logger = logging.getLogger(__name__)

HTTP_TIMEOUT_SECONDS = 5.0
PRS_PATH = "/api/prs"
STALE_LIMIT = 500


def _int(value, default: int = 0) -> int:
    """A tolerant int, because one bad row must not fail the whole poll."""
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


class ArgusClient:
    """Polls Argus and mirrors its payroll pull requests into SQLite."""

    def __init__(self):
        self._task: asyncio.Task | None = None
        self._on_update: Callable[[], Awaitable[None]] | None = None

    # lifecycle

    def set_on_update(self, callback: Callable[[], Awaitable[None]]) -> None:
        """Register the async callback run after every successful poll (a broadcast)."""
        self._on_update = callback

    async def start(self) -> None:
        cfg = config.argus
        if cfg is None or not cfg.enabled:
            logger.info("argus: disabled (no argus config)")
            return
        self._task = asyncio.create_task(self._loop_forever(cfg))
        logger.info(f"argus: polling {cfg.url} every {cfg.intervalSeconds}s")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    async def _loop_forever(self, cfg) -> None:
        while True:
            try:
                await self.refresh()
            except asyncio.CancelledError:
                raise
            except Exception as error:  # never let the loop die
                logger.warning(f"argus: poll failed ({type(error).__name__}): {error}")
            await asyncio.sleep(max(5, cfg.intervalSeconds))

    # work

    async def refresh(self) -> int:
        """Poll now and return how many board rows moved."""
        cfg = config.argus
        if cfg is None or not cfg.enabled:
            return 0
        return await self._poll(cfg)

    async def _poll(self, cfg) -> int:
        """One GET plus the mirror. Any failure leaves the board untouched."""
        url = f"{cfg.url.rstrip('/')}{PRS_PATH}"
        try:
            async with httpx.AsyncClient(
                timeout=HTTP_TIMEOUT_SECONDS, follow_redirects=True
            ) as client:
                response = await client.get(url)
                response.raise_for_status()
                body = response.json()
        except Exception as error:
            logger.warning(f"argus: poll failed ({type(error).__name__}: {error})")
            return 0

        if not isinstance(body, list):
            logger.warning(f"argus: poll failed (unexpected body: {type(body).__name__})")
            return 0

        open_count, moved = self._mirror(body)
        if moved:
            logger.info(
                f"argus: poll ok, {open_count} open payroll PR(s) ({moved} changed)"
            )
        else:
            logger.debug(f"argus: poll ok, {open_count} open payroll PR(s)")

        if self._on_update is not None:
            try:
                await self._on_update()
            except Exception as error:
                logger.debug(f"argus: update callback failed: {error}")
        return moved

    def _mirror(self, prs: list) -> tuple[int, int]:
        """Write the list into the board and drop rows Argus no longer lists.

        The mirror carries no acknowledgement state: every row Argus lists is
        upserted, and its metadata (title, commit, counters) is refreshed from
        the poll.
        """
        moved = 0
        seen_keys: set[tuple[str, int]] = set()
        for pr in prs:
            if not isinstance(pr, dict):
                continue
            repo = str(pr.get("repo") or "")
            pr_id = _int(pr.get("pr_id"))
            if not repo or pr_id == 0:
                continue
            seen_keys.add((repo, pr_id))
            matched_paths = pr.get("matched_paths")
            matched_terms = pr.get("matched_terms")
            review_status = pr.get("review_status")
            if not isinstance(review_status, str):
                review_status = ""
            raw_findings = pr.get("findings_count")
            findings_count = (
                _int(raw_findings)
                if isinstance(raw_findings, (int, float)) and not isinstance(raw_findings, bool)
                else None
            )
            if db.upsert_payroll_change(
                repo=repo,
                pr_id=pr_id,
                title=pr.get("title") or "",
                author=pr.get("author") or "",
                state=pr.get("state") or "OPEN",
                source_branch=pr.get("source_branch") or "",
                destination_branch=pr.get("destination_branch") or "",
                url=pr.get("url") or "",
                source_commit=pr.get("source_commit") or "",
                updated_on=pr.get("updated_on") or "",
                file_count=_int(pr.get("file_count")),
                matched_paths=matched_paths if isinstance(matched_paths, list) else [],
                matched_terms=matched_terms if isinstance(matched_terms, list) else [],
                reason=pr.get("reason") or "",
                jev_payroll=pr.get("jev_payroll"),
                review_status=review_status,
                findings_count=findings_count,
            ):
                moved += 1

        for change in db.get_payroll_changes(limit=STALE_LIMIT):
            if (change.repo, change.pr_id) in seen_keys:
                continue
            if db.delete_payroll_change(change.repo, change.pr_id):
                moved += 1
        return len(seen_keys), moved

    # payload

    @staticmethod
    def payload(change) -> dict:
        """Wire shape for one row, shared with the websocket broadcaster."""
        return payload(change)


def payload(change) -> dict:
    """Wire shape for one row — everything the panel renders."""
    return {
        "id": change.id,
        "repo": change.repo,
        "pr_id": change.pr_id,
        "title": change.title,
        "author": change.author,
        "source_branch": change.source_branch,
        "destination_branch": change.destination_branch,
        "url": change.url,
        "updated_on": change.updated_on,
        "file_count": change.file_count,
        "matched_paths": change.matched_paths,
        "matched_terms": change.matched_terms,
        "reason": change.reason,
        "jev_payroll": change.jev_payroll,
        "review_status": change.review_status,
        "findings_count": change.findings_count,
        "created_at": change.created_at,
    }


argus_client = ArgusClient()
