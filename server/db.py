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
# Error history is the analytics corpus: long enough to compare a bad week to
# a good one, short enough that the table stays small (rows are ~2 KB).
_ERROR_RETENTION_SECONDS = 180 * 24 * 60 * 60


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
                decided_at REAL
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

            -- One row per error email the mail tracker parsed, from the Django
            -- error relay and from Sentry alerts. Grouping happens at read
            -- time (group_key) so a group's count is always the row count,
            -- never a counter that can drift.
            CREATE TABLE IF NOT EXISTS error_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                source TEXT NOT NULL,
                message_id TEXT NOT NULL UNIQUE,
                folder TEXT NOT NULL,
                uid TEXT NOT NULL DEFAULT '',
                received_at REAL NOT NULL,
                occurred_at REAL NOT NULL,
                environment TEXT NOT NULL DEFAULT '',
                endpoint TEXT NOT NULL DEFAULT '',
                http_method TEXT NOT NULL DEFAULT '',
                exception_type TEXT NOT NULL DEFAULT '',
                exception_value TEXT NOT NULL DEFAULT '',
                severity TEXT NOT NULL DEFAULT 'error',
                short_id TEXT NOT NULL DEFAULT '',
                issue_url TEXT NOT NULL DEFAULT '',
                culprit TEXT NOT NULL DEFAULT '',
                traceback TEXT NOT NULL DEFAULT '',
                request_url TEXT NOT NULL DEFAULT '',
                tags TEXT NOT NULL DEFAULT '{}',
                group_key TEXT NOT NULL,
                payroll INTEGER NOT NULL DEFAULT 0,
                created_at REAL NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_error_events_group
                ON error_events(group_key, received_at);
            CREATE INDEX IF NOT EXISTS idx_error_events_received
                ON error_events(received_at);

            -- Where each watched IMAP folder was left. UIDVALIDITY guards
            -- against Gmail renumbering a folder, which would silently make
            -- every stored UID point at the wrong message.
            CREATE TABLE IF NOT EXISTS mail_sync (
                folder TEXT PRIMARY KEY,
                uid_validity INTEGER NOT NULL DEFAULT 0,
                last_uid INTEGER NOT NULL DEFAULT 0,
                synced_at REAL NOT NULL DEFAULT 0
            );

        """)

        # Migration: decision facts on pre-existing notification rows.
        existing = {row[1] for row in self._conn.execute("PRAGMA table_info(notifications)")}
        for column, column_type in [
            ("needs_me", "REAL"),
            ("urgency", "REAL"),
            ("jev_model", "TEXT"),
            ("decided_at", "REAL"),
        ]:
            if column not in existing:
                self._conn.execute(f"ALTER TABLE notifications ADD COLUMN {column} {column_type}")

        # Migration: the payroll flag on pre-existing error rows.
        error_columns = {row[1] for row in self._conn.execute("PRAGMA table_info(error_events)")}
        if "payroll" not in error_columns:
            self._conn.execute(
                "ALTER TABLE error_events ADD COLUMN payroll INTEGER NOT NULL DEFAULT 0"
            )

        self._conn.commit()

    @property
    def usable(self) -> bool:
        return self._usable

    def create_notification(
        self, app_id: str, app_name: str, summary: str = "", body: str = "",
        notif_id: int | None = None, x_shell_sender: str = "",
        is_important: bool = False,
    ) -> Notification | None:
        if not self._usable:
            return None
        try:
            # Migrate: add columns if they don't exist yet
            for col, col_type in [("notif_id", "INTEGER"), ("x_shell_sender", "TEXT DEFAULT ''"), ("is_important", "INTEGER NOT NULL DEFAULT 0")]:
                try:
                    conn = self._connect()
                    conn.execute(f"ALTER TABLE notifications ADD COLUMN {col} {col_type}")
                    conn.commit()
                except sqlite3.OperationalError:
                    pass

            conn = self._connect()
            now = time.time()
            cur = conn.execute(
                "INSERT INTO notifications (app_id, app_name, summary, body, created_at, notif_id, x_shell_sender, is_important) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (app_id, app_name, summary, body, now, notif_id, x_shell_sender, int(is_important)),
            )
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
        )

    def get_payroll_changes(self, limit: int = 100) -> list[PayrollChange]:
        """The open board: unacknowledged first, newest first within each half.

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
                "ORDER BY seen ASC, updated_on DESC LIMIT ?",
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
                    "file_count, matched_paths, matched_terms, reason, jev_payroll, seen, "
                    "created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,0,?)",
                    (repo, pr_id, title, author, state, source_branch, destination_branch,
                     url, source_commit, updated_on, file_count, paths, terms, reason,
                     jev_payroll, time.time()),
                )
                conn.commit()
                return True

            if existing["source_commit"] == source_commit:
                # Only the PR metadata moved (a comment, a label). Keep the
                # acknowledged state and stay quiet.
                conn.execute(
                    "UPDATE payroll_changes SET state=?, updated_on=? WHERE repo=? AND pr_id=?",
                    (state, updated_on, repo, pr_id),
                )
                conn.commit()
                return False

            conn.execute(
                "UPDATE payroll_changes SET title=?, author=?, state=?, source_branch=?, "
                "destination_branch=?, url=?, source_commit=?, updated_on=?, file_count=?, "
                "matched_paths=?, matched_terms=?, reason=?, jev_payroll=?, seen=0 "
                "WHERE repo=? AND pr_id=?",
                (title, author, state, source_branch, destination_branch, url, source_commit,
                 updated_on, file_count, paths, terms, reason, jev_payroll, repo, pr_id),
            )
            conn.commit()
            return True
        except sqlite3.Error as e:
            logger.error(f"upsert_payroll_change failed: {e}")
            return False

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

    # ── Error analytics ────────────────────────────────────────────

    _SEVERITY_RANK = (
        "CASE severity WHEN 'critical' THEN 3 WHEN 'error' THEN 2 "
        "WHEN 'warning' THEN 1 ELSE 0 END"
    )

    def insert_error_event(self, event: dict) -> bool:
        """Store one parsed error email. False when that message was already seen."""
        if not self._usable:
            return False
        try:
            conn = self._connect()
            cur = conn.execute(
                """INSERT OR IGNORE INTO error_events (
                    source, message_id, folder, uid, received_at, occurred_at,
                    environment, endpoint, http_method, exception_type,
                    exception_value, severity, short_id, issue_url, culprit,
                    traceback, request_url, tags, group_key, payroll, created_at
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    event["source"], event["message_id"], event["folder"],
                    event.get("uid", ""), event["received_at"], event["occurred_at"],
                    event.get("environment", ""), event.get("endpoint", ""),
                    event.get("http_method", ""), event.get("exception_type", ""),
                    event.get("exception_value", ""), event.get("severity", "error"),
                    event.get("short_id", ""), event.get("issue_url", ""),
                    event.get("culprit", ""), event.get("traceback", ""),
                    event.get("request_url", ""), event.get("tags", "{}"),
                    event["group_key"], int(event.get("payroll", 0)), time.time(),
                ),
            )
            conn.commit()
            return cur.rowcount > 0
        except sqlite3.Error as e:
            logger.error(f"insert_error_event failed: {e}")
            return False

    def get_error_groups(self, since_ts: float, limit: int = 80) -> list[dict]:
        """Groups active since `since_ts`, with occurrence counts per window.

        The windows are fixed (24h/7d/30d) so the panel can switch range
        without another round trip: one payload carries every range's count.
        """
        if not self._usable:
            return []
        now = time.time()
        day = 24 * 60 * 60
        try:
            rows = self._connect().execute(
                f"""SELECT group_key,
                       MAX(source) AS source,
                       MAX(endpoint) AS endpoint,
                       MAX(exception_type) AS exception_type,
                       MAX({self._SEVERITY_RANK}) AS sev_rank,
                       MAX(payroll) AS payroll,
                       MIN(received_at) AS first_seen,
                       MAX(received_at) AS last_seen,
                       COUNT(*) AS c30,
                       SUM(CASE WHEN received_at >= ? THEN 1 ELSE 0 END) AS c24,
                       SUM(CASE WHEN received_at >= ? THEN 1 ELSE 0 END) AS c7,
                       GROUP_CONCAT(DISTINCT environment) AS envs,
                       GROUP_CONCAT(DISTINCT short_id) AS shorts,
                       (SELECT exception_value FROM error_events s
                         WHERE s.group_key = e.group_key
                         ORDER BY s.received_at DESC LIMIT 1) AS sample_value,
                       (SELECT culprit FROM error_events s
                         WHERE s.group_key = e.group_key
                         ORDER BY s.received_at DESC LIMIT 1) AS sample_culprit
                     FROM error_events e
                     WHERE received_at >= ?
                     GROUP BY group_key
                     ORDER BY (c24 * 8 + c7 * 4 + c30) DESC, last_seen DESC
                     LIMIT ?""",
                (now - day, now - 7 * day, since_ts, limit),
            ).fetchall()
        except sqlite3.Error as e:
            logger.error(f"get_error_groups failed: {e}")
            return []

        rank_to_severity = {3: "critical", 2: "error", 1: "warning", 0: "info"}
        groups = []
        for row in rows:
            groups.append({
                "key": row["group_key"],
                "source": row["source"],
                "endpoint": row["endpoint"],
                "exception_type": row["exception_type"],
                "severity": rank_to_severity[row["sev_rank"]],
                "payroll": bool(row["payroll"]),
                "count_24h": row["c24"] or 0,
                "count_7d": row["c7"] or 0,
                "count_30d": row["c30"] or 0,
                "first_seen": row["first_seen"],
                "last_seen": row["last_seen"],
                "environments": [v for v in (row["envs"] or "").split(",") if v],
                "short_ids": [v for v in (row["shorts"] or "").split(",") if v],
                "sample_value": row["sample_value"] or "",
                "sample_culprit": row["sample_culprit"] or "",
            })
        return groups

    def get_error_summary(self, since_ts: float) -> dict:
        """Totals and severity split per window, plus a daily histogram."""
        if not self._usable:
            return {"totals": {}, "severity": {}, "daily": [], "groups": {}}
        now = time.time()
        day = 24 * 60 * 60
        try:
            conn = self._connect()
            rows = conn.execute(
                """SELECT severity,
                       SUM(CASE WHEN received_at >= ? THEN 1 ELSE 0 END) AS c24,
                       SUM(CASE WHEN received_at >= ? THEN 1 ELSE 0 END) AS c7,
                       SUM(CASE WHEN received_at >= ? THEN 1 ELSE 0 END) AS c30,
                       COUNT(*) AS total
                     FROM error_events WHERE received_at >= ?
                     GROUP BY severity""",
                (now - day, now - 7 * day, now - 30 * day, since_ts),
            ).fetchall()
            daily = conn.execute(
                """SELECT CAST(received_at / 86400 AS INTEGER) AS day, COUNT(*) AS count
                     FROM error_events WHERE received_at >= ?
                     GROUP BY day ORDER BY day""",
                (since_ts,),
            ).fetchall()
            groups = conn.execute(
                """SELECT COUNT(DISTINCT CASE WHEN received_at >= ? THEN group_key END) AS g24,
                          COUNT(DISTINCT CASE WHEN received_at >= ? THEN group_key END) AS g7,
                          COUNT(DISTINCT CASE WHEN received_at >= ? THEN group_key END) AS g30
                     FROM error_events WHERE received_at >= ?""",
                (now - day, now - 7 * day, now - 30 * day, since_ts),
            ).fetchone()
        except sqlite3.Error as e:
            logger.error(f"get_error_summary failed: {e}")
            return {"totals": {}, "severity": {}, "daily": [], "groups": {}}

        severity = {"24h": {}, "7d": {}, "30d": {}}
        totals = {"24h": 0, "7d": 0, "30d": 0}
        for row in rows:
            for window, column in (("24h", "c24"), ("7d", "c7"), ("30d", "c30")):
                count = row[column] or 0
                if count:
                    severity[window][row["severity"]] = count
                    totals[window] += count
        return {
            "totals": totals,
            "severity": severity,
            "daily": [{"day": row["day"], "count": row["count"]} for row in daily],
            "groups": {"24h": groups["g24"], "7d": groups["g7"], "30d": groups["g30"]},
        }

    def get_error_events(self, group_key: str, since_ts: float, limit: int = 100) -> list[dict]:
        """Occurrences of one group, newest first, for the drill-in screen."""
        if not self._usable:
            return []
        try:
            rows = self._connect().execute(
                """SELECT id, source, occurred_at, received_at, environment, endpoint,
                          http_method, exception_type, exception_value, severity,
                          short_id, issue_url, culprit, traceback, request_url, tags
                     FROM error_events
                    WHERE group_key = ? AND received_at >= ?
                    ORDER BY received_at DESC LIMIT ?""",
                (group_key, since_ts, limit),
            ).fetchall()
        except sqlite3.Error as e:
            logger.error(f"get_error_events failed: {e}")
            return []
        return [dict(row) for row in rows]

    def get_mail_sync(self, folder: str) -> sqlite3.Row | None:
        if not self._usable:
            return None
        try:
            return self._connect().execute(
                "SELECT * FROM mail_sync WHERE folder = ?", (folder,)
            ).fetchone()
        except sqlite3.Error as e:
            logger.error(f"get_mail_sync failed: {e}")
            return None

    def set_mail_sync(self, folder: str, uid_validity: int, last_uid: int) -> None:
        if not self._usable:
            return
        try:
            conn = self._connect()
            conn.execute(
                """INSERT INTO mail_sync (folder, uid_validity, last_uid, synced_at)
                   VALUES (?,?,?,?)
                   ON CONFLICT(folder) DO UPDATE SET
                     uid_validity=excluded.uid_validity,
                     last_uid=excluded.last_uid,
                     synced_at=excluded.synced_at""",
                (folder, uid_validity, last_uid, time.time()),
            )
            conn.commit()
        except sqlite3.Error as e:
            logger.error(f"set_mail_sync failed: {e}")

    def delete_error_events_containing(self, needles: list[str]) -> int:
        """Drop rows whose signature or message contains an ignored phrase.

        Called at startup with `mailErrors.ignoreSubjects`, so turning a rule on
        also clears the history it was already collected into. Turning it off
        does not bring those rows back; they would need a re-ingest.
        """
        if not self._usable or not needles:
            return 0
        try:
            conn = self._connect()
            removed = 0
            for needle in needles:
                pattern = f"%{needle.lower()}%"
                cur = conn.execute(
                    """DELETE FROM error_events
                        WHERE lower(exception_type) LIKE ?
                           OR lower(exception_value) LIKE ?""",
                    (pattern, pattern),
                )
                removed += cur.rowcount
            conn.commit()
            return removed
        except sqlite3.Error as e:
            logger.error(f"delete_error_events_containing failed: {e}")
            return 0

    def _cleanup_old(self, conn: sqlite3.Connection):
        cutoff = time.time() - _RETENTION_SECONDS
        conn.execute("DELETE FROM notifications WHERE created_at < ?", (cutoff,))
        payroll_cutoff = time.time() - _PAYROLL_RETENTION_SECONDS
        conn.execute(
            "DELETE FROM payroll_changes WHERE seen=1 AND created_at < ?", (payroll_cutoff,)
        )
        conn.execute(
            "DELETE FROM payroll_checks WHERE checked_at < ?", (payroll_cutoff,)
        )
        error_cutoff = time.time() - _ERROR_RETENTION_SECONDS
        conn.execute("DELETE FROM error_events WHERE received_at < ?", (error_cutoff,))


db = Database()
