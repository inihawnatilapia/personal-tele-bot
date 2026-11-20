import asyncio
import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import database
from handlers import message_tracking
from handlers.message_tracking import (
    delete_tracked_messages,
    remember_bot_message,
    remember_user_message,
)
from telegram.error import BadRequest, Forbidden, RetryAfter, TimedOut


class SQLiteMessageTrackingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.original_database_path = database.DATABASE_PATH
        self.temp_directory = tempfile.TemporaryDirectory()
        database.DATABASE_PATH = Path(self.temp_directory.name) / "messages.sqlite3"
        database.initialize_database()

    def tearDown(self) -> None:
        database.DATABASE_PATH = self.original_database_path
        self.temp_directory.cleanup()

    def _message(
        self,
        message_id: int,
        chat_id: int,
        *,
        text: str | None,
    ) -> SimpleNamespace:
        chat = SimpleNamespace(id=chat_id, type="private")
        return SimpleNamespace(
            message_id=message_id,
            chat=chat,
            text=text,
            caption=None,
            date=datetime.now(timezone.utc),
        )

    def _cleanup_context(self, deleted):
        async def delete_message(chat_id, message_id):
            deleted.append((chat_id, message_id))
            return True

        return SimpleNamespace(
            chat_data={},
            bot_data={},
            bot=SimpleNamespace(delete_message=delete_message),
        )

    def test_records_persist_across_contexts_and_cleanup_from_sqlite(self) -> None:
        async def run() -> None:
            initial_context = SimpleNamespace(chat_data={})
            chat = SimpleNamespace(id=42, type="private")
            user_message = self._message(
                100,
                42,
                text="PAYMENT",
            )
            bot_message = self._message(
                101,
                42,
                text="Payment details",
            )
            menu_message = self._message(
                102,
                42,
                text="Menu",
            )
            self.assertTrue(remember_user_message(initial_context, user_message))
            self.assertTrue(remember_bot_message(initial_context, bot_message))
            self.assertTrue(remember_bot_message(initial_context, menu_message))
            self.assertFalse(remember_user_message(initial_context, user_message))

            update = SimpleNamespace(effective_chat=chat)
            records = database.get_tracked_messages(42)
            self.assertEqual(len(records), 3)

            deleted = []
            restarted_context = self._cleanup_context(deleted)
            complete = await delete_tracked_messages(update, restarted_context)
            self.assertTrue(complete)
            self.assertEqual(deleted, [(42, 100), (42, 101)])
            self.assertEqual(
                [
                    (entry["message_id"], entry["message_text"])
                    for entry in database.get_tracked_messages(42)
                ],
                [(102, "Menu")],
            )

        asyncio.run(run())

    def test_cleanup_isolated_by_chat_id(self) -> None:
        async def run() -> None:
            database.track_message(41, 10, "user", "chat one")
            database.track_message(42, 10, "user", "chat two")
            deleted = []
            update = SimpleNamespace(
                effective_chat=SimpleNamespace(id=42, type="private")
            )

            complete = await delete_tracked_messages(
                update,
                self._cleanup_context(deleted),
            )

            self.assertTrue(complete)
            self.assertEqual(deleted, [(42, 10)])
            self.assertEqual(
                [entry["chat_id"] for entry in database.get_tracked_messages(41)],
                [41],
            )
            self.assertEqual(database.get_tracked_messages(42), [])

        asyncio.run(run())

    def test_deletions_run_concurrently_within_configured_limit(self) -> None:
        async def run() -> None:
            concurrency_limit = 3
            self.assertEqual(message_tracking.CLEANUP_CONCURRENCY, 5)
            for chat_id, message_ids in ((42, range(1, 6)), (43, range(1, 5))):
                for message_id in message_ids:
                    database.track_message(chat_id, message_id, "user", "message")

            active = 0
            max_active = 0
            started = asyncio.Event()
            release = asyncio.Event()

            async def delete_message(chat_id, message_id):
                nonlocal active, max_active
                self.assertIn(chat_id, {42, 43})
                active += 1
                max_active = max(max_active, active)
                if active == concurrency_limit:
                    started.set()
                await release.wait()
                active -= 1
                return True

            shared_bot_data = {}
            updates_and_contexts = []
            for chat_id in (42, 43):
                context = SimpleNamespace(
                    chat_data={},
                    bot_data=shared_bot_data,
                    bot=SimpleNamespace(delete_message=delete_message),
                )
                update = SimpleNamespace(
                    effective_chat=SimpleNamespace(
                        id=chat_id,
                        type="private",
                    )
                )
                updates_and_contexts.append((update, context))
            with patch.object(
                message_tracking,
                "CLEANUP_CONCURRENCY",
                concurrency_limit,
            ):
                async def clean_both_chats():
                    return await asyncio.gather(
                        *(
                            delete_tracked_messages(update, context)
                            for update, context in updates_and_contexts
                        )
                    )

                cleanup_task = asyncio.create_task(clean_both_chats())
                await asyncio.wait_for(started.wait(), timeout=1)
                self.assertEqual(active, concurrency_limit)
                release.set()
                self.assertEqual(await cleanup_task, [True, True])

            self.assertLessEqual(max_active, concurrency_limit)
            self.assertEqual(max_active, concurrency_limit)
            self.assertEqual(database.get_tracked_messages(42), [])
            self.assertEqual(database.get_tracked_messages(43), [])

        asyncio.run(run())

    def test_retry_after_uses_server_delay_and_bounded_backoff(self) -> None:
        async def run() -> None:
            database.track_message(42, 10, "user", "message")
            attempts = 0
            delays = []

            async def delete_message(chat_id, message_id):
                nonlocal attempts
                attempts += 1
                if attempts == 1:
                    raise RetryAfter(2)
                return True

            async def fake_sleep(delay):
                delays.append(delay)

            context = SimpleNamespace(
                chat_data={},
                bot=SimpleNamespace(delete_message=delete_message),
            )
            update = SimpleNamespace(
                effective_chat=SimpleNamespace(id=42, type="private")
            )
            with patch.object(message_tracking.asyncio, "sleep", fake_sleep):
                self.assertTrue(await delete_tracked_messages(update, context))

            self.assertEqual(attempts, 2)
            self.assertEqual(delays, [2.5])
            self.assertEqual(database.get_tracked_messages(42), [])

            database.track_message(42, 20, "user", "limited retries")
            attempts = 0
            delays.clear()

            async def always_rate_limited(chat_id, message_id):
                nonlocal attempts
                attempts += 1
                raise RetryAfter(0)

            context.bot.delete_message = always_rate_limited
            with patch.object(message_tracking.asyncio, "sleep", fake_sleep):
                self.assertFalse(
                    await delete_tracked_messages(update, context)
                )
            self.assertEqual(attempts, message_tracking.MAX_DELETE_RETRIES + 1)
            self.assertEqual(len(delays), message_tracking.MAX_DELETE_RETRIES)
            self.assertEqual(
                [
                    entry["message_id"]
                    for entry in database.get_tracked_messages(42)
                ],
                [20],
            )

        asyncio.run(run())

    def test_network_errors_retry_but_permanent_errors_do_not(self) -> None:
        async def run() -> None:
            database.track_message(42, 10, "user", "network")
            database.track_message(42, 11, "user", "bad request")
            database.track_message(42, 12, "user", "forbidden")
            attempts = {10: 0, 11: 0, 12: 0}
            delays = []

            async def delete_message(chat_id, message_id):
                attempts[message_id] += 1
                if message_id == 10 and attempts[message_id] < 3:
                    raise TimedOut("network timeout")
                if message_id == 11:
                    raise BadRequest("invalid message")
                if message_id == 12:
                    raise Forbidden("not permitted")
                return True

            async def fake_sleep(delay):
                delays.append(delay)

            context = SimpleNamespace(
                chat_data={},
                bot=SimpleNamespace(delete_message=delete_message),
            )
            update = SimpleNamespace(
                effective_chat=SimpleNamespace(id=42, type="private")
            )
            with patch.object(message_tracking.asyncio, "sleep", fake_sleep):
                self.assertFalse(
                    await delete_tracked_messages(update, context)
                )

            self.assertEqual(attempts, {10: 3, 11: 1, 12: 1})
            self.assertEqual(delays, [0.5, 1.0])
            self.assertEqual(
                [
                    entry["message_id"]
                    for entry in database.get_tracked_messages(42)
                ],
                [11, 12],
            )

        asyncio.run(run())

    def test_expired_records_are_pruned_from_the_database(self) -> None:
        expired_at = datetime.now(timezone.utc) - timedelta(hours=49)
        with closing(sqlite3.connect(database.DATABASE_PATH)) as connection, connection:
            connection.execute(
                """
                INSERT INTO tracked_messages (
                    chat_id, message_id, sender_type, message_text, created_at
                ) VALUES (?, ?, ?, ?, ?)
                """,
                (
                    42,
                    1,
                    "user",
                    "expired",
                    expired_at.strftime("%Y-%m-%d %H:%M:%S"),
                ),
            )

        self.assertEqual(database.get_tracked_messages(42), [])

    def test_initialization_adds_tracker_without_changing_existing_data(self) -> None:
        legacy_path = Path(self.temp_directory.name) / "legacy.sqlite3"
        database.DATABASE_PATH = legacy_path
        with closing(sqlite3.connect(legacy_path)) as connection, connection:
            connection.execute(
                """
                CREATE TABLE payments (
                    payment_id INTEGER PRIMARY KEY,
                    telegram_user_id INTEGER NOT NULL,
                    receipt_file_id TEXT NOT NULL,
                    vault_code TEXT NOT NULL
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE subscriptions (
                    telegram_user_id INTEGER PRIMARY KEY,
                    status TEXT NOT NULL
                )
                """
            )
            connection.execute(
                "INSERT INTO payments VALUES (?, ?, ?, ?)",
                (7, 123, "receipt-id", "vault"),
            )
            connection.execute(
                "INSERT INTO subscriptions VALUES (?, ?)",
                (123, "PAUSED"),
            )

        database.initialize_database()
        with closing(sqlite3.connect(legacy_path)) as connection:
            payment = connection.execute(
                "SELECT payment_id, receipt_file_id, vault_code FROM payments"
            ).fetchone()
            subscription = connection.execute(
                "SELECT status FROM subscriptions WHERE telegram_user_id = ?",
                (123,),
            ).fetchone()
            tracked_table = connection.execute(
                """
                SELECT name FROM sqlite_master
                WHERE type = 'table' AND name = 'tracked_messages'
                """
            ).fetchone()

        self.assertEqual(payment, (7, "receipt-id", "vault"))
        self.assertEqual(subscription, ("PAUSED",))
        self.assertEqual(tracked_table, ("tracked_messages",))
