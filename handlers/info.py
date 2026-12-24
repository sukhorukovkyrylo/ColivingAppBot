from telebot import TeleBot
from telebot.types import Message, CallbackQuery
from database import repository as repo
from keyboards.reply import BTN_INFO
from keyboards import inline
from handlers.utils import esc, safe_edit_message


def register_info_handlers(bot: TeleBot) -> None:
    @bot.message_handler(func=lambda m: m.text == BTN_INFO)
    def handle_info_menu(message: Message, data: dict):
        bot.clear_step_handler_by_chat_id(message.chat.id)
        sections = repo.get_all_info_sections()
        if not sections:
            bot.send_message(message.chat.id, "📌 Розділів важливої інформації поки немає.")
            return

        bot.send_message(
            message.chat.id,
            "📌 <b>Важлива інформація по колівінгу</b>\n\nОбери потрібний розділ:",
            parse_mode="HTML",
            reply_markup=inline.info_sections_kb(sections),
        )

    @bot.callback_query_handler(func=lambda c: c.data == "info:list")
    def cb_info_list(call: CallbackQuery, data: dict):
        sections = repo.get_all_info_sections()
        safe_edit_message(
            bot,
            "📌 <b>Важлива інформація по колівінгу</b>\n\nОбери потрібний розділ:",
            call.message.chat.id,
            call.message.message_id,
            reply_markup=inline.info_sections_kb(sections),
        )
        bot.answer_callback_query(call.id)

    @bot.callback_query_handler(func=lambda c: c.data.startswith("info:view:"))
    def cb_info_view(call: CallbackQuery, data: dict):
        sec_id = int(call.data.split(":")[2])
        sec = repo.get_info_section(sec_id)
        if not sec:
            bot.answer_callback_query(call.id, "Розділ не знайдено.", show_alert=True)
            return

        text = f"📌 <b>{esc(sec['title'])}</b>\n\n{esc(sec['content'])}"
        safe_edit_message(
            bot,
            text,
            call.message.chat.id,
            call.message.message_id,
            reply_markup=inline.info_back_kb(),
        )
        bot.answer_callback_query(call.id)