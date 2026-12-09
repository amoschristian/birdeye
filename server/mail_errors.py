"""
Error analytics — reads the two error-mail streams and answers one question:
what is breaking, where, and how often?

Two mailboxes feed it:

  Ops/Django  the Django technical-error relay (hregpro/hregpro-uat/
              hregpro-rel). Each mail carries the request path, the exception
              type and value, and the traceback. AWS CodePipeline SNS mail also
              lands in this label and is skipped — a pipeline state change is
              not an error.
  Ops/Sentry  Sentry issue alerts. Each mail carries the issue short id, the
              tag set (level, environment, transaction) and the stack.

Nothing here is a judgement call, so nothing calls a model: severity comes from
the relay's level or Sentry's `level` tag, and the endpoint comes from the
request URL or the `transaction` tag. The grouping key is
`source|endpoint|exception type`, which is what makes 4,000 "InterfaceError at
/payroll/rest-api/payslips/" mails one row with a count.

Mail is read with imaplib rather than through the Himalaya CLI: a backfill is
thousands of messages, and per-message CLI invocations would take tens of
minutes and cannot be split reliably. The password is the same app password
Himalaya already uses; this process only reads.

UIDVALIDITY is stored per folder. Gmail renumbers a label's UIDs when that
changes, and a stale `last_uid` would then silently skip mail, so a changed
UIDVALIDITY forces a fresh window instead.

Sentry alert mail does not carry Sentry's event count — it is an alert, not a
digest. For Sentry rows "occurrences" therefore means alerts received. Django
rows are one per error mail, so their counts are exact.
"""

import asyncio
import email
import imaplib
import json
import logging
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from email.header import decode_header, make_header
from email.utils import parseaddr, parsedate_to_datetime
from pathlib import Path

from config_loader import config
from db import Database, db

logger = logging.getLogger(__name__)

MAX_TRACEBACK_CHARS = 4000
MAX_VALUE_CHARS = 600
FETCH_CHUNK = 40
RANGE_DAYS = 30           # what the board shows and what the bundle carries
# Every group active in the window is shipped, ordered by 30-day volume. The
# cap is a guard against a pathological explosion of groups, not a page size:
# if it ever truncated, a brand-new critical error with little 30-day history
# could fall out of the 24h view.
GROUPS_LIMIT = 200
IMAP_TIMEOUT_SECONDS = 40.0
BROADCAST_EVERY_NEW = 150  # progressive first paint during a backfill

_NUMERIC_SEGMENT = re.compile(r"/\d+(?=/|$)")
_UUID_SEGMENT = re.compile(r"/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}(?=/|$)", re.I)
_HASH_SEGMENT = re.compile(r"/[0-9a-f]{16,}(?=/|$)", re.I)
# OTP links and other opaque tokens are long base64-ish runs, not hex.
_TOKEN_SEGMENT = re.compile(r"/[A-Za-z0-9_\-=+%:]{20,}(?=/|$)")

_DJANGO_SUBJECT = re.compile(
    r"^\[Django\]\s+(ERROR|WARNING|CRITICAL)(?:\s+\(([^)]*)\))?\s*:\s*(.*)$", re.S
)
_DJANGO_EXCEPTION_LINE = re.compile(
    r"^([A-Za-z_][\w.]*(?:Error|Exception|Warning|Exit|Interrupt|Failure)) at (/\S*)$", re.M
)
_SENTRY_SUBJECT = re.compile(r"^([A-Z][A-Z0-9]*-\w+)\s+-\s+(.+)$")
_SENTRY_TAG = re.compile(r"^\*\s+([^=\n]+?)\s*=\s*(.*)$")
_SENTRY_URL = re.compile(r"https://[^\s]*?/issues/(\d+)/[^\s]*")
_APP_FRAME = re.compile(r'File "(/usr/src/app/[^"]+)", line (\d+), in (\S+)')

_SNS_MARKER = "AWS Notification Message"

# An error counts as payroll when its endpoint, culprit or stack names payroll
# code. The Home board shows only these; the Errors board keeps everything.
PAYROLL_PATTERNS = (
    "payroll", "payslip", "payitem", "pay_item", "pay-item",
    "perquisite", "remuneration", "statutory",
)


def is_payroll(event: "Event") -> bool:
    haystack = " ".join((event.endpoint, event.culprit, event.traceback)).lower()
    return any(pattern in haystack for pattern in PAYROLL_PATTERNS)


@dataclass
class Event:
    """One parsed error mail, already reduced to what the board needs."""

    source: str
    message_id: str
    folder: str
    uid: str
    received_at: float
    occurred_at: float
    environment: str = ""
    endpoint: str = ""
    http_method: str = ""
    exception_type: str = ""
    exception_value: str = ""
    severity: str = "error"
    short_id: str = ""
    issue_url: str = ""
    culprit: str = ""
    traceback: str = ""
    request_url: str = ""
    tags: dict = field(default_factory=dict)
    group_key: str = ""
    payroll: bool = False

    def row(self) -> dict:
        return {
            "source": self.source,
            "message_id": self.message_id,
            "folder": self.folder,
            "uid": self.uid,
            "received_at": self.received_at,
            "occurred_at": self.occurred_at,
            "environment": self.environment,
            "endpoint": self.endpoint,
            "http_method": self.http_method,
            "exception_type": self.exception_type,
            "exception_value": self.exception_value,
            "severity": self.severity,
            "short_id": self.short_id,
            "issue_url": self.issue_url,
            "culprit": self.culprit,
            "traceback": self.traceback,
            "request_url": self.request_url,
            "tags": json.dumps(self.tags)[:2000],
            "group_key": self.group_key,
            "payroll": int(self.payroll),
        }


# ── Normalisation ─────────────────────────────────────────────────


def normalise_endpoint(path: str) -> str:
    """Collapse id-bearing paths so `/payslips/123/` and `/payslips/124/` group.

    Without this, a detail route with an integer id makes one group per id,
    which is the opposite of what the board is for.
    """
    if not path:
        return ""
    path = path.split("?")[0].split("#")[0].strip()
    path = _UUID_SEGMENT.sub("/:uuid", path)
    path = _HASH_SEGMENT.sub("/:hash", path)
    path = _NUMERIC_SEGMENT.sub("/:id", path)
    path = _TOKEN_SEGMENT.sub("/:token", path)
    if not path.startswith("/"):
        path = "/" + path
    return path.rstrip("/") or "/"


def _signature(text: str) -> str:
    """A group identity for errors that have no exception class.

    `logging.error(...)` mail carries no exception type, only the message. Using
    the raw message as the group key would give one group per company id, so
    the variable parts are folded: numbers, uuids and long quoted blobs.
    """
    text = re.sub(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", ":uuid", text or "", flags=re.I)
    text = re.sub(r"'[^']{40,}'", "'…'", text)
    text = re.sub(r"\b\d+\b", ":n", text)
    text = " ".join(text.split())
    return text[:96].strip() or "LoggedError"


def _looks_like_exception(token: str) -> bool:
    """An exception class is one word; a logged message is a sentence."""
    return bool(re.fullmatch(r"[A-Za-z_][\w.]*", token or ""))


def environment_from_host(host: str) -> str:
    host = (host or "").lower()
    if "uat" in host:
        return "uat"
    if "secure.pro" in host or host.endswith("hreasilygroup.com"):
        return "prod"
    return ""


def environment_from_sender(address: str) -> str:
    """The relay's From address names the environment.

    A logged error has no `Request URL` and no `Server Name`, so a background
    error would otherwise carry no environment at all. The relay sends from
    hregpro@, hregpro-uat@ and hregpro-rel@, which is exactly what is needed.
    """
    local = (address or "").strip().lower().split("@")[0]
    if "uat" in local:
        return "uat"
    if local.startswith("hregpro") or local.startswith("hrepro"):
        return "prod"
    return ""


# Sentry's environment tags name the deployment, not the tier. Without this the
# same incident shows `hrepro` from Sentry and `prod` from the relay, and the
# board cannot group or filter them together.
_SENTRY_ENVIRONMENTS = {
    "hrepro": "prod",
    "hregpro": "prod",
    "hrepro-rel": "prod",
    "hregpro-rel": "prod",
    "hrepro-uat": "uat",
    "hregpro-uat": "uat",
}


def normalise_environment(value: str) -> str:
    key = (value or "").strip().lower()
    if not key:
        return ""
    if key in _SENTRY_ENVIRONMENTS:
        return _SENTRY_ENVIRONMENTS[key]
    if "uat" in key:
        return "uat"
    return value.strip()


def _clean(text: str, limit: int) -> str:
    text = re.sub(r"\s+", " ", (text or "").strip())
    return text[:limit]


def _block(text: str, limit: int) -> str:
    """Same as _clean, but keeps line breaks: a stack without them is unreadable."""
    lines = [" ".join(line.split()) for line in (text or "").strip().splitlines()]
    return "\n".join(line for line in lines if line)[:limit]


def _decode(value: str | None) -> str:
    if not value:
        return ""
    try:
        return str(make_header(decode_header(value)))
    except Exception:
        return value


def message_text(message: email.message.Message) -> str:
    """The plain-text body. Django and Sentry both send a text part."""
    text = _raw_text(message)
    # The relay writes CRLF. Every parser here is line-oriented, and a stray
    # \r makes `$` stop matching at the end of a line.
    return text.replace("\r\n", "\n").replace("\r", "\n")


def ignored_subject(subject: str) -> bool:
    """Configured subject substrings whose mail is not worth tracking.

    Some relay mail is a bare `logging.error("<message>")` with no stack and no
    request — nothing to group, nothing to act on. Those are skipped here and
    purged from history on startup (see `MailErrorTracker.start`).
    """
    cfg = config.mail_errors
    if cfg is None or not cfg.ignoreSubjects:
        return False
    subject = (subject or "").lower()
    return any(rule.lower() in subject for rule in cfg.ignoreSubjects)


def _raw_text(message: email.message.Message) -> str:
    if message.is_multipart():
        for part in message.walk():
            if part.get_content_type() == "text/plain":
                payload = part.get_payload(decode=True)
                if payload:
                    return payload.decode("utf-8", "replace")
        for part in message.walk():
            if part.get_content_type() == "text/html":
                payload = part.get_payload(decode=True)
                if payload:
                    return re.sub(r"<[^>]+>", " ", payload.decode("utf-8", "replace"))
        return ""
    payload = message.get_payload(decode=True)
    if payload:
        return payload.decode("utf-8", "replace")
    return str(message.get_payload() or "")


# ── Django ────────────────────────────────────────────────────────


def parse_django(subject: str, body: str, fallback_time: float, sender: str = "") -> Event | None:
    """The Django technical-500 relay. Returns None for non-error mail."""
    subject = _clean(subject, 400)
    if _SNS_MARKER in subject or "sns.amazonaws.com" in body[:200]:
        return None

    match = _DJANGO_SUBJECT.match(subject)
    if not match:
        return None
    level, _origin, message = match.group(1), match.group(2) or "", match.group(3).strip()
    severity = {"ERROR": "error", "WARNING": "warning", "CRITICAL": "critical"}[level]

    # Request facts.
    request_url = ""
    url_match = re.search(r"^Request URL:\s*(\S+)", body, re.M)
    if url_match:
        request_url = url_match.group(1)
    method_match = re.search(r"^Request Method:\s*(\S+)", body, re.M)
    server_match = re.search(r"^Server Name:\s*(\S+)", body, re.M)

    # Exception facts: the structured section wins, the summary line is next.
    type_match = re.search(r"^Exception Type:\s*(.+)$", body, re.M)
    value_match = re.search(r"^Exception Value:\s*(.+)$", body, re.M)
    header_line = _DJANGO_EXCEPTION_LINE.search(body)

    exception_type = type_match.group(1).strip() if type_match else ""
    if not exception_type and header_line:
        exception_type = header_line.group(1)
    # This relay sometimes writes "Exception Type: InterfaceError at /path/",
    # so the type field has to be cut back to the type itself.
    exception_type = re.sub(r"\s+at\s+/\S*$", "", exception_type).strip()
    raised = re.search(r"^Raised during:\s*(\S+)", body, re.M)
    if not exception_type:
        # A logged 500 has no exception class. The view that handled it is the
        # next best identity, and it is more useful than "Error".
        if raised:
            exception_type = raised.group(1).rsplit(".", 1)[-1]
        else:
            exception_type = _signature(message)
    elif not _looks_like_exception(exception_type):
        exception_type = _signature(exception_type)

    # A relayed 500 names the path in the subject; a background error does not.
    # Only the known phrase is trusted — a bare "/" search would turn
    # "unsupported operand type(s) for /" into an endpoint.
    subject_path = ""
    path_in_subject = re.search(r"Internal Server Error:\s*(/\S*)", message)
    if path_in_subject:
        subject_path = path_in_subject.group(1)

    exception_value = value_match.group(1).strip() if value_match else message
    if not value_match and header_line:
        # Body form: "<message>\n\n<ExceptionType> at <path>\n<message>"
        prefix = body[: header_line.start()].strip().splitlines()
        if prefix:
            exception_value = prefix[-1].strip()
    exception_value = _clean(exception_value, MAX_VALUE_CHARS)

    # Endpoint: request path, else the path in the subject, else the frame that
    # raised — a Celery task has no request, but its frame is just as specific.
    raw_path = ""
    if request_url:
        raw_path = re.sub(r"^[a-z]+://[^/]+", "", request_url)
    elif subject_path:
        raw_path = subject_path
    elif header_line:
        raw_path = header_line.group(2)

    traceback = ""
    trace_start = body.find("Traceback (most recent call last):")
    if trace_start != -1:
        trace_end = body.find("Exception Type:", trace_start)
        traceback = body[trace_start: trace_end if trace_end != -1 else trace_start + MAX_TRACEBACK_CHARS]
        # Django appends the whole request and settings dump after the frames;
        # none of it explains the error, and it would dominate the row.
        for marker in ("\n\n\n\n", "Request data not supplied", "\nSettings:", "\nRequest information"):
            cut = traceback.find(marker)
            if cut != -1:
                traceback = traceback[:cut]
        traceback = traceback.strip()[:MAX_TRACEBACK_CHARS]

    culprit = ""
    frames = _APP_FRAME.findall(traceback)
    if frames:
        path, line, function = frames[-1]
        culprit = f"{path.replace('/usr/src/app/', '')}:{function}"
    elif raised:
        culprit = raised.group(1)

    environment = ""
    if request_url:
        environment = environment_from_host(re.sub(r"^[a-z]+://([^/]+).*", r"\1", request_url))
    if not environment and server_match:
        environment = "uat" if "uat" in server_match.group(1).lower() else "prod"
    if not environment:
        environment = environment_from_sender(sender)

    endpoint = normalise_endpoint(raw_path) if raw_path else (culprit or "(background)")

    event = Event(
        source="django",
        message_id="",
        folder="",
        uid="",
        received_at=fallback_time,
        occurred_at=fallback_time,
        environment=environment,
        endpoint=endpoint,
        http_method=method_match.group(1).upper() if method_match else "",
        exception_type=exception_type,
        exception_value=exception_value,
        severity=severity,
        culprit=culprit,
        traceback=traceback,
        request_url=request_url,
    )
    event.group_key = f"django|{endpoint}|{exception_type}"
    return event


# ── Sentry ────────────────────────────────────────────────────────


def _section(body: str, name: str) -> str:
    """Text under Sentry's `Name\n-----` section header, up to the next one."""
    pattern = re.compile(rf"^{re.escape(name)}\s*\n-+\s*\n(.*?)(?=\n[A-Z][A-Za-z ]*\s*\n-+\s*\n|\Z)", re.S | re.M)
    match = pattern.search(body)
    return match.group(1) if match else ""


def parse_sentry(subject: str, body: str, fallback_time: float) -> Event | None:
    subject = _clean(subject, 400)
    match = _SENTRY_SUBJECT.match(subject)
    if not match:
        return None  # "Weekly Report for ..." style mail is not an issue

    short_id, headline = match.group(1), match.group(2).strip()
    # A digest ("PRODUCTION-Z4 - 2 new alerts since Dec. 7") is not an issue:
    # a real alert always reads "<ExceptionType>: <message>".
    if ":" not in headline or re.search(r"\bnew alerts? since\b", headline, re.I):
        return None
    head, _, tail = headline.partition(":")
    if _looks_like_exception(head.strip()):
        exception_type = head.strip()
        exception_value = _clean(tail.strip() or headline, MAX_VALUE_CHARS)
    else:
        # "Error in creating sales account for Company ID: 2121" — a logged
        # message, not an exception class, so the message is the identity.
        exception_type = _signature(headline)
        exception_value = _clean(headline, MAX_VALUE_CHARS)

    tag_block = _section(body, "Tags")
    tags = {}
    for line in tag_block.splitlines():
        parsed = _SENTRY_TAG.match(line)
        if parsed:
            key = parsed.group(1).replace("\u2060", "").strip()
            tags[key] = parsed.group(2).strip()

    exact_type = re.search(r"^Exception\s*\n-+\s*\n(.+?)\n", body, re.S | re.M)
    if exact_type:
        line = exact_type.group(1).strip()
        if ":" in line:
            head, _, exact_value = line.partition(":")
            if _looks_like_exception(head.strip()):
                exception_type = head.strip()
                exception_value = _clean(exact_value.strip() or exception_value, MAX_VALUE_CHARS)

    issue_url = ""
    url_match = _SENTRY_URL.search(body)
    if url_match:
        issue_url = url_match.group(0)
    else:
        first = re.search(r"https://\S+/issues/\S+", body)
        issue_url = first.group(0) if first else ""

    url_tag = tags.get("url", "")
    transaction = tags.get("transaction", "")
    raw_path = ""
    if url_tag:
        raw_path = re.sub(r"^[a-z]+://[^/]+", "", url_tag)
    elif transaction.startswith("/"):
        raw_path = transaction
    endpoint = normalise_endpoint(raw_path) if raw_path else (transaction or "(no endpoint)")

    environment = normalise_environment(tags.get("environment", ""))
    if not environment:
        env_match = re.search(r"[?&]environment=([^&\s]+)", issue_url)
        environment = normalise_environment(env_match.group(1) if env_match else "")

    severity = {"fatal": "critical", "error": "error", "warning": "warning",
                "info": "info", "debug": "info"}.get(tags.get("level", "error"), "error")

    exception_block = _section(body, "Exception")
    traceback = _block(exception_block, MAX_TRACEBACK_CHARS) if exception_block else ""

    culprit = tags.get("logger", "")
    if not culprit:
        frame = re.search(r"at (?:\w+ )?\(?([^()\s]+\.(?:js|ts|tsx|py))(?::\d+:\d+)?", exception_block or "")
        culprit = frame.group(1) if frame else ""

    event = Event(
        source="sentry",
        message_id="",
        folder="",
        uid="",
        received_at=fallback_time,
        occurred_at=fallback_time,
        environment=environment,
        endpoint=endpoint,
        exception_type=exception_type,
        exception_value=exception_value,
        severity=severity,
        short_id=short_id,
        issue_url=issue_url,
        culprit=culprit,
        traceback=traceback,
        request_url=url_tag,
        tags=tags,
    )
    event.group_key = f"sentry|{endpoint}|{exception_type}"
    return event


# ── Message → Event ───────────────────────────────────────────────


def parse_message(raw: bytes, folder: str, uid: str) -> Event | None:
    message = email.message_from_bytes(raw)
    subject = _decode(message.get("Subject"))
    if ignored_subject(subject):
        return None
    body = message_text(message)

    try:
        received = parsedate_to_datetime(message.get("Date")).timestamp()
    except (TypeError, ValueError):
        received = time.time()
    if not received or received > time.time() + 3600:
        received = time.time()

    parsed = (
        parse_sentry(subject, body, received)
        if folder.endswith("Ops/Sentry") or "getsentry" in (message.get("From") or "")
        else parse_django(subject, body, received, parseaddr(_decode(message.get("From")))[1])
    )
    if parsed is None:
        return None

    parsed.message_id = (message.get("Message-ID") or f"{folder}:{uid}").strip()
    parsed.folder = folder
    parsed.uid = uid
    parsed.received_at = received
    parsed.occurred_at = received
    parsed.payroll = is_payroll(parsed)
    return parsed


# ── IMAP ──────────────────────────────────────────────────────────


@dataclass
class SyncResult:
    scanned: int = 0
    stored: int = 0
    skipped: int = 0


def _connect(cfg):
    password_path = Path(cfg.passwordFile).expanduser()
    password = password_path.read_text().strip()
    if not password:
        raise RuntimeError(f"empty mail password file: {password_path}")
    client = imaplib.IMAP4_SSL(cfg.host, cfg.port, timeout=IMAP_TIMEOUT_SECONDS)
    client.login(cfg.login, password)
    return client


def _uid_validity(client) -> int:
    try:
        kind, data = client.response("UIDVALIDITY")
        if kind and data and data[0]:
            return int(data[0])
    except (TypeError, ValueError, imaplib.IMAP4.error):
        pass
    return 0


def _search_uids(client, cfg, last_uid: int) -> list[int]:
    if last_uid:
        kind, data = client.uid("search", None, "UID", f"{last_uid + 1}:*")
    else:
        since = (datetime.now(timezone.utc) - timedelta(days=cfg.backfillDays)).strftime("%d-%b-%Y")
        kind, data = client.uid("search", None, "SINCE", since)
    if kind != "OK" or not data or not data[0]:
        return []
    uids = sorted(int(value) for value in data[0].split())
    return [uid for uid in uids if uid > last_uid]


def _fetch_chunk(client, uids: list[int]) -> list[tuple[int, bytes]]:
    """Fetch raw messages. IMAP returns them as a flat list of literal tuples."""
    fetched: list[tuple[int, bytes]] = []
    kind, data = client.uid("fetch", ",".join(str(uid) for uid in uids), "(UID RFC822)")
    if kind != "OK":
        return fetched
    for part in data:
        if not isinstance(part, tuple):
            continue
        header, raw = part
        match = re.search(rb"UID (\d+)", header)
        if not match or not isinstance(raw, bytes):
            continue
        fetched.append((int(match.group(1)), raw))
    return fetched


def sync_folder(client, cfg, folder: str, database, progress=None) -> SyncResult:
    result = SyncResult()
    quoted = f'"{folder}"'
    kind, _ = client.select(quoted, readonly=True)
    if kind != "OK":
        logger.warning(f"mail_errors: cannot select {folder}")
        return result

    uid_validity = _uid_validity(client)
    state = database.get_mail_sync(folder)
    last_uid = 0
    if state is not None:
        stored_validity = state["uid_validity"] or 0
        if stored_validity and uid_validity and stored_validity != uid_validity:
            logger.info(f"mail_errors: UIDVALIDITY changed in {folder}, re-reading the window")
        else:
            last_uid = state["last_uid"] or 0

    uids = _search_uids(client, cfg, last_uid)
    if not uids:
        database.set_mail_sync(folder, uid_validity, last_uid)
        return result

    result.scanned = len(uids)
    highest = last_uid
    for start in range(0, len(uids), FETCH_CHUNK):
        chunk = uids[start:start + FETCH_CHUNK]
        batch_stored = 0
        for uid, raw in _fetch_chunk(client, chunk):
            highest = max(highest, uid)
            event = parse_message(raw, folder, str(uid))
            if event is None:
                result.skipped += 1
                continue
            if database.insert_error_event(event.row()):
                result.stored += 1
                batch_stored += 1
        database.set_mail_sync(folder, uid_validity, highest)
        if progress is not None and batch_stored:
            progress(batch_stored)
    return result


def poll_blocking(cfg, database, progress=None) -> SyncResult:
    total = SyncResult()
    client = _connect(cfg)
    try:
        for folder in cfg.folders:
            partial = sync_folder(client, cfg, folder, database, progress)
            total.scanned += partial.scanned
            total.stored += partial.stored
            total.skipped += partial.skipped
    finally:
        try:
            client.logout()
        except Exception:
            pass
    return total


# ── Wrapper: the thing ws.py and main.py call ─────────────────────


class MailErrorTracker:
    """Owns the poll loop and the payload the board renders."""

    def __init__(self):
        self._task: asyncio.Task | None = None
        self._lock: asyncio.Lock | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self.syncing = False
        self.last_poll_at = 0.0
        self.last_new = 0
        self.last_error = ""
        self._pending_broadcast = 0

    # lifecycle

    async def start(self) -> None:
        cfg = config.mail_errors
        if cfg is None or not cfg.enabled:
            logger.info("mail_errors: disabled (no mailErrors config)")
            return
        self._lock = asyncio.Lock()
        self._loop = asyncio.get_running_loop()
        removed = db.delete_error_events_containing(cfg.ignoreSubjects)
        if removed:
            logger.info(f"mail_errors: dropped {removed} rows for ignored subjects")
        self._task = asyncio.create_task(self._loop_forever(cfg))
        logger.info(f"mail_errors: watching {', '.join(cfg.folders)} every {cfg.intervalSeconds}s")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    async def _loop_forever(self, cfg) -> None:
        # First pass is the backfill; let the server finish starting first.
        await asyncio.sleep(5)
        while True:
            try:
                await self.refresh()
            except asyncio.CancelledError:
                raise
            except Exception as error:
                self.last_error = str(error)
                logger.warning(f"mail_errors: poll failed ({type(error).__name__}): {error}")
            await asyncio.sleep(max(60, cfg.intervalSeconds))

    # work

    async def refresh(self) -> int:
        """Poll now and return how many new events were stored."""
        cfg = config.mail_errors
        if cfg is None or not cfg.enabled:
            return 0
        if self._lock is None:
            self._lock = asyncio.Lock()
        async with self._lock:
            self.syncing = True
            try:
                result = await asyncio.to_thread(self._poll_in_thread, cfg)
            finally:
                self.syncing = False
            self.last_poll_at = time.time()
            self.last_new = result.stored
            self.last_error = ""
            logger.info(
                f"mail_errors: scanned {result.scanned}, stored {result.stored}, "
                f"skipped {result.skipped}"
            )
            return result.stored

    def _poll_in_thread(self, cfg) -> SyncResult:
        """The poll runs in a worker thread, so it opens its own connection:
        sqlite3 connections are bound to the thread that created them."""
        return poll_blocking(cfg, Database(), self._progress)

    def _progress(self, batch_stored: int) -> None:
        """Called from the worker thread, so hop back to the event loop."""
        self._pending_broadcast += batch_stored
        if self._loop is None or self._pending_broadcast < BROADCAST_EVERY_NEW:
            return
        self._pending_broadcast = 0
        try:
            from ws import broadcast_errors
            asyncio.run_coroutine_threadsafe(broadcast_errors(), self._loop)
        except Exception:
            pass

    # payload

    def payload(self) -> dict:
        since = time.time() - RANGE_DAYS * 86400
        return {
            "type": "errors",
            "groups": db.get_error_groups(since, GROUPS_LIMIT),
            "summary": db.get_error_summary(since),
            "status": {
                "syncing": self.syncing,
                "last_poll_at": self.last_poll_at,
                "last_new": self.last_new,
                "error": self.last_error,
                "range_days": RANGE_DAYS,
            },
        }

    def group_payload(self, group_key: str, days: int) -> dict:
        days = max(1, min(days, RANGE_DAYS))
        since = time.time() - days * 86400
        return {
            "type": "error_group",
            "key": group_key,
            "days": days,
            "events": db.get_error_events(group_key, since),
        }


mail_errors = MailErrorTracker()
