import asyncio
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import database
import main
from handlers import payment, preview
from handlers.message_tracking import (
    CHAT_CLEANUP_LOCK_KEY,
    delete_tracked_messages,
    run_shared_chat_cleanup,
)
from keyboards.main_menu import (
    GO_BACK_BUTTON,
    OFF_BUTTON,
    PAYMENT_BUTTON,
    PREVIEW_BUTTON,
)
from telegram import ReplyKeyboardMarkup, ReplyKeyboardRemove
from telegram.error import TelegramError


class SharedCleanupLockTests(unittest.TestCase):
    def setUp(self) -> None:
        self.original_database_path = database.DATABASE_PATH
        self.temp_directory = tempfile.TemporaryDirectory()
        database.DATABASE_PATH = Path(self.temp_directory.name) / "tracker.sqlite3"
        database.initialize_database()

    def tearDown(self) -> None:
        database.DATABASE_PATH = self.original_database_path
        self.temp_directory.cleanup()

    def _context(
        self,
        events,
        chat_id=42,
        deletion_started=None,
        release_deletions=None,
    ):
        database.track_message(chat_id, 300, "bot", "old")
        database.track_message(chat_id, 301, "bot", "Menu")
        context = SimpleNamespace(
            chat_data={},
            user_data={},
            bot=None,
            next_message_id=500,
        )

        async def delete_message(chat_id, message_id):
            events.append(("delete", chat_id, message_id))
            if deletion_started is not None:
                deletion_started.set()
                await release_deletions.wait()
            return True

        context.bot = SimpleNamespace(delete_message=delete_message)
        return context

    def _update(self, context, events, chat_id, message_id, text, message_date):
        chat = SimpleNamespace(id=chat_id, type="private")

        async def reply_text(reply_text, reply_markup=None):
            context.next_message_id += 1
            events.append(("send", reply_text, reply_markup))
            return SimpleNamespace(
                message_id=context.next_message_id,
                chat=chat,
                text=reply_text,
                caption=None,
            )

        message = SimpleNamespace(
            message_id=message_id,
            text=text,
            date=message_date,
            chat=chat,
            reply_text=reply_text,
            photo=[SimpleNamespace(file_id="receipt")] if text is None else [],
        )
        return SimpleNamespace(
            message=message,
            effective_message=message,
            effective_chat=chat,
            effective_user=SimpleNamespace(id=123),
        )

    def test_rapid_updates_are_ignored_during_both_cleanup_flows(self) -> None:
        async def run_flow(cleanup_button: str) -> None:
            events = []
            deletion_started = asyncio.Event()
            release_deletions = asyncio.Event()
            context = self._context(
                events,
                deletion_started=deletion_started,
                release_deletions=release_deletions,
            )
            trigger_date = datetime.now(timezone.utc) - timedelta(seconds=5)
            trigger = self._update(
                context,
                events,
                42,
                200,
                cleanup_button,
                trigger_date,
            )

            async def begin_cleanup() -> None:
                await main.handle_main_menu_text(trigger, context)

            paused_users = []
            with patch.object(
                main,
                "pause_subscription",
                lambda user_id: paused_users.append(user_id),
            ):
                cleanup_task = asyncio.create_task(begin_cleanup())
                await asyncio.wait_for(deletion_started.wait(), timeout=1)
                self.assertTrue(context.chat_data[CHAT_CLEANUP_LOCK_KEY].locked())

                during_date = datetime.now(timezone.utc)
                rapid_updates = [
                    main.start(
                        self._update(
                            context,
                            events,
                            42,
                            201,
                            "/start",
                            during_date,
                        ),
                        context,
                    ),
                    main.show_choices(
                        self._update(
                            context,
                            events,
                            42,
                            202,
                            "/choices",
                            during_date,
                        ),
                        context,
                    ),
                    main.handle_unknown_command(
                        self._update(
                            context,
                            events,
                            42,
                            203,
                            "/unknown",
                            during_date,
                        ),
                        context,
                    ),
                    payment.start_payment(
                        self._update(
                            context,
                            events,
                            42,
                            204,
                            "/payment",
                            during_date,
                        ),
                        context,
                    ),
                    preview.start_previews(
                        self._update(
                            context,
                            events,
                            42,
                            205,
                            "/previews",
                            during_date,
                        ),
                        context,
                    ),
                    main.handle_main_menu_text(
                        self._update(
                            context,
                            events,
                            42,
                            206,
                            "📋 CHOICES",
                            during_date,
                        ),
                        context,
                    ),
                    main.handle_main_menu_text(
                        self._update(
                            context,
                            events,
                            42,
                            207,
                            cleanup_button,
                            during_date,
                        ),
                        context,
                    ),
                    main.handle_main_menu_text(
                        self._update(
                            context,
                            events,
                            42,
                            210,
                            GO_BACK_BUTTON,
                            during_date,
                        ),
                        context,
                    ),
                    main.handle_main_menu_text(
                        self._update(
                            context,
                            events,
                            42,
                            211,
                            OFF_BUTTON,
                            during_date,
                        ),
                        context,
                    ),
                    preview.handle_channel_button(
                        self._update(
                            context,
                            events,
                            42,
                            212,
                            "CHANNEL 1",
                            during_date,
                        ),
                        context,
                    ),
                    payment.handle_payment_text(
                        self._update(
                            context,
                            events,
                            42,
                            213,
                            "vault code",
                            during_date,
                        ),
                        context,
                    ),
                    payment.handle_payment_photo(
                        self._update(
                            context,
                            events,
                            42,
                            208,
                            None,
                            during_date,
                        ),
                        context,
                    ),
                ]
                await asyncio.gather(*rapid_updates)
                self.assertEqual(
                    len([event for event in events if event[0] == "send"]),
                    1,
                )
                self.assertTrue(any(event[0] == "delete" for event in events))

                queued_start = self._update(
                    context,
                    events,
                    42,
                    209,
                    "/start",
                    during_date,
                )
                other_events = []
                other_context = self._context(other_events, chat_id=99)
                other_start = self._update(
                    other_context,
                    other_events,
                    99,
                    1,
                    "/start",
                    during_date,
                )
                await main.start(other_start, other_context)
                self.assertEqual(len(other_events), 1)

                release_deletions.set()
                await cleanup_task

            self.assertFalse(context.chat_data[CHAT_CLEANUP_LOCK_KEY].locked())
            sent_during_cleanup = len(
                [event for event in events if event[0] == "send"]
            )
            await main.start(queued_start, context)
            self.assertEqual(
                len([event for event in events if event[0] == "send"]),
                sent_during_cleanup,
            )

            if cleanup_button == OFF_BUTTON:
                self.assertEqual(paused_users, [123])
            else:
                self.assertEqual(paused_users, [])

        async def run() -> None:
            await run_flow(GO_BACK_BUTTON)
            await run_flow(OFF_BUTTON)

        asyncio.run(run())

    def test_cleanup_releases_lock_if_completion_fails(self) -> None:
        async def run() -> None:
            events = []
            context = self._context(events)
            update = self._update(
                context,
                events,
                42,
                200,
                GO_BACK_BUTTON,
                datetime.now(timezone.utc),
            )

            async def fail_completion() -> None:
                raise RuntimeError("completion failed")

            with self.assertRaisesRegex(RuntimeError, "completion failed"):
                await run_shared_chat_cleanup(update, context, fail_completion)
            self.assertFalse(context.chat_data[CHAT_CLEANUP_LOCK_KEY].locked())

        asyncio.run(run())

    def test_go_back_sends_and_protects_welcome_before_deletion(self) -> None:
        async def run() -> None:
            events = []
            context = self._context(events)
            update = self._update(
                context,
                events,
                42,
                200,
                GO_BACK_BUTTON,
                datetime.now(timezone.utc),
            )
            delete_message = context.bot.delete_message

            async def verify_lock_while_deleting(chat_id, message_id):
                self.assertTrue(context.chat_data[CHAT_CLEANUP_LOCK_KEY].locked())
                return await delete_message(chat_id, message_id)

            context.bot.delete_message = verify_lock_while_deleting
            reply_text = update.message.reply_text

            async def verify_lock_while_sending(text, reply_markup=None):
                self.assertTrue(context.chat_data[CHAT_CLEANUP_LOCK_KEY].locked())
                return await reply_text(text, reply_markup=reply_markup)

            update.message.reply_text = verify_lock_while_sending
            await main.handle_main_menu_text(update, context)

            welcome_index = next(
                index
                for index, event in enumerate(events)
                if event[0] == "send" and event[1] == main.build_welcome_message()
            )
            deletion_indexes = [
                index for index, event in enumerate(events) if event[0] == "delete"
            ]
            self.assertTrue(deletion_indexes)
            self.assertLess(welcome_index, min(deletion_indexes))
            self.assertIsInstance(events[welcome_index][2], ReplyKeyboardMarkup)
            self.assertFalse(
                any(
                    event[0] == "send"
                    and isinstance(event[2], ReplyKeyboardRemove)
                    for event in events
                )
            )

            welcome_message_id = next(
                int(entry["message_id"])
                for entry in database.get_tracked_messages(42)
                if entry["sender_type"] == "bot"
                and entry["message_text"] == main.build_welcome_message()
            )
            deleted_ids = {
                event[2] for event in events if event[0] == "delete"
            }
            self.assertNotIn(welcome_message_id, deleted_ids)
            self.assertIn(200, deleted_ids)
            self.assertNotIn(301, deleted_ids)
            self.assertFalse(context.chat_data[CHAT_CLEANUP_LOCK_KEY].locked())

        asyncio.run(run())

    def test_go_back_welcome_failure_preserves_previous_messages(self) -> None:
        async def run() -> None:
            events = []
            context = self._context(events)
            update = self._update(
                context,
                events,
                42,
                200,
                GO_BACK_BUTTON,
                datetime.now(timezone.utc),
            )

            async def fail_welcome(text, reply_markup=None):
                raise TelegramError("welcome send failed")

            update.message.reply_text = fail_welcome
            with self.assertRaisesRegex(TelegramError, "welcome send failed"):
                await main.handle_main_menu_text(update, context)

            self.assertFalse(any(event[0] == "delete" for event in events))
            tracked = database.get_tracked_messages(42)
            self.assertEqual(
                [
                    entry["message_id"]
                    for entry in tracked
                    if entry["sender_type"] == "bot"
                ],
                [300, 301],
            )
            self.assertEqual(
                [
                    entry["message_id"]
                    for entry in tracked
                    if entry["sender_type"] == "user"
                ],
                [200],
            )
            self.assertFalse(context.chat_data[CHAT_CLEANUP_LOCK_KEY].locked())

        asyncio.run(run())

    def test_failed_deletions_are_logged_retained_and_retried(self) -> None:
        async def run() -> None:
            events = []
            context = self._context(events)
            update = self._update(
                context,
                events,
                42,
                200,
                GO_BACK_BUTTON,
                datetime.now(timezone.utc),
            )
            database.track_message(42, 401, "user", "PAYMENT")
            database.track_message(42, 402, "user", "PREVIEW")
            failed_once = {401}

            async def delete_message(chat_id, message_id):
                events.append(("delete", chat_id, message_id))
                if message_id in failed_once:
                    failed_once.remove(message_id)
                    raise TelegramError("message deletion rejected")
                return True

            context.bot.delete_message = delete_message
            with self.assertLogs("handlers.message_tracking", level="WARNING") as logs:
                complete = await delete_tracked_messages(update, context)

            self.assertFalse(complete)
            self.assertIn("chat_id=42 message_id=401", "\n".join(logs.output))
            tracked = database.get_tracked_messages(42)
            self.assertEqual(
                [
                    entry["message_id"]
                    for entry in tracked
                    if entry["sender_type"] == "user"
                ],
                [401],
            )
            self.assertEqual(
                [
                    entry["message_id"]
                    for entry in tracked
                    if entry["sender_type"] == "bot"
                ],
                [301],
            )

            complete = await delete_tracked_messages(update, context)
            self.assertTrue(complete)
            self.assertEqual(
                [
                    entry["message_id"]
                    for entry in database.get_tracked_messages(42)
                    if entry["sender_type"] == "bot"
                ],
                [301],
            )
            self.assertIn(("delete", 42, 401), events)

        asyncio.run(run())

    def test_repeated_payment_and_preview_messages_are_tracked_before_off(self) -> None:
        async def run() -> None:
            events = []
            context = self._context(events)
            next_user_message_id = 400
            current_date = datetime.now(timezone.utc)
            all_user_ids = [400, 401, 402, 403, 404]

            async def process_message(message_id: int, text: str) -> None:
                update = self._update(
                    context,
                    events,
                    42,
                    message_id,
                    text,
                    current_date,
                )
                await main.track_incoming_message(update, context)
                await main.handle_main_menu_text(update, context)

            with (
                patch.object(payment, "ADMIN_ID", None),
                patch.object(
                    preview,
                    "resolve_project_path",
                    return_value=Path("__missing_preview_intro__.png"),
                ),
                patch.object(main, "pause_subscription"),
            ):
                for text in (
                    PAYMENT_BUTTON,
                    PREVIEW_BUTTON,
                    PAYMENT_BUTTON,
                    PREVIEW_BUTTON,
                ):
                    await process_message(next_user_message_id, text)
                    next_user_message_id += 1

                tracked_before_off = database.get_tracked_messages(42)
                self.assertEqual(
                    [
                        entry["message_id"]
                        for entry in tracked_before_off
                        if entry["sender_type"] == "user"
                    ],
                    all_user_ids[:4],
                )

                await process_message(next_user_message_id, OFF_BUTTON)

            attempted_user_ids = {
                event[2]
                for event in events
                if event[0] == "delete" and event[1] == 42
            }
            self.assertTrue(set(all_user_ids).issubset(attempted_user_ids))
            self.assertNotIn(301, attempted_user_ids)
            self.assertIn(
                (301, "bot", "Menu"),
                [
                    (
                        entry["message_id"],
                        entry["sender_type"],
                        entry["message_text"],
                    )
                    for entry in database.get_tracked_messages(42)
                ],
            )

        asyncio.run(run())


if __name__ == "__main__":
    unittest.main()
