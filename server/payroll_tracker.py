"""
Payroll changes tracker — surfaces the pull requests that touch payroll.

The panel answers one question: is anything payroll-related about to go into
the release? It watches open pull requests only — once one is merged it has
shipped, and the row stays on the board until the user acknowledges it.
Everything else (deploy noise, unrelated features) stays out of it.

Two ways a pull request is judged payroll, cheapest first:

  rules  the changed file paths against the repository's `pathPatterns`, and
         the title, description and source branch against its `keywords`.
         Paths come from the diffstat endpoint, so the diff itself is never
         downloaded.
  jev    for the PRs the rules did not match, `typesafe/jev` reads the title,
         description and file list and answers one typed question. Rules miss
         payroll that lives outside `apps/payroll/` — a pay-related field on
         a shared employee model, say — and this is what catches it.

What lands in the table is the PR plus the evidence that matched, so the
panel can say why a row is there. A row is re-evaluated only when the source
commit changes; a comment or a label moving `updated_on` costs no API call.

The token is the Bitbucket access token used by git, read from
BITBUCKET_TOKEN or the token file the SSH setup already keeps. Without one
the tracker stays off and logs it once.
"""

import asyncio
import json
import logging
import os
import time
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

import httpx

import jev
from config_loader import config
from db import db

logger = logging.getLogger(__name__)

API_ROOT = "https://api.bitbucket.org/2.0"
TOKEN_FILE = Path.home() / ".ssh" / "bitbucket_token.token"
HTTP_TIMEOUT_SECONDS = 25.0
MAX_PAGES = 3
DESCRIPTION_CHARS = 1200
MAX_FILES_IN_JEV_STATE = 50

# A PR is described to Jev the way a reviewer would: what it claims to do,
# which files it touches, where it is going.
JEV_QUESTIONS = {
    "payroll": {
        "type": "noul",
        "instructions": (
            "Does this pull request change payroll behaviour or payroll data — "
            "payroll calculation, pay items, payslips, deductions, statutory "
            "contributions, payroll reports, or the employee fields payroll reads? "
            "A migration, test or fixture for that code counts. Infrastructure, "
            "scheduling, attendance, leave and generic refactors that only happen "
            "to be in a payroll file do not."
        ),
    },
}

# Set when the Provider API refuses the key: the CLI answers from then on, and
# a rejected key is not retried once per pull request.
_api_unusable = False


@dataclass(frozen=True)
class Verdict:
    """Why a pull request counts as payroll, and how sure the tracker is."""

    payroll: bool
    reason: str = ""  # "path", "summary" or "jev"
    paths: list[str] = field(default_factory=list)
    terms: list[str] = field(default_factory=list)
    jev_payroll: float | None = None


def token() -> str | None:
    """The Bitbucket access token, from the environment or the SSH token file."""
    value = os.environ.get("BITBUCKET_TOKEN", "").strip()
    if value:
        return value
    try:
        for line in TOKEN_FILE.read_text().splitlines():
            if line.startswith("ACCESS_TOKEN="):
                return line.split("=", 1)[1].strip() or None
    except OSError:
        return None
    return None


def _normalise(value: str) -> str:
    return " ".join((value or "").lower().split())


def judge(pr: dict, paths: list[str], rules, path_patterns: list[str]) -> Verdict:
    """Apply the configured rules. No network, no model."""
    title = pr.get("title") or ""
    branch = (pr.get("source") or {}).get("branch", {}).get("name") or ""
    description = (pr.get("description") or "")[:DESCRIPTION_CHARS]
    summary_text = _normalise(" ".join((title, branch, description)))

    matched_terms = [term for term in rules.keywords if _normalise(term) in summary_text]
    matched_paths = [
        path
        for path in paths
        if any(_normalise(pattern) in _normalise(path) for pattern in path_patterns)
    ]

    if matched_paths:
        return Verdict(payroll=True, reason="path", paths=matched_paths, terms=matched_terms)
    if matched_terms:
        return Verdict(payroll=True, reason="summary", paths=[], terms=matched_terms)
    return Verdict(payroll=False)


async def ask_jev(pr: dict, paths: list[str]) -> float | None:
    """The model's probability that this PR is payroll, or None when it could not answer."""
    global _api_unusable
    state = {
        "repo": pr.get("_repo", ""),
        "title": pr.get("title") or "",
        "description": (pr.get("description") or "")[:DESCRIPTION_CHARS],
        "source_branch": (pr.get("source") or {}).get("branch", {}).get("name") or "",
        "destination_branch": (pr.get("destination") or {}).get("branch", {}).get("name") or "",
        "files": paths[:MAX_FILES_IN_JEV_STATE],
    }
    if len(paths) > MAX_FILES_IN_JEV_STATE:
        state["files_omitted"] = len(paths) - MAX_FILES_IN_JEV_STATE

    request = {"model": jev.COMMANDCODE_MODEL, "state": state, "questions": JEV_QUESTIONS}
    try:
        if jev.commandcode_api_key() and not _api_unusable:
            try:
                return await _ask_api(request)
            except Exception as error:
                # A key that is present but rejected must not cost a 401 on
                # every pull request; the CLI login answers instead.
                _api_unusable = True
                logger.warning(f"Provider API refused ({error}); using the CLI from here")
        if jev.cmd_binary() is not None:
            return await _ask_cli(request)
    except Exception as error:
        logger.warning(f"Payroll tracker Jev call failed: {error}")
    return None


async def _ask_api(request: dict) -> float | None:
    async with httpx.AsyncClient(timeout=jev.PROVIDER_TIMEOUT_SECONDS) as client:
        response = await client.post(
            jev.PROVIDER_ENDPOINT,
            headers={"Authorization": f"Bearer {jev.commandcode_api_key()}"},
            json=request,
        )
        response.raise_for_status()
        return _payroll_probability(response.json())


async def _ask_cli(request: dict) -> float | None:
    binary = jev.cmd_binary()
    environment = dict(os.environ)
    environment["PATH"] = str(Path(binary).parent) + os.pathsep + environment.get("PATH", "")
    process = await asyncio.create_subprocess_exec(
        binary, "-p", json.dumps(request), "-m", jev.COMMANDCODE_MODEL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        env=environment,
        cwd=str(Path.home()),
    )
    stdout, stderr = await asyncio.wait_for(
        process.communicate(), jev.COMMANDCODE_TIMEOUT_SECONDS
    )
    if process.returncode != 0:
        raise RuntimeError(f"cmd exited {process.returncode}: {stderr.decode()[:200]}")
    text = stdout.decode(errors="replace")
    start = text.find("{")
    if start == -1:
        raise RuntimeError(f"cmd printed no JSON: {text[:200]!r}")
    return _payroll_probability(json.JSONDecoder().raw_decode(text, start)[0])


def _payroll_probability(body: dict) -> float | None:
    answer = (body.get("answers") or {}).get("payroll")
    if not isinstance(answer, dict):
        return None
    value = answer.get("noul")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


class PayrollTracker:
    """Polls Bitbucket for new payroll pull requests and keeps the table current."""

    def __init__(self):
        self._task: asyncio.Task | None = None
        # One poll at a time: the dashboard's refresh button must not stack a
        # second pass on top of the timer's.
        self._lock = asyncio.Lock()
        self._warned_no_token = False

    async def start(self):
        rules = config.payroll_tracker
        if rules is None or not rules.enabled:
            logger.info("Payroll tracker disabled")
            return
        if not rules.repos:
            logger.info("Payroll tracker enabled but watches no repositories")
            return
        if token() is None:
            logger.warning("Payroll tracker has no Bitbucket token (BITBUCKET_TOKEN)")
            return
        self._task = asyncio.create_task(self._run())
        logger.info(
            f"Payroll tracker watching {', '.join(r.name for r in rules.repos)} "
            f"every {rules.intervalSeconds}s"
        )

    async def stop(self):
        if self._task is None:
            return
        self._task.cancel()
        try:
            await self._task
        except asyncio.CancelledError:
            pass
        self._task = None

    async def _run(self):
        while True:
            try:
                await self.poll_once()
            except asyncio.CancelledError:
                raise
            except Exception as error:
                logger.warning(f"Payroll tracker poll failed: {error}")
            await asyncio.sleep(config.payroll_tracker.intervalSeconds)

    async def poll_once(self) -> int:
        """One pass over every watched repository. Returns rows that changed."""
        async with self._lock:
            return await self._poll_once()

    async def _poll_once(self) -> int:
        rules = config.payroll_tracker
        if rules is None:
            return 0
        changed = 0
        headers = {"Authorization": f"Bearer {token()}", "Accept": "application/json"}
        async with httpx.AsyncClient(
            headers=headers, timeout=HTTP_TIMEOUT_SECONDS, follow_redirects=True
        ) as client:
            for repo in rules.repos:
                pull_requests = await self._list_pull_requests(client, repo.name, rules.lookbackDays)
                for pr in pull_requests:
                    pr["_repo"] = repo.name
                    if pr.get("state") == "OPEN":
                        if pr.get("draft"):
                            if self._drop_draft(repo, pr):
                                changed += 1
                        elif await self._inspect(client, repo, pr, rules):
                            changed += 1
                    elif await self._close(repo, pr):
                        changed += 1

        if changed:
            from ws import broadcast_payroll_changes
            await broadcast_payroll_changes()
            logger.info(f"Payroll tracker updated {changed} row(s)")
        return changed

    def _drop_draft(self, repo, pr: dict) -> bool:
        """A draft is not going in yet, so it does not belong on the board.

        The cached verdict goes with the row: when the draft is published the
        same commit must be judged again, or it would never come back.
        """
        if not db.delete_payroll_change(repo.name, pr["id"]):
            return False
        db.delete_payroll_check(repo.name, pr["id"])
        return True

    async def _close(self, repo, pr: dict) -> bool:
        """Apply a tracked pull request's exit from the open list."""
        if db.get_payroll_change(repo.name, pr["id"]) is None:
            return False
        state = pr.get("state") or ""
        if state == "DECLINED":
            return db.delete_payroll_change(repo.name, pr["id"])
        return db.close_payroll_change(repo.name, pr["id"], state)

    async def _list_pull_requests(self, client: httpx.AsyncClient, repo: str,
                                  lookback_days: int) -> list[dict]:
        since = (date.today() - timedelta(days=lookback_days)).isoformat()
        url = f"{API_ROOT}/repositories/{repo}/pullrequests"
        # `state=` is ignored whenever `q` is present, so the states go in the
        # query itself. Merged and declined ones are listed only so a tracked
        # row can be closed; they never add a row of their own.
        params = {
            "q": (
                f'updated_on>={since} AND '
                '(state="OPEN" OR state="MERGED" OR state="DECLINED")'
            ),
            "sort": "-updated_on",
            "pagelen": 50,  # the endpoint rejects anything above this
            "fields": (
                "values.id,values.title,values.description.raw,values.state,values.draft,"
                "values.updated_on,values.author.display_name,"
                "values.source.branch.name,values.source.commit.hash,"
                "values.destination.branch.name,values.links.html.href,next"
            ),
        }
        pull_requests: list[dict] = []
        for _ in range(MAX_PAGES):
            response = await client.get(url, params=params)
            response.raise_for_status()
            body = response.json()
            pull_requests.extend(body.get("values") or [])
            next_url = body.get("next")
            if not next_url:
                break
            url, params = next_url, None
        return pull_requests

    async def _changed_paths(self, client: httpx.AsyncClient, repo: str, pr_id: int) -> list[str]:
        url = f"{API_ROOT}/repositories/{repo}/pullrequests/{pr_id}/diffstat"
        paths: list[str] = []
        params = {"pagelen": 500, "fields": "values.new.path,values.old.path,next"}
        for _ in range(MAX_PAGES):
            response = await client.get(url, params=params)
            response.raise_for_status()
            body = response.json()
            for entry in body.get("values") or []:
                side = entry.get("new") or entry.get("old") or {}
                path = side.get("path")
                if path:
                    paths.append(path)
            next_url = body.get("next")
            if not next_url:
                break
            url, params = next_url, None
        return paths

    async def _inspect(self, client: httpx.AsyncClient, repo, pr: dict, rules) -> bool:
        """Judge one pull request and store it when it is payroll."""
        commit = ((pr.get("source") or {}).get("commit") or {}).get("hash") or ""
        checked = db.get_payroll_check(repo.name, pr["id"])
        if checked is not None and commit and checked["source_commit"] == commit:
            # This exact code has already been judged. Nothing to re-read and
            # nothing to ask, whichever way it went.
            return False

        paths = await self._changed_paths(client, repo.name, pr["id"])
        verdict = judge(pr, paths, rules, repo.pathPatterns)

        # Recorded whether the model says yes or no: the rejected probabilities
        # are what would justify moving jevThreshold, and they cost the call anyway.
        probability: float | None = None
        if not verdict.payroll and rules.jev:
            probability = await ask_jev(pr, paths)
            if probability is not None and probability >= rules.jevThreshold:
                verdict = Verdict(payroll=True, reason="jev", jev_payroll=probability)

        db.record_payroll_check(
            repo=repo.name, pr_id=pr["id"], source_commit=commit,
            payroll=verdict.payroll, jev_payroll=probability,
        )
        if not verdict.payroll:
            # A force-push can take payroll files back out of a PR that was on
            # the board. The row goes with them.
            return db.delete_payroll_change(repo.name, pr["id"])

        return db.upsert_payroll_change(
            repo=repo.name,
            pr_id=pr["id"],
            title=pr.get("title") or "",
            author=((pr.get("author") or {}).get("display_name")) or "",
            state=pr.get("state") or "",
            source_branch=((pr.get("source") or {}).get("branch") or {}).get("name") or "",
            destination_branch=((pr.get("destination") or {}).get("branch") or {}).get("name") or "",
            url=((pr.get("links") or {}).get("html") or {}).get("href") or "",
            source_commit=commit,
            updated_on=pr.get("updated_on") or "",
            file_count=len(paths),
            matched_paths=verdict.paths,
            matched_terms=verdict.terms,
            reason=verdict.reason,
            jev_payroll=verdict.jev_payroll,
        )


def payload(change) -> dict:
    """Wire shape for one row — everything the panel renders."""
    return {
        "id": change.id,
        "repo": change.repo,
        "pr_id": change.pr_id,
        "title": change.title,
        "author": change.author,
        "state": change.state,
        "source_branch": change.source_branch,
        "destination_branch": change.destination_branch,
        "url": change.url,
        "updated_on": change.updated_on,
        "file_count": change.file_count,
        "matched_paths": change.matched_paths,
        "matched_terms": change.matched_terms,
        "reason": change.reason,
        "jev_payroll": change.jev_payroll,
        "seen": change.seen,
        "created_at": change.created_at,
    }


payroll_tracker = PayrollTracker()


async def refresh() -> int:
    """Poll now, on demand. Used by the dashboard's refresh button."""
    return await payroll_tracker.poll_once()


def _main():
    """One poll from the command line, for checking the rules against real PRs."""
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(name)s: %(message)s")
    config.load()
    started = time.time()
    changed = asyncio.run(payroll_tracker.poll_once())
    print(f"{changed} row(s) changed in {time.time() - started:.1f}s")
    for change in db.get_payroll_changes(limit=20):
        flags = " ".join([change.reason] + [f"{p}" for p in change.matched_paths[:2]])
        print(f"  #{change.pr_id:<6} {change.state:<6} {change.repo:<24} {change.title[:64]}")
        print(f"           {flags} · {change.file_count} file(s)")


if __name__ == "__main__":
    _main()
