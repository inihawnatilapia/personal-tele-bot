import asyncio
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import config
import database
import main
from handlers import admin, payment
from keyboards.main_menu import (
    build_main_menu_keyboard,
    build_payment_choice_keyboard,
)


class PaymentChoiceFlowTests(unittest.TestCase):
    USER_ID = 8123
    ADMIN_ID = 9001

    def setUp(self) -> None:
        self.original_database_path = database.DATABASE_PATH
        self.temp_directory = tempfile.TemporaryDirectory()
        directory = Path(self.temp_directory.name)
        database.DATABASE_PATH = directory / "payment-flow.sqlite3"
        database.initialize_database()
        self.choices_image = directory / "choices.png"
        self.choices_image.write_bytes(b"choices image")

    def tearDown(self) -> None:
        database.DATABASE_PATH = self.original_database_path
        self.temp_directory.cleanup()

    def _context(self):
        events = []
        admin_photos = []
        chat = SimpleNamespace(id=self.USER_ID, type="private")
        context = SimpleNamespace(
            user_data={},
            chat_data={},
            bot_data={},
        )

        async def send_admin_photo(**kwargs):
            admin_photos.append(kwargs)
            events.append(("admin_photo", kwargs["caption"]))
            return SimpleNamespace(
                message_id=900,
                chat=SimpleNamespace(id=self.ADMIN_ID, type="private"),
                text=None,
                caption=kwargs["caption"],
            )

        context.bot = SimpleNamespace(send_photo=send_admin_photo)
        context.events = events
        context.admin_photos = admin_photos
        context.chat = chat
        return context

    def _update(
        self,
        context,
        message_id: int,
        text: str | None,
        *,
        photo_file_id: str | None = None,
        caption: str | None = None,
    ):
        async def reply_text(reply_text, reply_markup=None):
            context.events.append(("text", reply_text, reply_markup))
            return SimpleNamespace(
                message_id=message_id + 100,
                chat=context.chat,
                text=reply_text,
                caption=None,
            )

        async def reply_photo(photo, caption, reply_markup=None):
            context.events.append(("choices_photo", caption, reply_markup))
            return SimpleNamespace(
                message_id=message_id + 100,
                chat=context.chat,
                text=None,
                caption=caption,
            )

        message = SimpleNamespace(
            message_id=message_id,
            text=text,
            caption=caption,
            chat=context.chat,
            date=None,
            photo=(
                [SimpleNamespace(file_id=photo_file_id)]
                if photo_file_id is not None
                else []
            ),
            reply_text=reply_text,
            reply_photo=reply_photo,
        )
        return SimpleNamespace(
            message=message,
            effective_chat=context.chat,
            effective_user=SimpleNamespace(
                id=self.USER_ID,
                username="payment_user",
            ),
        )

    async def _prepare_choice_selection(self, context):
        start_update = self._update(context, 1, config.PAYMENT_BUTTON_TEXT)
        photo_update = self._update(
            context,
            2,
            None,
            photo_file_id="receipt-file",
        )
        vault_update = self._update(context, 3, "vault-abc")

        with (
            patch.object(payment, "ADMIN_ID", self.ADMIN_ID),
            patch.object(payment, "PAYMENT_QR_PATH", Path("missing-qr.png")),
            patch.object(payment, "CHOICES_IMAGE_PATH", self.choices_image),
        ):
            await payment.start_payment(start_update, context)
            await payment.handle_payment_text(vault_update, context)
            await payment.handle_payment_photo(photo_update, context)

    def test_receipt_immediately_shows_choices_without_vault_code(self) -> None:
        async def run() -> None:
            context = self._context()
            start_update = self._update(context, 1, config.PAYMENT_BUTTON_TEXT)
            photo_update = self._update(
                context,
                2,
                None,
                photo_file_id="receipt-file",
            )

            with (
                patch.object(payment, "ADMIN_ID", self.ADMIN_ID),
                patch.object(payment, "PAYMENT_QR_PATH", Path("missing-qr.png")),
                patch.object(payment, "CHOICES_IMAGE_PATH", self.choices_image),
            ):
                await payment.start_payment(start_update, context)
                await payment.handle_payment_photo(photo_update, context)

            choice_event = next(
                event for event in context.events if event[0] == "choices_photo"
            )
            self.assertEqual(choice_event[1], config.CHOICES_CAPTION)
            keyboard_labels = [
                button.text
                for row in choice_event[2].keyboard
                for button in row
            ]
            self.assertEqual(
                keyboard_labels,
                [
                    *(choice["label"] for choice in config.PAYMENT_CHOICES.values()),
                    config.GO_BACK_BUTTON_TEXT,
                ],
            )
            self.assertTrue(
                context.user_data[payment.PAYMENT_STATE_KEY]["awaiting_choice"]
            )
            self.assertIsNone(
                context.user_data[payment.PAYMENT_STATE_KEY]["vault_code"]
            )
            self.assertEqual(database.get_pending_payments(), [])

            with patch.object(payment, "ADMIN_ID", self.ADMIN_ID):
                await main.handle_main_menu_text(
                    self._update(
                        context,
                        3,
                        config.PAYMENT_CHOICE_1_LABEL,
                    ),
                    context,
                )
            pending = database.get_pending_payments()
            self.assertEqual(len(pending), 1)
            self.assertEqual(pending[0]["receipt_file_id"], "receipt-file")
            self.assertEqual(pending[0]["vault_code"], "")
            self.assertEqual(pending[0]["selected_choice_id"], "choice_1")
            self.assertEqual(
                pending[0]["selected_choice"],
                config.PAYMENT_CHOICE_1_LABEL,
            )
            self.assertEqual(pending[0]["payment_status"], "PENDING")
            self.assertEqual(len(context.admin_photos), 1)

        asyncio.run(run())

    def test_choice_is_required_before_creating_pending_submission(self) -> None:
        async def run() -> None:
            context = self._context()
            await self._prepare_choice_selection(context)

            self.assertEqual(database.get_pending_payments(), [])
            with closing(sqlite3.connect(database.DATABASE_PATH)) as connection:
                self.assertEqual(
                    connection.execute(
                        "SELECT COUNT(*) FROM payments"
                    ).fetchone()[0],
                    0,
                )
            choice_event = next(
                event for event in context.events if event[0] == "choices_photo"
            )
            self.assertEqual(choice_event[1], config.CHOICES_CAPTION)
            self.assertEqual(
                choice_event[2].keyboard,
                build_payment_choice_keyboard().keyboard,
            )
            description_event = next(
                event
                for event in context.events
                if event[0] == "text"
                and event[1].startswith(config.PAYMENT_CHOICES_DESCRIPTION_HEADER)
            )
            for choice in config.PAYMENT_CHOICES.values():
                self.assertIn(choice["description"], description_event[1])

        asyncio.run(run())

    def test_public_id_exhaustion_is_reported_without_creating_a_payment(self) -> None:
        async def run() -> None:
            context = self._context()
            await self._prepare_choice_selection(context)
            choice_update = self._update(
                context,
                4,
                config.PAYMENT_CHOICE_1_LABEL,
            )

            with (
                patch.object(payment, "ADMIN_ID", self.ADMIN_ID),
                patch.object(
                    payment,
                    "create_payment_submission",
                    side_effect=database.PaymentPublicIdExhausted,
                ),
            ):
                await main.handle_main_menu_text(choice_update, context)

            self.assertTrue(
                any(
                    event[0] == "text"
                    and event[1] == config.PAYMENT_PUBLIC_ID_EXHAUSTED_MESSAGE
                    for event in context.events
                )
            )
            self.assertNotIn(payment.PAYMENT_STATE_KEY, context.user_data)
            self.assertEqual(database.get_pending_payments(), [])

        asyncio.run(run())

    def test_valid_choice_persists_with_payment_and_repeated_press_is_ignored(self) -> None:
        async def run() -> None:
            context = self._context()
            await self._prepare_choice_selection(context)
            choice_update = self._update(
                context,
                4,
                config.PAYMENT_CHOICE_2_LABEL,
            )

            with patch.object(payment, "ADMIN_ID", self.ADMIN_ID):
                await main.handle_main_menu_text(choice_update, context)
                await main.handle_main_menu_text(
                    self._update(context, 5, config.PAYMENT_CHOICE_2_LABEL),
                    context,
                )

            pending = database.get_pending_payments()
            self.assertEqual(len(pending), 1)
            self.assertEqual(pending[0]["selected_choice"], "CHOICE 2")
            self.assertEqual(pending[0]["receipt_file_id"], "receipt-file")
            self.assertEqual(pending[0]["vault_code"], "vault-abc")
            self.assertEqual(pending[0]["payment_status"], "PENDING")
            self.assertEqual(len(context.admin_photos), 1)
            self.assertIn("Selected choice: CHOICE 2", context.admin_photos[0]["caption"])

        asyncio.run(run())

    def test_invalid_choice_does_not_create_payment(self) -> None:
        async def run() -> None:
            context = self._context()
            await self._prepare_choice_selection(context)
            invalid_update = self._update(context, 7, "CHOICE 5")

            await main.handle_main_menu_text(invalid_update, context)

            self.assertEqual(database.get_pending_payments(), [])
            self.assertTrue(
                any(
                    event[0] == "text"
                    and event[1] == config.PAYMENT_INVALID_CHOICE_MESSAGE
                    for event in context.events
                )
            )
            self.assertTrue(
                context.user_data[payment.PAYMENT_STATE_KEY]["awaiting_choice"]
            )

        asyncio.run(run())

    def test_custom_label_saves_stable_id_and_historical_label(self) -> None:
        async def run() -> None:
            context = self._context()
            choice = config.PAYMENT_CHOICES["choice_2"]
            original_label = choice["label"]
            saved_label = "CUSTOM CHOICE TWO"
            try:
                choice["label"] = saved_label
                await self._prepare_choice_selection(context)
                with patch.object(payment, "ADMIN_ID", self.ADMIN_ID):
                    await main.handle_main_menu_text(
                        self._update(context, 14, saved_label),
                        context,
                    )

                pending = database.get_pending_payments()
                self.assertEqual(len(pending), 1)
                self.assertEqual(pending[0]["selected_choice_id"], "choice_2")
                self.assertEqual(pending[0]["selected_choice"], saved_label)

                choice["label"] = "RENAMED AFTER SUBMISSION"
                self.assertEqual(
                    database.get_pending_payments()[0]["selected_choice"],
                    saved_label,
                )
                self.assertIn(
                    f"Selected choice: {saved_label}",
                    admin._payment_details(pending[0]),
                )
            finally:
                choice["label"] = original_label

        asyncio.run(run())

    def test_simultaneous_choice_buttons_create_only_one_record(self) -> None:
        async def run() -> None:
            context = self._context()
            await self._prepare_choice_selection(context)
            updates = [
                self._update(context, 8, config.PAYMENT_CHOICE_1_LABEL),
                self._update(context, 9, config.PAYMENT_CHOICE_4_LABEL),
            ]

            with patch.object(payment, "ADMIN_ID", self.ADMIN_ID):
                await asyncio.gather(
                    *(
                        main.handle_main_menu_text(update, context)
                        for update in updates
                    )
                )

            pending = database.get_pending_payments()
            self.assertEqual(len(pending), 1)
            self.assertIn(
                pending[0]["selected_choice"],
                config.PAYMENT_CHOICE_LABELS,
            )
            self.assertEqual(len(context.admin_photos), 1)

        asyncio.run(run())

    def test_main_menu_no_longer_contains_choices(self) -> None:
        labels = [
            button.text
            for row in build_main_menu_keyboard().keyboard
            for button in row
        ]
        self.assertNotIn(config.CHOICES_BUTTON_TEXT, labels)
        self.assertEqual(
            labels,
            [
                config.PAYMENT_BUTTON_TEXT,
                config.PREVIEW_BUTTON_TEXT,
                config.OFF_BUTTON_TEXT,
            ],
        )

    def test_schema_migration_preserves_existing_payment_records(self) -> None:
        legacy_path = Path(self.temp_directory.name) / "legacy-payments.sqlite3"
        with closing(sqlite3.connect(legacy_path)) as connection, connection:
            connection.execute(
                """
                CREATE TABLE payments (
                    payment_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    telegram_user_id INTEGER NOT NULL,
                    receipt_file_id TEXT NOT NULL,
                    vault_code TEXT NOT NULL,
                    payment_status TEXT NOT NULL DEFAULT 'PENDING',
                    submission_date TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    admin_verification_status TEXT NOT NULL DEFAULT 'PENDING',
                    admin_notification_status TEXT NOT NULL DEFAULT 'PENDING'
                )
                """
            )
            connection.execute(
                "INSERT INTO payments (telegram_user_id, receipt_file_id, vault_code) "
                "VALUES (?, ?, ?)",
                (111, "old-receipt", "old-vault"),
            )

        database.DATABASE_PATH = legacy_path
        database.initialize_database()
        with closing(sqlite3.connect(legacy_path)) as connection:
            row = connection.execute(
                """
                SELECT telegram_user_id, receipt_file_id, vault_code,
                       selected_choice, payment_status
                FROM payments WHERE payment_id = 1
                """
            ).fetchone()
        self.assertEqual(
            row,
            (111, "old-receipt", "old-vault", None, "PENDING"),
        )
        with closing(sqlite3.connect(legacy_path)) as connection:
            columns = {
                str(column[1])
                for column in connection.execute("PRAGMA table_info(payments)")
            }
        self.assertIn("selected_choice_id", columns)


if __name__ == "__main__":
    unittest.main()
