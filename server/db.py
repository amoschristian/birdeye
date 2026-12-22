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
                dedupe_key TEXT NOT NULL UNIQUE,
                conversation_key TEXT NOT NULL DEFAULT ''
            );
            CREATE INDEX IF NOT EXISTS idx_chat_events_app_ts
                ON chat_events(app_id, event_ts DESC);
            CREATE INDEX IF NOT EXISTS idx_chat_events_read_at
                ON chat_events(read_at);

            -- Assistant todos: one row per ask Jev judged worth tracking,
            -- from chat bursts or Jira mention comments. Probabilities are
            -- the persisted facts; score/band are derived at read time.
            CREATE TABLE IF NOT EXISTS assistant_todos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                kind TEXT NOT NULL,
                title TEXT NOT NULL DEFAULT '',
                snippet TEXT NOT NULL DEFAULT '',
                source_type TEXT NOT NULL DEFAULT '',
                source_ref TEXT NOT NULL DEFAULT '',
                app_id TEXT NOT NULL DEFAULT '',
                conversation TEXT NOT NULL DEFAULT '',
                sender TEXT NOT NULL DEFAULT '',
                ticket_key TEXT NOT NULL DEFAULT '',
                url TEXT NOT NULL DEFAULT '',
                needs_check REAL,
                needs_solution REAL,
                urgency REAL,
                jev_model TEXT,
                mentions_me INTEGER NOT NULL DEFAULT 0,
                state TEXT NOT NULL DEFAULT 'open',
                snooze_until REAL,
                dedupe_key TEXT NOT NULL UNIQUE,
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL,
                acted_at REAL
            );
            CREATE INDEX IF NOT EXISTS idx_assistant_todos_state
                ON assistant_todos(state);

            -- Jira comments already considered by the poller, so a comment
            -- is judged once even when polls overlap.
            CREATE TABLE IF NOT EXISTS jira_seen_comments (
                comment_id TEXT PRIMARY KEY,
                issue_key TEXT NOT NULL DEFAULT '',
                seen_at REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS poller_state (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL DEFAULT ''
            );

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
            ("classified_at", "REAL"),
            ("conversation_key", "TEXT NOT NULL DEFAULT ''"),
        ]:
            if column not in chat_columns:
                self._conn.execute(
                    f"ALTER TABLE chat_events ADD COLUMN {column} {column_type}"
                )
        self._conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_chat_events_dedupe_key "
            "ON chat_events(dedupe_key)"
        )
        # Normalized conversation key, stored at insert so burst queries
        # filter in SQL before LIMIT instead of scanning the whole app.
        pending_keys = self._conn.execute(
            "SELECT id, conversation FROM chat_events "
            "WHERE conversation_key='' OR conversation_key IS NULL"
        ).fetchall()
        if pending_keys:
            self._conn.executemany(
                "UPDATE chat_events SET conversation_key=? WHERE id=?",
                [(conversation_key(row["conversation"]), row["id"]) for row in pending_keys],
            )
            logger.info(f"chat_events: backfilled conversation_key on {len(pending_keys)} row(s)")
        self._conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_chat_events_conv_classified "
            "ON chat_events(app_id, conversation_key, classified_at, received_at)"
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
                "kind, mine, dedupe_key, conversation_key) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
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
                    conversation_key(conversation),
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

    def find_identical_snippet_recent(
        self, app_id: str, conv_key: str, snippet_digest: str,
        event_ts_ms: float, window_ms: float = 5000,
    ) -> dict | None:
        """The queued copy of this snippet in this conversation ±window, if any.

        The extension tracker sometimes captures one message twice through
        two parse paths (~1s apart, one with an empty sender); sender-blind
        matching is what catches those pairs. Returns the existing row so
        the caller can enrich it with the richer copy's sender/mine.
        """
        if not self._usable:
            return None
        try:
            conn = self._connect()
            rows = conn.execute(
                "SELECT id, sender, mine, snippet FROM chat_events "
                "WHERE app_id=? AND conversation_key=? AND event_ts >= ? AND event_ts <= ?",
                (app_id, conv_key, float(event_ts_ms) - window_ms, float(event_ts_ms) + window_ms),
            ).fetchall()
            for row in rows:
                if snippet_hash(row["snippet"]) == snippet_digest:
                    return {"id": row["id"], "sender": row["sender"], "mine": bool(row["mine"])}
            return None
        except sqlite3.Error as e:
            logger.error(f"find_identical_snippet_recent failed: {e}")
            return None

    def update_chat_event_identity(self, event_id: int, sender: str, mine: bool) -> None:
        """Fill in sender/mine on a queued copy from its richer duplicate."""
        if not self._usable:
            return
        try:
            conn = self._connect()
            conn.execute(
                "UPDATE chat_events SET sender=?, mine=? WHERE id=?",
                (str(sender or "")[:120], 1 if mine else 0, event_id),
            )
            conn.commit()
        except sqlite3.Error as e:
            logger.error(f"update_chat_event_identity failed: {e}")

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

    # ── Assistant todos ───────────────────────────────────────────

    def mark_chat_events_classified(self, event_ids: list[int]) -> None:
        """Mark chat events as consumed by the assistant burst judge."""
        if not self._usable or not event_ids:
            return
        try:
            conn = self._connect()
            placeholders = ",".join("?" for _ in event_ids)
            conn.execute(
                f"UPDATE chat_events SET classified_at=? WHERE id IN ({placeholders})",
                (time.time(), *event_ids),
            )
            conn.commit()
        except sqlite3.Error as e:
            logger.error(f"mark_chat_events_classified failed: {e}")

    def get_unclassified_chat_events(
        self, app_id: str | None = None, since_received_at: float | None = None,
        limit: int = 500,
    ) -> list[dict]:
        """Events the assistant judge has not consumed yet, oldest message first."""
        if not self._usable:
            return []
        clauses = ["classified_at IS NULL"]
        params: list = []
        if app_id:
            clauses.append("app_id=?")
            params.append(app_id)
        if since_received_at is not None:
            clauses.append("received_at>=?")
            params.append(since_received_at)
        try:
            conn = self._connect()
            rows = conn.execute(
                "SELECT id, app_id, conversation, sender, snippet, event_ts, "
                "received_at, kind, mine, read_at FROM chat_events "
                f"WHERE {' AND '.join(clauses)} ORDER BY event_ts ASC, id ASC LIMIT ?",
                (*params, limit),
            ).fetchall()
            return [self._row_to_chat_event(row) for row in rows]
        except sqlite3.Error as e:
            logger.error(f"get_unclassified_chat_events failed: {e}")
            return []

    def get_unclassified_for_conversation(
        self, app_id: str, conv_key: str, limit: int = 500,
    ) -> list[dict]:
        """Unjudged events of one conversation, oldest message first.

        Scoped by recency, not by the global oldest-first queue: the
        pre-feature backlog must never starve a fresh burst.
        """
        if not self._usable:
            return []
        try:
            conn = self._connect()
            rows = conn.execute(
                "SELECT id, app_id, conversation, sender, snippet, event_ts, "
                "received_at, kind, mine, read_at FROM chat_events "
                "WHERE app_id=? AND conversation_key=? AND classified_at IS NULL "
                "ORDER BY event_ts ASC, id ASC LIMIT ?",
                (app_id, conv_key, limit),
            ).fetchall()
        except sqlite3.Error as e:
            logger.error(f"get_unclassified_for_conversation failed: {e}")
            return []
        return [self._row_to_chat_event(row) for row in rows]

    def mark_unclassified_before(self, cutoff_received_at: float) -> int:
        """Consume backlog older than the cutoff without judging it."""
        if not self._usable:
            return 0
        try:
            conn = self._connect()
            cur = conn.execute(
                "UPDATE chat_events SET classified_at=? "
                "WHERE classified_at IS NULL AND received_at<?",
                (time.time(), cutoff_received_at),
            )
            conn.commit()
            return cur.rowcount
        except sqlite3.Error as e:
            logger.error(f"mark_unclassified_before failed: {e}")
            return 0

    def get_unclassified_conversation_keys(
        self, since_received_at: float | None = None,
    ) -> list[tuple[str, str]]:
        """Distinct (app_id, conversation) pairs with unjudged events."""
        if not self._usable:
            return []
        clauses = ["classified_at IS NULL"]
        params: list = []
        if since_received_at is not None:
            clauses.append("received_at>=?")
            params.append(since_received_at)
        try:
            conn = self._connect()
            rows = conn.execute(
                "SELECT DISTINCT app_id, conversation FROM chat_events "
                f"WHERE {' AND '.join(clauses)}",
                params,
            ).fetchall()
            return [(row["app_id"], row["conversation"]) for row in rows]
        except sqlite3.Error as e:
            logger.error(f"get_unclassified_conversation_keys failed: {e}")
            return []

    def get_classified_context(
        self, app_id: str, conv_key: str, before_event_ts: float, limit: int = 3,
    ) -> list[dict]:
        """The last few already-judged messages of a conversation before a burst."""
        if not self._usable:
            return []
        try:
            conn = self._connect()
            rows = conn.execute(
                "SELECT id, app_id, conversation, sender, snippet, event_ts, "
                "received_at, kind, mine, read_at FROM chat_events "
                "WHERE app_id=? AND conversation_key=? AND classified_at IS NOT NULL AND event_ts<? "
                "ORDER BY event_ts DESC, id DESC LIMIT ?",
                (app_id, conv_key, before_event_ts, limit),
            ).fetchall()
        except sqlite3.Error as e:
            logger.error(f"get_classified_context failed: {e}")
            return []
        picked = [self._row_to_chat_event(row) for row in rows]
        return list(reversed(picked))

    @staticmethod
    def todo_score(todo: dict) -> tuple[float, str]:
        """Derived priority: strongest intent × urgency, banded like attention."""
        check = todo.get("needs_check") or 0.0
        solve = todo.get("needs_solution") or 0.0
        urgency = todo.get("urgency") or 0.0
        score = max(check, solve) * (urgency / 2.0)
        if todo.get("mentions_me"):
            score = max(score, 0.5)
        if score >= 0.6:
            band = "pinned"
        elif score >= 0.35:
            band = "top"
        elif score >= 0.15:
            band = "current"
        else:
            band = "quiet"
        return score, band

    def _row_to_todo(self, row: sqlite3.Row) -> dict:
        todo = {
            "id": row["id"],
            "kind": row["kind"],
            "title": row["title"],
            "snippet": row["snippet"],
            "source_type": row["source_type"],
            "source_ref": row["source_ref"],
            "app_id": row["app_id"],
            "conversation": row["conversation"],
            "sender": row["sender"],
            "ticket_key": row["ticket_key"],
            "url": row["url"],
            "needs_check": row["needs_check"],
            "needs_solution": row["needs_solution"],
            "urgency": row["urgency"],
            "jev_model": row["jev_model"],
            "mentions_me": bool(row["mentions_me"]),
            "snooze_until": row["snooze_until"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "acted_at": row["acted_at"],
        }
        state = row["state"]
        if state == "snoozed" and row["snooze_until"] and row["snooze_until"] <= time.time():
            state = "open"
        todo["state"] = state
        return todo

    def upsert_todo(self, *, kind: str, title: str, snippet: str, source_type: str,
                    source_ref: str, app_id: str, conversation: str, sender: str,
                    ticket_key: str, url: str, needs_check: float,
                    needs_solution: float, urgency: float, jev_model: str | None,
                    mentions_me: bool, dedupe_key: str, state: str = "open") -> dict | None:
        """Insert a todo, or refresh the open one for the same ask.

        New rows start in `state` (the assistant passes 'pending' for
        Jev-flagged asks so the owner confirms first; manual adds pass
        'open'). A repeat ask re-enters via excluded.state from done or
        snoozed (someone is asking again — a Jev re-ask re-proposes as
        pending); a dismissed todo stays dismissed — the user already said
        no to it.
        """
        if not self._usable or not dedupe_key:
            return None
        try:
            conn = self._connect()
            now = time.time()
            conn.execute(
                "INSERT INTO assistant_todos (kind, title, snippet, source_type, source_ref, "
                "app_id, conversation, sender, ticket_key, url, needs_check, "
                "needs_solution, urgency, jev_model, mentions_me, state, "
                "dedupe_key, created_at, updated_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?, ?, ?, ?, ?) "
                "ON CONFLICT(dedupe_key) DO UPDATE SET "
                "kind=excluded.kind, title=excluded.title, snippet=excluded.snippet, "
                "source_type=excluded.source_type, source_ref=excluded.source_ref, "
                "app_id=excluded.app_id, conversation=excluded.conversation, "
                "sender=excluded.sender, ticket_key=excluded.ticket_key, "
                "url=excluded.url, needs_check=excluded.needs_check, "
                "needs_solution=excluded.needs_solution, urgency=excluded.urgency, "
                "jev_model=excluded.jev_model, mentions_me=excluded.mentions_me, "
                "snooze_until=NULL, updated_at=excluded.updated_at, "
                "state=CASE WHEN assistant_todos.state IN ('done','snoozed') THEN excluded.state ELSE assistant_todos.state END, "
                "acted_at=CASE WHEN assistant_todos.state IN ('done','snoozed') THEN NULL ELSE assistant_todos.acted_at END",
                (kind, title[:200], snippet[:500], source_type, source_ref[:200],
                 app_id, conversation[:200], sender[:120], ticket_key, url[:500],
                 needs_check, needs_solution, urgency, jev_model,
                 1 if mentions_me else 0, state, dedupe_key, now, now),
            )
            conn.commit()
            row = conn.execute(
                "SELECT * FROM assistant_todos WHERE dedupe_key=?", (dedupe_key,)
            ).fetchone()
            return self._row_to_todo(row) if row else None
        except sqlite3.Error as e:
            logger.error(f"upsert_todo failed: {e}")
            return None

    def get_todos(self, limit: int = 200) -> list[dict]:
        """All todos, active first by derived score, then newest activity.

        Open rows are fetched without a limit first: applying one global
        limit before sorting would let 200 history rows push an older
        still-open todo out of every payload.
        """
        if not self._usable:
            return []
        try:
            conn = self._connect()
            open_rows = conn.execute(
                "SELECT * FROM assistant_todos WHERE state IN ('open','pending') "
                "ORDER BY updated_at DESC LIMIT 500"
            ).fetchall()
            history_rows = conn.execute(
                "SELECT * FROM assistant_todos WHERE state NOT IN ('open','pending') "
                "ORDER BY updated_at DESC LIMIT ?", (limit,)
            ).fetchall()
        except sqlite3.Error as e:
            logger.error(f"get_todos failed: {e}")
            return []
        todos = [self._row_to_todo(row) for row in open_rows + history_rows]

        def sort_key(todo: dict):
            score, _band = self.todo_score(todo)
            if todo["state"] == "pending":
                return (0, todo["created_at"], todo["id"])
            if todo["state"] == "open":
                return (1, -score, -todo["updated_at"])
            return (2, -score, -todo["updated_at"])

        return sorted(todos, key=sort_key)

    def expire_snoozed_todos(self) -> int:
        """Persist snooze expiry (state snoozed → open) once due; returns count."""
        if not self._usable:
            return 0
        try:
            conn = self._connect()
            cur = conn.execute(
                "UPDATE assistant_todos SET state='open', snooze_until=NULL, acted_at=NULL "
                "WHERE state='snoozed' AND snooze_until IS NOT NULL AND snooze_until<=?",
                (time.time(),),
            )
            conn.commit()
            return cur.rowcount
        except sqlite3.Error as e:
            logger.error(f"expire_snoozed_todos failed: {e}")
            return 0

    def set_todo_state(self, todo_id: int, state: str,
                       snooze_until: float | None = None) -> bool:
        if not self._usable or state not in ("open", "pending", "done", "dismissed", "snoozed"):
            return False
        try:
            conn = self._connect()
            cur = conn.execute(
                "UPDATE assistant_todos SET state=?, snooze_until=?, acted_at=? WHERE id=?",
                (state, snooze_until, time.time() if state in ("done", "dismissed") else None, todo_id),
            )
            conn.commit()
            return cur.rowcount > 0
        except sqlite3.Error as e:
            logger.error(f"set_todo_state failed: {e}")
            return False

    # ── Jira poller bookkeeping ───────────────────────────────────

    def has_jira_comment_seen(self, comment_id: str) -> bool:
        if not self._usable:
            return True
        try:
            conn = self._connect()
            row = conn.execute(
                "SELECT 1 FROM jira_seen_comments WHERE comment_id=?", (str(comment_id),)
            ).fetchone()
            return row is not None
        except sqlite3.Error as e:
            logger.error(f"has_jira_comment_seen failed: {e}")
            return True

    def record_jira_comment_seen(self, comment_id: str, issue_key: str) -> None:
        if not self._usable:
            return
        try:
            conn = self._connect()
            conn.execute(
                "INSERT OR IGNORE INTO jira_seen_comments (comment_id, issue_key, seen_at) "
                "VALUES (?,?,?)",
                (str(comment_id), issue_key, time.time()),
            )
            conn.commit()
        except sqlite3.Error as e:
            logger.error(f"record_jira_comment_seen failed: {e}")

    def get_poller_state(self, key: str) -> str | None:
        if not self._usable:
            return None
        try:
            conn = self._connect()
            row = conn.execute(
                "SELECT value FROM poller_state WHERE key=?", (key,)
            ).fetchone()
            return row["value"] if row else None
        except sqlite3.Error as e:
            logger.error(f"get_poller_state failed: {e}")
            return None

    def set_poller_state(self, key: str, value: str) -> None:
        if not self._usable:
            return
        try:
            conn = self._connect()
            conn.execute(
                "INSERT INTO poller_state (key, value) VALUES (?,?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, value),
            )
            conn.commit()
        except sqlite3.Error as e:
            logger.error(f"set_poller_state failed: {e}")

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
            "DELETE FROM assistant_todos WHERE state IN ('done','dismissed') "
            "AND acted_at IS NOT NULL AND acted_at < ?",
            (payroll_cutoff,),
        )
        conn.execute(
            "DELETE FROM jira_seen_comments WHERE seen_at < ?",
            (time.time() - _DECISION_RETENTION_SECONDS,),
        )
        # Chat queue retention: only rows already read and judged, so unread
        # counts and previews are unaffected.
        conn.execute(
            "DELETE FROM chat_events WHERE classified_at IS NOT NULL "
            "AND read_at IS NOT NULL AND received_at < ?",
            (time.time() - _DECISION_RETENTION_SECONDS,),
        )
        conn.execute(
            "DELETE FROM payroll_checks WHERE checked_at < ?", (payroll_cutoff,)
        )


db = Database()
