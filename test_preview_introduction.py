import asyncio
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import database
from config import (
    CHANNEL_1_LABEL,
    GO_BACK_BUTTON_TEXT,
    PREVIEW_BUTTON_TEXT,
    PREVIEW_INTRO_CAPTION,
    PREVIEW_INTRO_IMAGE_PATH,
    PREVIEW_PAYMENT_MESSAGE,
    PROJECT_ROOT,
    WELCOME_MESSAGE,
    resolve_project_path,
)
from handlers import preview
from keyboards.main_menu import build_main_menu_keyboard, build_preview_keyboard
from main import handle_main_menu_text


class PreviewIntroductionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_directory = tempfile.TemporaryDirectory()
        self.image_path = Path(self.temp_directory.name) / "preview_intro.png"
        self.image_path.write_bytes(b"preview intro")
        self.original_database_path = database.DATABASE_PATH
        database.DATABASE_PATH = Path(self.temp_directory.name) / "tracker.sqlite3"
        database.initialize_database()

    def tearDown(self) -> None:
        database.DATABASE_PATH = self.original_database_path
        self.temp_directory.cleanup()

    def _create_context(self, events):
        context = SimpleNamespace(
            chat_data={},
            user_data={},
            bot=None,
            reply_markups=[],
            sent_markups=[],
        )

        async def delete_message(chat_id, message_id):
            events.append(("delete", chat_id, message_id))
            return True

        context.bot = SimpleNamespace(delete_message=delete_message)
        return context

    def _create_update(self, context, events, message_id, text):
        chat = SimpleNamespace(id=42, type="private")
        context.next_message_id = max(
            getattr(context, "next_message_id", 0),
            message_id,
        )

        async def reply_text(reply_text, reply_markup=None):
            context.next_message_id += 1
            events.append(("text", reply_text))
            context.reply_markups.append(reply_markup)
            context.sent_markups.append(reply_markup)
            return SimpleNamespace(
                message_id=context.next_message_id,
                chat=chat,
                text=reply_text,
                caption=None,
            )

        async def reply_photo(photo, caption, reply_markup=None):
            context.next_message_id += 1
            events.append(("photo", caption))
            context.sent_markups.append(reply_markup)
            return SimpleNamespace(
                message_id=context.next_message_id,
                chat=chat,
                text=None,
                caption=caption,
            )

        message = SimpleNamespace(
            message_id=message_id,
            text=text,
            chat=chat,
            reply_text=reply_text,
            reply_photo=reply_photo,
        )
        return SimpleNamespace(
            message=message,
            effective_chat=chat,
            effective_user=SimpleNamespace(id=7),
        )

    def test_preview_button_and_command_send_one_intro_image(self) -> None:
        async def run() -> None:
            for index, entry_text in enumerate(
                (PREVIEW_BUTTON_TEXT, "/previews")
            ):
                with self.subTest(entry_text=entry_text):
                    events = []
                    context = self._create_context(events)
                    update = self._create_update(
                        context,
                        events,
                        10 + index * 10,
                        entry_text,
                    )
                    with patch.object(
                        preview,
                        "PREVIEW_INTRO_IMAGE_PATH",
                        self.image_path,
                    ):
                        if entry_text == PREVIEW_BUTTON_TEXT:
                            await handle_main_menu_text(update, context)
                        else:
                            await preview.start_previews(update, context)

                    self.assertEqual(events, [("photo", PREVIEW_INTRO_CAPTION)])
                    self.assertEqual(
                        context.sent_markups[0].keyboard,
                        build_preview_keyboard().keyboard,
                    )
                    self.assertEqual(
                        next(
                            entry["message_text"]
                            for entry in database.get_tracked_messages(42)
                            if entry["sender_type"] == "user"
                            and entry["message_id"] == update.message.message_id
                        ),
                        entry_text,
                    )
                    self.assertEqual(
                        next(
                            entry["message_text"]
                            for entry in database.get_tracked_messages(42)
                            if entry["sender_type"] == "bot"
                        ),
                        PREVIEW_INTRO_CAPTION,
                    )

        asyncio.run(run())

    def test_missing_intro_image_falls_back_to_caption_text(self) -> None:
        async def run() -> None:
            events = []
            context = self._create_context(events)
            update = self._create_update(context, events, 10, "/previews")
            missing_path = Path("missing-preview-intro.png")
            self.assertFalse(resolve_project_path(missing_path).exists())
            with patch.object(
                preview,
                "PREVIEW_INTRO_IMAGE_PATH",
                missing_path,
            ):
                await preview.start_previews(update, context)

            self.assertEqual(events, [("text", PREVIEW_INTRO_CAPTION)])
            self.assertEqual(
                context.sent_markups[0].keyboard,
                build_preview_keyboard().keyboard,
            )
            self.assertEqual(
                next(
                    entry["message_text"]
                    for entry in database.get_tracked_messages(42)
                    if entry["sender_type"] == "bot"
                ),
                PREVIEW_INTRO_CAPTION,
            )

        asyncio.run(run())

    def test_channel_selection_then_go_back_uses_shared_cleanup(self) -> None:
        async def run() -> None:
            events = []
            context = self._create_context(events)
            preview_update = self._create_update(
                context,
                events,
                10,
                PREVIEW_BUTTON_TEXT,
            )
            with patch.object(
                preview,
                "PREVIEW_INTRO_IMAGE_PATH",
                self.image_path,
            ):
                await preview.start_previews(preview_update, context)

            channel_update = self._create_update(
                context,
                events,
                12,
                CHANNEL_1_LABEL,
            )

            def no_media(_channel_name, _channel):
                return [], []

            with patch.object(preview, "_configured_media", no_media):
                await handle_main_menu_text(channel_update, context)
            self.assertEqual(events[0], ("photo", PREVIEW_INTRO_CAPTION))
            self.assertIn(
                ("text", "⏳ Please wait... Sending previews."),
                events,
            )
            self.assertIn(("text", PREVIEW_PAYMENT_MESSAGE), events)

            database.track_message(42, 900, "bot", "Menu")
            previous_intro_message_id = next(
                int(entry["message_id"])
                for entry in database.get_tracked_messages(42)
                if entry["sender_type"] == "bot"
                and entry["message_text"] == PREVIEW_INTRO_CAPTION
            )
            go_back_update = self._create_update(
                context,
                events,
                16,
                GO_BACK_BUTTON_TEXT,
            )
            await handle_main_menu_text(go_back_update, context)

            deleted_ids = {
                event[2] for event in events if event[0] == "delete"
            }
            self.assertIn(10, deleted_ids)
            self.assertIn(11, deleted_ids)
            self.assertIn(13, deleted_ids)
            self.assertIn(12, deleted_ids)
            self.assertIn(16, deleted_ids)
            self.assertNotIn(900, deleted_ids)
            self.assertFalse(
                [
                    entry
                    for entry in database.get_tracked_messages(42)
                    if entry["sender_type"] == "user"
                ]
            )
            welcome_index = events.index(("text", WELCOME_MESSAGE))
            intro_delete_index = next(
                index
                for index, event in enumerate(events)
                if event[0] == "delete"
                and event[2] == previous_intro_message_id
            )
            self.assertLess(welcome_index, intro_delete_index)
            self.assertEqual(
                context.reply_markups[-1].keyboard,
                build_main_menu_keyboard().keyboard,
            )

        asyncio.run(run())

    def test_default_intro_path_is_project_root_relative(self) -> None:
        self.assertEqual(
            PREVIEW_INTRO_IMAGE_PATH,
            Path("src/medias/preview_intro.png"),
        )
        self.assertEqual(
            resolve_project_path(PREVIEW_INTRO_IMAGE_PATH),
            PROJECT_ROOT / "src" / "medias" / "preview_intro.png",
        )


if __name__ == "__main__":
    unittest.main()
