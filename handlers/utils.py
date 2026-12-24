import html
from telebot import TeleBot
from telebot.apihelper import ApiTelegramException
from telebot.types import Message
from keyboards.reply import ALL_MENU_BUTTONS


def esc(value) -> str:
    """Безпечно екранує текст для HTML-розмітки Telegram."""
    return html.escape("" if value is None else str(value))


def safe_edit_message(
    bot: TeleBot,
    text: str,
    chat_id: int,
    message_id: int,
    reply_markup=None,
    parse_mode: str = "HTML",
) -> None:
    """Редагує повідомлення, ігноруючи помилку 'message is not modified'."""
    try:
        bot.edit_message_text(
            text,
            chat_id,
            message_id,
            parse_mode=parse_mode,
            reply_markup=reply_markup,
        )
    except ApiTelegramException as e:
        if "message is not modified" not in str(e).lower():
            raise


def check_step_cancel(bot: TeleBot, message: Message) -> bool:
    """Перевіряє, чи користувач натиснув кнопку меню або команду під час вводу тексту."""
    if not message.text:
        return False
    txt = message.text.strip()
    if txt == "/cancel" or txt.startswith("/") or txt in ALL_MENU_BUTTONS:
        bot.send_message(
            message.chat.id,
            "✖️ Введення скасовано. Натисни потрібну кнопку меню ще раз (або /start).",
        )
        return True
    return False