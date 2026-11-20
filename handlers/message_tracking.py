import asyncio
import logging
import sqlite3
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta, timezone
from typing import Any

from telegram import ReplyKeyboardRemove
from telegram.error import (
    BadRequest,
    Forbidden,
    NetworkError,
    RetryAfter,
    TelegramError,
)
from telegram.ext import ContextTypes

from config import CLEANUP_CONCURRENCY, CLEANUP_KEYBOARD_HIDE_TEXT
from database import (
    delete_tracked_message,
    delete_tracked_messages as delete_tracked_message_records,
    get_tracked_messages,
    track_message,
)


logger = logging.getLogger(__name__)
CHAT_CLEANUP_LOCK_KEY = "chat_cleanup_lock"
CHAT_CLEANUP_FINISHED_AT_KEY = "chat_cleanup_finished_at"
OFF_WAITING_FOR_START_KEY = "off_waiting_for_start"
CLEANUP_SEMAPHORE_KEY = "cleanup_semaphore"
MAX_DELETE_RETRIES = 2


def _retry_after_seconds(retry_after: int | float | timedelta) -> float:
    if isinstance(retry_after, timedelta):
        return max(0.0, retry_after.total_seconds())
    return max(0.0, float(retry_after))


def _cleanup_semaphore(context: ContextTypes.DEFAULT_TYPE) -> asyncio.Semaphore:
    bot_data = getattr(context, "bot_data", None)
    if bot_data is None:
        return asyncio.Semaphore(CLEANUP_CONCURRENCY)

    semaphore = bot_data.get(CLEANUP_SEMAPHORE_KEY)
    if semaphore is None:
        semaphore = asyncio.Semaphore(CLEANUP_CONCURRENCY)
        bot_data[CLEANUP_SEMAPHORE_KEY] = semaphore
    return semaphore


def remember_bot_message(
    context: ContextTypes.DEFAULT_TYPE,
    message: Any,
) -> bool:
    """Remember a bot message for later chat cleanup."""
    if message is None:
        return False

    message_id = getattr(message, "message_id", None)
    if message_id is None:
        return False

    chat = getattr(message, "chat", None)
    chat_id = getattr(chat, "id", None)
    if chat_id is None or (
        getattr(chat, "type", None) is not None
        and getattr(chat, "type", None) != "private"
    ):
        return False

    text = getattr(message, "text", None)
    if text is None:
        text = getattr(message, "caption", None)
    created_at = getattr(message, "date", None)

    try:
        return track_message(
            chat_id=int(chat_id),
            message_id=int(message_id),
            sender_type="bot",
            message_text=text,
            created_at=created_at if isinstance(created_at, datetime) else None,
        )
    except sqlite3.Error:
        logger.exception(
            "Could not persist tracked bot message chat_id=%s message_id=%s.",
            chat_id,
            message_id,
        )
        return False


def remember_user_message(
    context: ContextTypes.DEFAULT_TYPE,
    message: Any,
) -> bool:
    """Remember an incoming chat message for later private-chat cleanup."""
    if message is None:
        return False

    message_id = getattr(message, "message_id", None)
    chat = getattr(message, "chat", None)
    chat_id = getattr(chat, "id", None)
    if message_id is None or chat_id is None:
        return False
    if (
        getattr(chat, "type", None) is not None
        and getattr(chat, "type", None) != "private"
    ):
        return False

    text = getattr(message, "text", None)
    if text is None:
        text = getattr(message, "caption", None)
    created_at = getattr(message, "date", None)

    try:
        return track_message(
            chat_id=int(chat_id),
            message_id=int(message_id),
            sender_type="user",
            message_text=text,
            created_at=created_at if isinstance(created_at, datetime) else None,
        )
    except sqlite3.Error:
        logger.exception(
            "Could not persist tracked user message chat_id=%s message_id=%s.",
            chat_id,
            message_id,
        )
        return False


def forget_bot_message(
    context: ContextTypes.DEFAULT_TYPE,
    message: Any,
) -> bool:
    """Forget a bot message after Telegram confirms its deletion."""
    if message is None:
        return False

    message_id = getattr(message, "message_id", None)
    chat_id = getattr(getattr(message, "chat", None), "id", None)
    if message_id is None or chat_id is None:
        return False

    try:
        return delete_tracked_message(int(chat_id), int(message_id))
    except sqlite3.Error:
        logger.exception(
            "Could not remove deleted bot message tracker chat_id=%s "
            "message_id=%s.",
            chat_id,
            message_id,
        )
        return False


async def _delete_tracked_message(
    context: ContextTypes.DEFAULT_TYPE,
    chat_id: int,
    entry: dict[str, int | str | None],
    semaphore: asyncio.Semaphore,
) -> bool:
    message_id = entry["message_id"]
    sender_type = str(entry["sender_type"])
    async with semaphore:
        for retry_number in range(MAX_DELETE_RETRIES + 1):
            logger.info(
                "Attempting %s-message deletion chat_id=%s message_id=%s "
                "attempt=%s.",
                sender_type,
                chat_id,
                message_id,
                retry_number + 1,
            )
            try:
                deleted = await context.bot.delete_message(
                    chat_id=chat_id,
                    message_id=int(message_id),
                )
            except RetryAfter as error:
                if retry_number >= MAX_DELETE_RETRIES:
                    logger.warning(
                        "%s-message deletion exhausted RetryAfter retries "
                        "chat_id=%s message_id=%s.",
                        sender_type.title(),
                        chat_id,
                        message_id,
                    )
                    return False
                retry_delay = _retry_after_seconds(error.retry_after)
                backoff = min(0.5 * (2**retry_number), 2.0)
                logger.warning(
                    "%s-message deletion rate-limited chat_id=%s "
                    "message_id=%s; retrying in %.2f seconds.",
                    sender_type.title(),
                    chat_id,
                    message_id,
                    retry_delay + backoff,
                )
                await asyncio.sleep(retry_delay + backoff)
                continue
            except (BadRequest, Forbidden) as error:
                logger.warning(
                    "%s-message deletion permanently rejected "
                    "chat_id=%s message_id=%s: %s",
                    sender_type.title(),
                    chat_id,
                    message_id,
                    error,
                )
                return False
            except NetworkError as error:
                if retry_number >= MAX_DELETE_RETRIES:
                    logger.warning(
                        "%s-message deletion exhausted network retries "
                        "chat_id=%s message_id=%s: %s",
                        sender_type.title(),
                        chat_id,
                        message_id,
                        error,
                    )
                    return False
                backoff = min(0.5 * (2**retry_number), 2.0)
                logger.warning(
                    "%s-message deletion encountered a network error "
                    "chat_id=%s message_id=%s; retrying in %.2f seconds: %s",
                    sender_type.title(),
                    chat_id,
                    message_id,
                    backoff,
                    error,
                )
                await asyncio.sleep(backoff)
                continue
            except TelegramError as error:
                logger.warning(
                    "%s-message deletion failed without retry "
                    "chat_id=%s message_id=%s: %s",
                    sender_type.title(),
                    chat_id,
                    message_id,
                    error,
                    exc_info=True,
                )
                return False

            if not deleted:
                logger.warning(
                    "%s-message deletion returned false chat_id=%s "
                    "message_id=%s; tracker row retained.",
                    sender_type.title(),
                    chat_id,
                    message_id,
                )
                return False

            logger.info(
                "Telegram confirmed %s-message deletion chat_id=%s "
                "message_id=%s.",
                sender_type,
                chat_id,
                message_id,
            )
            return True

    return False


async def delete_tracked_messages(
    update: Any,
    context: ContextTypes.DEFAULT_TYPE,
    preserve_bot_message_ids: set[int] | None = None,
) -> bool:
    """Delete tracked messages, retaining entries that could not be deleted."""
    effective_chat = getattr(update, "effective_chat", None)
    chat_id = getattr(effective_chat, "id", None)
    chat_type = getattr(effective_chat, "type", None)
    if chat_id is None or chat_type != "private":
        return False

    try:
        tracked = get_tracked_messages(int(chat_id))
    except sqlite3.Error:
        logger.exception(
            "Could not load tracked messages for chat_id=%s.",
            chat_id,
        )
        return False

    complete = True
    preserve_ids = preserve_bot_message_ids or set()
    to_delete = []
    for entry in tracked:
        message_id = int(entry["message_id"])
        if entry["sender_type"] == "bot" and (
            entry["message_text"] == "Menu" or message_id in preserve_ids
        ):
            continue
        to_delete.append(entry)

    semaphore = _cleanup_semaphore(context)
    deletion_results = await asyncio.gather(
        *(
            _delete_tracked_message(
                context,
                int(chat_id),
                entry,
                semaphore,
            )
            for entry in to_delete
        )
    )
    successfully_deleted_ids = [
        int(entry["message_id"])
        for entry, deleted in zip(to_delete, deletion_results)
        if deleted
    ]
    complete = all(deletion_results)
    if successfully_deleted_ids:
        try:
            removed_count = delete_tracked_message_records(
                int(chat_id),
                successfully_deleted_ids,
            )
        except sqlite3.Error:
            logger.exception(
                "Telegram deletions succeeded but tracker rows could not be "
                "removed for chat_id=%s.",
                chat_id,
            )
            return False
        if removed_count != len(successfully_deleted_ids):
            logger.warning(
                "Deleted %s tracker rows for chat_id=%s after %s Telegram "
                "deletions; records not confirmed removed remain retryable.",
                removed_count,
                chat_id,
                len(successfully_deleted_ids),
            )
            complete = False
    return complete


async def delete_tracked_bot_messages(
    update: Any,
    context: ContextTypes.DEFAULT_TYPE,
) -> bool:
    """Backward-compatible name for the combined cleanup operation."""
    return await delete_tracked_messages(update, context)


def is_chat_cleanup_active(
    update: Any,
    context: ContextTypes.DEFAULT_TYPE,
) -> bool:
    """Reject active cleanup traffic and updates queued before cleanup finished."""
    lock = context.chat_data.get(CHAT_CLEANUP_LOCK_KEY)
    if lock is not None and lock.locked():
        return True

    finished_at = context.chat_data.get(CHAT_CLEANUP_FINISHED_AT_KEY)
    message = getattr(update, "effective_message", None)
    if message is None:
        message = getattr(update, "message", None)
    message_date = getattr(message, "date", None)
    if not isinstance(finished_at, datetime) or not isinstance(
        message_date,
        datetime,
    ):
        return False

    if message_date.tzinfo is None:
        message_date = message_date.replace(tzinfo=timezone.utc)
    else:
        message_date = message_date.astimezone(timezone.utc)
    return message_date <= finished_at


def should_ignore_chat_update(
    update: Any,
    context: ContextTypes.DEFAULT_TYPE,
    *,
    allow_start: bool = False,
) -> bool:
    """Block cleanup traffic and keep OFF chats closed until an explicit /start."""
    if is_chat_cleanup_active(update, context):
        return True
    return bool(
        context.chat_data.get(OFF_WAITING_FOR_START_KEY)
        and not allow_start
    )


async def run_shared_chat_cleanup(
    update: Any,
    context: ContextTypes.DEFAULT_TYPE,
    after_cleanup: Callable[[], Awaitable[None]] | None = None,
    *,
    before_delete: Callable[[], Awaitable[Any]] | None = None,
    remove_keyboard: bool = True,
) -> bool:
    """Run one locked chat cleanup with optional before/after actions."""
    effective_chat = getattr(update, "effective_chat", None)
    if (
        effective_chat is None
        or getattr(effective_chat, "type", None) != "private"
        or getattr(update, "message", None) is None
    ):
        return False

    lock = context.chat_data.get(CHAT_CLEANUP_LOCK_KEY)
    if lock is None:
        lock = asyncio.Lock()
        context.chat_data[CHAT_CLEANUP_LOCK_KEY] = lock
    if lock.locked():
        return False

    await lock.acquire()
    try:
        if remove_keyboard:
            try:
                removal_message = await update.message.reply_text(
                    CLEANUP_KEYBOARD_HIDE_TEXT,
                    reply_markup=ReplyKeyboardRemove(),
                )
                remember_bot_message(context, removal_message)
            except TelegramError:
                logger.exception("Could not send temporary keyboard removal.")

        try:
            before_message = (
                await before_delete() if before_delete is not None else None
            )
        except TelegramError:
            logger.exception(
                "Could not send the replacement message; retaining chat history."
            )
            raise
        before_message_id = getattr(before_message, "message_id", None)
        preserved_ids = (
            {int(before_message_id)} if before_message_id is not None else set()
        )
        cleanup_complete = await delete_tracked_messages(
            update,
            context,
            preserve_bot_message_ids=preserved_ids,
        )
        if not cleanup_complete:
            logger.warning(
                "Chat cleanup incomplete for chat_id=%s; failed tracker entries "
                "were retained for a later retry.",
                effective_chat.id,
            )
        if after_cleanup is not None:
            await after_cleanup()
        return cleanup_complete
    finally:
        context.chat_data[CHAT_CLEANUP_FINISHED_AT_KEY] = datetime.now(
            timezone.utc
        )
        lock.release()
