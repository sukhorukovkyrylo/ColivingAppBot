from telebot import TeleBot
from telebot.types import Message, CallbackQuery
from database import repository as repo
from services.duty_service import format_user_short
from keyboards.reply import BTN_DOSSIER
from keyboards import inline
from handlers.utils import esc, safe_edit_message, check_step_cancel

FIELD_LABELS = {
    "study_program": "🎓 Програму навчання (напр. Програмна інженерія, 1 курс)",
    "birthday": "🎂 Дату народження (напр. 15.05.2008)",
    "contacts": "📱 Контакти (номер телефону, Instagram тощо)",
    "bank_cards": "💳 Номер банківської картки або посилання на банку",
}


def _format_dossier_card(user: dict) -> str:
    uname = f"@{esc(user['username'])}" if user.get("username") else "не вказано"
    study = esc(user["study_program"]) if user.get("study_program") else "—"
    bday = esc(user["birthday"]) if user.get("birthday") else "—"
    contacts = esc(user["contacts"]) if user.get("contacts") else "—"
    cards = f"<code>{esc(user['bank_cards'])}</code>" if user.get("bank_cards") else "—"

    role_badge = ""
    if user["role"] == "superadmin":
        role_badge = " 👑"
    elif user["role"] == "sotnyk":
        role_badge = " 🛡 (Сотник)"

    return (
        f"🗂 <b>Досьє: {esc(format_user_short(user))}</b>{role_badge}\n\n"
        f"👤 <b>ПІБ:</b> {esc(user['last_name'])} {esc(user['first_name'])}\n"
        f"🔹 <b>Telegram:</b> {uname}\n"
        f"🎓 <b>Програма навчання:</b> {study}\n"
        f"🎂 <b>День народження:</b> {bday}\n"
        f"📱 <b>Контакти:</b> {contacts}\n"
        f"💳 <b>Банківські картки:</b> {cards}"
    )


def register_dossier_handlers(bot: TeleBot) -> None:
    @bot.message_handler(func=lambda m: m.text == BTN_DOSSIER)
    def handle_dossier_menu(message: Message, data: dict):
        bot.clear_step_handler_by_chat_id(message.chat.id)
        users = repo.get_all_active_users()
        bot.send_message(
            message.chat.id,
            "🗂 <b>Досьє мешканців колівінгу</b>\n\nОбери мешканця, щоб переглянути його картку (або відредагувати свою):",
            parse_mode="HTML",
            reply_markup=inline.dossier_list_kb(users),
        )

    @bot.callback_query_handler(func=lambda c: c.data == "dossier:list")
    def cb_dossier_list(call: CallbackQuery, data: dict):
        users = repo.get_all_active_users()
        safe_edit_message(
            bot,
            "🗂 <b>Досьє мешканців колівінгу</b>\n\nОбери мешканця:",
            call.message.chat.id,
            call.message.message_id,
            reply_markup=inline.dossier_list_kb(users),
        )
        bot.answer_callback_query(call.id)

    @bot.callback_query_handler(func=lambda c: c.data == "dossier:my")
    def cb_dossier_my(call: CallbackQuery, data: dict):
        user = repo.get_user(data["db_user"]["telegram_id"])
        safe_edit_message(
            bot,
            _format_dossier_card(user),
            call.message.chat.id,
            call.message.message_id,
            reply_markup=inline.dossier_view_kb(is_own=True),
        )
        bot.answer_callback_query(call.id)

    @bot.callback_query_handler(func=lambda c: c.data.startswith("dossier:view:"))
    def cb_dossier_view(call: CallbackQuery, data: dict):
        target_id = int(call.data.split(":")[2])
        target_user = repo.get_user(target_id)
        if not target_user:
            bot.answer_callback_query(call.id, "Користувача не знайдено.", show_alert=True)
            return

        is_own = target_id == data["db_user"]["telegram_id"]
        safe_edit_message(
            bot,
            _format_dossier_card(target_user),
            call.message.chat.id,
            call.message.message_id,
            reply_markup=inline.dossier_view_kb(is_own=is_own),
        )
        bot.answer_callback_query(call.id)

    @bot.callback_query_handler(func=lambda c: c.data == "dossier:edit_menu")
    def cb_dossier_edit_menu(call: CallbackQuery, data: dict):
        safe_edit_message(
            bot,
            "✏️ <b>Редагування твого досьє</b>\n\nОбери поле, яке хочеш оновити:",
            call.message.chat.id,
            call.message.message_id,
            reply_markup=inline.dossier_edit_fields_kb(),
        )
        bot.answer_callback_query(call.id)

    @bot.callback_query_handler(func=lambda c: c.data.startswith("dossier:edit:"))
    def cb_dossier_edit_field(call: CallbackQuery, data: dict):
        field = call.data.split(":")[2]
        if field not in FIELD_LABELS:
            bot.answer_callback_query(call.id)
            return

        msg = bot.send_message(
            call.message.chat.id,
            f"Введи нове значення для поля <b>{FIELD_LABELS[field]}</b>:\n"
            f"<i>(надішли <code>-</code> щоб очистити поле, або /cancel для скасування)</i>",
            parse_mode="HTML",
        )
        bot.register_next_step_handler(msg, _process_dossier_input, bot, call.from_user.id, field)
        bot.answer_callback_query(call.id)


def _process_dossier_input(message: Message, bot: TeleBot, user_id: int, field: str):
    if check_step_cancel(bot, message):
        return
    if not message.text:
        bot.send_message(message.chat.id, "⚠️ Будь ласка, надішли текстове повідомлення.")
        return

    val = None if message.text.strip() == "-" else message.text.strip()
    repo.update_dossier_field(user_id, field, val)
    updated_user = repo.get_user(user_id)

    bot.send_message(
        message.chat.id,
        "✅ Дані оновлено!\n\n" + _format_dossier_card(updated_user),
        parse_mode="HTML",
        reply_markup=inline.dossier_view_kb(is_own=True),
    )