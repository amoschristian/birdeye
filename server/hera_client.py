"""Hera sprint signals — the only thing Birdeye knows about the current sprint.

Hera (a separate app in ~/dev/hera, 127.0.0.1:6006) owns the sprint board,
Jira sync and delivery signals. Birdeye polls the current sprint plus its
stale-ticket and handoff-gap signals and broadcasts a compact status for the
Home screen. Failures never raise out of the loop: they become an
`available=False` payload with the error text, so the column goes muted instead
of showing a stale sprint.

The poll is three GETs with a short timeout. Like the other pollers it never
takes down the event loop; any failure yields an unavailable payload.
"""

import asyncio
import json
import logging
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Awaitable, Callable

import httpx

logger = logging.getLogger(__name__)

HTTP_TIMEOUT_SECONDS = 5.0
CONFIG_PATH = Path(__file__).resolve().parent / "config.json"


@dataclass
class HeraConfig:
    enabled: bool = False
    url: str = "http://127.0.0.1:6006"
    intervalSeconds: int = 300


def load_hera_config() -> HeraConfig:
    """Read the `hera` section from config.json.

    Kept local so the poller owns its own tiny config surface without changing
    the shared config loader.
    """
    try:
        with open(CONFIG_PATH) as handle:
            raw = json.load(handle)
    except (FileNotFoundError, json.JSONDecodeError) as error:
        logger.warning(f"hera: cannot read config ({error})")
        return HeraConfig()
    section = raw.get("hera") if isinstance(raw, dict) else None
    if not isinstance(section, dict):
        return HeraConfig()
    return HeraConfig(
        enabled=bool(section.get("enabled", False)),
        url=str(section.get("url") or "http://127.0.0.1:6006"),
        intervalSeconds=int(section.get("intervalSeconds") or 300),
    )


def _parse_date(value) -> date | None:
    try:
        return date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        return None


def _weekdays_between(start: date, end: date) -> int:
    """Inclusive Monday-Friday count, matching Hera's own day counter."""
    if end < start:
        return 1
    days = 0
    cursor = start
    while cursor <= end:
        if cursor.weekday() < 5:
            days += 1
        cursor += timedelta(days=1)
    return max(1, days)


class HeraClient:
    """Owns the poll loop and the last status the dashboard renders."""

    def __init__(self):
        self._task: asyncio.Task | None = None
        self._on_update: Callable[[], Awaitable[None]] | None = None
        self._payload = self._unavailable("not checked yet")

    # lifecycle

    def set_on_update(self, callback: Callable[[], Awaitable[None]]) -> None:
        """Register the async callback run after every poll (a broadcast)."""
        self._on_update = callback

    async def start(self) -> None:
        cfg = load_hera_config()
        if not cfg.enabled:
            logger.info("hera: disabled (no hera config)")
            return
        self._task = asyncio.create_task(self._loop_forever(cfg))
        logger.info(f"hera: polling {cfg.url} every {cfg.intervalSeconds}s")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    async def _loop_forever(self, cfg: HeraConfig) -> None:
        while True:
            try:
                await self.refresh()
            except asyncio.CancelledError:
                raise
            except Exception as error:  # never let the loop die
                logger.warning(f"hera: poll failed ({type(error).__name__}): {error}")
            await asyncio.sleep(max(5, cfg.intervalSeconds))

    # work

    async def refresh(self) -> dict:
        """Poll now and return the payload that was broadcast."""
        cfg = load_hera_config()
        if not cfg.enabled:
            return self._payload
        self._payload = await self._poll(cfg)
        if self._on_update is not None:
            try:
                await self._on_update()
            except Exception as error:
                logger.debug(f"hera: update callback failed: {error}")
        return self._payload

    async def _poll(self, cfg: HeraConfig) -> dict:
        base = cfg.url.rstrip("/")
        try:
            async with httpx.AsyncClient(
                timeout=HTTP_TIMEOUT_SECONDS, follow_redirects=True
            ) as client:
                current_res = await client.get(f"{base}/api/sprint/current")
                current_res.raise_for_status()
                current = current_res.json()
                if not isinstance(current, dict) or not current.get("sprint_id"):
                    raise ValueError("no current sprint")

                sprint_id = str(current["sprint_id"])
                stale_res = await client.get(f"{base}/api/sprint/{sprint_id}/stale")
                stale_res.raise_for_status()
                stale = stale_res.json()
                if not isinstance(stale, dict):
                    stale = {}

                gaps_res = await client.get(
                    f"{base}/api/sprint/{sprint_id}/handoff-gaps"
                )
                gaps_res.raise_for_status()
                gaps_body = gaps_res.json()
                if not isinstance(gaps_body, dict):
                    gaps_body = {}
        except Exception as error:
            message = f"{type(error).__name__}: {error}"
            logger.warning(f"hera: poll failed ({message})")
            return self._unavailable(message)

        return self._build_payload(current, stale, gaps_body)

    def _build_payload(self, current: dict, stale: dict, gaps_body: dict) -> dict:
        start = _parse_date(current.get("start_date"))
        end = _parse_date(current.get("end_date"))
        today = datetime.now().date()

        if start and end:
            total = _weekdays_between(start, end)
            day = _weekdays_between(start, min(today, end))
            day = max(1, min(day, total))
        else:
            total = 0
            day = 0

        stuck_rows = stale.get("stuck") if isinstance(stale.get("stuck"), list) else []
        cold_rows = stale.get("cold") if isinstance(stale.get("cold"), list) else []
        unstarted_rows = (
            stale.get("unstarted") if isinstance(stale.get("unstarted"), list) else []
        )
        stuck_count = stale.get("stuck_count")
        if not isinstance(stuck_count, (int, float)) or isinstance(stuck_count, bool):
            stuck_count = len(stuck_rows)

        idle_candidates = []
        for row in [*stuck_rows, *cold_rows, *unstarted_rows]:
            if not isinstance(row, dict):
                continue
            key = str(row.get("issue_key") or "")
            if not key:
                continue
            days = row.get("days_stale")
            try:
                idle_days = int(round(float(days))) if days is not None else 0
            except (TypeError, ValueError):
                idle_days = 0
            state = (
                row.get("component_type")
                or row.get("status")
                or row.get("signal")
                or ""
            )
            idle_candidates.append(
                {
                    "key": key,
                    "state": str(state).upper(),
                    "idleDays": max(0, idle_days),
                }
            )
        idle_candidates.sort(key=lambda item: item["idleDays"], reverse=True)
        idle_tickets = idle_candidates[:3]

        gap_count = gaps_body.get("count")
        if not isinstance(gap_count, (int, float)) or isinstance(gap_count, bool):
            gaps = gaps_body.get("gaps")
            gap_count = len(gaps) if isinstance(gaps, list) else 0

        return {
            "type": "hera_status",
            "available": True,
            "sprintName": str(current.get("name") or current.get("sprint_id") or "Sprint"),
            "sprintDay": int(day),
            "sprintTotal": int(total),
            "stuckCount": int(stuck_count),
            "handoffGaps": int(gap_count),
            "idleTickets": idle_tickets,
            "error": "",
        }

    def _unavailable(self, error: str) -> dict:
        return {
            "type": "hera_status",
            "available": False,
            "sprintName": "",
            "sprintDay": 0,
            "sprintTotal": 0,
            "stuckCount": 0,
            "handoffGaps": 0,
            "idleTickets": [],
            "error": error,
        }

    # payload

    def payload(self) -> dict:
        return self._payload


hera_client = HeraClient()
