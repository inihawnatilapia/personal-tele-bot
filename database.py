import secrets
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

DATABASE_PATH = Path(__file__).resolve().parent / "payments.sqlite3"
MESSAGE_DELETE_WINDOW = timedelta(hours=48)
PUBLIC_PAYMENT_ID_MIN = 1000
PUBLIC_PAYMENT_ID_MAX = 9999
PUBLIC_PAYMENT_ID_COUNT = PUBLIC_PAYMENT_ID_MAX - PUBLIC_PAYMENT_ID_MIN + 1


class PaymentPublicIdExhausted(RuntimeError):
    """Raised when every unique four-digit public payment ID is reserved."""


def _reserve_public_payment_id(
    connection: sqlite3.Connection,
    reserved_ids: set[int] | None = None,
) -> int:
    if reserved_ids is None:
        reserved_ids = {
            int(row[0])
            for row in connection.execute(
                "SELECT public_payment_id FROM reserved_payment_ids"
            )
        }
    if len(reserved_ids) >= PUBLIC_PAYMENT_ID_COUNT:
        raise PaymentPublicIdExhausted(
            "No four-digit public payment IDs remain."
        )

    def try_reserve(candidate: int) -> bool:
        try:
            connection.execute(
                "INSERT INTO reserved_payment_ids (public_payment_id) VALUES (?)",
                (candidate,),
            )
        except sqlite3.IntegrityError:
            reserved_ids.add(candidate)
            return False
        reserved_ids.add(candidate)
        return True

    for _ in range(32):
        candidate = (
            secrets.randbelow(PUBLIC_PAYMENT_ID_COUNT)
            + PUBLIC_PAYMENT_ID_MIN
        )
        if candidate not in reserved_ids and try_reserve(candidate):
            return candidate

    available_ids = [
        candidate
        for candidate in range(
            PUBLIC_PAYMENT_ID_MIN,
            PUBLIC_PAYMENT_ID_MAX + 1,
        )
        if candidate not in reserved_ids
    ]
    while available_ids:
        candidate = secrets.choice(available_ids)
        if try_reserve(candidate):
            return candidate
        available_ids.remove(candidate)

    raise PaymentPublicIdExhausted(
        "No four-digit public payment IDs remain."
    )


def _migrate_public_payment_ids(connection: sqlite3.Connection) -> None:
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS reserved_payment_ids (
            public_payment_id INTEGER PRIMARY KEY
                CHECK (public_payment_id BETWEEN 1000 AND 9999),
            reserved_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    reserved_ids = {
        int(row[0])
        for row in connection.execute(
            "SELECT public_payment_id FROM reserved_payment_ids"
        )
    }
    existing_rows = connection.execute(
        "SELECT payment_id, public_payment_id FROM payments ORDER BY payment_id"
    ).fetchall()
    seen_public_ids: set[int] = set()
    for internal_id, public_id in existing_rows:
        if public_id is None:
            continue
        public_id = int(public_id)
        if (
            public_id < PUBLIC_PAYMENT_ID_MIN
            or public_id > PUBLIC_PAYMENT_ID_MAX
            or public_id in seen_public_ids
        ):
            connection.execute(
                "UPDATE payments SET public_payment_id = NULL WHERE payment_id = ?",
                (internal_id,),
            )
            continue
        connection.execute(
            """
            INSERT OR IGNORE INTO reserved_payment_ids (public_payment_id)
            VALUES (?)
            """,
            (public_id,),
        )
        reserved_ids.add(public_id)
        seen_public_ids.add(public_id)

    missing_rows = connection.execute(
        """
        SELECT payment_id FROM payments
        WHERE public_payment_id IS NULL
        ORDER BY payment_id
        """
    ).fetchall()
    for (internal_id,) in missing_rows:
        public_id = _reserve_public_payment_id(connection, reserved_ids)
        connection.execute(
            """
            UPDATE payments
            SET public_payment_id = ?
            WHERE payment_id = ? AND public_payment_id IS NULL
            """,
            (public_id, internal_id),
        )

    connection.execute(
        """
        CREATE UNIQUE INDEX IF NOT EXISTS idx_payments_public_payment_id
        ON payments (public_payment_id)
        WHERE public_payment_id IS NOT NULL
        """
    )


def _format_timestamp(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    else:
        value = value.astimezone(timezone.utc)
    return value.strftime("%Y-%m-%d %H:%M:%S")


def _prune_expired_tracked_messages(
    connection: sqlite3.Connection,
    now: datetime | None = None,
) -> int:
    current_time = now or datetime.now(timezone.utc)
    cutoff = _format_timestamp(current_time - MESSAGE_DELETE_WINDOW)
    cursor = connection.execute(
        "DELETE FROM tracked_messages WHERE created_at <= ?",
        (cutoff,),
    )
    return cursor.rowcount


def initialize_database() -> None:
    """Create bot tables and safely add the message tracker for existing users."""
    with closing(sqlite3.connect(DATABASE_PATH)) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS payments (
                payment_id INTEGER PRIMARY KEY AUTOINCREMENT,
                public_payment_id INTEGER,
                telegram_user_id INTEGER NOT NULL,
                receipt_file_id TEXT NOT NULL,
                vault_code TEXT NOT NULL,
                selected_choice TEXT,
                selected_choice_id TEXT,
                submission_token TEXT,
                payment_status TEXT NOT NULL DEFAULT 'PENDING',
                submission_date TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                admin_verification_status TEXT NOT NULL DEFAULT 'PENDING',
                admin_notification_status TEXT NOT NULL DEFAULT 'PENDING'
            )
            """
        )
        payment_columns = {
            str(row[1])
            for row in connection.execute("PRAGMA table_info(payments)")
        }
        if "selected_choice" not in payment_columns:
            connection.execute(
                "ALTER TABLE payments ADD COLUMN selected_choice TEXT"
            )
        if "public_payment_id" not in payment_columns:
            connection.execute(
                "ALTER TABLE payments ADD COLUMN public_payment_id INTEGER"
            )
        if "selected_choice_id" not in payment_columns:
            connection.execute(
                "ALTER TABLE payments ADD COLUMN selected_choice_id TEXT"
            )
        if "submission_token" not in payment_columns:
            connection.execute(
                "ALTER TABLE payments ADD COLUMN submission_token TEXT"
            )
        connection.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS idx_payments_submission_token
            ON payments (submission_token)
            WHERE submission_token IS NOT NULL
            """
        )
        _migrate_public_payment_ids(connection)
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS subscriptions (
                telegram_user_id INTEGER PRIMARY KEY,
                status TEXT NOT NULL,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                CHECK (status IN ('ACTIVE', 'PAUSED'))
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS tracked_messages (
                chat_id INTEGER NOT NULL,
                message_id INTEGER NOT NULL,
                sender_type TEXT NOT NULL
                    CHECK (sender_type IN ('user', 'bot')),
                message_text TEXT,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                UNIQUE (chat_id, message_id)
            )
            """
        )
        connection.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_tracked_messages_created_at
            ON tracked_messages (created_at)
            """
        )
        _prune_expired_tracked_messages(connection)


def track_message(
    chat_id: int,
    message_id: int,
    sender_type: str,
    message_text: str | None = None,
    created_at: datetime | None = None,
) -> bool:
    """Persist one Telegram message for later private-chat cleanup."""
    if sender_type not in {"user", "bot"}:
        raise ValueError("sender_type must be 'user' or 'bot'")

    with closing(sqlite3.connect(DATABASE_PATH)) as connection, connection:
        now = datetime.now(timezone.utc)
        _prune_expired_tracked_messages(connection, now)
        if created_at is None:
            cursor = connection.execute(
                """
                INSERT INTO tracked_messages (
                    chat_id, message_id, sender_type, message_text
                ) VALUES (?, ?, ?, ?)
                ON CONFLICT(chat_id, message_id) DO NOTHING
                """,
                (chat_id, message_id, sender_type, message_text),
            )
        else:
            created_at_text = _format_timestamp(created_at)
            cutoff = _format_timestamp(now - MESSAGE_DELETE_WINDOW)
            if created_at_text <= cutoff:
                return False
            cursor = connection.execute(
                """
                INSERT INTO tracked_messages (
                    chat_id, message_id, sender_type, message_text, created_at
                ) VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(chat_id, message_id) DO NOTHING
                """,
                (
                    chat_id,
                    message_id,
                    sender_type,
                    message_text,
                    created_at_text,
                ),
            )
        return cursor.rowcount > 0


def get_tracked_messages(chat_id: int) -> list[dict[str, int | str | None]]:
    """Return non-expired tracked messages for one chat."""
    with closing(sqlite3.connect(DATABASE_PATH)) as connection, connection:
        _prune_expired_tracked_messages(connection)
        rows = connection.execute(
            """
            SELECT chat_id, message_id, sender_type, message_text, created_at
            FROM tracked_messages
            WHERE chat_id = ?
            ORDER BY created_at, message_id
            """,
            (chat_id,),
        ).fetchall()
    return [
        {
            "chat_id": int(row[0]),
            "message_id": int(row[1]),
            "sender_type": str(row[2]),
            "message_text": row[3],
            "created_at": str(row[4]),
        }
        for row in rows
    ]


def delete_tracked_message(chat_id: int, message_id: int) -> bool:
    """Remove a tracker row after Telegram confirms message deletion."""
    with closing(sqlite3.connect(DATABASE_PATH)) as connection, connection:
        cursor = connection.execute(
            """
            DELETE FROM tracked_messages
            WHERE chat_id = ? AND message_id = ?
            """,
            (chat_id, message_id),
        )
        return cursor.rowcount > 0


def delete_tracked_messages(chat_id: int, message_ids: list[int]) -> int:
    """Remove confirmed-deleted message rows in one transaction."""
    if not message_ids:
        return 0

    with closing(sqlite3.connect(DATABASE_PATH)) as connection, connection:
        cursor = connection.executemany(
            """
            DELETE FROM tracked_messages
            WHERE chat_id = ? AND message_id = ?
            """,
            [(chat_id, message_id) for message_id in message_ids],
        )
        return cursor.rowcount


def prune_expired_tracked_messages(now: datetime | None = None) -> int:
    """Remove message IDs outside Telegram's usual 48-hour delete window."""
    with closing(sqlite3.connect(DATABASE_PATH)) as connection, connection:
        return _prune_expired_tracked_messages(connection, now)


def pause_subscription(telegram_user_id: int) -> bool:
    """Pause an existing subscription; never create a fake subscription."""
    with closing(sqlite3.connect(DATABASE_PATH)) as connection, connection:
        cursor = connection.execute(
            """
            UPDATE subscriptions
            SET status = 'PAUSED', updated_at = CURRENT_TIMESTAMP
            WHERE telegram_user_id = ?
            """,
            (telegram_user_id,),
        )
        return cursor.rowcount > 0


def get_subscription_status(telegram_user_id: int) -> str | None:
    """Return the persisted subscription status for a user, if any."""
    with closing(sqlite3.connect(DATABASE_PATH)) as connection, connection:
        row = connection.execute(
            "SELECT status FROM subscriptions WHERE telegram_user_id = ?",
            (telegram_user_id,),
        ).fetchone()
        return str(row[0]) if row is not None else None


def create_payment_submission(
    telegram_user_id: int,
    receipt_file_id: str,
    vault_code: str,
    selected_choice: str | None = None,
    submission_token: str | None = None,
    selected_choice_id: str | None = None,
) -> int | None:
    """Store a submission and return its permanent four-digit public ID."""
    with closing(sqlite3.connect(DATABASE_PATH)) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        if submission_token is not None:
            existing = connection.execute(
                "SELECT 1 FROM payments WHERE submission_token = ?",
                (submission_token,),
            ).fetchone()
            if existing is not None:
                return None

        public_payment_id = _reserve_public_payment_id(connection)
        cursor = connection.execute(
            """
            INSERT INTO payments (
                public_payment_id, telegram_user_id, receipt_file_id,
                vault_code, selected_choice, selected_choice_id,
                submission_token
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                public_payment_id,
                telegram_user_id,
                receipt_file_id,
                vault_code,
                selected_choice,
                selected_choice_id,
                submission_token,
            ),
        )
        if cursor.rowcount != 1:
            return None
        return public_payment_id


def get_pending_payments() -> list[dict[str, int | str]]:
    """Return payment submissions awaiting an administrator decision."""
    with closing(sqlite3.connect(DATABASE_PATH)) as connection, connection:
        rows = connection.execute(
            """
            SELECT public_payment_id, telegram_user_id, receipt_file_id,
                   vault_code, selected_choice, selected_choice_id,
                   submission_date, payment_status,
                   admin_verification_status
            FROM payments
            WHERE payment_status = 'PENDING'
              AND admin_verification_status = 'PENDING'
            ORDER BY submission_date, payment_id
            """
        ).fetchall()
    return [
        {
            "payment_id": int(row[0]),
            "telegram_user_id": int(row[1]),
            "receipt_file_id": str(row[2]),
            "vault_code": str(row[3]),
            "selected_choice": str(row[4]) if row[4] is not None else "",
            "selected_choice_id": str(row[5]) if row[5] is not None else "",
            "submission_date": str(row[6]),
            "payment_status": str(row[7]),
            "admin_verification_status": str(row[8]),
        }
        for row in rows
    ]


def get_payment_submission(
    payment_id: int,
) -> dict[str, int | str] | None:
    """Return one payment submission by its four-digit public ID."""
    with closing(sqlite3.connect(DATABASE_PATH)) as connection, connection:
        row = connection.execute(
            """
            SELECT public_payment_id, telegram_user_id, receipt_file_id,
                   vault_code, selected_choice, selected_choice_id,
                   submission_date, payment_status,
                   admin_verification_status
            FROM payments
            WHERE public_payment_id = ?
            """,
            (payment_id,),
        ).fetchone()
    if row is None:
        return None
    return {
        "payment_id": int(row[0]),
        "telegram_user_id": int(row[1]),
        "receipt_file_id": str(row[2]),
        "vault_code": str(row[3]),
        "selected_choice": str(row[4]) if row[4] is not None else "",
        "selected_choice_id": str(row[5]) if row[5] is not None else "",
        "submission_date": str(row[6]),
        "payment_status": str(row[7]),
        "admin_verification_status": str(row[8]),
    }


def review_payment_submission(
    payment_id: int,
    decision: str,
) -> dict[str, int | str] | None:
    """Atomically transition one pending payment and return its user details."""
    normalized_decision = decision.strip().lower()
    if normalized_decision not in {"approved", "rejected"}:
        raise ValueError("decision must be 'approved' or 'rejected'")

    with closing(sqlite3.connect(DATABASE_PATH)) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute(
            """
            SELECT public_payment_id, telegram_user_id,
                   selected_choice_id, selected_choice
            FROM payments
            WHERE public_payment_id = ?
              AND payment_status = 'PENDING'
              AND admin_verification_status = 'PENDING'
            """,
            (payment_id,),
        ).fetchone()
        if row is None:
            return None

        cursor = connection.execute(
            """
            UPDATE payments
            SET payment_status = ?, admin_verification_status = ?
            WHERE public_payment_id = ?
              AND payment_status = 'PENDING'
              AND admin_verification_status = 'PENDING'
            """,
            (normalized_decision, normalized_decision, payment_id),
        )
        if cursor.rowcount != 1:
            return None
        return {
            "payment_id": int(row[0]),
            "telegram_user_id": int(row[1]),
            "selected_choice_id": str(row[2]) if row[2] is not None else "",
            "selected_choice": str(row[3]) if row[3] is not None else "",
            "decision": normalized_decision,
        }


def delete_pending_payment(payment_id: int) -> bool:
    """Atomically delete one payment only while both status fields are pending."""
    with closing(sqlite3.connect(DATABASE_PATH)) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        cursor = connection.execute(
            """
            DELETE FROM payments
            WHERE public_payment_id = ?
              AND payment_status = 'PENDING'
              AND admin_verification_status = 'PENDING'
            """,
            (payment_id,),
        )
        return cursor.rowcount == 1


def get_reviewed_payment_history(limit: int = 10) -> list[dict[str, int | str]]:
    """Return the latest reviewed submissions, newest first."""
    if limit <= 0:
        return []
    with closing(sqlite3.connect(DATABASE_PATH)) as connection, connection:
        rows = connection.execute(
            """
            SELECT public_payment_id, telegram_user_id, submission_date,
                   payment_status, admin_verification_status
            FROM payments
            WHERE payment_status IN ('approved', 'rejected')
              AND admin_verification_status IN ('approved', 'rejected')
            ORDER BY submission_date DESC, payment_id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
    return [
        {
            "payment_id": int(row[0]),
            "telegram_user_id": int(row[1]),
            "submission_date": str(row[2]),
            "payment_status": str(row[3]),
            "admin_verification_status": str(row[4]),
        }
        for row in rows
    ]


def update_admin_notification_status(payment_id: int, status: str) -> None:
    """Record whether the administrator was notified about a submission."""
    with closing(sqlite3.connect(DATABASE_PATH)) as connection, connection:
        connection.execute(
            "UPDATE payments SET admin_notification_status = ? "
            "WHERE public_payment_id = ?",
            (status, payment_id),
        )
