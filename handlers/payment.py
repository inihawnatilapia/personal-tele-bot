import logging
import sqlite3
import asyncio
from uuid import uuid4

from telegram import Update
from telegram.error import TelegramError
from telegram.ext import ContextTypes

from config import (
    ADMIN_ID,
    ADMIN_VAULT_CODE_NOT_PROVIDED,
    PAYMENT_ADMIN_CAPTION_TEMPLATE,
    CHOICES_CAPTION,
    CHOICES_IMAGE_PATH,
    CHOICES_IMAGE_UNAVAILABLE,
    PAYMENT_ADMIN_MISSING_ON_SUBMIT,
    PAYMENT_ADMIN_NOTIFICATION_FAILED_TEMPLATE,
    PAYMENT_ADMIN_NOT_CONFIGURED,
    PAYMENT_COMMAND_TEXT,
    PAYMENT_DATABASE_ERROR,
    PAYMENT_BUTTON_TEXT,
    PAYMENT_INVALID_VAULT_CODE,
    PAYMENT_INSTRUCTIONS,
    PAYMENT_INVALID_CHOICE_MESSAGE,
    PAYMENT_ALREADY_SUBMITTED_MESSAGE,
    PAYMENT_PENDING_CONFIRMATION_TEMPLATE,
    PAYMENT_CHOICES,
    PAYMENT_PUBLIC_ID_EXHAUSTED_MESSAGE,
    PAYMENT_QR_MISSING,
    PAYMENT_QR_PATH,
    PAYMENT_QR_SEND_FAILED,
    PAYMENT_RECEIPT_MENU_REQUIRED,
    PAYMENT_VAULT_CODE_RECEIVED,
    PAYMENT_USERNAME_UNSET,
    PAYMENT_CHOICE_PROMPT_MESSAGE,
    payment_choices_description_text,
)
from database import (
    PaymentPublicIdExhausted,
    create_payment_submission,
    update_admin_notification_status,
)
from handlers.message_tracking import (
    remember_bot_message,
    remember_user_message,
    should_ignore_chat_update,
)
from keyboards.main_menu import (
    build_payment_choice_keyboard,
    build_payment_keyboard,
)

logger = logging.getLogger(__name__)
PAYMENT_STATE_KEY = "payment_submission"
PAYMENT_FINALIZE_LOCK_KEY = "payment_finalize_lock"


def _is_valid_vault_code(value: str) -> bool:
    return bool(value) and len(value) <= 100 and not any(
        ord(char) < 32 for char in value
    )


async def start_payment(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
) -> None:
    """Show payment instructions and begin collecting a receipt."""
    if update.message is None or should_ignore_chat_update(update, context):
        return

    if update.message.text in {PAYMENT_COMMAND_TEXT, PAYMENT_BUTTON_TEXT}:
        remember_user_message(context, update.message)
    if ADMIN_ID is None:
        sent_message = await update.message.reply_text(
            PAYMENT_ADMIN_NOT_CONFIGURED,
            reply_markup=build_payment_keyboard(),
        )
        remember_bot_message(context, sent_message)
        return

    context.user_data[PAYMENT_STATE_KEY] = {
        "receipt_file_id": None,
        "vault_code": None,
        "submission_token": uuid4().hex,
        "awaiting_choice": False,
    }

    if PAYMENT_QR_PATH.is_file():
        try:
            with PAYMENT_QR_PATH.open("rb") as qr_image:
                sent_message = await update.message.reply_photo(
                    photo=qr_image,
                    caption=PAYMENT_INSTRUCTIONS,
                    reply_markup=build_payment_keyboard(),
                )
                remember_bot_message(context, sent_message)
        except (OSError, TelegramError):
            logger.exception("Could not send the configured payment QR image.")
            sent_message = await update.message.reply_text(
                PAYMENT_QR_SEND_FAILED,
                reply_markup=build_payment_keyboard(),
            )
            remember_bot_message(context, sent_message)
    else:
        logger.warning("Payment QR image not found at %s", PAYMENT_QR_PATH)
        sent_message = await update.message.reply_text(
            PAYMENT_QR_MISSING,
            reply_markup=build_payment_keyboard(),
        )
        remember_bot_message(context, sent_message)


async def handle_payment_text(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
) -> bool:
    """Collect a vault code while a payment submission is in progress."""
    if (
        update.message is None
        or update.message.text is None
        or PAYMENT_STATE_KEY not in context.user_data
        or should_ignore_chat_update(update, context)
    ):
        return False

    vault_code = update.message.text.strip()
    if not _is_valid_vault_code(vault_code):
        sent_message = await update.message.reply_text(
            PAYMENT_INVALID_VAULT_CODE,
            reply_markup=build_payment_keyboard(),
        )
        remember_bot_message(context, sent_message)
        return True

    submission = context.user_data[PAYMENT_STATE_KEY]
    if submission.get("awaiting_choice"):
        sent_message = await update.message.reply_text(
            PAYMENT_CHOICE_PROMPT_MESSAGE,
            reply_markup=build_payment_choice_keyboard(),
        )
        remember_bot_message(context, sent_message)
        return True

    submission["vault_code"] = vault_code
    if submission["receipt_file_id"] is None:
        sent_message = await update.message.reply_text(
            PAYMENT_VAULT_CODE_RECEIVED,
            reply_markup=build_payment_keyboard(),
        )
        remember_bot_message(context, sent_message)
    else:
        await _show_choice_selection(update, context, submission)
    return True


async def handle_payment_photo(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
) -> None:
    """Collect a receipt photo and immediately show the choice selection."""
    if (
        update.message is None
        or not update.message.photo
        or should_ignore_chat_update(update, context)
    ):
        return

    remember_user_message(context, update.message)
    submission = context.user_data.get(PAYMENT_STATE_KEY)
    if submission is None:
        sent_message = await update.message.reply_text(
            PAYMENT_RECEIPT_MENU_REQUIRED,
        )
        remember_bot_message(context, sent_message)
        return
    if submission.get("awaiting_choice"):
        sent_message = await update.message.reply_text(
            PAYMENT_CHOICE_PROMPT_MESSAGE,
            reply_markup=build_payment_choice_keyboard(),
        )
        remember_bot_message(context, sent_message)
        return

    submission["receipt_file_id"] = update.message.photo[-1].file_id
    if update.message.caption:
        caption_code = update.message.caption.strip()
        if _is_valid_vault_code(caption_code):
            submission["vault_code"] = caption_code

    await _show_choice_selection(update, context, submission)


async def _show_choice_selection(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    submission: dict[str, str | bool | None],
) -> None:
    if update.message is None:
        return
    submission["awaiting_choice"] = True
    keyboard = build_payment_choice_keyboard()
    try:
        with CHOICES_IMAGE_PATH.open("rb") as choices_image:
            sent_message = await update.message.reply_photo(
                photo=choices_image,
                caption=CHOICES_CAPTION,
                reply_markup=keyboard,
            )
            remember_bot_message(context, sent_message)
    except (OSError, TelegramError):
        logger.exception("Could not send choices image %s", CHOICES_IMAGE_PATH)
        sent_message = await update.message.reply_text(
            CHOICES_IMAGE_UNAVAILABLE,
            reply_markup=keyboard,
        )
        remember_bot_message(context, sent_message)

    descriptions_message = await update.message.reply_text(
        payment_choices_description_text(),
    )
    remember_bot_message(context, descriptions_message)


async def handle_payment_choice(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
) -> bool:
    """Finalize a payment only after an exact configured choice is selected."""
    if (
        update.message is None
        or update.message.text is None
        or should_ignore_chat_update(update, context)
    ):
        return False

    submission = context.user_data.get(PAYMENT_STATE_KEY)
    if submission is None or not submission.get("awaiting_choice"):
        return False

    selected_choice_id = next(
        (
            choice_id
            for choice_id, choice in PAYMENT_CHOICES.items()
            if choice["label"] == update.message.text
        ),
        None,
    )
    if selected_choice_id is None:
        sent_message = await update.message.reply_text(
            PAYMENT_INVALID_CHOICE_MESSAGE,
            reply_markup=build_payment_choice_keyboard(),
        )
        remember_bot_message(context, sent_message)
        return True

    lock = context.chat_data.get(PAYMENT_FINALIZE_LOCK_KEY)
    if lock is None:
        lock = asyncio.Lock()
        context.chat_data[PAYMENT_FINALIZE_LOCK_KEY] = lock
    async with lock:
        submission = context.user_data.get(PAYMENT_STATE_KEY)
        if submission is None or not submission.get("awaiting_choice"):
            return True
        await _save_and_notify(
            update,
            context,
            submission,
            selected_choice_id,
            PAYMENT_CHOICES[selected_choice_id]["label"],
        )
    return True


async def _save_and_notify(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    submission: dict[str, str | bool | None],
    selected_choice_id: str,
    selected_choice: str,
) -> None:
    if update.effective_user is None or update.message is None:
        return

    receipt_file_id = submission["receipt_file_id"]
    if receipt_file_id is None:
        return
    vault_code = str(submission["vault_code"] or "")
    if ADMIN_ID is None:
        sent_message = await update.message.reply_text(
            PAYMENT_ADMIN_MISSING_ON_SUBMIT,
            reply_markup=build_payment_keyboard(),
        )
        remember_bot_message(context, sent_message)
        return

    try:
        payment_id = create_payment_submission(
            update.effective_user.id,
            receipt_file_id,
            vault_code,
            selected_choice=selected_choice,
            submission_token=str(submission["submission_token"]),
            selected_choice_id=selected_choice_id,
        )
    except PaymentPublicIdExhausted:
        logger.error("No four-digit public payment IDs remain.")
        context.user_data.pop(PAYMENT_STATE_KEY, None)
        sent_message = await update.message.reply_text(
            PAYMENT_PUBLIC_ID_EXHAUSTED_MESSAGE,
            reply_markup=build_payment_keyboard(),
        )
        remember_bot_message(context, sent_message)
        return
    except sqlite3.Error:
        logger.exception("Could not save a payment submission.")
        sent_message = await update.message.reply_text(
            PAYMENT_DATABASE_ERROR,
            reply_markup=build_payment_keyboard(),
        )
        remember_bot_message(context, sent_message)
        return

    if payment_id is None:
        context.user_data.pop(PAYMENT_STATE_KEY, None)
        sent_message = await update.message.reply_text(
            PAYMENT_ALREADY_SUBMITTED_MESSAGE,
            reply_markup=build_payment_keyboard(),
        )
        remember_bot_message(context, sent_message)
        return

    username = (
        f"@{update.effective_user.username}"
        if update.effective_user.username
        else PAYMENT_USERNAME_UNSET
    )
    admin_caption = PAYMENT_ADMIN_CAPTION_TEMPLATE.format(
        payment_id=payment_id,
        user_id=update.effective_user.id,
        username=username,
        vault_code=vault_code or ADMIN_VAULT_CODE_NOT_PROVIDED,
        selected_choice=selected_choice,
    )
    try:
        await context.bot.send_photo(
            chat_id=ADMIN_ID,
            photo=receipt_file_id,
            caption=admin_caption,
        )
    except TelegramError:
        logger.exception(
            "Could not forward payment %s to the administrator.",
            payment_id,
        )
        try:
            update_admin_notification_status(payment_id, "FAILED")
        except sqlite3.Error:
            logger.exception(
                "Could not record notification failure for payment %s.",
                payment_id,
            )
        sent_message = await update.message.reply_text(
                PAYMENT_ADMIN_NOTIFICATION_FAILED_TEMPLATE.format(
                    payment_id=payment_id,
                ),
            reply_markup=build_payment_keyboard(),
        )
        remember_bot_message(context, sent_message)
        context.user_data.pop(PAYMENT_STATE_KEY, None)
        return

    try:
        update_admin_notification_status(payment_id, "SENT")
    except sqlite3.Error:
        logger.exception(
            "Payment %s was forwarded, but notification status could not be saved.",
            payment_id,
        )

    context.user_data.pop(PAYMENT_STATE_KEY, None)
    sent_message = await update.message.reply_text(
        PAYMENT_PENDING_CONFIRMATION_TEMPLATE.format(payment_id=payment_id),
        reply_markup=build_payment_keyboard(),
    )
    remember_bot_message(context, sent_message)
