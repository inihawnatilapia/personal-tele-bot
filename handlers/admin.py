import logging
import re
import sqlite3
import time
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlsplit

from telegram import ReplyKeyboardRemove, Update
from telegram.error import TelegramError
from telegram.ext import ContextTypes

from config import (
    ADMIN_ACCESS_DENIED_MESSAGE,
    ADMIN_APPROVE_COMMAND,
    ADMIN_CONFIRM_DELETE_COMMAND,
    ADMIN_DATABASE_ERROR_MESSAGE,
    ADMIN_DECISION_ALREADY_REVIEWED_MESSAGE,
    ADMIN_DECISION_APPROVED_MESSAGE,
    ADMIN_DECISION_REJECTED_MESSAGE,
    ADMIN_DELETE_CONFIRMATION_EXPIRED_MESSAGE,
    ADMIN_DELETE_CONFIRMATION_MISMATCH_TEMPLATE,
    ADMIN_DELETE_CONFIRMATION_MISSING_MESSAGE,
    ADMIN_DELETE_CONFIRMATION_SECONDS,
    ADMIN_DELETE_NOT_PENDING_TEMPLATE,
    ADMIN_DELETE_REQUEST_TEMPLATE,
    ADMIN_DELETE_SUCCESS_TEMPLATE,
    ADMIN_GUIDE_TEXT,
    ADMIN_HISTORY_EMPTY_MESSAGE,
    ADMIN_HISTORY_HEADER,
    ADMIN_HISTORY_ITEM_TEMPLATE,
    ADMIN_INVALID_PAYMENT_ID_TEMPLATE,
    ADMIN_MENU_MESSAGE,
    ADMIN_NO_PENDING_MESSAGE,
    ADMIN_PAYMENT_DETAILS_COMMAND,
    ADMIN_PAYMENT_NOT_FOUND_TEMPLATE,
    ADMIN_PENDING_HEADER,
    ADMIN_PENDING_ITEM_TEMPLATE,
    ADMIN_PENDING_DETAILS_TEMPLATE,
    ADMIN_RECEIPT_UNAVAILABLE_TEMPLATE,
    ADMIN_REJECT_COMMAND,
    ADMIN_VAULT_CODE_NOT_PROVIDED,
    ADMIN_DELETE_PAYMENT_COMMAND,
    ADMIN_ACCESS_LINK_DELIVERED_MESSAGE,
    ADMIN_ACCESS_LINK_DELIVERY_FAILED_TEMPLATE,
    ADMIN_ACCESS_LINK_NOT_CONFIGURED_TEMPLATE,
    CHOICE_ACCESS_LINKS,
    PAYMENT_APPROVAL_LINK_MESSAGE_TEMPLATE,
    PAYMENT_CHOICES,
    PAYMENT_APPROVED_USER_MESSAGE,
    PAYMENT_DECISION_NOTIFICATION_FAILED_MESSAGE,
    PAYMENT_REJECTED_USER_MESSAGE,
)
from database import (
    delete_pending_payment,
    get_pending_payments,
    get_payment_submission,
    get_reviewed_payment_history,
    review_payment_submission,
)
from handlers.message_tracking import (
    remember_bot_message,
    run_shared_chat_cleanup,
    should_ignore_chat_update,
)

logger = logging.getLogger(__name__)
ADMIN_DELETE_CONFIRMATION_KEY = "admin_delete_confirmation"


def _is_configured_admin(update: Update) -> bool:
    from config import ADMIN_ID

    return (
        ADMIN_ID is not None
        and update.effective_user is not None
        and update.effective_user.id == ADMIN_ID
        and update.effective_chat is not None
        and update.effective_chat.type == "private"
    )


async def _reply(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    text: str,
    reply_markup: ReplyKeyboardRemove | None = None,
) -> None:
    if update.message is None:
        return
    try:
        sent_message = await update.message.reply_text(
            text,
            reply_markup=reply_markup,
        )
    except TelegramError:
        logger.exception("Could not send admin command response.")
        return
    remember_bot_message(context, sent_message)


async def _authorized_command(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
) -> bool:
    if update.message is None:
        return False
    if not _is_configured_admin(update):
        await _reply(update, context, ADMIN_ACCESS_DENIED_MESSAGE)
        return False
    return not should_ignore_chat_update(update, context)


async def start_admin(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
) -> None:
    """Open the private, command-based admin dashboard and hide any keyboard."""
    if not await _authorized_command(update, context):
        return
    await _reply(
        update,
        context,
        ADMIN_MENU_MESSAGE,
        ReplyKeyboardRemove(),
    )


async def clear_chat(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
) -> None:
    """Clear tracked messages only in the authorized admin's private chat."""
    if not await _authorized_command(update, context):
        return
    await run_shared_chat_cleanup(update, context)


async def guide(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
) -> None:
    if await _authorized_command(update, context):
        await _reply(update, context, ADMIN_GUIDE_TEXT)


async def _payment_id_argument(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    command: str,
) -> int | None:
    args = getattr(context, "args", [])
    if len(args) == 1:
        payment_id_text = str(args[0])
        if (
            len(payment_id_text) == 4
            and payment_id_text.isascii()
            and payment_id_text.isdecimal()
        ):
            payment_id = int(payment_id_text)
            if 1000 <= payment_id <= 9999:
                return payment_id
    await _reply(
        update,
        context,
        ADMIN_INVALID_PAYMENT_ID_TEMPLATE.format(command=command),
    )
    return None


def _payment_details(payment: dict[str, Any]) -> str:
    return ADMIN_PENDING_DETAILS_TEMPLATE.format(
        payment_id=payment["payment_id"],
        user_id=payment["telegram_user_id"],
        vault_code=payment["vault_code"] or ADMIN_VAULT_CODE_NOT_PROVIDED,
        selected_choice=payment["selected_choice"]
        or ADMIN_VAULT_CODE_NOT_PROVIDED,
        submission_time=payment["submission_date"],
        status=payment["payment_status"],
    )


def _choice_access_url(choice_id: str) -> str | None:
    if choice_id not in PAYMENT_CHOICES:
        return None
    configured_link = CHOICE_ACCESS_LINKS.get(choice_id)
    if not isinstance(configured_link, str):
        return None

    markdown_link = re.fullmatch(
        r"\[[^\]]+\]\((https://[^)\s]+)\)",
        configured_link.strip(),
    )
    access_url = markdown_link.group(1) if markdown_link else configured_link.strip()
    try:
        parsed_url = urlsplit(access_url)
        hostname = (parsed_url.hostname or "").lower().rstrip(".")
    except ValueError:
        return None
    if (
        parsed_url.scheme.lower() != "https"
        or not hostname
        or parsed_url.username is not None
        or parsed_url.password is not None
        or hostname == "example.com"
        or hostname.endswith(".example.com")
    ):
        return None
    return access_url


async def pending(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
) -> None:
    if not await _authorized_command(update, context):
        return
    try:
        payments = get_pending_payments()
    except sqlite3.Error:
        logger.exception("Could not load pending payment submissions.")
        await _reply(update, context, ADMIN_DATABASE_ERROR_MESSAGE)
        return

    if not payments:
        await _reply(update, context, ADMIN_NO_PENDING_MESSAGE)
        return

    await _reply(update, context, ADMIN_PENDING_HEADER)
    for payment in payments:
        await _reply(
            update,
            context,
            ADMIN_PENDING_ITEM_TEMPLATE.format(
                payment_id=payment["payment_id"],
                user_id=payment["telegram_user_id"],
                selected_choice=payment["selected_choice"]
                or ADMIN_VAULT_CODE_NOT_PROVIDED,
                submission_time=payment["submission_date"],
                status=payment["payment_status"],
            ),
        )


async def payment_details(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
) -> None:
    if not await _authorized_command(update, context):
        return
    payment_id = await _payment_id_argument(
        update,
        context,
        ADMIN_PAYMENT_DETAILS_COMMAND,
    )
    if payment_id is None:
        return

    try:
        payment = get_payment_submission(payment_id)
    except sqlite3.Error:
        logger.exception("Could not load payment submission %s.", payment_id)
        await _reply(update, context, ADMIN_DATABASE_ERROR_MESSAGE)
        return
    if payment is None:
        await _reply(
            update,
            context,
            ADMIN_PAYMENT_NOT_FOUND_TEMPLATE.format(payment_id=payment_id),
        )
        return

    try:
        sent_message = await context.bot.send_photo(
            chat_id=update.effective_chat.id,
            photo=payment["receipt_file_id"],
            caption=_payment_details(payment),
        )
    except TelegramError:
        logger.warning(
            "Could not display receipt for payment %s.",
            payment_id,
            exc_info=True,
        )
        await _reply(
            update,
            context,
            ADMIN_RECEIPT_UNAVAILABLE_TEMPLATE.format(
                payment_id=payment["payment_id"],
                user_id=payment["telegram_user_id"],
                vault_code=payment["vault_code"]
                or ADMIN_VAULT_CODE_NOT_PROVIDED,
                selected_choice=payment["selected_choice"]
                or ADMIN_VAULT_CODE_NOT_PROVIDED,
                submission_time=payment["submission_date"],
                status=payment["payment_status"],
            ),
        )
        return
    remember_bot_message(context, sent_message)


async def history(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
) -> None:
    if not await _authorized_command(update, context):
        return
    try:
        payments = get_reviewed_payment_history(limit=10)
    except sqlite3.Error:
        logger.exception("Could not load reviewed payment history.")
        await _reply(update, context, ADMIN_DATABASE_ERROR_MESSAGE)
        return

    if not payments:
        await _reply(update, context, ADMIN_HISTORY_EMPTY_MESSAGE)
        return
    lines = [
        ADMIN_HISTORY_ITEM_TEMPLATE.format(
            payment_id=payment["payment_id"],
            user_id=payment["telegram_user_id"],
            status=payment["payment_status"],
            submission_time=payment["submission_date"],
        )
        for payment in payments
    ]
    await _reply(update, context, f"{ADMIN_HISTORY_HEADER}\n" + "\n".join(lines))


async def _decide_payment(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    payment_id: int,
    decision: str,
) -> None:
    try:
        result = review_payment_submission(payment_id, decision)
    except (sqlite3.Error, ValueError):
        logger.exception("Could not record decision for payment %s.", payment_id)
        await _reply(update, context, ADMIN_DATABASE_ERROR_MESSAGE)
        return

    if result is None:
        await _reply(
            update,
            context,
            ADMIN_DECISION_ALREADY_REVIEWED_MESSAGE.format(
                payment_id=payment_id,
            ),
        )
        return

    choice_id = str(result.get("selected_choice_id", ""))
    access_url = (
        _choice_access_url(choice_id)
        if decision == "approved"
        else None
    )
    link_configuration_warning: str | None = None
    if decision == "approved" and access_url is not None:
        choice_label = str(result.get("selected_choice", "")) or str(
            PAYMENT_CHOICES[choice_id]["label"]
        )
        notification_text = PAYMENT_APPROVAL_LINK_MESSAGE_TEMPLATE.format(
            choice_label=choice_label,
            access_link=access_url,
        )
    elif decision == "approved":
        notification_text = PAYMENT_APPROVED_USER_MESSAGE
        link_configuration_warning = (
            ADMIN_ACCESS_LINK_NOT_CONFIGURED_TEMPLATE.format(
                payment_id=payment_id,
                choice_id=choice_id or "unknown choice",
            )
        )
    else:
        notification_text = PAYMENT_REJECTED_USER_MESSAGE

    notification_succeeded = True
    try:
        notification = await context.bot.send_message(
            chat_id=result["telegram_user_id"],
            text=notification_text,
        )
        remember_bot_message(context, notification)
    except TelegramError:
        notification_succeeded = False
        if access_url is not None:
            logger.exception(
                "Could not deliver access link to user %s for payment %s.",
                result["telegram_user_id"],
                payment_id,
            )
        else:
            logger.exception(
                "Could not notify user %s about payment %s decision.",
                result["telegram_user_id"],
                payment_id,
            )

    response = (
        ADMIN_DECISION_APPROVED_MESSAGE
        if decision == "approved"
        else ADMIN_DECISION_REJECTED_MESSAGE
    ).format(payment_id=payment_id)
    admin_notices = []
    if link_configuration_warning is not None:
        admin_notices.append(link_configuration_warning)
    if (
        decision == "approved"
        and access_url is not None
        and notification_succeeded
    ):
        admin_notices.append(ADMIN_ACCESS_LINK_DELIVERED_MESSAGE)
    if not notification_succeeded:
        admin_notices.append(
            ADMIN_ACCESS_LINK_DELIVERY_FAILED_TEMPLATE.format(
                payment_id=payment_id,
            )
            if access_url is not None
            else PAYMENT_DECISION_NOTIFICATION_FAILED_MESSAGE
        )
    if admin_notices:
        response = f"{response}\n" + "\n".join(admin_notices)
    await _reply(update, context, response)


async def _decide_payment_command(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    command: str,
    decision: str,
) -> None:
    if not await _authorized_command(update, context):
        return
    payment_id = await _payment_id_argument(update, context, command)
    if payment_id is not None:
        await _decide_payment(update, context, payment_id, decision)


async def approve(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
) -> None:
    await _decide_payment_command(
        update,
        context,
        ADMIN_APPROVE_COMMAND,
        "approved",
    )


async def reject(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
) -> None:
    await _decide_payment_command(
        update,
        context,
        ADMIN_REJECT_COMMAND,
        "rejected",
    )


async def delete_payment(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
) -> None:
    if not await _authorized_command(update, context):
        return
    payment_id = await _payment_id_argument(
        update,
        context,
        ADMIN_DELETE_PAYMENT_COMMAND,
    )
    if payment_id is None:
        return

    try:
        payment = get_payment_submission(payment_id)
    except sqlite3.Error:
        logger.exception(
            "Could not load payment %s before deletion confirmation.",
            payment_id,
        )
        await _reply(update, context, ADMIN_DATABASE_ERROR_MESSAGE)
        return
    if (
        payment is None
        or payment["payment_status"] != "PENDING"
        or payment["admin_verification_status"] != "PENDING"
    ):
        await _reply(
            update,
            context,
            ADMIN_DELETE_NOT_PENDING_TEMPLATE.format(payment_id=payment_id),
        )
        return

    context.user_data[ADMIN_DELETE_CONFIRMATION_KEY] = {
        "payment_id": payment_id,
        "expires_at": time.monotonic() + ADMIN_DELETE_CONFIRMATION_SECONDS,
    }
    await _reply(
        update,
        context,
        ADMIN_DELETE_REQUEST_TEMPLATE.format(payment_id=payment_id),
    )


async def confirm_delete(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
) -> None:
    if not await _authorized_command(update, context):
        return
    payment_id = await _payment_id_argument(
        update,
        context,
        ADMIN_CONFIRM_DELETE_COMMAND,
    )
    if payment_id is None:
        return

    confirmation = context.user_data.get(ADMIN_DELETE_CONFIRMATION_KEY)
    if confirmation is None:
        await _reply(
            update,
            context,
            ADMIN_DELETE_CONFIRMATION_MISSING_MESSAGE,
        )
        return
    if time.monotonic() >= confirmation["expires_at"]:
        context.user_data.pop(ADMIN_DELETE_CONFIRMATION_KEY, None)
        await _reply(
            update,
            context,
            ADMIN_DELETE_CONFIRMATION_EXPIRED_MESSAGE,
        )
        return
    confirmed_payment_id = int(confirmation["payment_id"])
    if payment_id != confirmed_payment_id:
        await _reply(
            update,
            context,
            ADMIN_DELETE_CONFIRMATION_MISMATCH_TEMPLATE.format(
                payment_id=confirmed_payment_id,
            ),
        )
        return

    context.user_data.pop(ADMIN_DELETE_CONFIRMATION_KEY, None)
    try:
        deleted = delete_pending_payment(payment_id)
    except sqlite3.Error:
        logger.exception(
            "Could not delete pending payment %s after admin confirmation.",
            payment_id,
        )
        await _reply(update, context, ADMIN_DATABASE_ERROR_MESSAGE)
        return

    timestamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
    admin_id = update.effective_user.id
    if not deleted:
        logger.info(
            "Admin pending-payment deletion admin_id=%s payment_id=%s "
            "timestamp=%s outcome=not_pending.",
            admin_id,
            payment_id,
            timestamp,
        )
        await _reply(
            update,
            context,
            ADMIN_DELETE_NOT_PENDING_TEMPLATE.format(payment_id=payment_id),
        )
        return

    logger.info(
        "Admin pending-payment deletion admin_id=%s payment_id=%s "
        "timestamp=%s outcome=deleted.",
        admin_id,
        payment_id,
        timestamp,
    )
    await _reply(
        update,
        context,
        ADMIN_DELETE_SUCCESS_TEMPLATE.format(payment_id=payment_id),
    )


