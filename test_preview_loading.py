import asyncio
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import database
from handlers import preview
from keyboards.main_menu import (
    CHANNEL_1_BUTTON,
    CHANNEL_2_BUTTON,
    CHANNEL_3_BUTTON,
)
from telegram.error import TimedOut


class PreviewLoadingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_directory = tempfile.TemporaryDirectory()
        directory = Path(self.temp_directory.name)
        self.video_path = directory / "1.mp4"
        self.photo_path = directory / "2.png"
        self.video_path.write_bytes(b"video")
        self.photo_path.write_bytes(b"photo")
        self.original_database_path = database.DATABASE_PATH
        database.DATABASE_PATH = directory / "tracker.sqlite3"
        database.initialize_database()

    def tearDown(self) -> None:
        database.DATABASE_PATH = self.original_database_path
        self.temp_directory.cleanup()

    def _run_channel(
        self,
        channel_name: str,
        fail_video: bool,
        fail_photo: bool = False,
    ) -> None:
        async def run() -> None:
            events = []
            text_messages = []
            video_calls = []
            photo_calls = []
            next_message_id = 100

            async def reply_text(text, reply_markup=None):
                nonlocal next_message_id
                next_message_id += 1
                events.append(("text", text))
                text_messages.append(text)
                return SimpleNamespace(
                    message_id=next_message_id,
                    chat=SimpleNamespace(id=42),
                    text=text,
                    caption=None,
                )

            async def reply_video(**kwargs):
                video_calls.append(kwargs)
                events.append(("video",))
                if fail_video:
                    raise TimedOut("test upload timeout")
                return SimpleNamespace(
                    message_id=next_message_id + 1,
                    chat=SimpleNamespace(id=42),
                    text=None,
                    caption=kwargs["caption"],
                )

            async def reply_photo(**kwargs):
                photo_calls.append(kwargs)
                events.append(("photo",))
                if fail_photo:
                    raise TimedOut("test photo upload timeout")
                return SimpleNamespace(
                    message_id=next_message_id + 2,
                    chat=SimpleNamespace(id=42),
                    text=None,
                    caption=kwargs["caption"],
                )

            async def delete_message(chat_id, message_id):
                events.append(("delete", chat_id, message_id))
                return True

            message = SimpleNamespace(
                text=channel_name,
                reply_text=reply_text,
                reply_video=reply_video,
                reply_photo=reply_photo,
            )
            chat = SimpleNamespace(id=42, type="private")
            update = SimpleNamespace(message=message, effective_chat=chat)
            context = SimpleNamespace(
                chat_data={},
                bot=SimpleNamespace(delete_message=delete_message),
            )

            def configured_media(_name, _channel):
                return [self.video_path, self.photo_path], []

            with (
                patch.dict(
                    preview.PREVIEW_CHANNELS,
                    {channel_name: {"directory": Path(self.temp_directory.name)}},
                ),
                patch.object(
                    preview,
                    "PROJECT_ROOT",
                    Path(self.temp_directory.name),
                ),
                patch.object(
                    preview,
                    "MEDIA_CAPTIONS",
                    {
                        "1.mp4": "Short sample",
                        "2.png": "Short sample",
                    },
                ),
                patch.object(preview, "_configured_media", configured_media),
            ):
                await preview.handle_channel_button(update, context)

            self.assertEqual(
                text_messages[0],
                preview.PREVIEW_LOADING_MESSAGE,
            )
            self.assertEqual(text_messages[-1], preview.PREVIEW_PAYMENT_PROMPT)
            self.assertEqual(video_calls[0]["read_timeout"], 60.0)
            self.assertEqual(video_calls[0]["write_timeout"], 120.0)
            self.assertEqual(len(photo_calls), 1)
            media_event_indexes = [
                index
                for index, event in enumerate(events)
                if event[0] in {"video", "photo"}
            ]
            delete_index = next(
                index for index, event in enumerate(events) if event[0] == "delete"
            )
            final_index = next(
                index
                for index, event in enumerate(events)
                if event == ("text", preview.PREVIEW_PAYMENT_PROMPT)
            )
            self.assertTrue(media_event_indexes)
            self.assertGreater(delete_index, max(media_event_indexes))
            self.assertGreater(final_index, delete_index)
            self.assertNotIn(
                101,
                [
                    entry["message_id"]
                    for entry in database.get_tracked_messages(42)
                    if entry["sender_type"] == "bot"
                ],
            )

        asyncio.run(run())

    def test_all_channels_successful_uploads(self) -> None:
        for channel in (CHANNEL_1_BUTTON, CHANNEL_2_BUTTON, CHANNEL_3_BUTTON):
            with self.subTest(channel=channel):
                self._run_channel(channel, fail_video=False)

    def test_all_channels_remove_loading_after_upload_timeout(self) -> None:
        for channel in (CHANNEL_1_BUTTON, CHANNEL_2_BUTTON, CHANNEL_3_BUTTON):
            with self.subTest(channel=channel):
                self._run_channel(
                    channel,
                    fail_video=True,
                    fail_photo=True,
                )


if __name__ == "__main__":
    unittest.main()
