from telebot import TeleBot
from telebot.handler_backends import BaseMiddleware, CancelUpdate
from telebot.types import Message, CallbackQuery
from database import repository as repo


class WhitelistMiddleware(BaseMiddleware):
    def __init__(self, bot: TeleBot):
        super().__init__()
        self.bot = bot
        self.update_types = ["message", "callback_query"]

    def pre_process(self, update, data):
        user_obj = update.from_user
        if not user_obj:
            return CancelUpdate()

        user_id = user_obj.id
        db_user = repo.get_user(user_id)

        if not db_user:
            text = (
                "⛔ <b>Доступ заборонено.</b>\n\n"
                "Тебе немає у білому списку мешканців колівінгу.\n"
                f"Передай свій Telegram ID адміну для додавання: <code>{user_id}</code>"
            )
            if isinstance(update, Message):
                self.bot.send_message(update.chat.id, text, parse_mode="HTML")
            elif isinstance(update, CallbackQuery):
                self.bot.answer_callback_query(update.id, "⛔ Доступ заборонено", show_alert=True)
            return CancelUpdate()

        # Актуалізуємо username, якщо він змінився
        repo.update_username_if_changed(user_id, user_obj.username)
        data["db_user"] = db_user

    def post_process(self, update, data, exception):
        pass