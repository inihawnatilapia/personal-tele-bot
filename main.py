import logging
import sqlite3

from telegram import Message, ReplyKeyboardRemove, Update
from telegram.error import TelegramError
from telegram.ext import (
    Application,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from config import (
    ADMIN_COMMAND,
    ADMIN_GUIDE_COMMAND,
    ADMIN_PENDING_COMMAND,
    ADMIN_PAYMENT_DETAILS_COMMAND,
    ADMIN_APPROVE_COMMAND,
    ADMIN_REJECT_COMMAND,
    ADMIN_HISTORY_COMMAND,
    ADMIN_DELETE_PAYMENT_COMMAND,
    ADMIN_CONFIRM_DELETE_COMMAND,
    ADMIN_CLEAR_COMMAND,
    BOT_TOKEN,
    CHOICES_COMMAND,
    CHOICES_IMAGE_PATH,
    CHOICES_CAPTION,
    CHOICES_IMAGE_UNAVAILABLE,
    payment_choices_description_text,
    OFF_CONFIRMATION_MESSAGE,
    PAYMENT_MENU_REMINDER,
    UNKNOWN_COMMAND_MESSAGE,
    UNIMPLEMENTED_MENU_MESSAGE,
    WELCOME_MESSAGE,
    CHOOSE_MENU_BUTTON_MESSAGE,
    START_COMMAND,
    PAYMENT_COMMAND,
    PREVIEWS_COMMAND,
    START_COMMAND_TEXT,
    CHOICES_COMMAND_TEXT,
)
from database import (
    initialize_database,
    pause_subscription,
)
from handlers.payment import (
    PAYMENT_STATE_KEY,
    handle_payment_choice,
    handle_payment_photo,
    handle_payment_text,
    start_payment,
)
from handlers.admin import (
    approve as approve_payment,
    clear_chat as clear_admin_chat,
    confirm_delete,
    delete_payment,
    guide as admin_guide,
    history as admin_history,
    payment_details,
    pending as pending_payments,
    reject as reject_payment,
    start_admin,
)
from handlers.preview import (
    handle_channel_button,
    start_previews,
)
from handlers.message_tracking import (
    OFF_WAITING_FOR_START_KEY,
    remember_bot_message,
    remember_user_message,
    run_shared_chat_cleanup,
    should_ignore_chat_update,
)
from keyboards.main_menu import (
    GO_BACK_BUTTON,
    OFF_BUTTON,
    PAYMENT_BUTTON,
    PREVIEW_BUTTON,
    build_main_menu_keyboard,
    build_choices_keyboard,
    build_payment_keyboard,
)

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logging.getLogger("httpx").setLevel(logging.WARNING)
logger = logging.getLogger(__name__)

MAIN_MENU_KEYBOARD = build_main_menu_keyboard()


def build_welcome_message() -> str:
    """Return the editable welcome text configured in config.py."""
    return WELCOME_MESSAGE


async def track_incoming_message(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
) -> None:
    """Track private-chat messages before command and menu routing."""
    message = update.effective_message
    chat = update.effective_chat
    if message is not None and chat is not None and chat.type == "private":
        remember_user_message(context, message)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Send the welcome message and show the main reply keyboard."""
    if update.message is None:
        return
    is_start_command = update.message.text == START_COMMAND_TEXT
    if should_ignore_chat_update(
        update,
        context,
        allow_start=is_start_command,
    ):
        return

    if is_start_command:
        context.chat_data.pop(OFF_WAITING_FOR_START_KEY, None)
        remember_user_message(context, update.message)
    await _send_welcome(update, context)


async def _send_welcome(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
) -> Message:
    """Send the welcome after a completed GO BACK cleanup."""
    context.user_data.pop(PAYMENT_STATE_KEY, None)
    context.chat_data.pop(OFF_WAITING_FOR_START_KEY, None)
    sent_message = await update.message.reply_text(
        build_welcome_message(),
        reply_markup=MAIN_MENU_KEYBOARD,
    )
    remember_bot_message(context, sent_message)
    return sent_message


async def show_choices(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
) -> None:
    """Send the choices image with its configured caption and main menu."""
    if update.message is None or should_ignore_chat_update(update, context):
        return

    if update.message.text == CHOICES_COMMAND_TEXT:
        remember_user_message(context, update.message)
    try:
        with CHOICES_IMAGE_PATH.open("rb") as image_file:
            sent_message = await update.message.reply_photo(
                photo=image_file,
                caption=CHOICES_CAPTION,
                reply_markup=build_choices_keyboard(),
            )
            remember_bot_message(context, sent_message)
    except (OSError, TelegramError):
        logger.exception("Could not send choices image %s", CHOICES_IMAGE_PATH)
        sent_message = await update.message.reply_text(
            CHOICES_IMAGE_UNAVAILABLE,
            reply_markup=build_choices_keyboard(),
        )
        remember_bot_message(context, sent_message)
    descriptions_message = await update.message.reply_text(
        payment_choices_description_text(),
    )
    remember_bot_message(context, descriptions_message)


async def handle_main_menu_text(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
) -> None:
    """Acknowledge main-menu buttons until their stages are implemented."""
    if (
        update.message is None
        or update.message.text is None
        or should_ignore_chat_update(update, context)
    ):
        return

    text = update.message.text
    remember_user_message(context, update.message)
    if text == PAYMENT_BUTTON:
        await start_payment(update, context)
        return
    if text == PREVIEW_BUTTON:
        await start_previews(update, context)
        return
    if text == OFF_BUTTON:
        context.user_data.pop(PAYMENT_STATE_KEY, None)

        async def send_off_confirmation() -> None:
            context.chat_data[OFF_WAITING_FOR_START_KEY] = True
            if update.effective_user is not None:
                try:
                    pause_subscription(update.effective_user.id)
                except sqlite3.Error:
                    logger.exception(
                        "Could not pause subscription for user %s.",
                        update.effective_user.id,
                    )
            sent_message = await update.message.reply_text(
                OFF_CONFIRMATION_MESSAGE,
                reply_markup=ReplyKeyboardRemove(),
            )
            remember_bot_message(context, sent_message)

        await run_shared_chat_cleanup(
            update,
            context,
            send_off_confirmation,
        )
        return
    if text == GO_BACK_BUTTON:
        context.user_data.pop(PAYMENT_STATE_KEY, None)

        await run_shared_chat_cleanup(
            update,
            context,
            before_delete=lambda: _send_welcome(update, context),
            remove_keyboard=False,
        )
        return

    if await handle_payment_choice(update, context):
        return

    if await handle_channel_button(update, context):
        return

    menu_buttons = {
        PAYMENT_BUTTON,
        PREVIEW_BUTTON,
        OFF_BUTTON,
    }
    if PAYMENT_STATE_KEY in context.user_data:
        if text in menu_buttons:
            sent_message = await update.message.reply_text(
                PAYMENT_MENU_REMINDER,
                reply_markup=build_payment_keyboard(),
            )
            remember_bot_message(context, sent_message)
        else:
            await handle_payment_text(update, context)
        return

    if text in menu_buttons:
        response = UNIMPLEMENTED_MENU_MESSAGE
    else:
        response = CHOOSE_MENU_BUTTON_MESSAGE

    sent_message = await update.message.reply_text(
        response,
        reply_markup=MAIN_MENU_KEYBOARD,
    )
    remember_bot_message(context, sent_message)


async def handle_unknown_command(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
) -> None:
    """Guide users who send a command that is not available yet."""
    if update.message is None or should_ignore_chat_update(update, context):
        return

    remember_user_message(context, update.message)
    sent_message = await update.message.reply_text(
        UNKNOWN_COMMAND_MESSAGE,
        reply_markup=MAIN_MENU_KEYBOARD,
    )
    remember_bot_message(context, sent_message)


def main() -> None:
    if not BOT_TOKEN:
        raise RuntimeError(
            "BOT_TOKEN is missing. Add your Telegram bot token to the .env file."
        )

    initialize_database()
    application = Application.builder().token(BOT_TOKEN).build()
    application.add_handler(
        MessageHandler(filters.ALL, track_incoming_message),
        group=-1,
    )
    application.add_handler(CommandHandler(START_COMMAND, start))
    application.add_handler(CommandHandler(ADMIN_COMMAND, start_admin))
    application.add_handler(CommandHandler(ADMIN_GUIDE_COMMAND, admin_guide))
    application.add_handler(CommandHandler(ADMIN_PENDING_COMMAND, pending_payments))
    application.add_handler(
        CommandHandler(ADMIN_PAYMENT_DETAILS_COMMAND, payment_details)
    )
    application.add_handler(CommandHandler(ADMIN_APPROVE_COMMAND, approve_payment))
    application.add_handler(CommandHandler(ADMIN_REJECT_COMMAND, reject_payment))
    application.add_handler(CommandHandler(ADMIN_HISTORY_COMMAND, admin_history))
    application.add_handler(
        CommandHandler(ADMIN_DELETE_PAYMENT_COMMAND, delete_payment)
    )
    application.add_handler(
        CommandHandler(ADMIN_CONFIRM_DELETE_COMMAND, confirm_delete)
    )
    application.add_handler(CommandHandler(ADMIN_CLEAR_COMMAND, clear_admin_chat))
    application.add_handler(CommandHandler(PAYMENT_COMMAND, start_payment))
    application.add_handler(CommandHandler(PREVIEWS_COMMAND, start_previews))
    application.add_handler(CommandHandler(CHOICES_COMMAND, show_choices))
    application.add_handler(
        MessageHandler(filters.TEXT & ~filters.COMMAND, handle_main_menu_text)
    )
    application.add_handler(MessageHandler(filters.PHOTO, handle_payment_photo))
    application.add_handler(
        MessageHandler(filters.COMMAND, handle_unknown_command)
    )

    logger.info("Starting the Telegram bot.")
    application.run_polling()


if __name__ == "__main__":
    main()