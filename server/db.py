import hashlib
import json
import logging
import sqlite3
import time
from pathlib import Path
from dataclasses import dataclass


logger = logging.getLogger(__name__)

DB_PATH = Path(__file__).resolve().parent / "birdeye.db"
_RETENTION_SECONDS = 7 * 24 * 60 * 60  # 7 days
# Decisions outlive the notifications they describe: they are the labelled
# history the attention thresholds get tuned against.
_DECISION_RETENTION_SECONDS = 90 * 24 * 60 * 60


_PAYROLL_RETENTION_SECONDS = 30 * 24 * 60 * 60  # acknowledged rows, 30 days


@dataclass
class Notification:
    id: int
    app_id: str
    app_name: str
    summary: str
    body: str
    is_read: bool
    created_at: float
    notif_id: int | None = None
    x_shell_sender: str = ""
    is_important: bool = False
    needs_me: float | None = None
    urgency: float | None = None
    jev_model: str | None = None
    decided_at: float | None = None



def normalize_conversation(value) -> str:
    text = str(value or "").strip().lstrip("#").strip()
    return " ".join(text.split()).lower()


def conversation_key(value) -> str:
    """Match key shared by the queue and the sidebar: DMs appear as '@name' or 'name'."""
    return normalize_conversation(value).lstrip("#@").strip()


def snippet_hash(snippet) -> str:
    return hashlib.sha1(str(snippet or "").encode("utf-8")).hexdigest()


def extension_chat_event_key(
    app_id: str, conversation: str, sender: str, event_ts_ms: float, snippet: str
) -> str:
    """Dedupe key for events detected in the page DOM by the extension."""
    ts = int(round(float(event_ts_ms)))
    return (
        f"{app_id}|{normalize_conversation(conversation)}|"
        f"{str(sender or '').strip()}|{ts}|{snippet_hash(snippet)}"
    )


def dbus_chat_event_key(
    app_id: str, conversation: str, sender: str, snippet: str, event_ts_ms: float
) -> str:
    """Dedupe key for events derived from a browser D-Bus notification."""
    bucket = int(float(event_ts_ms) // 3_600_000)
    return (
        f"{app_id}|{normalize_conversation(conversation)}|"
        f"{str(sender or '').strip()}|{snippet_hash(snippet)}|{bucket}"
    )


@dataclass
class PayrollChange:
    """One pull request the tracker decided is payroll, plus why it decided that."""

    id: int
    repo: str
    pr_id: int
    title: str
    author: str
    state: str
    source_branch: str
    destination_branch: str
    url: str
    source_commit: str
    updated_on: str
    file_count: int
    matched_paths: list[str]
    matched_terms: list[str]
    reason: str  # "path" (rule), "summary" (rule) or "jev" (model)
    jev_payroll: float | None
    seen: bool
    created_at: float
    review_status: str = ""
    findings_count: int | None = None


class Database:
    def __init__(self, path: str | Path = DB_PATH):
        self._path = str(path)
        self._conn: sqlite3.Connection | None = None
        self._usable = True

    def _connect(self) -> sqlite3.Connection:
        if self._conn is None:
            try:
                self._conn = sqlite3.connect(self._path)
                self._conn.row_factory = sqlite3.Row
                self._conn.execute("PRAGMA journal_mode=WAL")
                self._conn.execute("PRAGMA foreign_keys=ON")
                self._init_schema()
            except sqlite3.Error as e:
                logger.error(f"SQLite connection failed: {e}")
                self._usable = False
                raise
        return self._conn

    def _init_schema(self):
        assert self._conn is not None
        self._conn.executescript("""
            CREATE TABLE IF NOT EXISTS notifications (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                app_id TEXT NOT NULL,
                app_name TEXT NOT NULL,
                summary TEXT NOT NULL DEFAULT '',
                body TEXT DEFAULT '',
                is_read INTEGER NOT NULL DEFAULT 0,
                created_at REAL NOT NULL,
                notif_id INTEGER,
                x_shell_sender TEXT DEFAULT '',
                is_important INTEGER NOT NULL DEFAULT 0,
                needs_me REAL,
                urgency REAL,
                jev_model TEXT,
                decided_at REAL,
                dedupe_key TEXT
            );

            -- Decision facts are kept longer than notifications: thresholds
            -- are tuned against them, and the row is pruned after 7 days.
            -- Never stores message content.
            CREATE TABLE IF NOT EXISTS decisions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                notification_id INTEGER NOT NULL,
                app_id TEXT NOT NULL,
                needs_me REAL,
                urgency REAL,
                model TEXT,
                band TEXT NOT NULL,
                pin_needs_me REAL,
                pin_urgency REAL,
                scored_at REAL NOT NULL,
                action TEXT,
                action_at REAL
            );
            CREATE INDEX IF NOT EXISTS idx_decisions_scored_at
                ON decisions(scored_at);
            CREATE INDEX IF NOT EXISTS idx_decisions_notification_id
                ON decisions(notification_id);
            CREATE INDEX IF NOT EXISTS idx_notifications_app_id
                ON notifications(app_id);
            CREATE INDEX IF NOT EXISTS idx_notifications_created_at
                ON notifications(created_at);

            -- Pull requests the payroll tracker matched, with the evidence it
            -- matched on. Rows survive until acknowledged, so a merged payroll
            -- change never disappears just because it left the PR list.
            CREATE TABLE IF NOT EXISTS payroll_changes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                repo TEXT NOT NULL,
                pr_id INTEGER NOT NULL,
                title TEXT NOT NULL,
                author TEXT NOT NULL DEFAULT '',
                state TEXT NOT NULL DEFAULT '',
                source_branch TEXT NOT NULL DEFAULT '',
                destination_branch TEXT NOT NULL DEFAULT '',
                url TEXT NOT NULL DEFAULT '',
                source_commit TEXT NOT NULL DEFAULT '',
                updated_on TEXT NOT NULL DEFAULT '',
                file_count INTEGER NOT NULL DEFAULT 0,
                matched_paths TEXT NOT NULL DEFAULT '[]',
                matched_terms TEXT NOT NULL DEFAULT '[]',
                reason TEXT NOT NULL DEFAULT 'path',
                jev_payroll REAL,
                review_status TEXT NOT NULL DEFAULT '',
                findings_count INTEGER,
                seen INTEGER NOT NULL DEFAULT 0,
                created_at REAL NOT NULL,
                UNIQUE(repo, pr_id)
            );
            CREATE INDEX IF NOT EXISTS idx_payroll_changes_seen
                ON payroll_changes(seen);

            -- Every pull request the tracker has judged, including the ones it
            -- rejected. Without this the same non-payroll PR would be diffed
            -- and sent to the model again on every poll.
            CREATE TABLE IF NOT EXISTS payroll_checks (
                repo TEXT NOT NULL,
                pr_id INTEGER NOT NULL,
                source_commit TEXT NOT NULL DEFAULT '',
                payroll INTEGER NOT NULL DEFAULT 0,
                jev_payroll REAL,
                checked_at REAL NOT NULL,
                PRIMARY KEY (repo, pr_id)
            );

            -- Olympus issue keys the user has already seen. Keyed by the issue
            -- itself so a repeat of the same error stays quiet while a brand-new
            -- issue_key flashes again.
            CREATE TABLE IF NOT EXISTS olympus_acknowledged (
                issue_key TEXT PRIMARY KEY,
                acked_at REAL NOT NULL
            );

            -- Chat events captured as they arrive (extension DOM observer or
            -- browser D-Bus fallback). The dashboard Chats preview reads from
            -- this persisted queue, never from the open page snapshot.
            CREATE TABLE IF NOT EXISTS chat_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                app_id TEXT NOT NULL,
                conversation TEXT NOT NULL DEFAULT '',
                sender TEXT NOT NULL DEFAULT '',
                snippet TEXT NOT NULL DEFAULT '',
                event_ts REAL NOT NULL,
                received_at REAL NOT NULL,
                kind TEXT NOT NULL DEFAULT 'message',
                mine INTEGER NOT NULL DEFAULT 0,
                read_at REAL,
                dedupe_key TEXT NOT NULL UNIQUE
            );
            CREATE INDEX IF NOT EXISTS idx_chat_events_app_ts
                ON chat_events(app_id, event_ts DESC);
            CREATE INDEX IF NOT EXISTS idx_chat_events_read_at
                ON chat_events(read_at);

        """)

        # Migration: decision facts on pre-existing notification rows.
        existing = {row[1] for row in self._conn.execute("PRAGMA table_info(notifications)")}
        for column, column_type in [
            ("needs_me", "REAL"),
            ("urgency", "REAL"),
            ("jev_model", "TEXT"),
            ("decided_at", "REAL"),
            ("dedupe_key", "TEXT"),
        ]:
            if column not in existing:
                self._conn.execute(f"ALTER TABLE notifications ADD COLUMN {column} {column_type}")

        # Dedupe key for notification rows synthesized from extension chat
        # snapshots. Null for D-Bus / other rows, which are never deduped here.
        self._conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_notifications_dedupe_key "
            "ON notifications(dedupe_key) WHERE dedupe_key IS NOT NULL"
        )

        # Migration: chat_events columns on a pre-existing table (normally the
        # CREATE TABLE above is enough; this keeps old DBs forward-compatible).
        chat_columns = {
            row[1] for row in self._conn.execute("PRAGMA table_info(chat_events)")
        }
        for column, column_type in [
            ("conversation", "TEXT NOT NULL DEFAULT ''"),
            ("sender", "TEXT NOT NULL DEFAULT ''"),
            ("snippet", "TEXT NOT NULL DEFAULT ''"),
            ("event_ts", "REAL NOT NULL DEFAULT 0"),
            ("received_at", "REAL NOT NULL DEFAULT 0"),
            ("kind", "TEXT NOT NULL DEFAULT 'message'"),
            ("mine", "INTEGER NOT NULL DEFAULT 0"),
            ("read_at", "REAL"),
            ("dedupe_key", "TEXT NOT NULL DEFAULT ''"),
        ]:
            if column not in chat_columns:
                self._conn.execute(
                    f"ALTER TABLE chat_events ADD COLUMN {column} {column_type}"
                )
        self._conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_chat_events_dedupe_key "
            "ON chat_events(dedupe_key)"
        )

        # Migration: Argus review metadata on pre-existing payroll rows.
        payroll_columns = {
            row[1] for row in self._conn.execute("PRAGMA table_info(payroll_changes)")
        }
        for column, column_type in [
            ("review_status", "TEXT NOT NULL DEFAULT ''"),
            ("findings_count", "INTEGER"),
        ]:
            if column not in payroll_columns:
                self._conn.execute(
                    f"ALTER TABLE payroll_changes ADD COLUMN {column} {column_type}"
                )

        # Error analytics moved to Olympus; drop the legacy tables for real.
        self._conn.executescript("""
            DROP TABLE IF EXISTS error_events;
            DROP TABLE IF EXISTS mail_sync;
        """)

        self._conn.commit()

    @property
    def usable(self) -> bool:
        return self._usable

    def create_notification(
        self, app_id: str, app_name: str, summary: str = "", body: str = "",
        notif_id: int | None = None, x_shell_sender: str = "",
        is_important: bool = False, dedupe_key: str | None = None,
    ) -> Notification | None:
        if not self._usable:
            return None
        try:
            # Migrate: add columns if they don't exist yet
            for col, col_type in [("notif_id", "INTEGER"), ("x_shell_sender", "TEXT DEFAULT ''"), ("is_important", "INTEGER NOT NULL DEFAULT 0"), ("dedupe_key", "TEXT")]:
                try:
                    conn = self._connect()
                    conn.execute(f"ALTER TABLE notifications ADD COLUMN {col} {col_type}")
                    conn.commit()
                except sqlite3.OperationalError:
                    pass

            conn = self._connect()
            now = time.time()
            cur = conn.execute(
                "INSERT OR IGNORE INTO notifications (app_id, app_name, summary, body, created_at, notif_id, x_shell_sender, is_important, dedupe_key) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (app_id, app_name, summary, body, now, notif_id, x_shell_sender, int(is_important), dedupe_key),
            )
            if cur.rowcount == 0:
                conn.commit()
                return None
            row_id = cur.lastrowid
            self._cleanup_old(conn)
            conn.commit()
            return Notification(
                id=row_id,
                app_id=app_id,
                app_name=app_name,
                summary=summary,
                body=body,
                is_read=False,
                created_at=now,
                notif_id=notif_id,
                x_shell_sender=x_shell_sender,
                is_important=is_important,
            )
        except sqlite3.Error as e:
            logger.error(f"create_notification failed: {e}")
            self._usable = False
            return None

    def get_notification(self, notification_id: int) -> Notification | None:
        """Get a single notification by its SQLite row ID."""
        if not self._usable:
            return None
        try:
            conn = self._connect()
            row = conn.execute(
                "SELECT id, app_id, app_name, summary, body, is_read, created_at, "
                "COALESCE(notif_id, NULL) AS notif_id, "
                "COALESCE(x_shell_sender, '') AS x_shell_sender, "
                "COALESCE(is_important, 0) AS is_important, "
                "needs_me, urgency, jev_model, decided_at "
                "FROM notifications WHERE id=?",
                (notification_id,),
            ).fetchone()
            if not row:
                return None
            return Notification(
                id=row["id"],
                app_id=row["app_id"],
                app_name=row["app_name"],
                summary=row["summary"],
                body=row["body"],
                is_read=bool(row["is_read"]),
                created_at=row["created_at"],
                notif_id=row["notif_id"],
                x_shell_sender=row["x_shell_sender"] or "",
                is_important=bool(row["is_important"]),
                needs_me=row["needs_me"],
                urgency=row["urgency"],
                jev_model=row["jev_model"],
                decided_at=row["decided_at"],
            )
        except sqlite3.Error as e:
            logger.error(f"get_notification({notification_id}) failed: {e}")
            return None

    def mark_read(self, notification_id: int) -> bool:
        if not self._usable:
            return False
        try:
            conn = self._connect()
            cur = conn.execute(
                "UPDATE notifications SET is_read=1 WHERE id=?",
                (notification_id,),
            )
            conn.commit()
            return cur.rowcount > 0
        except sqlite3.Error as e:
            logger.error(f"mark_read failed: {e}")
            return False

    def set_notification_decision(self, notification_id: int, needs_me: float,
                                  urgency: float, model: str | None) -> Notification | None:
        """Store the raw decision facts. The first answer for a row wins."""
        if not self._usable:
            return None
        try:
            conn = self._connect()
            cursor = conn.execute(
                "UPDATE notifications SET needs_me=?, urgency=?, jev_model=?, decided_at=? "
                "WHERE id=? AND needs_me IS NULL",
                (needs_me, urgency, model, time.time(), notification_id),
            )
            conn.commit()
            if cursor.rowcount == 0:
                return None
            return self.get_notification(notification_id)
        except sqlite3.Error as e:
            logger.error(f"set_notification_decision({notification_id}) failed: {e}")
            return None

    def log_decision(self, *, notification_id: int, app_id: str, needs_me: float,
                     urgency: float, model: str | None, band: str,
                     pin_needs_me: float, pin_urgency: float) -> None:
        """Append the decision to the tuning log. Never stores message content."""
        if not self._usable:
            return
        try:
            conn = self._connect()
            now = time.time()
            conn.execute(
                "INSERT INTO decisions (notification_id, app_id, needs_me, urgency, "
                "model, band, pin_needs_me, pin_urgency, scored_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (notification_id, app_id, needs_me, urgency, model, band,
                 pin_needs_me, pin_urgency, now),
            )
            conn.execute("DELETE FROM decisions WHERE scored_at < ?",
                         (now - _DECISION_RETENTION_SECONDS,))
            conn.commit()
        except sqlite3.Error as e:
            logger.error(f"log_decision({notification_id}) failed: {e}")

    def record_decision_action(self, notification_id: int, action: str) -> None:
        """Record what the user did with the row — the label to tune against."""
        if not self._usable:
            return
        try:
            conn = self._connect()
            conn.execute(
                "UPDATE decisions SET action=?, action_at=? "
                "WHERE notification_id=? AND action IS NULL",
                (action, time.time(), notification_id),
            )
            conn.commit()
        except sqlite3.Error as e:
            logger.error(f"record_decision_action({notification_id}) failed: {e}")

    def delete_notification(self, notification_id: int) -> bool:
        """Remove a single notification permanently."""
        if not self._usable:
            return False
        try:
            conn = self._connect()
            cur = conn.execute("DELETE FROM notifications WHERE id=?", (notification_id,))
            conn.commit()
            return cur.rowcount > 0
        except sqlite3.Error as e:
            logger.error(f"delete_notification failed: {e}")
            return False

    def get_all(self, limit: int = 200) -> list[Notification]:
        if not self._usable:
            return []
        try:
            conn = self._connect()
            rows = conn.execute(
                "SELECT id, app_id, app_name, summary, body, is_read, created_at, "
                "COALESCE(notif_id, NULL) AS notif_id, "
                "COALESCE(x_shell_sender, '') AS x_shell_sender, "
                "COALESCE(is_important, 0) AS is_important, "
                "needs_me, urgency, jev_model, decided_at "
                "FROM notifications ORDER BY created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return [
                Notification(
                    id=r["id"],
                    app_id=r["app_id"],
                    app_name=r["app_name"],
                    summary=r["summary"],
                    body=r["body"],
                    is_read=bool(r["is_read"]),
                    created_at=r["created_at"],
                    notif_id=r["notif_id"],
                    x_shell_sender=r["x_shell_sender"] or "",
                    is_important=bool(r["is_important"]),
                    needs_me=r["needs_me"],
                    urgency=r["urgency"],
                    jev_model=r["jev_model"],
                    decided_at=r["decided_at"],
                )
                for r in rows
            ]
        except sqlite3.Error as e:
            logger.error(f"get_all failed: {e}")
            return []

    def get_unread_count(self, app_id: str) -> int:
        if not self._usable:
            return 0
        try:
            conn = self._connect()
            row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM notifications "
                "WHERE app_id=? AND is_read=0",
                (app_id,),
            ).fetchone()
            return row["cnt"] if row else 0
        except sqlite3.Error as e:
            logger.error(f"get_unread_count failed: {e}")
            return 0

    def get_unread_counts_per_app(self) -> dict[str, int]:
        """Return {app_id: unread_count} for all apps with unread notifications."""
        if not self._usable:
            return {}
        try:
            conn = self._connect()
            rows = conn.execute(
                "SELECT app_id, COUNT(*) AS cnt FROM notifications "
                "WHERE is_read=0 GROUP BY app_id"
            ).fetchall()
            return {r["app_id"]: r["cnt"] for r in rows}
        except sqlite3.Error as e:
            logger.error(f"get_unread_counts_per_app failed: {e}")
            return {}

    def mark_all_read(self, app_id: str | None = None) -> int:
        """Mark all unread notifications as read. Optionally filter by app_id."""
        if not self._usable:
            return 0
        try:
            conn = self._connect()
            if app_id:
                cur = conn.execute(
                    "UPDATE notifications SET is_read=1 WHERE is_read=0 AND app_id=?",
                    (app_id,),
                )
            else:
                cur = conn.execute(
                    "UPDATE notifications SET is_read=1 WHERE is_read=0"
                )
            conn.commit()
            count = cur.rowcount
            if count > 0:
                logger.info(f"Marked {count} notification(s) as read")
            return count
        except sqlite3.Error as e:
            logger.error(f"mark_all_read failed: {e}")
            return 0

    def get_unread_for_app(self, app_id: str) -> list[Notification]:
        """Every unread row for one app — unbounded, unlike get_all's window.
        Used where the row set is resolved in Python by a derived rule."""
        if not self._usable:
            return []
        try:
            conn = self._connect()
            rows = conn.execute(
                "SELECT id, app_id, app_name, summary, body, is_read, created_at, "
                "COALESCE(notif_id, NULL) AS notif_id, "
                "COALESCE(x_shell_sender, '') AS x_shell_sender, "
                "COALESCE(is_important, 0) AS is_important, "
                "needs_me, urgency, jev_model, decided_at "
                "FROM notifications WHERE app_id=? AND is_read=0",
                (app_id,),
            ).fetchall()
            return [
                Notification(
                    id=r["id"],
                    app_id=r["app_id"],
                    app_name=r["app_name"],
                    summary=r["summary"],
                    body=r["body"],
                    is_read=bool(r["is_read"]),
                    created_at=r["created_at"],
                    notif_id=r["notif_id"],
                    x_shell_sender=r["x_shell_sender"] or "",
                    is_important=bool(r["is_important"]),
                    needs_me=r["needs_me"],
                    urgency=r["urgency"],
                    jev_model=r["jev_model"],
                    decided_at=r["decided_at"],
                )
                for r in rows
            ]
        except sqlite3.Error as e:
            logger.error(f"get_unread_for_app({app_id}) failed: {e}")
            return []

    def mark_read_many(self, notification_ids: list[int]) -> int:
        """Mark a specific set of rows read — used when the set is decided by
        a derived rule (room scope) rather than by app_id alone."""
        if not self._usable or not notification_ids:
            return 0
        try:
            conn = self._connect()
            placeholders = ",".join("?" for _ in notification_ids)
            cur = conn.execute(
                f"UPDATE notifications SET is_read=1 WHERE is_read=0 AND id IN ({placeholders})",
                notification_ids,
            )
            conn.commit()
            return cur.rowcount
        except sqlite3.Error as e:
            logger.error(f"mark_read_many failed: {e}")
            return 0

    def clear_read(self) -> int:
        """Delete all read notifications. Returns count of deleted rows."""
        if not self._usable:
            return 0
        try:
            conn = self._connect()
            cur = conn.execute("DELETE FROM notifications WHERE is_read=1")
            conn.commit()
            count = cur.rowcount
            if count > 0:
                logger.info(f"Cleared {count} read notification(s)")
            return count
        except sqlite3.Error as e:
            logger.error(f"clear_read failed: {e}")
            return 0

    # ── Chat events queue ─────────────────────────────────────────

    def _row_to_chat_event(self, row: sqlite3.Row) -> dict:
        return {
            "id": row["id"],
            "app_id": row["app_id"],
            "conversation": row["conversation"],
            "sender": row["sender"],
            "snippet": row["snippet"],
            "event_ts": row["event_ts"],
            "received_at": row["received_at"],
            "kind": row["kind"],
            "mine": bool(row["mine"]),
            "read_at": row["read_at"],
        }

    def insert_chat_event(
        self,
        *,
        app_id: str,
        conversation: str,
        sender: str,
        snippet: str,
        event_ts: float,
        kind: str = "message",
        mine: bool = False,
        dedupe_key: str,
    ) -> dict | None:
        """Insert one event unless its dedupe key already exists."""
        if not self._usable or not app_id or not snippet:
            return None
        try:
            conn = self._connect()
            cur = conn.execute(
                "INSERT OR IGNORE INTO chat_events "
                "(app_id, conversation, sender, snippet, event_ts, received_at, "
                "kind, mine, dedupe_key) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    app_id,
                    str(conversation or "")[:200],
                    str(sender or "")[:120],
                    str(snippet or "")[:500],
                    float(event_ts),
                    time.time(),
                    "reaction" if kind == "reaction" else "message",
                    1 if mine else 0,
                    dedupe_key,
                ),
            )
            if cur.rowcount == 0:
                conn.commit()
                return None
            row_id = cur.lastrowid
            conn.commit()
            row = conn.execute(
                "SELECT id, app_id, conversation, sender, snippet, event_ts, "
                "received_at, kind, mine, read_at FROM chat_events WHERE id=?",
                (row_id,),
            ).fetchone()
            return self._row_to_chat_event(row) if row else None
        except sqlite3.Error as e:
            logger.error(f"insert_chat_event failed: {e}")
            return None

    def get_chat_events(self, limit: int = 100, app_id: str | None = None) -> list[dict]:
        """Recent chat events, newest message time first."""
        if not self._usable:
            return []
        try:
            conn = self._connect()
            if app_id:
                rows = conn.execute(
                    "SELECT id, app_id, conversation, sender, snippet, event_ts, "
                    "received_at, kind, mine, read_at FROM chat_events "
                    "WHERE app_id=? ORDER BY event_ts DESC, id DESC LIMIT ?",
                    (app_id, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT id, app_id, conversation, sender, snippet, event_ts, "
                    "received_at, kind, mine, read_at FROM chat_events "
                    "ORDER BY event_ts DESC, id DESC LIMIT ?",
                    (limit,),
                ).fetchall()
            return [self._row_to_chat_event(row) for row in rows]
        except sqlite3.Error as e:
            logger.error(f"get_chat_events failed: {e}")
            return []

    def has_similar_chat_event(
        self,
        app_id: str,
        sender: str,
        snippet_digest: str,
        event_ts_ms: float,
        window_ms: float = 600_000,
    ) -> bool:
        """True when an event with same sender+snippet exists within ±window."""
        if not self._usable:
            return False
        try:
            conn = self._connect()
            rows = conn.execute(
                "SELECT sender, snippet FROM chat_events "
                "WHERE app_id=? AND event_ts >= ? AND event_ts <= ?",
                (app_id, float(event_ts_ms) - window_ms, float(event_ts_ms) + window_ms),
            ).fetchall()
            for row in rows:
                if str(row["sender"] or "").strip() != str(sender or "").strip():
                    continue
                if snippet_hash(row["snippet"]) == snippet_digest:
                    return True
            return False
        except sqlite3.Error as e:
            logger.error(f"has_similar_chat_event failed: {e}")
            return False

    def mark_chat_events_read(self, app_id: str, conversation: str) -> int:
        """Mark queued events for one conversation read; returns rows updated."""
        if not self._usable:
            return 0
        target = normalize_conversation(conversation)
        if not target:
            return 0
        try:
            conn = self._connect()
            rows = conn.execute(
                "SELECT id, conversation FROM chat_events "
                "WHERE app_id=? AND read_at IS NULL",
                (app_id,),
            ).fetchall()
            ids = [
                row["id"]
                for row in rows
                if normalize_conversation(row["conversation"]) == target
            ]
            if not ids:
                return 0
            placeholders = ",".join("?" for _ in ids)
            cur = conn.execute(
                f"UPDATE chat_events SET read_at=? WHERE id IN ({placeholders})",
                [time.time(), *ids],
            )
            conn.commit()
            return cur.rowcount
        except sqlite3.Error as e:
            logger.error(f"mark_chat_events_read failed: {e}")
            return 0

    def mark_chat_events_read_app(self, app_id: str) -> int:
        """Mark every queued event for one app read (channel ✓); returns rows updated."""
        if not self._usable:
            return 0
        try:
            conn = self._connect()
            cur = conn.execute(
                "UPDATE chat_events SET read_at=? WHERE app_id=? AND read_at IS NULL",
                (time.time(), app_id),
            )
            conn.commit()
            return cur.rowcount
        except sqlite3.Error as e:
            logger.error(f"mark_chat_events_read_app failed: {e}")
            return 0

    def mark_chat_events_read_seen(
        self, app_id: str, seen_at: float, still_unread: set[str]
    ) -> int:
        """Mark events received before `seen_at` read when a fresh snapshot no
        longer lists their conversation as unread (the sidebar only lists unread
        conversations). `still_unread` holds conversation_key values."""
        if not self._usable:
            return 0
        try:
            conn = self._connect()
            rows = conn.execute(
                "SELECT id, conversation FROM chat_events "
                "WHERE app_id=? AND read_at IS NULL AND received_at<=?",
                (app_id, seen_at),
            ).fetchall()
            ids = [
                row["id"]
                for row in rows
                if conversation_key(row["conversation"]) not in still_unread
            ]
            if not ids:
                return 0
            placeholders = ",".join("?" for _ in ids)
            cur = conn.execute(
                f"UPDATE chat_events SET read_at=? WHERE id IN ({placeholders})",
                [time.time(), *ids],
            )
            conn.commit()
            return cur.rowcount
        except sqlite3.Error as e:
            logger.error(f"mark_chat_events_read_seen failed: {e}")
            return 0

    def unread_chat_events_by_conversation(self, app_id: str) -> dict[str, tuple[str, int]]:
        """{conversation_key: (raw name, unread queued events)}."""
        if not self._usable:
            return {}
        try:
            conn = self._connect()
            rows = conn.execute(
                "SELECT conversation, COUNT(*) AS cnt FROM chat_events "
                "WHERE app_id=? AND read_at IS NULL GROUP BY conversation",
                (app_id,),
            ).fetchall()
            counts: dict[str, tuple[str, int]] = {}
            for row in rows:
                key = conversation_key(row["conversation"])
                if not key:
                    continue
                raw, total = counts.get(key, (row["conversation"], 0))
                counts[key] = (raw, total + row["cnt"])
            return counts
        except sqlite3.Error as e:
            logger.error(f"unread_chat_events_by_conversation failed: {e}")
            return {}

    # ── Payroll changes ───────────────────────────────────────────

    def _row_to_payroll_change(self, row: sqlite3.Row) -> PayrollChange:
        return PayrollChange(
            id=row["id"],
            repo=row["repo"],
            pr_id=row["pr_id"],
            title=row["title"],
            author=row["author"],
            state=row["state"],
            source_branch=row["source_branch"],
            destination_branch=row["destination_branch"],
            url=row["url"],
            source_commit=row["source_commit"],
            updated_on=row["updated_on"],
            file_count=row["file_count"],
            matched_paths=json.loads(row["matched_paths"] or "[]"),
            matched_terms=json.loads(row["matched_terms"] or "[]"),
            reason=row["reason"],
            jev_payroll=row["jev_payroll"],
            seen=bool(row["seen"]),
            created_at=row["created_at"],
            review_status=row["review_status"] or "",
            findings_count=row["findings_count"],
        )

    def get_payroll_changes(self, limit: int = 100) -> list[PayrollChange]:
        """The open board, newest first.

        Rows that shipped are kept — they are the record of what went in — but
        they are not the board: a merged pull request is no longer something to
        look at, and it is pruned after 30 days.
        """
        if not self._usable:
            return []
        try:
            conn = self._connect()
            rows = conn.execute(
                "SELECT * FROM payroll_changes WHERE state='OPEN' "
                "ORDER BY updated_on DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return [self._row_to_payroll_change(row) for row in rows]
        except sqlite3.Error as e:
            logger.error(f"get_payroll_changes failed: {e}")
            return []

    def get_payroll_change(self, repo: str, pr_id: int) -> PayrollChange | None:
        if not self._usable:
            return None
        try:
            conn = self._connect()
            row = conn.execute(
                "SELECT * FROM payroll_changes WHERE repo=? AND pr_id=?", (repo, pr_id)
            ).fetchone()
            return self._row_to_payroll_change(row) if row else None
        except sqlite3.Error as e:
            logger.error(f"get_payroll_change failed: {e}")
            return None

    def upsert_payroll_change(
        self, *, repo: str, pr_id: int, title: str, author: str, state: str,
        source_branch: str, destination_branch: str, url: str, source_commit: str,
        updated_on: str, file_count: int, matched_paths: list[str],
        matched_terms: list[str], reason: str, jev_payroll: float | None,
        review_status: str = "", findings_count: int | None = None,
    ) -> bool:
        """Insert or refresh a payroll change. Returns True when the board moved.

        A row the user already acknowledged comes back unflagged when new
        commits land on it: the change is new work again, not a repeat.
        """
        if not self._usable:
            return False
        try:
            conn = self._connect()
            existing = conn.execute(
                "SELECT source_commit, seen FROM payroll_changes WHERE repo=? AND pr_id=?",
                (repo, pr_id),
            ).fetchone()
            paths = json.dumps(matched_paths)
            terms = json.dumps(matched_terms)
            if existing is None:
                conn.execute(
                    "INSERT INTO payroll_changes (repo, pr_id, title, author, state, "
                    "source_branch, destination_branch, url, source_commit, updated_on, "
                    "file_count, matched_paths, matched_terms, reason, jev_payroll, "
                    "review_status, findings_count, seen, created_at) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,0,?)",
                    (repo, pr_id, title, author, state, source_branch, destination_branch,
                     url, source_commit, updated_on, file_count, paths, terms, reason,
                     jev_payroll, review_status, findings_count, time.time()),
                )
                conn.commit()
                return True

            if existing["source_commit"] == source_commit:
                # Only the PR metadata moved (a comment, a label, or Argus
                # finishing its review of this commit). Keep the acknowledged
                # state and stay quiet.
                conn.execute(
                    "UPDATE payroll_changes SET state=?, updated_on=?, review_status=?, "
                    "findings_count=? WHERE repo=? AND pr_id=?",
                    (state, updated_on, review_status, findings_count, repo, pr_id),
                )
                conn.commit()
                return False

            conn.execute(
                "UPDATE payroll_changes SET title=?, author=?, state=?, source_branch=?, "
                "destination_branch=?, url=?, source_commit=?, updated_on=?, file_count=?, "
                "matched_paths=?, matched_terms=?, reason=?, jev_payroll=?, "
                "review_status=?, findings_count=?, seen=0 WHERE repo=? AND pr_id=?",
                (title, author, state, source_branch, destination_branch, url, source_commit,
                 updated_on, file_count, paths, terms, reason, jev_payroll,
                 review_status, findings_count, repo, pr_id),
            )
            conn.commit()
            return True
        except sqlite3.Error as e:
            logger.error(f"upsert_payroll_change failed: {e}")
            return False

    def get_olympus_acknowledged_keys(self) -> set[str]:
        """Issue keys the user has already acknowledged."""
        if not self._usable:
            return set()
        try:
            conn = self._connect()
            rows = conn.execute("SELECT issue_key FROM olympus_acknowledged").fetchall()
            return {row["issue_key"] for row in rows}
        except sqlite3.Error as e:
            logger.error(f"get_olympus_acknowledged_keys failed: {e}")
            return set()

    def ack_olympus_issues(self, keys: list[str]) -> int:
        """Mark Olympus issue keys as seen; returns how many rows were new."""
        if not self._usable or not keys:
            return 0
        try:
            conn = self._connect()
            now = time.time()
            added = 0
            for key in keys:
                cur = conn.execute(
                    "INSERT OR IGNORE INTO olympus_acknowledged (issue_key, acked_at) "
                    "VALUES (?,?)",
                    (key, now),
                )
                added += cur.rowcount
            conn.commit()
            return added
        except sqlite3.Error as e:
            logger.error(f"ack_olympus_issues failed: {e}")
            return 0

    def ack_payroll_change(self, change_id: int) -> bool:
        if not self._usable:
            return False
        try:
            conn = self._connect()
            cur = conn.execute(
                "UPDATE payroll_changes SET seen=1 WHERE id=? AND seen=0", (change_id,)
            )
            conn.commit()
            return cur.rowcount > 0
        except sqlite3.Error as e:
            logger.error(f"ack_payroll_change failed: {e}")
            return False

    def record_payroll_check(
        self, *, repo: str, pr_id: int, source_commit: str, payroll: bool,
        jev_payroll: float | None,
    ) -> None:
        """Remember the verdict for one commit so it is never judged twice."""
        if not self._usable:
            return
        try:
            conn = self._connect()
            conn.execute(
                "INSERT INTO payroll_checks (repo, pr_id, source_commit, payroll, "
                "jev_payroll, checked_at) VALUES (?,?,?,?,?,?) "
                "ON CONFLICT(repo, pr_id) DO UPDATE SET source_commit=excluded.source_commit, "
                "payroll=excluded.payroll, jev_payroll=excluded.jev_payroll, "
                "checked_at=excluded.checked_at",
                (repo, pr_id, source_commit, 1 if payroll else 0, jev_payroll, time.time()),
            )
            conn.commit()
        except sqlite3.Error as e:
            logger.error(f"record_payroll_check failed: {e}")

    def delete_payroll_check(self, repo: str, pr_id: int) -> bool:
        """Forget a verdict, so the next poll judges the pull request again."""
        if not self._usable:
            return False
        try:
            conn = self._connect()
            cur = conn.execute(
                "DELETE FROM payroll_checks WHERE repo=? AND pr_id=?", (repo, pr_id)
            )
            conn.commit()
            return cur.rowcount > 0
        except sqlite3.Error as e:
            logger.error(f"delete_payroll_check failed: {e}")
            return False

    def get_payroll_check(self, repo: str, pr_id: int) -> sqlite3.Row | None:
        if not self._usable:
            return None
        try:
            conn = self._connect()
            return conn.execute(
                "SELECT source_commit, payroll FROM payroll_checks WHERE repo=? AND pr_id=?",
                (repo, pr_id),
            ).fetchone()
        except sqlite3.Error as e:
            logger.error(f"get_payroll_check failed: {e}")
            return None

    def delete_payroll_change(self, repo: str, pr_id: int) -> bool:
        """A later commit made the pull request stop being payroll."""
        if not self._usable:
            return False
        try:
            conn = self._connect()
            cur = conn.execute(
                "DELETE FROM payroll_changes WHERE repo=? AND pr_id=?", (repo, pr_id)
            )
            conn.commit()
            return cur.rowcount > 0
        except sqlite3.Error as e:
            logger.error(f"delete_payroll_change failed: {e}")
            return False

    def close_payroll_change(self, repo: str, pr_id: int, state: str) -> bool:
        """The pull request left the open list: record its final state.

        It is acknowledged in the same breath — a merged change needs no
        decision any more — but the row stays as history so a payroll change
        that shipped while nobody was looking is still visible.
        """
        if not self._usable:
            return False
        try:
            conn = self._connect()
            cur = conn.execute(
                "UPDATE payroll_changes SET state=?, seen=1 "
                "WHERE repo=? AND pr_id=? AND (state<>? OR seen=0)",
                (state, repo, pr_id, state),
            )
            conn.commit()
            return cur.rowcount > 0
        except sqlite3.Error as e:
            logger.error(f"close_payroll_change failed: {e}")
            return False

    def ack_all_payroll_changes(self) -> int:
        if not self._usable:
            return 0
        try:
            conn = self._connect()
            cur = conn.execute("UPDATE payroll_changes SET seen=1 WHERE seen=0")
            conn.commit()
            return cur.rowcount
        except sqlite3.Error as e:
            logger.error(f"ack_all_payroll_changes failed: {e}")
            return 0

    def _cleanup_old(self, conn: sqlite3.Connection):
        cutoff = time.time() - _RETENTION_SECONDS
        # Unread rows are retained until the user handles them; only read rows
        # fall off after 7 days.
        conn.execute(
            "DELETE FROM notifications WHERE is_read=1 AND created_at < ?", (cutoff,)
        )
        payroll_cutoff = time.time() - _PAYROLL_RETENTION_SECONDS
        conn.execute(
            "DELETE FROM payroll_changes WHERE seen=1 AND created_at < ?", (payroll_cutoff,)
        )
        conn.execute(
            "DELETE FROM payroll_checks WHERE checked_at < ?", (payroll_cutoff,)
        )


db = Database()
