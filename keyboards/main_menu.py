from telegram import KeyboardButton, ReplyKeyboardMarkup

from config import (
    CHANNEL_1_LABEL as CHANNEL_1_BUTTON,
    CHANNEL_2_LABEL as CHANNEL_2_BUTTON,
    CHANNEL_3_LABEL as CHANNEL_3_BUTTON,
    GO_BACK_BUTTON_TEXT as GO_BACK_BUTTON,
    OFF_BUTTON_TEXT as OFF_BUTTON,
    PAYMENT_BUTTON_TEXT as PAYMENT_BUTTON,
    PAYMENT_CHOICES,
    PREVIEW_BUTTON_TEXT as PREVIEW_BUTTON,
)


def build_main_menu_keyboard() -> ReplyKeyboardMarkup:
    """Create the persistent keyboard shown in the main menu."""
    keyboard = [
        [KeyboardButton(PAYMENT_BUTTON), KeyboardButton(PREVIEW_BUTTON)],
        [KeyboardButton(OFF_BUTTON)],
    ]
    return ReplyKeyboardMarkup(
        keyboard,
        resize_keyboard=True,
        is_persistent=True,
    )


def build_payment_keyboard() -> ReplyKeyboardMarkup:
    """Create the reply keyboard used while submitting a payment."""
    return ReplyKeyboardMarkup(
        [[KeyboardButton(GO_BACK_BUTTON)]],
        resize_keyboard=True,
        is_persistent=True,
    )


def build_preview_keyboard() -> ReplyKeyboardMarkup:
    """Create the reply keyboard used to navigate preview channels."""
    keyboard = [
        [KeyboardButton(CHANNEL_1_BUTTON), KeyboardButton(CHANNEL_2_BUTTON)],
        [KeyboardButton(CHANNEL_3_BUTTON), KeyboardButton(GO_BACK_BUTTON)],
    ]
    return ReplyKeyboardMarkup(
        keyboard,
        resize_keyboard=True,
        is_persistent=True,
    )


def build_choices_keyboard() -> ReplyKeyboardMarkup:
    """Create the reply keyboard shown while browsing choices."""
    return ReplyKeyboardMarkup(
        [[KeyboardButton(GO_BACK_BUTTON)]],
        resize_keyboard=True,
        is_persistent=True,
    )


def build_payment_choice_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        [
            [KeyboardButton(choice["label"])]
            for choice in PAYMENT_CHOICES.values()
        ]
        + [[KeyboardButton(GO_BACK_BUTTON)]],
        resize_keyboard=True,
        is_persistent=True,
    )
