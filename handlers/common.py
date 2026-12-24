from telebot import TeleBot
from telebot.types import Message
from keyboards.reply import main_menu_kb
from handlers.utils import esc


def register_common_handlers(bot: TeleBot) -> None:
    @bot.message_handler(commands=["start", "menu"])
    def cmd_start(message: Message, data: dict):
        bot.clear_step_handler_by_chat_id(message.chat.id)
        user = data["db_user"]
        text = (
            f"👋 Привіт, <b>{esc(user['first_name'])}</b>!\n\n"
            "Це бот нашого колівінгу. Обирай потрібний розділ у меню нижче:"
        )
        bot.send_message(
            message.chat.id,
            text,
            parse_mode="HTML",
            reply_markup=main_menu_kb(user["role"]),
        )