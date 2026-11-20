import logging
from pathlib import Path
from typing import Any

from telegram import Update
from telegram.error import TelegramError
from telegram.ext import ContextTypes

from config import (
    MEDIA_CAPTIONS,
    PROJECT_ROOT,
    PREVIEW_CHANNELS,
    PREVIEW_BUTTON_TEXT,
    PREVIEWS_COMMAND_TEXT,
    PREVIEW_INTRO_CAPTION,
    PREVIEW_INTRO_IMAGE_PATH,
    PREVIEW_LOADING_MESSAGE,
    PREVIEW_MISSING_FOLDER_TEMPLATE,
    PREVIEW_MISSING_IMAGES_TEMPLATE,
    PREVIEW_MISSING_VIDEOS_TEMPLATE,
    PREVIEW_NO_MEDIA_AVAILABLE_TEMPLATE,
    PREVIEW_NO_MEDIA_CONFIGURED_TEMPLATE,
    PREVIEW_PAYMENT_MESSAGE,
    PREVIEW_UNKNOWN_CHANNEL,
    PREVIEW_UNAVAILABLE_MEDIA_TEMPLATE,
    PREVIEW_UNREADABLE_FOLDER_TEMPLATE,
    resolve_project_path,
)
from handlers.payment import PAYMENT_STATE_KEY
from handlers.message_tracking import (
    forget_bot_message,
    remember_bot_message,
    remember_user_message,
    should_ignore_chat_update,
)
from keyboards.main_menu import (
    CHANNEL_1_BUTTON,
    CHANNEL_2_BUTTON,
    CHANNEL_3_BUTTON,
    build_preview_keyboard,
)

logger = logging.getLogger(__name__)
PREVIEW_PAYMENT_PROMPT = PREVIEW_PAYMENT_MESSAGE
VIDEO_EXTENSIONS = {".mp4"}
PHOTO_EXTENSIONS = {".jpg", ".jpeg", ".png"}


async def start_previews(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
) -> None:
    """Show the preview menu and its channel navigation keyboard."""
    if update.message is None or should_ignore_chat_update(update, context):
        return

    if update.message.text in {PREVIEWS_COMMAND_TEXT, PREVIEW_BUTTON_TEXT}:
        remember_user_message(context, update.message)
    context.user_data.pop(PAYMENT_STATE_KEY, None)
    keyboard = build_preview_keyboard()
    intro_image_path = resolve_project_path(PREVIEW_INTRO_IMAGE_PATH)
    try:
        with intro_image_path.open("rb") as image_file:
            sent_message = await update.message.reply_photo(
                photo=image_file,
                caption=PREVIEW_INTRO_CAPTION,
                reply_markup=keyboard,
            )
            remember_bot_message(context, sent_message)
    except (OSError, TelegramError):
        logger.exception(
            "Could not send preview introduction image %s.",
            intro_image_path,
        )
        sent_message = await update.message.reply_text(
            PREVIEW_INTRO_CAPTION,
            reply_markup=keyboard,
        )
        remember_bot_message(context, sent_message)


def _configured_media(
    channel_name: str,
    channel: dict[str, Any],
) -> tuple[list[Path], list[str]]:
    """Find supported media in the channel directory and report missing counts."""
    directory = channel["directory"]
    expected_videos = channel["videos"]
    expected_photos = channel["photos"]

    if not directory.is_dir():
        return [], [
            PREVIEW_MISSING_FOLDER_TEMPLATE.format(channel=channel_name)
        ]

    try:
        files = sorted(
            (path for path in directory.iterdir() if path.is_file()),
            key=_media_sort_key,
        )
    except OSError:
        logger.exception("Could not read preview directory %s", directory)
        return [], [
            PREVIEW_UNREADABLE_FOLDER_TEMPLATE.format(channel=channel_name)
        ]

    videos = [path for path in files if path.suffix.lower() in VIDEO_EXTENSIONS]
    photos = [path for path in files if path.suffix.lower() in PHOTO_EXTENSIONS]
    selected = videos[:expected_videos] + photos[:expected_photos]
    missing: list[str] = []

    if len(videos) < expected_videos:
        missing.append(
            PREVIEW_MISSING_VIDEOS_TEMPLATE.format(
                count=expected_videos - len(videos),
                channel=channel_name,
            )
        )
    if len(photos) < expected_photos:
        missing.append(
            PREVIEW_MISSING_IMAGES_TEMPLATE.format(
                count=expected_photos - len(photos),
                channel=channel_name,
            )
        )
    return selected, missing


def _media_sort_key(media_path: Path) -> tuple[int, int, str]:
    stem = media_path.stem
    if stem.isdecimal():
        return 0, int(stem), media_path.name.casefold()
    return 1, 0, media_path.name.casefold()


def _caption_for_media(
    media_path: Path,
) -> str | None:
    try:
        caption_key = media_path.relative_to(PROJECT_ROOT).as_posix()
    except ValueError:
        logger.error(
            "Preview media path %s is outside the project root; no caption matched.",
            media_path,
        )
        return None

    caption = MEDIA_CAPTIONS.get(caption_key)
    if caption is not None and len(caption) > 1024:
        logger.error(
            "Configured caption for %s exceeds Telegram's 1024-character limit; "
            "sending media without a caption.",
            caption_key,
        )
        return None
    return caption


async def send_channel_preview(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    channel_name: str,
) -> None:
    """Deliver all configured media for a channel using individual captions."""
    if update.message is None or should_ignore_chat_update(update, context):
        return

    channel = PREVIEW_CHANNELS[channel_name]
    keyboard = build_preview_keyboard()
    loading_message = None
    try:
        loading_message = await update.message.reply_text(
            PREVIEW_LOADING_MESSAGE,
            reply_markup=keyboard,
        )
        remember_bot_message(context, loading_message)
    except TelegramError:
        logger.exception("Could not send preview loading message.")

    delivered = 0
    missing: list[str] = []
    try:
        media_files, missing = _configured_media(channel_name, channel)
        if not media_files and not missing:
            missing.append(
                PREVIEW_NO_MEDIA_CONFIGURED_TEMPLATE.format(
                    channel=channel_name,
                )
            )

        for media_path in media_files:
            is_video = media_path.suffix.lower() in VIDEO_EXTENSIONS
            caption = _caption_for_media(media_path)
            caption_arguments = (
                {} if caption is None else {"caption": caption}
            )
            try:
                with media_path.open("rb") as media_file:
                    if is_video:
                        sent_message = await update.message.reply_video(
                            video=media_file,
                            reply_markup=keyboard,
                            **caption_arguments,
                            read_timeout=60.0,
                            write_timeout=120.0,
                        )
                    else:
                        sent_message = await update.message.reply_photo(
                            photo=media_file,
                            reply_markup=keyboard,
                            **caption_arguments,
                        )
                remember_bot_message(context, sent_message)
                delivered += 1
            except (OSError, TelegramError) as error:
                logger.exception(
                    "Could not send preview media file %s for %s (%s: %s)",
                    media_path,
                    channel_name,
                    type(error).__name__,
                    error,
                )
                missing.append(
                    PREVIEW_UNAVAILABLE_MEDIA_TEMPLATE.format(
                        filename=media_path.name,
                    )
                )
    finally:
        if loading_message is not None:
            loading_message_id = getattr(loading_message, "message_id", None)
            loading_chat = getattr(loading_message, "chat", None)
            loading_chat_id = getattr(
                loading_chat,
                "id",
                getattr(getattr(update, "effective_chat", None), "id", None),
            )
            if loading_message_id is not None and loading_chat_id is not None:
                try:
                    deleted = await context.bot.delete_message(
                        chat_id=loading_chat_id,
                        message_id=loading_message_id,
                    )
                    if deleted:
                        forget_bot_message(context, loading_message)
                    else:
                        logger.warning(
                            "Preview loading-message deletion returned false "
                            "chat_id=%s message_id=%s; retaining tracker entry.",
                            loading_chat_id,
                            loading_message_id,
                        )
                except TelegramError:
                    logger.exception("Could not delete preview loading message.")

    if missing and channel_name == "CHANNEL 2":
        logger.warning(
            "Incomplete preview media for %s: %s",
            channel_name,
            "; ".join(missing),
        )
    elif missing:
        sent_message = await update.message.reply_text(
            "\n".join(missing),
            reply_markup=keyboard,
        )
        remember_bot_message(context, sent_message)
    if delivered == 0 and not missing:
        sent_message = await update.message.reply_text(
            PREVIEW_NO_MEDIA_AVAILABLE_TEMPLATE.format(
                channel=channel_name,
            ),
            reply_markup=keyboard,
        )
        remember_bot_message(context, sent_message)
    sent_message = await update.message.reply_text(
        PREVIEW_PAYMENT_PROMPT,
        reply_markup=keyboard,
    )
    remember_bot_message(context, sent_message)


async def handle_preview_button(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    channel_name: str,
) -> None:
    """Dispatch a selected channel to the shared media delivery function."""
    if should_ignore_chat_update(update, context):
        return
    if channel_name not in PREVIEW_CHANNELS:
        logger.error("Unknown preview channel requested: %s", channel_name)
        if update.message is not None:
            sent_message = await update.message.reply_text(
                PREVIEW_UNKNOWN_CHANNEL,
                reply_markup=build_preview_keyboard(),
            )
            remember_bot_message(context, sent_message)
        return
    await send_channel_preview(update, context, channel_name)


async def handle_channel_button(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
) -> bool:
    """Handle a channel reply-keyboard button and report whether it matched."""
    if (
        update.message is None
        or update.message.text is None
        or should_ignore_chat_update(update, context)
    ):
        return False

    channel_names = {
        CHANNEL_1_BUTTON: CHANNEL_1_BUTTON,
        CHANNEL_2_BUTTON: CHANNEL_2_BUTTON,
        CHANNEL_3_BUTTON: CHANNEL_3_BUTTON,
    }
    channel_name = channel_names.get(update.message.text)
    if channel_name is None:
        return False

    await handle_preview_button(update, context, channel_name)
    return True
