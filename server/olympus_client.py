"""Olympus payroll-error status — the only thing Birdeye knows about errors.

Olympus (a separate app in ~/dev/hre-olympus) owns IMAP ingest, parsing and the
issue database. Birdeye no longer reads mail; it polls one summary endpoint and
broadcasts a compact status for the Home widget. When Olympus is down the widget
goes muted instead of showing a stale count.

The poll is a single GET with a short timeout, so it cannot hold the event loop
for long. Failures never raise out of the loop: they become an `available=False`
payload with the error text, which is what the widget renders.
"""

import asyncio
import logging
import time
from typing import Awaitable, Callable

import httpx

from config_loader import config
from db import db

logger = logging.getLogger(__name__)

HTTP_TIMEOUT_SECONDS = 5.0
ISSUES_PATH = "/api/issues"


class OlympusClient:
    """Owns the poll loop and the last status the dashboard renders."""

    def __init__(self):
        self._task: asyncio.Task | None = None
        self._on_update: Callable[[], Awaitable[None]] | None = None
        self._payload = self._unavailable(
            "not checked yet",
            "",
            config.olympus.range if config.olympus is not None else "24h",
        )
        # Raw results of the last successful poll, so an acknowledge can rebuild
        # the payload without another HTTP round trip.
        self._last_issues: list[dict] = []
        self._last_summary: dict = {}
        self._last_unacked_keys: list[str] = []

    # lifecycle

    def set_on_update(self, callback: Callable[[], Awaitable[None]]) -> None:
        """Register the async callback run after every poll (a broadcast)."""
        self._on_update = callback

    async def start(self) -> None:
        cfg = config.olympus
        if cfg is None or not cfg.enabled:
            logger.info("olympus: disabled (no olympus config)")
            return
        self._task = asyncio.create_task(self._loop_forever(cfg))
        logger.info(f"olympus: polling {cfg.url} every {cfg.intervalSeconds}s")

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
                logger.warning(f"olympus: poll failed ({type(error).__name__}): {error}")
            await asyncio.sleep(max(5, cfg.intervalSeconds))

    # work

    async def refresh(self) -> dict:
        """Poll now and return the payload that was broadcast."""
        cfg = config.olympus
        if cfg is None or not cfg.enabled:
            return self._payload

        self._payload = await self._poll(cfg)
        if self._on_update is not None:
            try:
                await self._on_update()
            except Exception as error:
                logger.debug(f"olympus: update callback failed: {error}")
        return self._payload

    async def _poll(self, cfg) -> dict:
        url = f"{cfg.url.rstrip('/')}{ISSUES_PATH}"
        params = {
            "range": cfg.range,
            "payroll": "only",
            "resolution": "active",
            "env": getattr(cfg, "env", "prod,uat"),
        }
        try:
            async with httpx.AsyncClient(
                timeout=HTTP_TIMEOUT_SECONDS, follow_redirects=True
            ) as client:
                response = await client.get(url, params=params)
                response.raise_for_status()
                body = response.json()
        except Exception as error:
            message = f"{type(error).__name__}: {error}"
            logger.warning(f"olympus: poll failed ({message})")
            return self._unavailable(message, cfg.url, cfg.range)

        summary = body.get("summary") or {}
        issues = body.get("issues") or []
        if not isinstance(issues, list):
            issues = []
        self._last_issues = issues
        self._last_summary = summary
        return self._build_payload(True, cfg.url, issues, summary, "", cfg.range)

    def _build_payload(
        self, available: bool, url: str, issues: list[dict],
        summary: dict, error: str, range_: str,
    ) -> dict:
        """One payload shape for polls, failures and acknowledges.

        An issue is unacknowledged until its `issue_key` is in the ack table,
        which is what the widget's flashing tracks.
        """
        acked = db.get_olympus_acknowledged_keys() if available else set()
        unacked = [i for i in issues if i.get("issue_key") not in acked]
        if available:
            self._last_unacked_keys = [
                str(i["issue_key"]) for i in unacked if i.get("issue_key")
            ]
        top = unacked[0] if unacked else (issues[0] if issues else None)
        unacked_by_env = {"prod": 0, "uat": 0, "rel": 0}
        for issue in unacked:
            environments = issue.get("environments") or []
            if not isinstance(environments, list):
                continue
            for env in ("prod", "uat", "rel"):
                if env in environments:
                    unacked_by_env[env] += 1

        def _newest_first(issue: dict) -> float:
            try:
                return float(issue.get("last_seen") or 0)
            except (TypeError, ValueError):
                return 0.0

        unacked_items = [
            {
                "issue_key": str(issue.get("issue_key") or ""),
                "exception_type": issue.get("exception_type", ""),
                "exception_value": issue.get("exception_value", ""),
                "endpoint": issue.get("endpoint", ""),
                "culprit": issue.get("culprit", ""),
                "environments": issue.get("environments") or [],
                "occurrences": int(issue.get("total") or 0),
                "last_seen": issue.get("last_seen"),
                "payroll": True,
            }
            for issue in sorted(unacked, key=_newest_first, reverse=True)[:20]
        ]

        return {
            "type": "olympus_status",
            "available": available,
            "url": url,
            "range": range_,
            "payroll": True,
            "issues": int(summary.get("issues") or 0),
            "occurrences": int(summary.get("occurrences") or 0),
            "events": int(summary.get("events") or 0),
            "by_severity": summary.get("by_severity") or {},
            "unacked_issues": len(unacked),
            "unacked_occurrences": sum(int(i.get("total") or 0) for i in unacked),
            "unacked_by_env": unacked_by_env,
            "unacked_items": unacked_items,
            "top_issue": (
                {
                    "endpoint": top.get("endpoint", ""),
                    "exception_type": top.get("exception_type", ""),
                    "severity": top.get("severity", ""),
                    "occurrences": int(top.get("total") or 0),
                    "last_seen": top.get("last_seen"),
                    "environments": top.get("environments") or [],
                }
                if top is not None
                else None
            ),
            "last_seen": summary.get("last_seen"),
            "checked_at": time.time(),
            "error": error,
        }

    def _unavailable(self, error: str, url: str, range_: str = "24h") -> dict:
        return self._build_payload(False, url, [], {}, error, range_)

    def ack_current(self) -> dict:
        """Acknowledge the issues the last poll reported as unacknowledged.

        Keys come from the server's own poll, never from a client, so a
        dashboard cannot silence an issue it has not been shown.
        """
        try:
            keys = list(self._last_unacked_keys)
            if keys:
                db.ack_olympus_issues(keys)
                cfg = config.olympus
                self._payload = self._build_payload(
                    bool(self._payload.get("available")),
                    self._payload.get("url", ""),
                    self._last_issues,
                    self._last_summary,
                    self._payload.get("error", ""),
                    cfg.range if cfg is not None else self._payload.get("range", "24h"),
                )
        except Exception as error:  # an ack must never break the socket loop
            logger.warning(f"olympus: ack failed ({type(error).__name__}): {error}")
        return self._payload

    # payload

    def payload(self) -> dict:
        return self._payload


olympus_client = OlympusClient()
