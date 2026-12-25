import logging
from telebot import TeleBot
from telebot.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton
from database import repository as repo
from services import duty_service, sheets_sync
from services.duty_service import format_user_short, format_block_ua
from keyboards.reply import BTN_ADMIN, main_menu_kb
from keyboards import inline
from handlers.utils import esc, safe_edit_message, check_step_cancel
from datetime import datetime
import os
import sqlite3
import tempfile
import pytz
from config import DB_PATH, TIMEZONE

tz = pytz.timezone(TIMEZONE)

logger = logging.getLogger(__name__)


def _is_admin(role: str) -> bool:
    return role in ("sotnyk", "superadmin")


def _is_superadmin(role: str) -> bool:
    return role == "superadmin"


def _deny(bot: TeleBot, call: CallbackQuery) -> None:
    bot.answer_callback_query(call.id, "Немає прав доступу.", show_alert=True)

def _format_size(num_bytes: int) -> str:
    if num_bytes < 1024:
        return f"{num_bytes} Б"
    if num_bytes < 1024 * 1024:
        return f"{num_bytes / 1024:.1f} КБ"
    return f"{num_bytes / (1024 * 1024):.2f} МБ"


def _render_info_menu(bot: TeleBot, chat_id: int, message_id: int) -> None:
    sections = repo.get_all_info_sections()
    kb = InlineKeyboardMarkup(row_width=1)
    for sec in sections:
        kb.add(InlineKeyboardButton(f"✏️ {sec['title']}", callback_data=f"adm:info_edit:{sec['id']}"))
    kb.add(InlineKeyboardButton("➕ Додати новий розділ", callback_data="adm:info_add"))
    kb.add(InlineKeyboardButton("⬅️ В адмін-панель", callback_data="adm:main"))

    safe_edit_message(
        bot,
        "📌 <b>Керування важливою інформацією</b>\n\nОбери розділ для редагування/видалення або створи новий:",
        chat_id,
        message_id,
        reply_markup=kb,
    )


def _render_users_menu(bot: TeleBot, chat_id: int, message_id: int) -> None:
    users = repo.get_all_active_users()
    kb = InlineKeyboardMarkup(row_width=1)
    kb.add(InlineKeyboardButton("➕ Додати мешканця у Whitelist", callback_data="adm:user_add"))
    for u in users:
        if u["role"] != "superadmin":
            kb.add(InlineKeyboardButton(
                f"🗑 Видалити: {format_user_short(u)} ({u['telegram_id']})",
                callback_data=f"adm:user_del:{u['telegram_id']}",
            ))
    kb.add(InlineKeyboardButton("⬅️ В адмін-панель", callback_data="adm:main"))

    safe_edit_message(
        bot,
        f"👥 <b>Мешканці колівінгу ({len(users)} активних)</b>\n\nДодавання та видалення з білого списку:",
        chat_id,
        message_id,
        reply_markup=kb,
    )


def _render_sotnyk_menu(bot: TeleBot, chat_id: int, message_id: int) -> None:
    users = repo.get_all_active_users()
    kb = InlineKeyboardMarkup(row_width=1)
    for u in users:
        if u["role"] == "superadmin":
            continue
        is_sotnyk = u["role"] == "sotnyk"
        badge = "🛡 СОТНИК" if is_sotnyk else "👤 Мешканець"
        kb.add(InlineKeyboardButton(
            f"{badge}: {format_user_short(u)}",
            callback_data=f"adm:sotnyk_toggle:{u['telegram_id']}",
        ))
    kb.add(InlineKeyboardButton("⬅️ В адмін-панель", callback_data="adm:main"))

    safe_edit_message(
        bot,
        "👑 <b>Призначення Сотника</b>\n\nНатисни на мешканця, щоб надати або забрати права Сотника:",
        chat_id,
        message_id,
        reply_markup=kb,
    )


def register_admin_handlers(bot: TeleBot) -> None:
    @bot.message_handler(func=lambda m: m.text == BTN_ADMIN)
    def handle_admin_menu(message: Message, data: dict):
        bot.clear_step_handler_by_chat_id(message.chat.id)
        role = data["db_user"]["role"]
        if not _is_admin(role):
            return

        role_title = "Суперадмін 👑" if role == "superadmin" else "Сотник 🛡"
        bot.send_message(
            message.chat.id,
            f"🛡 <b>Адмін-панель</b> (твоя роль: {role_title})\n\nОбери розділ керування:",
            parse_mode="HTML",
            reply_markup=inline.admin_main_kb(role),
        )

    @bot.callback_query_handler(func=lambda c: c.data == "adm:main")
    def cb_admin_main(call: CallbackQuery, data: dict):
        role = data["db_user"]["role"]
        if not _is_admin(role):
            _deny(bot, call)
            return

        role_title = "Суперадмін 👑" if role == "superadmin" else "Сотник 🛡"
        safe_edit_message(
            bot,
            f"🛡 <b>Адмін-панель</b> (твоя роль: {role_title})\n\nОбери розділ керування:",
            call.message.chat.id,
            call.message.message_id,
            reply_markup=inline.admin_main_kb(role),
        )
        bot.answer_callback_query(call.id)

    # ==================== 1. СИНХРОНІЗАЦІЯ ТАБЛИЦЬ ====================

    @bot.callback_query_handler(func=lambda c: c.data == "adm:sync_duty")
    def cb_admin_sync_duty(call: CallbackQuery, data: dict):
        if not _is_admin(data["db_user"]["role"]):
            _deny(bot, call)
            return
        try:
            count = sheets_sync.pull_from_sheet_to_db()
            bot.answer_callback_query(
                call.id,
                f"✅ Чергування оновлено! Імпортовано змін: {count}",
                show_alert=True,
            )
        except Exception as e:
            logger.error(f"Помилка pull чергувань: {e}")
            bot.answer_callback_query(call.id, f"❌ Помилка синхронізації чергувань: {e}", show_alert=True)

    @bot.callback_query_handler(func=lambda c: c.data == "adm:sync_pay")
    def cb_admin_sync_pay(call: CallbackQuery, data: dict):
        if not _is_admin(data["db_user"]["role"]):
            _deny(bot, call)
            return
        try:
            months = sheets_sync.pull_payments_from_sheet_to_db()
            bot.answer_callback_query(
                call.id,
                f"✅ Вкладку оновлено! Синхронізовано місяців: {months}",
                show_alert=True,
            )
        except Exception as e:
            logger.error(f"Помилка pull вкладки: {e}")
            bot.answer_callback_query(call.id, f"❌ Помилка синхронізації вкладки: {e}", show_alert=True)

    # ==================== 2. ЗАМІНА ЧЕРГОВОГО (ІЗ ЗАПИСОМ У ТАБЛИЦЮ) ====================

    @bot.callback_query_handler(func=lambda c: c.data == "adm:duty_single")
    def cb_admin_duty_single(call: CallbackQuery, data: dict):
        if not _is_admin(data["db_user"]["role"]):
            _deny(bot, call)
            return

        blocks = repo.get_duty_blocks_from_date(duty_service.get_today_str(), limit=16)
        if not blocks:
            bot.answer_callback_query(call.id, "В актуальній таблиці немає змін для заміни.", show_alert=True)
            return

        safe_edit_message(
            bot,
            "✏️ <b>Заміна чергового на зміну</b>\n\nОбери зміну, яку потрібно перепризначити:",
            call.message.chat.id,
            call.message.message_id,
            reply_markup=inline.admin_pick_block_kb(blocks),
        )
        bot.answer_callback_query(call.id)

    @bot.callback_query_handler(func=lambda c: c.data.startswith("adm:duty_pick:"))
    def cb_admin_duty_pick(call: CallbackQuery, data: dict):
        if not _is_admin(data["db_user"]["role"]):
            _deny(bot, call)
            return

        block_start = call.data.split(":")[2]
        d = repo.get_duty_by_date(block_start)
        if not d:
            bot.answer_callback_query(call.id, "Ця зміна вже неактуальна.", show_alert=True)
            return

        users = repo.get_all_active_users()
        kb = InlineKeyboardMarkup(row_width=2)
        buttons = [
            InlineKeyboardButton(
                format_user_short(u),
                callback_data=f"adm:set_duty:{block_start}:{u['telegram_id']}",
            )
            for u in users
        ]
        kb.add(*buttons)
        kb.add(InlineKeyboardButton("⬅️ До вибору зміни", callback_data="adm:duty_single"))

        safe_edit_message(
            bot,
            f"✏️ Зміна: <b>{format_block_ua(d['block_start'], d['block_end'])}</b>\n"
            f"Зараз призначений: <b>{esc(format_user_short(d))}</b>\n\n"
            "Обери нового чергового:",
            call.message.chat.id,
            call.message.message_id,
            reply_markup=kb,
        )
        bot.answer_callback_query(call.id)

    @bot.callback_query_handler(func=lambda c: c.data.startswith("adm:set_duty:"))
    def cb_admin_set_duty_user(call: CallbackQuery, data: dict):
        if not _is_admin(data["db_user"]["role"]):
            _deny(bot, call)
            return

        _, _, block_start, target_uid_str = call.data.split(":")
        target_uid = int(target_uid_str)
        target_user = repo.get_user(target_uid)
        d = repo.get_duty_by_date(block_start)
        if not target_user or not d:
            bot.answer_callback_query(call.id, "Дані зміни або користувача не знайдено.", show_alert=True)
            return

        try:
            new_note = sheets_sync.push_single_block_to_sheet(block_start, target_uid)
        except Exception as e:
            logger.error(f"Помилка запису заміни адміном у Google Таблицю: {e}")
            bot.answer_callback_query(
                call.id,
                f"❌ Не вдалося записати в Google Таблицю:\n{e}",
                show_alert=True,
            )
            return

        repo.update_block_owner(block_start, target_uid, new_note)
        safe_edit_message(
            bot,
            f"✅ На зміну <b>{format_block_ua(d['block_start'], d['block_end'])}</b> призначено "
            f"<b>{esc(format_user_short(target_user))}</b> та оновлено в Google Таблиці.",
            call.message.chat.id,
            call.message.message_id,
            reply_markup=inline.admin_main_kb(data["db_user"]["role"]),
        )
        bot.answer_callback_query(call.id, "Зміну оновлено!")

    # ==================== 3. ВАЖЛИВА ІНФОРМАЦІЯ ====================

    @bot.callback_query_handler(func=lambda c: c.data == "adm:info_menu")
    def cb_admin_info_menu(call: CallbackQuery, data: dict):
        if not _is_admin(data["db_user"]["role"]):
            _deny(bot, call)
            return
        _render_info_menu(bot, call.message.chat.id, call.message.message_id)
        bot.answer_callback_query(call.id)

    @bot.callback_query_handler(func=lambda c: c.data == "adm:info_add")
    def cb_admin_info_add(call: CallbackQuery, data: dict):
        if not _is_admin(data["db_user"]["role"]):
            _deny(bot, call)
            return
        msg = bot.send_message(
            call.message.chat.id,
            "Введи <b>заголовок</b> нового розділу (або /cancel для скасування):",
            parse_mode="HTML",
        )
        bot.register_next_step_handler(msg, _process_info_new_title, bot)
        bot.answer_callback_query(call.id)

    @bot.callback_query_handler(func=lambda c: c.data.startswith("adm:info_edit:"))
    def cb_admin_info_edit(call: CallbackQuery, data: dict):
        if not _is_admin(data["db_user"]["role"]):
            _deny(bot, call)
            return
        sec_id = int(call.data.split(":")[2])
        sec = repo.get_info_section(sec_id)
        if not sec:
            bot.answer_callback_query(call.id, "Розділ не знайдено.", show_alert=True)
            return

        kb = InlineKeyboardMarkup(row_width=1)
        kb.add(
            InlineKeyboardButton("📝 Змінити текст розділу", callback_data=f"adm:info_upd:{sec_id}"),
            InlineKeyboardButton("🗑 Видалити розділ", callback_data=f"adm:info_del:{sec_id}"),
            InlineKeyboardButton("⬅️ Назад", callback_data="adm:info_menu"),
        )
        safe_edit_message(
            bot,
            f"📌 <b>{esc(sec['title'])}</b>\n\n{esc(sec['content'])}\n\nЩо робимо з цим розділом?",
            call.message.chat.id,
            call.message.message_id,
            reply_markup=kb,
        )
        bot.answer_callback_query(call.id)

    @bot.callback_query_handler(func=lambda c: c.data.startswith("adm:info_upd:"))
    def cb_admin_info_upd(call: CallbackQuery, data: dict):
        if not _is_admin(data["db_user"]["role"]):
            _deny(bot, call)
            return
        sec_id = int(call.data.split(":")[2])
        sec = repo.get_info_section(sec_id)
        if not sec:
            bot.answer_callback_query(call.id, "Розділ не знайдено.", show_alert=True)
            return

        msg = bot.send_message(
            call.message.chat.id,
            f"Введи новий текст для розділу <b>{esc(sec['title'])}</b> (або /cancel для скасування):",
            parse_mode="HTML",
        )
        bot.register_next_step_handler(msg, _process_info_update_content, bot, sec_id, sec["title"])
        bot.answer_callback_query(call.id)

    @bot.callback_query_handler(func=lambda c: c.data.startswith("adm:info_del:"))
    def cb_admin_info_del(call: CallbackQuery, data: dict):
        if not _is_admin(data["db_user"]["role"]):
            _deny(bot, call)
            return
        sec_id = int(call.data.split(":")[2])
        repo.delete_info_section(sec_id)
        bot.answer_callback_query(call.id, "🗑 Розділ видалено!", show_alert=True)
        _render_info_menu(bot, call.message.chat.id, call.message.message_id)

    # ==================== 4. ТІЛЬКИ СУПЕРАДМІН: МЕШКАНЦІ ТА СОТНИК ====================

    @bot.callback_query_handler(func=lambda c: c.data == "adm:users_menu")
    def cb_admin_users_menu(call: CallbackQuery, data: dict):
        if not _is_superadmin(data["db_user"]["role"]):
            _deny(bot, call)
            return
        _render_users_menu(bot, call.message.chat.id, call.message.message_id)
        bot.answer_callback_query(call.id)

    @bot.callback_query_handler(func=lambda c: c.data == "adm:user_add")
    def cb_admin_user_add(call: CallbackQuery, data: dict):
        if not _is_superadmin(data["db_user"]["role"]):
            _deny(bot, call)
            return
        msg = bot.send_message(
            call.message.chat.id,
            "➕ <b>Додавання мешканця</b>\n\n"
            "Надішли дані одним рядком у форматі:\n"
            "<code>TelegramID Ім'я Прізвище @username</code>\n\n"
            "<i>Приклад:</i> <code>987654321 Олександр Коваленко @alex_kov</code>\n"
            "Важливо: прізвище має точно збігатися зі стовпцем A у Google Таблицях.\n"
            "(або /cancel для скасування)",
            parse_mode="HTML",
        )
        bot.register_next_step_handler(msg, _process_add_user_input, bot)
        bot.answer_callback_query(call.id)

    @bot.callback_query_handler(func=lambda c: c.data.startswith("adm:user_del:"))
    def cb_admin_user_del(call: CallbackQuery, data: dict):
        if not _is_superadmin(data["db_user"]["role"]):
            _deny(bot, call)
            return
        target_id = int(call.data.split(":")[2])
        repo.deactivate_user(target_id)
        bot.answer_callback_query(call.id, "Мешканця видалено зі списку!", show_alert=True)
        _render_users_menu(bot, call.message.chat.id, call.message.message_id)

    @bot.callback_query_handler(func=lambda c: c.data == "adm:sotnyk_menu")
    def cb_admin_sotnyk_menu(call: CallbackQuery, data: dict):
        if not _is_superadmin(data["db_user"]["role"]):
            _deny(bot, call)
            return
        _render_sotnyk_menu(bot, call.message.chat.id, call.message.message_id)
        bot.answer_callback_query(call.id)

    @bot.callback_query_handler(func=lambda c: c.data.startswith("adm:sotnyk_toggle:"))
    def cb_admin_sotnyk_toggle(call: CallbackQuery, data: dict):
        if not _is_superadmin(data["db_user"]["role"]):
            _deny(bot, call)
            return
        target_id = int(call.data.split(":")[2])
        target_user = repo.get_user(target_id)
        if not target_user or target_user["role"] == "superadmin":
            bot.answer_callback_query(call.id)
            return

        new_role = "user" if target_user["role"] == "sotnyk" else "sotnyk"
        repo.set_user_role(target_id, new_role)

        # Оновлюємо нижнє меню користувача одразу
        try:
            role_note = "🛡 Тобі надано права Сотника!" if new_role == "sotnyk" else "👤 Твою роль змінено на мешканця."
            bot.send_message(target_id, role_note, reply_markup=main_menu_kb(new_role))
        except Exception:
            pass

        bot.answer_callback_query(
            call.id,
            f"Роль оновлено: {'Сотник 🛡' if new_role == 'sotnyk' else 'Звичайний мешканець 👤'}",
            show_alert=True,
        )
        _render_sotnyk_menu(bot, call.message.chat.id, call.message.message_id)

        # ==================== РЕЗЕРВНА КОПІЯ БАЗИ ДАНИХ ====================

    @bot.callback_query_handler(func=lambda c: c.data == "adm:db_backup")
    def cb_admin_db_backup(call: CallbackQuery, data: dict):
            if not _is_admin(data["db_user"]["role"]):
                _deny(bot, call)
                return

            if not os.path.exists(DB_PATH):
                bot.answer_callback_query(
                    call.id,
                    f"❌ Файл бази даних не знайдено: {DB_PATH}",
                    show_alert=True,
                )
                return

            # Надсилаємо в особисті повідомлення з ботом, щоб база не потрапила в груповий чат
            target_chat_id = call.from_user.id
            now = datetime.now(tz)
            backup_filename = f"coliving_backup_{now.strftime('%Y-%m-%d_%H-%M')}.db"

            try:
                bot.send_chat_action(target_chat_id, "upload_document")
                with tempfile.TemporaryDirectory() as tmp_dir:
                    backup_path = os.path.join(tmp_dir, backup_filename)
                    src_conn = sqlite3.connect(DB_PATH)
                    dst_conn = sqlite3.connect(backup_path)
                    try:
                        src_conn.backup(dst_conn)
                        users_cnt = dst_conn.execute(
                            "SELECT COUNT(*) FROM users WHERE is_active = 1"
                        ).fetchone()[0]
                        duty_cnt = dst_conn.execute(
                            "SELECT COUNT(*) FROM duty_schedule WHERE in_sheet = 1"
                        ).fetchone()[0]
                        payments_cnt = dst_conn.execute(
                            "SELECT COUNT(*) FROM payments"
                        ).fetchone()[0]
                        info_cnt = dst_conn.execute(
                            "SELECT COUNT(*) FROM info_sections"
                        ).fetchone()[0]
                    finally:
                        dst_conn.close()
                        src_conn.close()

                    size_str = _format_size(os.path.getsize(backup_path))
                    caption = (
                        f"💾 <b>Резервна копія бази даних</b>\n\n"
                        f"🕒 <b>Час:</b> {now.strftime('%d.%m.%Y %H:%M:%S')}\n"
                        f"📦 <b>Розмір:</b> {size_str}\n"
                        f"📊 <b>У базі:</b> {users_cnt} мешканців · "
                        f"{duty_cnt} днів чергувань · {payments_cnt} записів оплат · {info_cnt} розд. інфо"
                    )

                    with open(backup_path, "rb") as doc:
                        bot.send_document(
                            target_chat_id,
                            doc,
                            caption=caption,
                            parse_mode="HTML",
                            timeout=30,
                        )

                if call.message.chat.id != target_chat_id:
                    bot.answer_callback_query(call.id, "✅ Базу надіслано тобі в особисті повідомлення.")
                else:
                    bot.answer_callback_query(call.id, "✅ Базу даних надіслано!")
            except Exception as e:
                logger.error(f"Помилка створення/відправки бекапу БД: {e}")
                bot.answer_callback_query(
                    call.id,
                    f"❌ Не вдалося надіслати базу: {str(e)[:150]}",
                    show_alert=True,
                )


# ==================== STEP HANDLERS ====================

def _process_info_new_title(message: Message, bot: TeleBot):
    if check_step_cancel(bot, message):
        return
    if not message.text:
        return
    title = message.text.strip()
    msg = bot.send_message(
        message.chat.id,
        f"Тепер введи <b>текст</b> для розділу «{esc(title)}» (або /cancel для скасування):",
        parse_mode="HTML",
    )
    bot.register_next_step_handler(msg, _process_info_new_content, bot, title)


def _process_info_new_content(message: Message, bot: TeleBot, title: str):
    if check_step_cancel(bot, message):
        return
    if not message.text:
        return
    repo.create_info_section(title, message.text.strip())
    bot.send_message(message.chat.id, f"✅ Розділ «<b>{esc(title)}</b>» створено!", parse_mode="HTML")


def _process_info_update_content(message: Message, bot: TeleBot, sec_id: int, title: str):
    if check_step_cancel(bot, message):
        return
    if not message.text:
        return
    repo.update_info_section(sec_id, title, message.text.strip())
    bot.send_message(message.chat.id, f"✅ Розділ «<b>{esc(title)}</b>» оновлено!", parse_mode="HTML")


def _process_add_user_input(message: Message, bot: TeleBot):
    if check_step_cancel(bot, message):
        return
    if not message.text:
        return
    parts = message.text.strip().split()
    if len(parts) < 3:
        bot.send_message(
            message.chat.id,
            "⚠️ Недостатньо даних. Формат: <code>TelegramID Ім'я Прізвище [@username]</code>",
            parse_mode="HTML",
        )
        return

    try:
        tg_id = int(parts[0])
    except ValueError:
        bot.send_message(message.chat.id, "⚠️ TelegramID має бути числом.")
        return

    first_name = parts[1]
    last_name = parts[2]
    username = parts[3] if len(parts) >= 4 else None

    repo.add_or_reactivate_user(tg_id, first_name, last_name, username)
    bot.send_message(
        message.chat.id,
        f"✅ Мешканця <b>{esc(last_name)} {esc(first_name[0])}.</b> (<code>{tg_id}</code>) додано до білого списку!",
        parse_mode="HTML",
    )