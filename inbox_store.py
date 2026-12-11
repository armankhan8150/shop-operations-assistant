import sqlite3
import uuid
from contextlib import closing
from datetime import datetime

from tools import DATA

INBOX_DB = DATA / "inbox.sqlite3"
LEGACY_INBOX = DATA / "inbox.txt"


def _connect() -> sqlite3.Connection:
    INBOX_DB.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(INBOX_DB, timeout=30)
    connection.row_factory = sqlite3.Row
    return connection


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def initialize_inbox() -> None:
    """Create the queue and import the old text inbox once."""
    with closing(_connect()) as connection:
        connection.execute("PRAGMA journal_mode = WAL")
        with connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS inbox_messages (
                    id TEXT PRIMARY KEY,
                    created_at TEXT NOT NULL,
                    customer TEXT NOT NULL,
                    message TEXT NOT NULL,
                    status TEXT NOT NULL CHECK(status IN ('pending', 'completed')),
                    completed_at TEXT
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS inbox_metadata (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                )
                """
            )
            imported = connection.execute(
                "SELECT 1 FROM inbox_metadata WHERE key = 'legacy_imported'"
            ).fetchone()
            if imported:
                return

            if LEGACY_INBOX.exists():
                for line in LEGACY_INBOX.read_text(encoding="utf-8").splitlines():
                    if not line.strip():
                        continue
                    customer, separator, message = line.partition(":")
                    customer = customer.strip() if separator else "Customer"
                    message = message.strip() if separator else line.strip()
                    if not customer or not message:
                        continue
                    connection.execute(
                        """
                        INSERT INTO inbox_messages
                            (id, created_at, customer, message, status)
                        VALUES (?, ?, ?, ?, 'pending')
                        """,
                        (uuid.uuid4().hex, _now(), customer, message),
                    )

            connection.execute(
                "INSERT INTO inbox_metadata (key, value) VALUES ('legacy_imported', '1')"
            )


def _list_messages(status: str) -> list[dict[str, str]]:
    initialize_inbox()
    with closing(_connect()) as connection:
        rows = connection.execute(
            """
            SELECT id, created_at, customer, message, status, completed_at
            FROM inbox_messages
            WHERE status = ?
            ORDER BY rowid
            """,
            (status,),
        ).fetchall()
    return [dict(row) for row in rows]


def list_pending_messages() -> list[dict[str, str]]:
    return _list_messages("pending")


def list_completed_messages() -> list[dict[str, str]]:
    return _list_messages("completed")


def enqueue_message(customer: str, message: str) -> str:
    customer = customer.strip()
    message = message.strip()
    if not customer or not message:
        raise ValueError("Customer name and message are required.")

    initialize_inbox()
    message_id = uuid.uuid4().hex
    with closing(_connect()) as connection:
        with connection:
            connection.execute(
                """
                INSERT INTO inbox_messages
                    (id, created_at, customer, message, status)
                VALUES (?, ?, ?, ?, 'pending')
                """,
                (message_id, _now(), customer, message),
            )
    return message_id


def mark_completed(message_id: str) -> bool:
    initialize_inbox()
    with closing(_connect()) as connection:
        with connection:
            cursor = connection.execute(
                """
                UPDATE inbox_messages
                SET status = 'completed', completed_at = ?
                WHERE id = ? AND status = 'pending'
                """,
                (_now(), message_id),
            )
    return cursor.rowcount == 1


def cancel_pending_message(message_id: str) -> bool:
    """Permanently remove a request while it is still pending."""
    initialize_inbox()
    with closing(_connect()) as connection:
        with connection:
            cursor = connection.execute(
                "DELETE FROM inbox_messages WHERE id = ? AND status = 'pending'",
                (message_id,),
            )
    return cursor.rowcount == 1
