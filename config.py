import logging
import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)

# Credentials stay in .env; only non-secret presentation settings belong here.
BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
_admin_id = os.getenv("ADMIN_ID", "").strip()
ADMIN_ID = int(_admin_id) if _admin_id.isdecimal() else None
if _admin_id and ADMIN_ID is None:
    logger.error("ADMIN_ID must be a numeric Telegram user ID.")

PROJECT_ROOT = Path(__file__).resolve().parent


def resolve_project_path(path: Path) -> Path:
    """Resolve relative configured media paths from the project root."""
    return path if path.is_absolute() else PROJECT_ROOT / path


# /start Telegram introduction.
START_COMMAND = "start"
PAYMENT_COMMAND = "payment"
PREVIEWS_COMMAND = "previews"
CHOICES_COMMAND = "choices"
ADMIN_COMMAND = "admin"
START_COMMAND_TEXT = f"/{START_COMMAND}"
PAYMENT_COMMAND_TEXT = f"/{PAYMENT_COMMAND}"
PREVIEWS_COMMAND_TEXT = f"/{PREVIEWS_COMMAND}"
CHOICES_COMMAND_TEXT = f"/{CHOICES_COMMAND}"
ADMIN_COMMAND_TEXT = f"/{ADMIN_COMMAND}"
OFF_COMMAND_TEXT = "/off"
BOT_NAME = "４ＴＡＢＳ ＳＨＳ ＰＲＩＶＡＴＥ ＢＯＴ"
PRICE = "₱299"
DESCRIPTION = (
    "☑️ ᴇɴᴊᴏʏ ʙʀᴏᴡꜱɪɴɢ\n"
    "☑️ ʟɪꜰᴇᴛɪᴍᴇ ᴀᴄᴄᴇꜱꜱ\n"
    "☑️ Qᴜᴀʟɪᴛʏ ᴄᴏʟʟᴇᴄᴛɪᴏɴ\n"
    "☑️ ᴘᴜʀᴇ ɴᴀʏᴘɪ 4ᴛᴀʙ'ᴢ\n"
    "☑️ ꜰᴏʀᴇɪɢɴ ᴘ3ᴅᴏ ᴅᴀᴅ'ᴢ\n"
    "☑️ ꜱʜꜱ / ᴊꜱʜꜱ\n"
    "☑️ ʀᴀʀᴇ ꜰɪʟᴇꜱ ᴛᴏ ꜰɪɴᴅ\n"
    "☑️ Qᴜᴀʟɪᴛʏ ᴠɪᴅᴇᴏꜱ\n"
)
CONTACT_HANDLE = "@vex_projctlyr"
WELCOME_MESSAGE = (
    f"𝐒𝐎𝐋𝐈𝐃 𝐀𝐁𝐄𝐘𝐋 {BOT_NAME}\n\n"
    f"𝑭𝑶𝑹 𝑨𝑺 𝑳𝑶𝑾 𝑨𝑺 {PRICE}\n\n"
    f"{DESCRIPTION}\n\n"
    f"𝑭𝑶𝑹 𝑴𝑶𝑹𝑬 𝑰𝑵𝑭𝑶𝑹𝑴𝑨𝑻𝑰𝑶𝑵 𝑪𝑶𝑵𝑻𝑨𝑪𝑻 {CONTACT_HANDLE}\n\n"
    "Available commands:\n"
    f"{PREVIEWS_COMMAND_TEXT}\n"
    f"{PAYMENT_COMMAND_TEXT}\n"
    f"{CHOICES_COMMAND_TEXT}\n"
    f"{OFF_COMMAND_TEXT}\n\n"
    "CHECK THE BUTTON TABS UNDER THE CHAT BOX\n"
    "👇👇👇"
)

# Main, payment, preview, and choices Telegram reply-keyboard labels.
PAYMENT_BUTTON_TEXT = "𝙋𝘼𝙔𝙈𝙀𝙉𝙏"
PREVIEW_BUTTON_TEXT = "𝙋𝙍𝙀𝙑𝙄𝙀𝙒"
CHOICES_BUTTON_TEXT = "𝘾𝙃𝙊𝙄𝘾𝙀𝙎"
OFF_BUTTON_TEXT = "𝗢𝗙𝗙"
GO_BACK_BUTTON_TEXT = "<𝗕𝗔𝗖𝗞"
CHANNEL_1_LABEL = "𝗢𝗥𝗔𝗡𝗚𝗘 𝗞𝗜𝗗'𝘇"
CHANNEL_2_LABEL = "𝗧𝗘𝗘𝗡 𝗦𝗔𝗥𝗔𝗣"
CHANNEL_3_LABEL = "𝗣𝗘𝗥𝗦𝗢 𝗖𝗡𝗗𝗬𝗦"
PAYMENT_CHOICES: dict[str, dict[str, str]] = {
    "choice_1": {
        "label": "CHOICE 1 -𝗞𝗔𝗕𝗔𝗧𝗔𝗔𝗡",
        "description": "\n🔥 Pre teens pinay, rare virals gbang, pure p3do\n"
        "",
    },
    "choice_2": {
        "label": "CHOICE 2 -𝗧𝗘𝗘𝗡 𝗦𝗔𝗥𝗔𝗣",
        "description": "\n🔥 VIP sets organized by sets with age pure naypi's gbang sets\n"
        "",
    },
    "choice_3": {
        "label": "CHOICE 3 -𝗢𝗥𝗔𝗡𝗚𝗘 𝗞𝗜𝗗'𝗭",
        "description": "\n🔥 pur3 k..ds tito's hard to find, shs virals\n"
        "",
    },
    "choice_4": {
        "label": "CHOICE 4 -𝗣𝗘𝗥𝗦𝗢 𝗖𝗡𝗗𝗬𝗦",
        "description": "\n🔥 t1to series d..ghter s.x videojac0l sulit k..d'z\n"
        "",
    },
}
PAYMENT_CHOICE_1_LABEL = PAYMENT_CHOICES["choice_1"]["label"]
PAYMENT_CHOICE_2_LABEL = PAYMENT_CHOICES["choice_2"]["label"]
PAYMENT_CHOICE_3_LABEL = PAYMENT_CHOICES["choice_3"]["label"]
PAYMENT_CHOICE_4_LABEL = PAYMENT_CHOICES["choice_4"]["label"]
PAYMENT_CHOICE_LABELS = tuple(
    choice["label"] for choice in PAYMENT_CHOICES.values()
)
PAYMENT_CHOICES_DESCRIPTION_HEADER = "Choice descriptions:"
PAYMENT_CHOICE_DESCRIPTION_TEMPLATE = "{label}: {description}"


def payment_choices_description_text() -> str:
    """Render the configured choice descriptions for display in Telegram."""
    lines = [PAYMENT_CHOICES_DESCRIPTION_HEADER]
    lines.extend(
        PAYMENT_CHOICE_DESCRIPTION_TEMPLATE.format(
            label=choice["label"],
            description=choice["description"],
        )
        for choice in PAYMENT_CHOICES.values()
    )
    return "\n".join(lines)

# Payment messages and image shown during receipt submission.
_payment_qr_path = Path(
    os.getenv("PAYMENT_QR_PATH", "media/payment/qr.png")
)
PAYMENT_QR_PATH = resolve_project_path(_payment_qr_path)
PAYMENT_INSTRUCTIONS = (
    "RI****D G.\n"
    "\n"
    "09245816854\n" 
    "\n"
    "𝙆𝙄𝙉𝘿𝙇𝙔 𝙎𝙀𝙉𝘿 𝙔𝙊𝙐𝙍 𝙍𝙀𝘾𝙀𝙄𝙋𝙏 𝙃𝙀𝙍𝙀"
)
PAYMENT_USERNAME_UNSET = "not set"
PAYMENT_ADMIN_NOT_CONFIGURED = (
    "Payment is temporarily unavailable because ADMIN_ID is missing or "
    "invalid in the .env configuration. @vex_projctlyr."
)
PAYMENT_QR_SEND_FAILED = (
    "The payment QR image could not be sent. You can still submit "
    "a receipt and vault code if you have already paid.\n\n"
    f"{PAYMENT_INSTRUCTIONS}"
)
PAYMENT_QR_MISSING = (
    "The payment QR image is not configured or could not be found. "
    "You can still submit a receipt and vault code if you have already paid.\n\n"
    f"{PAYMENT_INSTRUCTIONS}"
)
PAYMENT_INVALID_VAULT_CODE = (
    "That vault code is invalid. Send a code between 1 and 100 characters."
)
PAYMENT_VAULT_CODE_RECEIVED = "Vault code received. Now send your receipt as a photo."
PAYMENT_RECEIPT_WITHOUT_CODE = (
    "Receipt received. Choose an option below. A vault code is optional."
)
PAYMENT_RECEIPT_MENU_REQUIRED = (
    "To submit a payment receipt, open the payment menu first."
)
PAYMENT_ADMIN_MISSING_ON_SUBMIT = (
    "Your receipt was not submitted because the "
    "administrator is not configured. Please contact support."
)
PAYMENT_DATABASE_ERROR = (
    "Your payment could not be saved due to a database error. "
    "Please try again later."
)
PAYMENT_PUBLIC_ID_EXHAUSTED_MESSAGE = (
    "No 4-digit payment submission IDs remain. Please contact support."
)
PAYMENT_ADMIN_CAPTION_TEMPLATE = (
    "Payment submission #{payment_id} — PENDING manual verification\n"
    "User ID: {user_id}\n"
    "Username: {username}\n"
    "Vault code: {vault_code}\n"
    "Selected choice: {selected_choice}"
)
PAYMENT_ADMIN_NOTIFICATION_FAILED_TEMPLATE = (
    "Your submission #{payment_id} was saved as PENDING, but the "
    "administrator could not be notified. Please contact support."
)
PAYMENT_PENDING_CONFIRMATION_TEMPLATE = (
    "Your payment submission #{payment_id} is awaiting manual verification. "
    "No payment is approved automatically."
)
PAYMENT_MENU_REMINDER = (
    "Send your receipt photo. A vault code is optional. Use GO BACK "
    "to leave payment."
)
PAYMENT_INVALID_CHOICE_MESSAGE = "Please select one of the four choices shown."
PAYMENT_ALREADY_SUBMITTED_MESSAGE = (
    "This payment submission has already been saved for review."
)
PAYMENT_CHOICE_PROMPT_MESSAGE = (
    "Choose one of the four choices shown with the image."
)

# Admin-only command names and messages shown in Telegram.
ADMIN_GUIDE_COMMAND = "guide"
ADMIN_PENDING_COMMAND = "pending"
ADMIN_PAYMENT_DETAILS_COMMAND = "paymentdetails"
ADMIN_APPROVE_COMMAND = "approve"
ADMIN_REJECT_COMMAND = "reject"
ADMIN_HISTORY_COMMAND = "history"
ADMIN_DELETE_PAYMENT_COMMAND = "deletepayment"
ADMIN_CONFIRM_DELETE_COMMAND = "confirmdelete"
ADMIN_CLEAR_COMMAND = "clear"
ADMIN_ACCESS_DENIED_MESSAGE = "This command is only available to the administrator."
ADMIN_MENU_MESSAGE = (
    "Payment administration.\n\n"
    "Available commands: /guide, /pending, /paymentdetails ID, /approve ID, "
    "/reject ID, /history, /deletepayment ID, /confirmdelete ID, /clear."
)
ADMIN_GUIDE_TEXT = (
    "🛠️ ADMIN COMMAND GUIDE\n\n"
    "/admin — Open admin dashboard\n"
    "/guide — Show this command guide\n"
    "/pending — View pending payments\n"
    "/paymentdetails ID — View receipt and details\n"
    "/approve ID — Approve payment\n"
    "/reject ID — Reject payment\n"
    "/history — View payment history\n"
    "/deletepayment ID — Request deletion\n"
    "/confirmdelete ID — Confirm deletion\n\n"
    "/clear — Clear this admin chat only\n\n"
    "📌 EXAMPLES\n\n"
    "/pending\n"
    "/paymentdetails 1234\n"
    "/approve 1234\n"
    "/deletepayment 1234\n"
    "/clear\n\n"
    "⚠️ NOTES\n\n"
    "• Replace ID with the actual 4-digit payment ID.\n"
    "• Only pending payments can be deleted.\n"
    "• Deletion requires confirmation.\n"
    "• /clear deletes only messages in this admin chat.\n"
    "• Admin commands are private and restricted."
)
ADMIN_NO_PENDING_MESSAGE = "There are no pending payment submissions."
ADMIN_PENDING_HEADER = "Pending payment submissions (oldest first):"
ADMIN_PENDING_ITEM_TEMPLATE = (
    "Payment ID: #{payment_id}\n"
    "Telegram user ID: {user_id}\n"
    "Selected choice: {selected_choice}\n"
    "Submission date: {submission_time}\n"
    "Payment status: {status}"
)
ADMIN_PENDING_DETAILS_TEMPLATE = (
    "Payment #{payment_id}\n"
    "Telegram user ID: {user_id}\n"
    "Vault code: {vault_code}\n"
    "Selected choice: {selected_choice}\n"
    "Submitted: {submission_time}\n"
    "Status: {status}"
)
ADMIN_VAULT_CODE_NOT_PROVIDED = "—"
ADMIN_RECEIPT_UNAVAILABLE_TEMPLATE = (
    "Payment #{payment_id}\n"
    "Telegram user ID: {user_id}\n"
    "Vault code: {vault_code}\n"
    "Selected choice: {selected_choice}\n"
    "Submitted: {submission_time}\n"
    "Status: {status}\n"
    "Receipt image is unavailable."
)
ADMIN_HISTORY_HEADER = "Latest reviewed payment submissions:"
ADMIN_HISTORY_EMPTY_MESSAGE = "There are no reviewed payment submissions yet."
ADMIN_HISTORY_ITEM_TEMPLATE = (
    "#{payment_id} — User {user_id} — {status} — {submission_time}"
)
ADMIN_DECISION_APPROVED_MESSAGE = "Payment #{payment_id} approved."
ADMIN_DECISION_REJECTED_MESSAGE = "Payment #{payment_id} rejected."
ADMIN_DECISION_ALREADY_REVIEWED_MESSAGE = (
    "Payment #{payment_id} is no longer pending or does not exist."
)
ADMIN_DATABASE_ERROR_MESSAGE = (
    "The payment records could not be loaded or updated. Please try again."
)
ADMIN_PAYMENT_NOT_FOUND_TEMPLATE = "Payment #{payment_id} was not found."
ADMIN_INVALID_PAYMENT_ID_TEMPLATE = (
    "Usage: /{command} 1234 (use the 4-digit payment ID)."
)
ADMIN_DELETE_REQUEST_TEMPLATE = (
    "⚠️ DELETE PAYMENT #{payment_id}?\n\n"
    "This will permanently delete the pending payment record.\n\n"
    "To confirm, type:\n"
    "/confirmdelete {payment_id}"
)
ADMIN_DELETE_CONFIRMATION_MISMATCH_TEMPLATE = (
    "Confirmation must use the exact payment ID #{payment_id}."
)
ADMIN_DELETE_CONFIRMATION_EXPIRED_MESSAGE = (
    "The deletion confirmation expired. Run /deletepayment ID again."
)
ADMIN_DELETE_CONFIRMATION_MISSING_MESSAGE = (
    "No active deletion confirmation. Run /deletepayment ID first."
)
ADMIN_DELETE_SUCCESS_TEMPLATE = (
    "✅ Pending payment #{payment_id} deleted successfully."
)
ADMIN_DELETE_NOT_PENDING_TEMPLATE = (
    "Payment #{payment_id} is not pending and was not deleted."
)
ADMIN_DELETE_CONFIRMATION_SECONDS = 60
PAYMENT_APPROVED_USER_MESSAGE = (
    "Your payment submission has been approved. Thank you."
)
CHOICE_ACCESS_LINKS = {
    "choice_1": "[https://t.me/+9RO1NbGkMIQxMzFl](https://t.me/+9RO1NbGkMIQxMzFl)",
    "choice_2": "[https://t.me/+uP0jzrvx1YFiYWY1](https://t.me/+uP0jzrvx1YFiYWY1)",
    "choice_3": "[https://t.me/+wtlExPIoVGU4ODg1](https://t.me/+wtlExPIoVGU4ODg1)",
    "choice_4": "[https://t.me/+xwwz_Z3nkuRmMGVl](https://t.me/+xwwz_Z3nkuRmMGVl)",
}
PAYMENT_APPROVAL_LINK_MESSAGE_TEMPLATE = (
    "PAYMENT APPROVED!\n\n"
    "Your selected choice: {choice_label}\n\n"
    "🎫 Your access vault:\n"
    "{access_link}\n\n"
    "Thank you!"
)
ADMIN_ACCESS_LINK_NOT_CONFIGURED_TEMPLATE = (
    "Payment #{payment_id} was approved, but no usable access link is "
    "configured for {choice_id}. Update CHOICE_ACCESS_LINKS in config.py."
)
ADMIN_ACCESS_LINK_DELIVERY_FAILED_TEMPLATE = (
    "Payment #{payment_id} was approved, but its access link could not be "
    "delivered. Check the bot logs and contact the user."
)
ADMIN_ACCESS_LINK_DELIVERED_MESSAGE = (
    "Access link delivered privately to the submitting user."
)
PAYMENT_REJECTED_USER_MESSAGE = (
    "Your payment submission was not approved. Please contact @vex_projctlyr if you "
    "have questions."
)
PAYMENT_DECISION_NOTIFICATION_FAILED_MESSAGE = (
    "The payment decision was saved, but the submitting user could not be "
    "notified."
)

# Preview introduction, channel media folders, captions, and delivery messages.
PREVIEW_INTRO_IMAGE_PATH = Path("src/medias/preview_intro.png")
PREVIEW_INTRO_CAPTION = "𝗳𝗼𝗿 𝗽𝗿𝗲𝘃𝗶𝗲𝘄𝘀 𝗮𝗻𝗱 𝘀𝗮𝗺𝗽𝗹𝗲𝘀 𝗷𝘂𝘀𝘁 𝗰𝗹𝗶𝗰𝗸 𝘁𝗵𝗲 𝘁𝗮𝗯 𝗯𝗲𝗹𝗼𝘄 👇"
PREVIEW_CHANNELS = {
    CHANNEL_1_LABEL: {
        "directory": resolve_project_path(Path("src/medias/channel 1")),
        "videos": 4,
        "photos": 1,
    },
    CHANNEL_2_LABEL: {
        "directory": resolve_project_path(Path("src/medias/channel 2")),
        "videos": 3,
        "photos": 1,
    },
    CHANNEL_3_LABEL: {
        "directory": resolve_project_path(Path("src/medias/channel 3")),
        "videos": 3,
        "photos": 1,
    },
}
# Keys are exact paths relative to PROJECT_ROOT; use "" for no visible caption.
MEDIA_CAPTIONS: dict[str, str] = {
    "src/medias/channel 1/1.mp4": "𝗢𝗥𝗔𝗡𝗚𝗘 𝗞𝗜𝗗'𝘇 𝗦𝗔𝗠𝗣𝗟𝗘\n"
    "\n"
    ">!𝗻𝗰𝟯𝘀𝘁 𝗽𝘂𝗿𝟯 𝗽𝟯𝗱𝗼'𝘇\n>𝗠𝗔𝗚𝗞𝗔𝗣𝗔𝗧𝗜𝗗",

    "src/medias/channel 1/2.mp4": "𝗢𝗥𝗔𝗡𝗚𝗘 𝗞𝗜𝗗'𝘇 𝗦𝗔𝗠𝗣𝗟𝗘\n"
    "\n"
    ">𝗞𝗨𝗬𝗔 𝗕𝗨𝗡𝗦𝗢\n>𝗦𝗨𝗖𝗝 𝗗𝗖𝗞",

    "src/medias/channel 1/3.mp4": "𝗢𝗥𝗔𝗡𝗚𝗘 𝗞𝗜𝗗'𝘇 𝗦𝗔𝗠𝗣𝗟𝗘\n"
    "\n"
    ">𝗞𝗔𝗠𝗔𝗚 𝗔𝗡𝗔𝗞\n>𝗜𝗡𝗖𝗘𝗦𝗧 𝗣𝟯𝗗𝗢\n>𝗦𝗪𝗔𝗟𝗟𝗢𝗪 𝗧𝟰𝗠𝗢𝗥𝗗'𝘇",

    "src/medias/channel 1/4.mp4": "𝗢𝗥𝗔𝗡𝗚𝗘 𝗞𝗜𝗗'𝘇 𝗦𝗔𝗠𝗣𝗟𝗘\n"
    "\n"
    ">𝗧𝗛𝗜𝗖𝗞 𝗣𝗜𝗡𝗔𝗬 𝟰𝗧𝗔𝗕'𝘇\n"
    "\n"
    "𝑾𝑨𝑵𝑻 𝑴𝑶𝑹𝑬 𝑽𝑰𝑫𝑬𝑶 𝑳𝑰𝑲𝑬 𝑻𝑯𝑰𝑺?\n 𝑨𝑽𝑨𝑰𝑳 𝑼𝑺 𝑵𝑶𝑾",

    "src/medias/channel 1/5.png": "𝑭𝑼𝑳𝑳 𝑷𝑹𝑬𝑽𝑰𝑬𝑾\n𝑾𝑯𝑨𝑻 𝑼 𝑺𝑬𝑬 𝑰𝑺 𝑾𝑯𝑨𝑻 𝑼 𝑮𝑬𝑻!",

    "src/medias/channel 2/1.mp4": "𝗧𝗘𝗘𝗡 𝗦𝗔𝗥𝗔𝗣 𝗦𝗔𝗠𝗣𝗟𝗘\n"
    "\n"
    ">𝗦𝗛𝗦 / 𝗝𝗛𝗦 𝗠𝗘𝗗𝗜𝗔\n>𝗘𝗦𝗠𝗜𝗥𝗜𝗡𝗚𝗛𝗢𝗬 𝗔𝗧𝟰𝗕'𝘇",

    "src/medias/channel 2/2.mp4": "𝗧𝗘𝗘𝗡 𝗦𝗔𝗥𝗔𝗣 𝗦𝗔𝗠𝗣𝗟𝗘\n"
    "\n"
    ">𝗚𝗕𝗔𝗡𝗚 𝟰𝗧𝟯𝗕𝗦\n>𝗣𝗨𝗥𝗘 𝗦𝗢𝗟𝗜𝗗𝗢𝗦 𝟰𝗧𝟯𝗕𝗦",

    "src/medias/channel 2/3.mp4": "𝗧𝗘𝗘𝗡 𝗦𝗔𝗥𝗔𝗣 𝗦𝗔𝗠𝗣𝗟𝗘\n"
    "\n"
    ">𝗖𝗟𝗔𝗦𝗦 𝗔 𝟰𝗧𝟯𝗕𝗦\n>𝗥𝗔𝗥𝗘 𝗩𝗜𝗗𝗘𝗢",

    "src/medias/channel 2/4.png": "𝑭𝑼𝑳𝑳 𝑷𝑹𝑬𝑽𝑰𝑬𝑾\n𝑾𝑯𝑨𝑻 𝑼 𝑺𝑬𝑬 𝑰𝑺 𝑾𝑯𝑨𝑻 𝑼 𝑮𝑬𝑻!",

    "src/medias/channel 3/1.mp4": "𝗣𝗘𝗥𝗦𝗢 𝗖𝗡𝗗𝗬𝗦 𝗦𝗔𝗠𝗣𝗟𝗘\n"
    "\n"
    ">𝗧𝟭𝗧𝗢 𝗕𝗝\n>𝗣𝗘𝗡𝗘𝗧𝗥𝗔𝗧𝗜𝗢𝗡 𝘀..𝘅",

    "src/medias/channel 3/2.mp4": "𝗣𝗘𝗥𝗦𝗢 𝗖𝗡𝗗𝗬𝗦 𝗦𝗔𝗠𝗣𝗟𝗘\n"
    "\n"
    ">𝗦𝗧𝗨𝗗𝗘𝗡𝗧 𝗔𝗧𝟯𝗕'𝘇\n>𝗧𝗜𝗧𝗢 𝗕𝗝",

    "src/medias/channel 3/3.mp4": "𝗣𝗘𝗥𝗦𝗢 𝗖𝗡𝗗𝗬𝗦 𝗦𝗔𝗠𝗣𝗟𝗘\n"
    "\n"
    ">𝗣𝗘𝗡𝗘𝗧𝗥𝗔..𝗢𝗡 𝗦.𝗫\n>𝗧𝟭𝗧𝗢 𝗦𝟯𝗥𝗜𝗘𝗦",

    "src/medias/channel 3/4.jpg": "𝗣𝗘𝗥𝗦𝗢 𝗖𝗡𝗗𝗬𝗦 𝗦𝗔𝗠𝗣𝗟𝗘\n"
    "\n"
    "𝑭𝑼𝑳𝑳 𝑷𝑹𝑬𝑽𝑰𝑬𝑾\n𝑾𝑯𝑨𝑻 𝑼 𝑺𝑬𝑬 𝑰𝑺 𝑾𝑯𝑨𝑻 𝑼 𝑮𝑬𝑻!",

}
PREVIEW_LOADING_MESSAGE = "Please wait... Sending previews."
PREVIEW_PAYMENT_MESSAGE = "If ur interested to avail just click /payment"
PREVIEW_MISSING_FOLDER_TEMPLATE = "{channel}: media folder is missing."
PREVIEW_UNREADABLE_FOLDER_TEMPLATE = "{channel}: media folder could not be read."
PREVIEW_MISSING_VIDEOS_TEMPLATE = "Missing {count} video(s) for {channel}."
PREVIEW_MISSING_IMAGES_TEMPLATE = "Missing {count} image(s) for {channel}."
PREVIEW_UNAVAILABLE_MEDIA_TEMPLATE = "Could not send {filename}."
PREVIEW_NO_MEDIA_CONFIGURED_TEMPLATE = (
    "No preview media is configured for {channel}."
)
PREVIEW_NO_MEDIA_AVAILABLE_TEMPLATE = (
    "No preview media is available for {channel} yet."
)
PREVIEW_UNKNOWN_CHANNEL = "That preview channel is not configured."

# Choices image, caption, and fallback displayed when it cannot be sent.
CHOICES_IMAGE_PATH = resolve_project_path(Path("src/medias/choices.png"))
CHOICES_CAPTION = "𝗪𝗛𝗔𝗧 𝗨 𝗦𝗘𝗘 𝗜𝗦 𝗪𝗛𝗔𝗧 𝗨 𝗚𝗘𝗧!"
CHOICES_IMAGE_UNAVAILABLE = (
    "The choices image is currently unavailable. Please try again later."
)

# GO BACK, OFF, and general command/button response messages.
UNKNOWN_COMMAND_MESSAGE = (
    "That command is not available yet. Use /start to see the main menu."
)
UNIMPLEMENTED_MENU_MESSAGE = (
    "This menu will be available in a later development stage."
)
CHOOSE_MENU_BUTTON_MESSAGE = "Please choose an option using the buttons below."
OFF_CONFIRMATION_MESSAGE = (
    "⏸️ Subscription paused. Type /start to open the menu again."
)
# Invisible Telegram text used only while removing the reply keyboard for cleanup.
CLEANUP_KEYBOARD_HIDE_TEXT = "\u2063"
# Maximum simultaneous Telegram message deletions across chat cleanups.
CLEANUP_CONCURRENCY = 5
