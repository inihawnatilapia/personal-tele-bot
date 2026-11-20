import asyncio
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import config
import database
from handlers import preview


class PreviewMediaCaptionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_directory = tempfile.TemporaryDirectory()
        self.original_database_path = database.DATABASE_PATH
        database.DATABASE_PATH = (
            Path(self.temp_directory.name) / "message-tracking.sqlite3"
        )
        database.initialize_database()

    def tearDown(self) -> None:
        database.DATABASE_PATH = self.original_database_path
        self.temp_directory.cleanup()

    def test_config_has_an_entry_for_every_existing_preview_media_file(self):
        configured_files = {
            path.relative_to(config.PROJECT_ROOT).as_posix()
            for channel in config.PREVIEW_CHANNELS.values()
            for path in channel["directory"].iterdir()
            if path.is_file()
            and path.suffix.lower() in preview.VIDEO_EXTENSIONS | preview.PHOTO_EXTENSIONS
        }
        self.assertEqual(set(config.MEDIA_CAPTIONS), configured_files)

    def test_individual_empty_missing_and_duplicate_filename_captions(self):
        async def run() -> None:
            project_root = Path(self.temp_directory.name) / "project"
            media_root = project_root / "src" / "medias"
            directories = {
                config.CHANNEL_1_LABEL: media_root / "channel 1",
                config.CHANNEL_2_LABEL: media_root / "channel 2",
                config.CHANNEL_3_LABEL: media_root / "channel 3",
            }
            files = {
                config.CHANNEL_1_LABEL: (
                    ("1.mp4", b"video"),
                    ("2.jpg", b"photo"),
                ),
                config.CHANNEL_2_LABEL: (
                    ("1.mp4", b"other video"),
                    ("2.jpg", b"overlong caption photo"),
                ),
                config.CHANNEL_3_LABEL: (("1.jpg", b"uncaptioned photo"),),
            }
            for channel_name, directory in directories.items():
                directory.mkdir(parents=True)
                for filename, contents in files[channel_name]:
                    (directory / filename).write_bytes(contents)

            channels = {
                config.CHANNEL_1_LABEL: {
                    "directory": directories[config.CHANNEL_1_LABEL],
                    "videos": 1,
                    "photos": 1,
                },
                config.CHANNEL_2_LABEL: {
                    "directory": directories[config.CHANNEL_2_LABEL],
                    "videos": 1,
                    "photos": 1,
                },
                config.CHANNEL_3_LABEL: {
                    "directory": directories[config.CHANNEL_3_LABEL],
                    "videos": 0,
                    "photos": 1,
                },
            }
            captions = {
                "src/medias/channel 1/1.mp4": "Channel 1 video",
                "src/medias/channel 1/2.jpg": "",
                "src/medias/channel 2/1.mp4": "Channel 2 video",
                "src/medias/channel 2/2.jpg": "x" * 1025,
            }

            async def send_channel(channel_name: str):
                media_calls = []
                message_id = 100
                chat = SimpleNamespace(id=42, type="private")

                def sent_message(text=None, caption=None):
                    nonlocal message_id
                    message_id += 1
                    return SimpleNamespace(
                        message_id=message_id,
                        chat=chat,
                        text=text,
                        caption=caption,
                    )

                async def reply_text(text, reply_markup=None):
                    return sent_message(text=text)

                async def reply_video(**kwargs):
                    media_calls.append(("video", kwargs.copy()))
                    return sent_message(caption=kwargs.get("caption"))

                async def reply_photo(**kwargs):
                    media_calls.append(("photo", kwargs.copy()))
                    return sent_message(caption=kwargs.get("caption"))

                async def delete_message(chat_id, message_id):
                    return True

                update = SimpleNamespace(
                    message=SimpleNamespace(
                        text=channel_name,
                        reply_text=reply_text,
                        reply_video=reply_video,
                        reply_photo=reply_photo,
                    ),
                    effective_chat=chat,
                )
                context = SimpleNamespace(
                    chat_data={},
                    bot=SimpleNamespace(delete_message=delete_message),
                )
                await preview.send_channel_preview(
                    update,
                    context,
                    channel_name,
                )
                return media_calls

            with (
                patch.object(preview, "PROJECT_ROOT", project_root),
                patch.object(preview, "MEDIA_CAPTIONS", captions),
                patch.object(preview, "PREVIEW_CHANNELS", channels),
            ):
                first_channel_calls = await send_channel(config.CHANNEL_1_LABEL)
                with self.assertLogs(
                    "handlers.preview",
                    level="ERROR",
                ) as log_context:
                    second_channel_calls = await send_channel(
                        config.CHANNEL_2_LABEL
                    )
                    third_channel_calls = await send_channel(config.CHANNEL_3_LABEL)

            self.assertTrue(
                any(
                    "1024-character limit" in message
                    for message in log_context.output
                )
            )
            self.assertEqual(
                [
                    (kind, kwargs.get("caption", "<omitted>"))
                    for kind, kwargs in first_channel_calls
                ],
                [("video", "Channel 1 video"), ("photo", "")],
            )
            self.assertEqual(
                [
                    (kind, kwargs.get("caption", "<omitted>"))
                    for kind, kwargs in second_channel_calls
                ],
                [
                    ("video", "Channel 2 video"),
                    ("photo", "<omitted>"),
                ],
            )
            self.assertEqual(
                [
                    (kind, kwargs.get("caption", "<omitted>"))
                    for kind, kwargs in third_channel_calls
                ],
                [("photo", "<omitted>")],
            )

        asyncio.run(run())


if __name__ == "__main__":
    unittest.main()
