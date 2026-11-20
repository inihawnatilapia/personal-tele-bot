import asyncio
import sqlite3
import tempfile
import unittest
from contextlib import closing
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import config
import database
import main
from handlers import admin
from handlers.message_tracking import CHAT_CLEANUP_LOCK_KEY
from keyboards.main_menu import (
    build_main_menu_keyboard,
    build_payment_choice_keyboard,
)
from telegram import ReplyKeyboardMarkup, ReplyKeyboardRemove
from telegram.error import BadRequest


class PaymentAdminTests(unittest.TestCase):
    ADMIN_ID = 7001

    def setUp(self) -> None:
        self.original_database_path = database.DATABASE_PATH
        self.temp_directory = tempfile.TemporaryDirectory()
        database.DATABASE_PATH = Path(self.temp_directory.name) / "admin.sqlite3"
        database.initialize_database()

    def tearDown(self) -> None:
        database.DATABASE_PATH = self.original_database_path
        self.temp_directory.cleanup()

    def _create_update(
        self,
        user_id: int,
        message_id: int,
        text: str,
        args: list[str] | None = None,
        *,
        chat_type: str = "private",
    ):
        chat = SimpleNamespace(id=user_id, type=chat_type)
        sent = []

        async def reply_text(reply_text, reply_markup=None):
            sent.append((reply_text, reply_markup))
            return SimpleNamespace(
                message_id=message_id + 1000 + len(sent),
                chat=chat,
                text=reply_text,
                caption=None,
                date=None,
            )

        message = SimpleNamespace(
            message_id=message_id,
            text=text,
            chat=chat,
            date=None,
            reply_text=reply_text,
        )
        update = SimpleNamespace(
            message=message,
            effective_message=message,
            effective_chat=chat,
            effective_user=SimpleNamespace(id=user_id),
        )
        context = self._context()
        context.args = args or []
        return update, sent, context

    def _context(
        self,
        *,
        fail_receipt=False,
        fail_notification=False,
        fail_delete_ids: set[int] | None = None,
    ):
        photo_calls = []
        text_calls = []
        notification_calls = []
        deletion_calls = []

        async def send_photo(**kwargs):
            photo_calls.append(kwargs)
            if fail_receipt:
                raise BadRequest("receipt file is unavailable")
            return SimpleNamespace(
                message_id=900 + len(photo_calls),
                chat=SimpleNamespace(id=kwargs["chat_id"], type="private"),
                text=None,
                caption=kwargs.get("caption"),
                date=None,
            )

        async def send_message(**kwargs):
            text_calls.append(kwargs)
            if kwargs.get("chat_id") != self.ADMIN_ID:
                notification_calls.append(kwargs)
                if fail_notification:
                    raise BadRequest("user blocked the bot")
            return SimpleNamespace(
                message_id=950 + len(text_calls),
                chat=SimpleNamespace(id=kwargs["chat_id"], type="private"),
                text=kwargs.get("text"),
                caption=None,
                date=None,
            )

        async def delete_message(*, chat_id, message_id):
            deletion_calls.append((chat_id, message_id))
            if message_id in (fail_delete_ids or set()):
                raise BadRequest("message cannot be deleted")
            return True

        context = SimpleNamespace(
            user_data={},
            chat_data={},
            bot_data={},
            bot=SimpleNamespace(
                send_photo=send_photo,
                send_message=send_message,
                delete_message=delete_message,
            ),
        )
        context.photo_calls = photo_calls
        context.text_calls = text_calls
        context.notification_calls = notification_calls
        context.deletion_calls = deletion_calls
        return context

    def _submit(
        self,
        user_id: int = 1234,
        selected_choice: str | None = None,
        selected_choice_id: str | None = None,
    ) -> int:
        payment_id = database.create_payment_submission(
            user_id,
            "receipt-file-id",
            "vault-secret",
            selected_choice=selected_choice,
            selected_choice_id=selected_choice_id,
        )
        assert payment_id is not None
        return payment_id

    def _admin_update(
        self,
        message_id: int,
        command: str,
        args: list[str] | None = None,
    ):
        return self._create_update(
            self.ADMIN_ID,
            message_id,
            command,
            args,
        )

    def test_every_command_rejects_non_admin_users(self) -> None:
        async def run() -> None:
            payment_id = self._submit()
            commands = (
                (admin.start_admin, "/admin", []),
                (admin.guide, "/guide", []),
                (admin.pending, "/pending", []),
                (admin.payment_details, "/paymentdetails", [str(payment_id)]),
                (admin.approve, "/approve", [str(payment_id)]),
                (admin.reject, "/reject", [str(payment_id)]),
                (admin.history, "/history", []),
                (admin.delete_payment, "/deletepayment", [str(payment_id)]),
                (admin.confirm_delete, "/confirmdelete", [str(payment_id)]),
                (admin.clear_chat, "/clear", []),
            )
            with patch.object(config, "ADMIN_ID", self.ADMIN_ID):
                for index, (handler, command, args) in enumerate(commands, 1):
                    update, sent, context = self._create_update(
                        self.ADMIN_ID + 1,
                        index,
                        command,
                        args,
                    )
                    await handler(update, context)
                    self.assertEqual(
                        sent[0][0],
                        config.ADMIN_ACCESS_DENIED_MESSAGE,
                    )
                group_update, group_sent, group_context = self._create_update(
                    self.ADMIN_ID,
                    20,
                    "/pending",
                    chat_type="group",
                )
                await admin.pending(group_update, group_context)
                group_clear_update, group_clear_sent, group_clear_context = (
                    self._create_update(
                        self.ADMIN_ID,
                        21,
                        "/clear",
                        chat_type="group",
                    )
                )
                await admin.clear_chat(group_clear_update, group_clear_context)

            self.assertEqual(
                group_sent[0][0],
                config.ADMIN_ACCESS_DENIED_MESSAGE,
            )
            self.assertEqual(
                group_clear_sent[0][0],
                config.ADMIN_ACCESS_DENIED_MESSAGE,
            )
            self.assertEqual(group_clear_context.deletion_calls, [])
            self.assertEqual(
                database.get_payment_submission(payment_id)["payment_status"],
                "PENDING",
            )

        asyncio.run(run())

    def test_clear_only_deletes_current_admin_chat_and_preserves_data(self) -> None:
        async def run() -> None:
            payment_id = self._submit(7123, "CHOICE 1")
            with closing(sqlite3.connect(database.DATABASE_PATH)) as connection, connection:
                connection.execute(
                    "INSERT INTO subscriptions (telegram_user_id, status) "
                    "VALUES (?, ?)",
                    (self.ADMIN_ID, "PAUSED"),
                )

            database.track_message(self.ADMIN_ID, 80, "user", "/pending")
            database.track_message(self.ADMIN_ID, 81, "bot", "Payment details")
            database.track_message(self.ADMIN_ID, 82, "bot", "Menu")
            database.track_message(self.ADMIN_ID + 1, 180, "user", "/payment")
            database.track_message(self.ADMIN_ID + 1, 181, "bot", "Other chat")
            update, sent, context = self._admin_update(83, "/clear")

            with patch.object(config, "ADMIN_ID", self.ADMIN_ID):
                await main.track_incoming_message(update, context)
                await admin.clear_chat(update, context)

            self.assertTrue(
                all(chat_id == self.ADMIN_ID for chat_id, _ in context.deletion_calls)
            )
            deleted_ids = {message_id for _, message_id in context.deletion_calls}
            self.assertIn(83, deleted_ids)
            self.assertIn(80, deleted_ids)
            self.assertIn(81, deleted_ids)
            self.assertNotIn(82, deleted_ids)
            self.assertTrue(
                any(
                    isinstance(markup, ReplyKeyboardRemove)
                    for _, markup in sent
                )
            )
            self.assertEqual(len(sent), 1)

            remaining_admin_messages = database.get_tracked_messages(self.ADMIN_ID)
            self.assertEqual(
                [
                    entry["message_text"]
                    for entry in remaining_admin_messages
                ],
                ["Menu"],
            )
            self.assertEqual(
                len(database.get_tracked_messages(self.ADMIN_ID + 1)),
                2,
            )
            self.assertEqual(
                database.get_payment_submission(payment_id)["payment_status"],
                "PENDING",
            )
            self.assertEqual(
                database.get_subscription_status(self.ADMIN_ID),
                "PAUSED",
            )

        asyncio.run(run())

    def test_clear_cleanup_failure_retains_retryable_tracker_entry(self) -> None:
        async def run() -> None:
            database.track_message(self.ADMIN_ID, 90, "user", "old command")
            database.track_message(self.ADMIN_ID, 91, "bot", "old response")
            update, _, context = self._admin_update(92, "/clear")
            context.bot.delete_message = self._context(
                fail_delete_ids={90}
            ).bot.delete_message

            with patch.object(config, "ADMIN_ID", self.ADMIN_ID):
                await main.track_incoming_message(update, context)
                await admin.clear_chat(update, context)

            remaining = database.get_tracked_messages(self.ADMIN_ID)
            self.assertIn(
                90,
                [entry["message_id"] for entry in remaining],
            )
            self.assertNotIn(
                91,
                [entry["message_id"] for entry in remaining],
            )

        asyncio.run(run())

    def test_clear_uses_existing_chat_cleanup_lock(self) -> None:
        async def run() -> None:
            database.track_message(self.ADMIN_ID, 100, "user", "leave locked")
            update, _, context = self._admin_update(101, "/clear")
            lock = asyncio.Lock()
            await lock.acquire()
            context.chat_data[CHAT_CLEANUP_LOCK_KEY] = lock

            with patch.object(config, "ADMIN_ID", self.ADMIN_ID):
                await main.track_incoming_message(update, context)
                await admin.clear_chat(update, context)

            lock.release()
            self.assertEqual(context.deletion_calls, [])
            self.assertEqual(len(database.get_tracked_messages(self.ADMIN_ID)), 2)

        asyncio.run(run())

    def test_admin_dashboard_removes_reply_keyboard_and_links_guide(self) -> None:
        async def run() -> None:
            update, sent, context = self._admin_update(10, "/admin")
            with patch.object(config, "ADMIN_ID", self.ADMIN_ID):
                await admin.start_admin(update, context)

            self.assertIn("/guide", sent[0][0])
            self.assertIn("/clear", sent[0][0])
            self.assertIsInstance(sent[0][1], ReplyKeyboardRemove)

        asyncio.run(run())

    def test_guide_shows_all_configured_admin_commands(self) -> None:
        async def run() -> None:
            update, sent, context = self._admin_update(11, "/guide")
            with patch.object(config, "ADMIN_ID", self.ADMIN_ID):
                await admin.guide(update, context)

            self.assertEqual(sent[0][0], config.ADMIN_GUIDE_TEXT)
            for command in (
                "/admin",
                "/guide",
                "/pending",
                "/paymentdetails ID",
                "/approve ID",
                "/reject ID",
                "/history",
                "/deletepayment ID",
                "/confirmdelete ID",
                "/clear",
            ):
                self.assertIn(command, sent[0][0])

        asyncio.run(run())

    def test_pending_lists_oldest_first_with_required_fields(self) -> None:
        async def run() -> None:
            first_id = self._submit(1111, "CHOICE A")
            second_id = self._submit(2222, "CHOICE B")
            update, sent, context = self._admin_update(12, "/pending")
            with patch.object(config, "ADMIN_ID", self.ADMIN_ID):
                await admin.pending(update, context)

            messages = [text for text, _ in sent]
            self.assertEqual(messages[0], config.ADMIN_PENDING_HEADER)
            self.assertIn(f"#{first_id}", messages[1])
            self.assertIn("Telegram user ID: 1111", messages[1])
            self.assertIn("Selected choice: CHOICE A", messages[1])
            self.assertIn("Submission date:", messages[1])
            self.assertIn("Payment status: PENDING", messages[1])
            self.assertIn(f"#{second_id}", messages[2])

        asyncio.run(run())

    def test_pending_empty_message_is_friendly(self) -> None:
        async def run() -> None:
            update, sent, context = self._admin_update(13, "/pending")
            with patch.object(config, "ADMIN_ID", self.ADMIN_ID):
                await admin.pending(update, context)
            self.assertEqual(sent[0][0], config.ADMIN_NO_PENDING_MESSAGE)

        asyncio.run(run())

    def test_payment_details_shows_receipt_choice_and_full_details(self) -> None:
        async def run() -> None:
            payment_id = self._submit(selected_choice="CHOICE 3")
            update, _, context = self._admin_update(
                14,
                "/paymentdetails",
                [str(payment_id)],
            )
            with patch.object(config, "ADMIN_ID", self.ADMIN_ID):
                await admin.payment_details(update, context)

            self.assertEqual(len(context.photo_calls), 1)
            self.assertEqual(
                context.photo_calls[0]["photo"],
                "receipt-file-id",
            )
            caption = context.photo_calls[0]["caption"]
            self.assertIn(f"Payment #{payment_id}", caption)
            self.assertIn("Telegram user ID: 1234", caption)
            self.assertIn("Selected choice: CHOICE 3", caption)
            self.assertIn("Vault code: vault-secret", caption)
            self.assertIn("Status: PENDING", caption)

        asyncio.run(run())

    def test_unavailable_receipt_falls_back_to_details(self) -> None:
        async def run() -> None:
            payment_id = self._submit()
            update, sent, context = self._admin_update(
                15,
                "/paymentdetails",
                [str(payment_id)],
            )
            context.bot.send_photo = self._context(fail_receipt=True).bot.send_photo
            with patch.object(config, "ADMIN_ID", self.ADMIN_ID):
                await admin.payment_details(update, context)

            self.assertIn(f"Payment #{payment_id}", sent[0][0])
            self.assertIn("Receipt image is unavailable.", sent[0][0])

        asyncio.run(run())

    def test_approval_rejection_and_duplicate_decisions_use_payment_ids(self) -> None:
        async def run() -> None:
            approved_id = self._submit(1111)
            rejected_id = self._submit(2222)
            update_approve, sent_approve, context = self._admin_update(
                20,
                "/approve",
                [str(approved_id)],
            )
            update_reject, sent_reject, _ = self._admin_update(
                21,
                "/reject",
                [str(rejected_id)],
            )
            update_repeat, sent_repeat, _ = self._admin_update(
                22,
                "/approve",
                [str(approved_id)],
            )
            with patch.object(config, "ADMIN_ID", self.ADMIN_ID):
                await admin.approve(update_approve, context)
                context.args = [str(rejected_id)]
                await admin.reject(update_reject, context)
                context.args = [str(approved_id)]
                await admin.approve(update_repeat, context)

            self.assertEqual(
                database.get_payment_submission(approved_id)["payment_status"],
                "approved",
            )
            self.assertEqual(
                database.get_payment_submission(rejected_id)["payment_status"],
                "rejected",
            )
            self.assertEqual(
                [call["chat_id"] for call in context.notification_calls],
                [1111, 2222],
            )
            self.assertEqual(
                [entry["message_text"] for entry in database.get_tracked_messages(1111)
                 if entry["sender_type"] == "bot"],
                [config.PAYMENT_APPROVED_USER_MESSAGE],
            )
            self.assertIn(
                config.ADMIN_DECISION_APPROVED_MESSAGE.format(
                    payment_id=approved_id,
                ),
                sent_approve[0][0],
            )
            self.assertIn(
                config.ADMIN_DECISION_REJECTED_MESSAGE.format(
                    payment_id=rejected_id,
                ),
                sent_reject[0][0],
            )
            self.assertIn(
                config.ADMIN_DECISION_ALREADY_REVIEWED_MESSAGE.format(
                    payment_id=approved_id,
                ),
                sent_repeat[0][0],
            )

        asyncio.run(run())

    def test_approval_delivers_link_for_each_saved_choice_id(self) -> None:
        async def run() -> None:
            choices = tuple(config.PAYMENT_CHOICES.items())
            links = {
                choice_id: (
                    f"[https://access.example.test/{choice_id}]"
                    f"(https://access.example.test/{choice_id})"
                )
                for choice_id, _ in choices
            }
            with patch.dict(config.CHOICE_ACCESS_LINKS, links, clear=True):
                for index, (choice_id, choice) in enumerate(choices, start=1):
                    payment_id = self._submit(
                        user_id=8000 + index,
                        selected_choice=f"Saved label for {choice_id}",
                        selected_choice_id=choice_id,
                    )
                    update, sent, context = self._admin_update(
                        100 + index,
                        "/approve",
                        [str(payment_id)],
                    )
                    with patch.object(config, "ADMIN_ID", self.ADMIN_ID):
                        await admin.approve(update, context)

                    self.assertEqual(len(context.notification_calls), 1)
                    self.assertEqual(
                        context.notification_calls[0]["chat_id"],
                        8000 + index,
                    )
                    delivered_text = context.notification_calls[0]["text"]
                    expected_url = f"https://access.example.test/{choice_id}"
                    self.assertIn(expected_url, delivered_text)
                    self.assertIn(f"Saved label for {choice_id}", delivered_text)
                    for other_choice_id, _ in choices:
                        if other_choice_id != choice_id:
                            self.assertNotIn(
                                f"https://access.example.test/{other_choice_id}",
                                delivered_text,
                            )
                    self.assertEqual(
                        database.get_payment_submission(payment_id)[
                            "payment_status"
                        ],
                        "approved",
                    )
                    self.assertIn(
                        config.ADMIN_DECISION_APPROVED_MESSAGE.format(
                            payment_id=payment_id,
                        ),
                        sent[0][0],
                    )
                    self.assertNotIn(expected_url, sent[0][0])
                    self.assertIn(
                        config.ADMIN_ACCESS_LINK_DELIVERED_MESSAGE,
                        sent[0][0],
                    )

        asyncio.run(run())

    def test_missing_and_placeholder_links_are_not_delivered(self) -> None:
        async def run() -> None:
            missing_id = self._submit(
                user_id=8111,
                selected_choice="CHOICE 1",
                selected_choice_id="choice_1",
            )
            placeholder_id = self._submit(
                user_id=8222,
                selected_choice="CHOICE 2",
                selected_choice_id="choice_2",
            )
            links = {
                "choice_2": (
                    "[https://example.com/choice2]"
                    "(https://example.com/choice2)"
                ),
            }
            with patch.dict(config.CHOICE_ACCESS_LINKS, links, clear=True):
                for index, payment_id in enumerate(
                    (missing_id, placeholder_id),
                    start=1,
                ):
                    update, sent, context = self._admin_update(
                        120 + index,
                        "/approve",
                        [str(payment_id)],
                    )
                    with patch.object(config, "ADMIN_ID", self.ADMIN_ID):
                        await admin.approve(update, context)

                    self.assertEqual(len(context.notification_calls), 1)
                    delivered_text = context.notification_calls[0]["text"]
                    self.assertEqual(
                        delivered_text,
                        config.PAYMENT_APPROVED_USER_MESSAGE,
                    )
                    self.assertNotIn("https://example.com", delivered_text)
                    self.assertIn("CHOICE_ACCESS_LINKS", sent[0][0])
                    self.assertEqual(
                        database.get_payment_submission(payment_id)[
                            "payment_status"
                        ],
                        "approved",
                    )

        asyncio.run(run())

    def test_rejected_payment_never_receives_an_access_link(self) -> None:
        async def run() -> None:
            payment_id = self._submit(
                user_id=8333,
                selected_choice="CHOICE 3",
                selected_choice_id="choice_3",
            )
            links = {
                f"choice_{index}": f"https://access.example.test/choice{index}"
                for index in range(1, 5)
            }
            with patch.dict(config.CHOICE_ACCESS_LINKS, links, clear=True):
                reject_update, admin_sent, context = self._admin_update(
                    130,
                    "/reject",
                    [str(payment_id)],
                )
                with patch.object(config, "ADMIN_ID", self.ADMIN_ID):
                    await admin.reject(reject_update, context)

                self.assertEqual(
                    context.notification_calls[0]["text"],
                    config.PAYMENT_REJECTED_USER_MESSAGE,
                )
                self.assertEqual(
                    context.notification_calls[0]["chat_id"],
                    8333,
                )
                self.assertNotIn(
                    "https://access.example.test/",
                    admin_sent[0][0],
                )
                self.assertNotIn(
                    "https://access.example.test/",
                    context.notification_calls[0]["text"],
                )
                context.args = [str(payment_id)]
                approve_update, _, _ = self._admin_update(
                    131,
                    "/approve",
                    [str(payment_id)],
                )
                with patch.object(config, "ADMIN_ID", self.ADMIN_ID):
                    await admin.approve(approve_update, context)

            self.assertEqual(len(context.notification_calls), 1)
            self.assertEqual(
                database.get_payment_submission(payment_id)["payment_status"],
                "rejected",
            )

        asyncio.run(run())

    def test_duplicate_approval_delivers_access_link_only_once(self) -> None:
        async def run() -> None:
            payment_id = self._submit(
                user_id=8444,
                selected_choice="CHOICE 4",
                selected_choice_id="choice_4",
            )
            update, sent, context = self._admin_update(
                140,
                "/approve",
                [str(payment_id)],
            )
            with (
                patch.object(config, "ADMIN_ID", self.ADMIN_ID),
                patch.dict(
                    config.CHOICE_ACCESS_LINKS,
                    {"choice_4": "https://access.example.test/choice4"},
                    clear=True,
                ),
            ):
                await admin.approve(update, context)
                await admin.approve(update, context)

            self.assertEqual(len(context.notification_calls), 1)
            self.assertIn(
                "https://access.example.test/choice4",
                context.notification_calls[0]["text"],
            )
            self.assertIn(
                config.ADMIN_DECISION_ALREADY_REVIEWED_MESSAGE.format(
                    payment_id=payment_id,
                ),
                sent[-1][0],
            )

        asyncio.run(run())

    def test_link_delivery_failure_keeps_payment_approved_and_alerts_admin(self) -> None:
        async def run() -> None:
            payment_id = self._submit(
                user_id=8555,
                selected_choice="CHOICE 1",
                selected_choice_id="choice_1",
            )
            update, sent, context = self._admin_update(
                150,
                "/approve",
                [str(payment_id)],
            )
            failing_context = self._context(fail_notification=True)
            context.bot.send_message = failing_context.bot.send_message
            with (
                patch.object(config, "ADMIN_ID", self.ADMIN_ID),
                patch.dict(
                    config.CHOICE_ACCESS_LINKS,
                    {"choice_1": "https://access.example.test/choice1"},
                    clear=True,
                ),
                self.assertLogs("handlers.admin", level="ERROR"),
            ):
                await admin.approve(update, context)

            self.assertEqual(
                failing_context.notification_calls[0]["chat_id"],
                8555,
            )
            self.assertEqual(
                database.get_payment_submission(payment_id)["payment_status"],
                "approved",
            )
            self.assertIn(
                config.ADMIN_ACCESS_LINK_DELIVERY_FAILED_TEMPLATE.format(
                    payment_id=payment_id,
                ),
                sent[0][0],
            )

        asyncio.run(run())

    def test_failed_notification_does_not_undo_decision(self) -> None:
        async def run() -> None:
            payment_id = self._submit(3333)
            update, sent, context = self._admin_update(
                23,
                "/reject",
                [str(payment_id)],
            )
            context.bot.send_message = self._context(
                fail_notification=True
            ).bot.send_message
            with (
                patch.object(config, "ADMIN_ID", self.ADMIN_ID),
                self.assertLogs("handlers.admin", level="ERROR"),
            ):
                await admin.reject(update, context)

            self.assertEqual(
                database.get_payment_submission(payment_id)["payment_status"],
                "rejected",
            )
            self.assertIn(
                config.PAYMENT_DECISION_NOTIFICATION_FAILED_MESSAGE,
                sent[0][0],
            )

        asyncio.run(run())

    def test_history_shows_latest_reviewed_payments(self) -> None:
        payment_ids = [self._submit(4000 + index) for index in range(3)]
        for payment_id, decision in zip(
            payment_ids,
            ("approved", "rejected", "approved"),
        ):
            self.assertIsNotNone(
                database.review_payment_submission(payment_id, decision)
            )

        async def run() -> None:
            update, sent, context = self._admin_update(24, "/history")
            with patch.object(config, "ADMIN_ID", self.ADMIN_ID):
                await admin.history(update, context)
            for payment_id in payment_ids:
                self.assertIn(f"#{payment_id}", sent[0][0])
            self.assertEqual(
                len(sent[0][0].splitlines()) - 1,
                min(10, len(payment_ids)),
            )

        asyncio.run(run())

    def test_delete_requires_exact_confirmation_and_does_not_notify_user(self) -> None:
        async def run() -> None:
            payment_id = self._submit(5555)
            wrong_payment_id = 1000 if payment_id != 1000 else 1001
            request_update, request_sent, context = self._admin_update(
                30,
                "/deletepayment",
                [str(payment_id)],
            )
            wrong_update, wrong_sent, _ = self._admin_update(
                31,
                "/confirmdelete",
                [str(wrong_payment_id)],
            )
            confirm_update, confirm_sent, _ = self._admin_update(
                32,
                "/confirmdelete",
                [str(payment_id)],
            )
            with patch.object(config, "ADMIN_ID", self.ADMIN_ID):
                await admin.delete_payment(request_update, context)
                self.assertIn(
                    f"/confirmdelete {payment_id}",
                    request_sent[0][0],
                )
                self.assertIsNotNone(database.get_payment_submission(payment_id))
                context.args = [str(wrong_payment_id)]
                await admin.confirm_delete(wrong_update, context)
                self.assertIn(
                    str(payment_id),
                    wrong_sent[0][0],
                )
                self.assertIsNotNone(database.get_payment_submission(payment_id))
                context.args = [str(payment_id)]
                await admin.confirm_delete(confirm_update, context)

            self.assertEqual(
                confirm_sent[0][0],
                config.ADMIN_DELETE_SUCCESS_TEMPLATE.format(
                    payment_id=payment_id,
                ),
            )
            self.assertIsNone(database.get_payment_submission(payment_id))
            self.assertEqual(context.notification_calls, [])

        asyncio.run(run())

    def test_confirmation_expires_after_sixty_seconds(self) -> None:
        async def run() -> None:
            payment_id = self._submit()
            request_update, _, context = self._admin_update(
                40,
                "/deletepayment",
                [str(payment_id)],
            )
            confirm_update, sent, _ = self._admin_update(
                41,
                "/confirmdelete",
                [str(payment_id)],
            )
            with (
                patch.object(config, "ADMIN_ID", self.ADMIN_ID),
                patch.object(admin.time, "monotonic", side_effect=[100.0, 160.0]),
            ):
                await admin.delete_payment(request_update, context)
                await admin.confirm_delete(confirm_update, context)

            self.assertEqual(
                sent[0][0],
                config.ADMIN_DELETE_CONFIRMATION_EXPIRED_MESSAGE,
            )
            self.assertIsNotNone(database.get_payment_submission(payment_id))

        asyncio.run(run())

    def test_reviewed_payments_cannot_be_deleted(self) -> None:
        approved_id = self._submit()
        rejected_id = self._submit()
        database.review_payment_submission(approved_id, "approved")
        database.review_payment_submission(rejected_id, "rejected")

        async def run() -> None:
            for message_id, payment_id in enumerate(
                (approved_id, rejected_id),
                start=50,
            ):
                update, sent, context = self._admin_update(
                    message_id,
                    "/deletepayment",
                    [str(payment_id)],
                )
                with patch.object(config, "ADMIN_ID", self.ADMIN_ID):
                    await admin.delete_payment(update, context)
                self.assertEqual(
                    sent[0][0],
                    config.ADMIN_DELETE_NOT_PENDING_TEMPLATE.format(
                        payment_id=payment_id,
                    ),
                )
                self.assertIsNone(
                    context.user_data.get(admin.ADMIN_DELETE_CONFIRMATION_KEY)
                )

        asyncio.run(run())

    def test_confirm_without_request_and_bad_arguments_are_rejected(self) -> None:
        async def run() -> None:
            update, sent, context = self._admin_update(
                60,
                "/confirmdelete",
                ["1234"],
            )
            with patch.object(config, "ADMIN_ID", self.ADMIN_ID):
                await admin.confirm_delete(update, context)
            self.assertEqual(
                sent[0][0],
                config.ADMIN_DELETE_CONFIRMATION_MISSING_MESSAGE,
            )

            for index, invalid_id in enumerate(("12x", "123", "10000"), 61):
                bad_update, bad_sent, bad_context = self._admin_update(
                    index,
                    "/approve",
                    [invalid_id],
                )
                with patch.object(config, "ADMIN_ID", self.ADMIN_ID):
                    await admin.approve(bad_update, bad_context)
                self.assertEqual(
                    bad_sent[0][0],
                    config.ADMIN_INVALID_PAYMENT_ID_TEMPLATE.format(
                        command=config.ADMIN_APPROVE_COMMAND,
                    ),
                )

        asyncio.run(run())

    def test_concurrent_approval_and_deletion_only_apply_one_transition(self) -> None:
        payment_id = self._submit()

        def approve_payment():
            return database.review_payment_submission(payment_id, "approved")

        def delete_payment():
            return database.delete_pending_payment(payment_id)

        with ThreadPoolExecutor(max_workers=2) as executor:
            review, deleted = list(
                executor.map(
                    lambda operation: operation(),
                    (approve_payment, delete_payment),
                )
            )

        self.assertNotEqual(review is not None, deleted)
        payment = database.get_payment_submission(payment_id)
        if deleted:
            self.assertIsNone(payment)
        else:
            self.assertEqual(payment["payment_status"], "approved")

    def test_concurrent_duplicate_deletion_is_idempotent(self) -> None:
        payment_id = self._submit()
        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(
                executor.map(
                    database.delete_pending_payment,
                    (payment_id, payment_id),
                )
            )
        self.assertEqual(sum(results), 1)
        self.assertIsNone(database.get_payment_submission(payment_id))

    def test_regular_user_keyboards_remain_reply_keyboards(self) -> None:
        self.assertIsInstance(build_main_menu_keyboard(), ReplyKeyboardMarkup)
        self.assertIsInstance(build_payment_choice_keyboard(), ReplyKeyboardMarkup)

    def test_admin_handlers_never_send_admin_reply_keyboards(self) -> None:
        async def run() -> None:
            self._submit()
            update, sent, context = self._admin_update(70, "/pending")
            with patch.object(config, "ADMIN_ID", self.ADMIN_ID):
                await admin.pending(update, context)
            self.assertTrue(sent)
            self.assertTrue(all(markup is None for _, markup in sent))

        asyncio.run(run())


if __name__ == "__main__":
    unittest.main()
