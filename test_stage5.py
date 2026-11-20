import asyncio
import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import database
from handlers.message_tracking import (
    CHAT_CLEANUP_LOCK_KEY,
    OFF_WAITING_FOR_START_KEY,
)
from keyboards.main_menu import (
    build_choices_keyboard,
    build_main_menu_keyboard,
    build_payment_keyboard,
    build_preview_keyboard,
)
from main import OFF_BUTTON, handle_main_menu_text, start
from telegram import ReplyKeyboardRemove


class Stage5DatabaseTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_directory = tempfile.TemporaryDirectory()
        database.DATABASE_PATH = (
            Path(self.temp_directory.name) / "stage5.sqlite3"
        )
        database.initialize_database()

    def tearDown(self) -> None:
        database.DATABASE_PATH = (
            Path(__file__).resolve().parent / "payments.sqlite3"
        )
        self.temp_directory.cleanup()

    def test_pause_requires_existing_subscription_and_preserves_payment(self) -> None:
        public_payment_id = database.create_payment_submission(
            123,
            "receipt-id",
            "vault",
        )
        self.assertIsNotNone(public_payment_id)
        self.assertFalse(database.pause_subscription(123))
        self.assertIsNone(database.get_subscription_status(123))

        with closing(sqlite3.connect(database.DATABASE_PATH)) as connection:
            connection.execute(
                "INSERT INTO subscriptions (telegram_user_id, status) VALUES (?, 'ACTIVE')",
                (123,),
            )
            connection.commit()

        self.assertTrue(database.pause_subscription(123))
        self.assertEqual(database.get_subscription_status(123), "PAUSED")

        with closing(sqlite3.connect(database.DATABASE_PATH)) as connection:
            payment = connection.execute(
                "SELECT payment_id, public_payment_id, receipt_file_id, vault_code "
                "FROM payments WHERE public_payment_id = ?",
                (public_payment_id,),
            ).fetchone()
        self.assertEqual(payment[0], 1)
        self.assertEqual(payment[1], public_payment_id)
        self.assertGreaterEqual(public_payment_id, 1000)
        self.assertLessEqual(public_payment_id, 9999)
        self.assertEqual(payment[2:], ("receipt-id", "vault"))


class Stage5HandlerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_directory = tempfile.TemporaryDirectory()
        database.DATABASE_PATH = (
            Path(self.temp_directory.name) / "stage5-handler.sqlite3"
        )
        database.initialize_database()

    def tearDown(self) -> None:
        database.DATABASE_PATH = (
            Path(__file__).resolve().parent / "payments.sqlite3"
        )
        self.temp_directory.cleanup()

    def test_off_cleanup_confirmation_and_start_after_off(self) -> None:
        async def run() -> None:
            sent = []
            deleted = []
            database.track_message(42, 300, "bot", "old bot")
            database.track_message(42, 301, "bot", "Menu")

            async def reply_text(text, reply_markup=None):
                sent.append((text, reply_markup))
                return SimpleNamespace(
                    message_id=500,
                    chat=SimpleNamespace(id=42),
                    text=text,
                    caption=None,
                )

            async def delete_message(chat_id, message_id):
                deleted.append((chat_id, message_id))
                return True

            chat = SimpleNamespace(id=42, type="private")
            off_message = SimpleNamespace(
                message_id=100,
                text=OFF_BUTTON,
                chat=chat,
                reply_text=reply_text,
            )
            context = SimpleNamespace(
                chat_data={},
                user_data={},
                bot=SimpleNamespace(delete_message=delete_message),
                effective_user=SimpleNamespace(id=123),
            )
            update = SimpleNamespace(
                message=off_message,
                effective_chat=chat,
                effective_user=SimpleNamespace(id=123),
            )

            await handle_main_menu_text(update, context)

            self.assertEqual(
                set(deleted),
                {(42, 300), (42, 500), (42, 100)},
            )
            self.assertIsInstance(sent[0][1], ReplyKeyboardRemove)
            self.assertEqual(
                sent[-1][0],
                "⏸️ Subscription paused. Type /start to open the menu again.",
            )
            self.assertIsInstance(sent[-1][1], ReplyKeyboardRemove)
            self.assertFalse(context.chat_data[CHAT_CLEANUP_LOCK_KEY].locked())
            self.assertTrue(context.chat_data[OFF_WAITING_FOR_START_KEY])

            other_message = SimpleNamespace(
                message_id=102,
                text="hello",
                chat=chat,
                reply_text=reply_text,
            )
            await handle_main_menu_text(
                SimpleNamespace(
                    message=other_message,
                    effective_chat=chat,
                    effective_user=SimpleNamespace(id=123),
                ),
                context,
            )
            self.assertEqual(len(sent), 2)

            start_message = SimpleNamespace(
                message_id=101,
                text="/start",
                date=datetime.now(timezone.utc) + timedelta(seconds=1),
                chat=chat,
                reply_text=reply_text,
            )
            start_update = SimpleNamespace(
                message=start_message,
                effective_chat=chat,
                effective_user=SimpleNamespace(id=123),
            )
            await start(start_update, context)

            self.assertNotIn(OFF_WAITING_FOR_START_KEY, context.chat_data)
            self.assertIn("SULIT AVAIL PRIVATE BOT", sent[-1][0])
            self.assertEqual(
                sent[-1][1].keyboard,
                build_main_menu_keyboard().keyboard,
            )

        asyncio.run(run())

    def test_existing_navigation_keyboards_remain_reply_keyboards(self) -> None:
        main_keyboard = build_main_menu_keyboard()
        payment_keyboard = build_payment_keyboard()
        preview_keyboard = build_preview_keyboard()
        choices_keyboard = build_choices_keyboard()
        self.assertIsNotNone(main_keyboard.keyboard)
        self.assertIsNotNone(payment_keyboard.keyboard)
        self.assertIsNotNone(preview_keyboard.keyboard)
        self.assertIsNotNone(choices_keyboard.keyboard)


if __name__ == "__main__":
    unittest.main()
