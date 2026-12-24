import logging
from datetime import timedelta
from telebot import TeleBot
from telebot.types import Message, CallbackQuery
from database import repository as repo
from services import duty_service, sheets_sync
from services.duty_service import format_user_short, format_block_ua, is_block_current
from keyboards.reply import BTN_DUTY
from keyboards import inline
from handlers.utils import esc, safe_edit_message

logger = logging.getLogger(__name__)


def _build_today_duty_text() -> str:
    today_str = duty_service.get_today_str()
    today_duty = repo.get_duty_by_date(today_str)

    if not today_duty:
        return "🧹 <b>Чергування</b>\n\nНа сьогодні в актуальній таблиці чергувань немає."

    b_range = format_block_ua(today_duty["block_start"], today_duty["block_end"])
    uname = f" (@{esc(today_duty['username'])})" if today_duty.get("username") else ""
    note = f"\n<i>{esc(today_duty['note'])}</i>" if today_duty.get("note") else ""

    return (
        f"🧹 <b>Зараз чергує (зміна {b_range}):</b>\n"
        f"👤 <b>{esc(format_user_short(today_duty))}</b>{uname}{note}\n\n"
        "Обери дію нижче:"
    )


def register_duty_handlers(bot: TeleBot) -> None:
    @bot.message_handler(func=lambda m: m.text == BTN_DUTY)
    def handle_duty_menu(message: Message, data: dict):
        bot.clear_step_handler_by_chat_id(message.chat.id)
        bot.send_message(
            message.chat.id,
            _build_today_duty_text(),
            parse_mode="HTML",
            reply_markup=inline.duty_menu_kb(),
        )

    @bot.callback_query_handler(func=lambda c: c.data == "duty:back")
    def cb_duty_back(call: CallbackQuery, data: dict):
        safe_edit_message(
            bot,
            _build_today_duty_text(),
            call.message.chat.id,
            call.message.message_id,
            reply_markup=inline.duty_menu_kb(),
        )
        bot.answer_callback_query(call.id)

    @bot.callback_query_handler(func=lambda c: c.data == "duty:table")
    def cb_duty_table(call: CallbackQuery, data: dict):
        today_str = duty_service.get_today_str()
        blocks = repo.get_duty_blocks_from_date(today_str, limit=15)

        if not blocks:
            text = "📅 У таблиці поки немає найближчих або майбутніх чергувань."
        else:
            lines = ["📅 <b>Найближчі чергування:</b>\n"]
            for b in blocks:
                b_range = format_block_ua(b["block_start"], b["block_end"])
                prefix = "👉 " if is_block_current(b["block_start"], b["block_end"]) else "• "
                note = f" <i>({esc(b['note'])})</i>" if b.get("note") else ""
                lines.append(f"{prefix}<code>{b_range}</code> — <b>{esc(format_user_short(b))}</b>{note}")
            text = "\n".join(lines)

        safe_edit_message(
            bot,
            text,
            call.message.chat.id,
            call.message.message_id,
            reply_markup=inline.duty_menu_kb(),
        )
        bot.answer_callback_query(call.id)

    @bot.callback_query_handler(func=lambda c: c.data == "duty:history")
    def cb_duty_history(call: CallbackQuery, data: dict):
        blocks = repo.get_all_duty_blocks()
        if not blocks:
            bot.answer_callback_query(call.id, "В актуальній таблиці немає записів.", show_alert=True)
            return

        lines = ["📜 <b>Графік чергувань із таблиці:</b>\n"]
        for b in blocks:
            b_range = format_block_ua(b["block_start"], b["block_end"])
            prefix = "👉 " if is_block_current(b["block_start"], b["block_end"]) else "• "
            note = f" <i>({esc(b['note'])})</i>" if b.get("note") else ""
            lines.append(f"{prefix}<code>{b_range}</code> — <b>{esc(format_user_short(b))}</b>{note}")

        chunks = []
        current = ""
        for line in lines:
            if len(current) + len(line) + 1 > 3800:
                chunks.append(current)
                current = line
            else:
                current = f"{current}\n{line}" if current else line
        if current:
            chunks.append(current)

        if len(chunks) == 1:
            safe_edit_message(
                bot,
                chunks[0],
                call.message.chat.id,
                call.message.message_id,
                reply_markup=inline.duty_menu_kb(),
            )
        else:
            safe_edit_message(bot, chunks[0], call.message.chat.id, call.message.message_id)
            for idx, chunk in enumerate(chunks[1:], start=1):
                kb = inline.duty_menu_kb() if idx == len(chunks) - 1 else None
                bot.send_message(call.message.chat.id, chunk, parse_mode="HTML", reply_markup=kb)

        bot.answer_callback_query(call.id)

    @bot.callback_query_handler(func=lambda c: c.data == "duty:my")
    def cb_duty_my(call: CallbackQuery, data: dict):
        user = data["db_user"]
        today_str = duty_service.get_today_str()
        my_blocks = repo.get_user_upcoming_duty_blocks(user["telegram_id"], today_str, limit=6)

        if not my_blocks:
            text = "⏳ В актуальній таблиці немає твоїх запланованих чергувань."
        else:
            lines = ["⏳ <b>Твої найближчі зміни:</b>\n"]
            for b in my_blocks:
                b_range = format_block_ua(b["block_start"], b["block_end"])
                now_tag = " — <b>ЗАРАЗ</b>" if is_block_current(b["block_start"], b["block_end"]) else ""
                note = f" <i>({esc(b['note'])})</i>" if b.get("note") else ""
                lines.append(f"• <code>{b_range}</code>{now_tag}{note}")
            text = "\n".join(lines)

        safe_edit_message(
            bot,
            text,
            call.message.chat.id,
            call.message.message_id,
            reply_markup=inline.duty_menu_kb(),
        )
        bot.answer_callback_query(call.id)

    # --- Крок 1 обміну ---
    @bot.callback_query_handler(func=lambda c: c.data == "duty:swap_start")
    def cb_swap_start(call: CallbackQuery, data: dict):
        user = data["db_user"]
        tomorrow_str = (duty_service.get_today() + timedelta(days=1)).strftime("%Y-%m-%d")
        my_blocks = repo.get_user_upcoming_blocks(user["telegram_id"], tomorrow_str, limit=6)

        if not my_blocks:
            bot.answer_callback_query(call.id, "У тебе немає майбутніх змін для обміну.", show_alert=True)
            return

        safe_edit_message(
            bot,
            "🔄 <b>Обмін чергуванням (Крок 1/3)</b>\n\nОбери <b>свою</b> зміну, яку хочеш віддати:",
            call.message.chat.id,
            call.message.message_id,
            reply_markup=inline.swap_my_blocks_kb(my_blocks),
        )
        bot.answer_callback_query(call.id)

    # --- Крок 2 обміну ---
    @bot.callback_query_handler(func=lambda c: c.data.startswith("swap_my:"))
    def cb_swap_pick_user(call: CallbackQuery, data: dict):
        my_block = call.data.split(":")[1]
        d = repo.get_duty_by_date(my_block)
        if not d:
            bot.answer_callback_query(call.id, "Ця зміна вже неактуальна.", show_alert=True)
            return

        user = data["db_user"]
        others = [u for u in repo.get_all_active_users() if u["telegram_id"] != user["telegram_id"]]

        safe_edit_message(
            bot,
            f"🔄 <b>Обмін чергуванням (Крок 2/3)</b>\n"
            f"Твоя зміна: <b>{format_block_ua(d['block_start'], d['block_end'])}</b>\n\n"
            "Обери мешканця, з яким хочеш помінятися:",
            call.message.chat.id,
            call.message.message_id,
            reply_markup=inline.swap_target_users_kb(others, my_block),
        )
        bot.answer_callback_query(call.id)

    # --- Крок 3 обміну ---
    @bot.callback_query_handler(func=lambda c: c.data.startswith("swap_user:"))
    def cb_swap_pick_target_block(call: CallbackQuery, data: dict):
        _, my_block, target_id_str = call.data.split(":")
        target_id = int(target_id_str)
        target_user = repo.get_user(target_id)
        d1 = repo.get_duty_by_date(my_block)
        if not target_user or not d1:
            bot.answer_callback_query(call.id, "Дані зміни застаріли.", show_alert=True)
            return

        tomorrow_str = (duty_service.get_today() + timedelta(days=1)).strftime("%Y-%m-%d")
        target_blocks = repo.get_user_upcoming_blocks(target_id, tomorrow_str, limit=6)
        if not target_blocks:
            bot.answer_callback_query(call.id, "У цього мешканця немає запланованих майбутніх змін.", show_alert=True)
            return

        safe_edit_message(
            bot,
            f"🔄 <b>Обмін чергуванням (Крок 3/3)</b>\n"
            f"Твоя зміна: <b>{format_block_ua(d1['block_start'], d1['block_end'])}</b>\n"
            f"Мешканець: <b>{esc(format_user_short(target_user))}</b>\n\n"
            "Обери зміну цього мешканця, яку забереш собі:",
            call.message.chat.id,
            call.message.message_id,
            reply_markup=inline.swap_target_blocks_kb(target_blocks, my_block, target_id),
        )
        bot.answer_callback_query(call.id)

    # --- Відправка запиту ---
    @bot.callback_query_handler(func=lambda c: c.data.startswith("swap_req:"))
    def cb_swap_send_request(call: CallbackQuery, data: dict):
        _, my_block, target_id_str, target_block = call.data.split(":")
        target_id = int(target_id_str)
        requester = data["db_user"]
        target_user = repo.get_user(target_id)
        d1 = repo.get_duty_by_date(my_block)
        d2 = repo.get_duty_by_date(target_block)
        if not target_user or not d1 or not d2:
            bot.answer_callback_query(call.id, "Одна зі змін уже неактуальна.", show_alert=True)
            return

        req_text = (
            f"🔄 <b>Запит на обмін змінами!</b>\n\n"
            f"<b>{esc(format_user_short(requester))}</b> пропонує помінятися чергуваннями:\n"
            f"• Забере твою зміну: <b>{format_block_ua(d2['block_start'], d2['block_end'])}</b>\n"
            f"• Ти чергуватимеш замість: <b>{format_block_ua(d1['block_start'], d1['block_end'])}</b>\n\n"
            "Підтверджуєш обмін?"
        )

        try:
            bot.send_message(
                target_id,
                req_text,
                parse_mode="HTML",
                reply_markup=inline.swap_confirm_kb(requester["telegram_id"], my_block, target_block),
            )
            safe_edit_message(
                bot,
                f"✅ Запит на обмін надіслано мешканцю <b>{esc(format_user_short(target_user))}</b>.\n"
                "Очікуй на підтвердження!",
                call.message.chat.id,
                call.message.message_id,
                reply_markup=inline.duty_menu_kb(),
            )
            bot.answer_callback_query(call.id)
        except Exception:
            bot.answer_callback_query(
                call.id,
                "Не вдалося надіслати повідомлення цьому користувачу (можливо, він ще не запустив бота).",
                show_alert=True,
            )

    # --- Підтвердження обміну (спочатку Google Таблиця, потім БД) ---
    @bot.callback_query_handler(func=lambda c: c.data.startswith("swap_ok:"))
    def cb_swap_approve(call: CallbackQuery, data: dict):
        _, req_id_str, req_block, target_block = call.data.split(":")
        req_id = int(req_id_str)
        target_user = data["db_user"]

        d1 = repo.get_duty_by_date(req_block)
        d2 = repo.get_duty_by_date(target_block)
        if (
            not d1
            or not d2
            or req_block == target_block
            or d1["user_id"] != req_id
            or d2["user_id"] != target_user["telegram_id"]
        ):
            safe_edit_message(
                bot,
                "⚠️ Цей запит на обмін вже неактуальний (графік змінився).",
                call.message.chat.id,
                call.message.message_id,
            )
            bot.answer_callback_query(call.id)
            return

        try:
            note1, note2 = sheets_sync.push_swap_to_sheet(
                req_block, target_user["telegram_id"], target_block, req_id
            )
        except Exception as e:
            logger.error(f"Помилка запису обміну в Google Таблицю: {e}")
            bot.answer_callback_query(
                call.id,
                f"❌ Не вдалося записати обмін у Google Таблицю. Спробуй пізніше.\n({e})",
                show_alert=True,
            )
            return

        repo.update_block_owner(req_block, target_user["telegram_id"], note1)
        repo.update_block_owner(target_block, req_id, note2)

        b1_fmt = format_block_ua(d1["block_start"], d1["block_end"])
        b2_fmt = format_block_ua(d2["block_start"], d2["block_end"])

        safe_edit_message(
            bot,
            f"✅ <b>Обмін підтверджено та записано в таблицю!</b>\n"
            f"Тепер твоя зміна: <b>{b1_fmt}</b>.",
            call.message.chat.id,
            call.message.message_id,
        )
        try:
            bot.send_message(
                req_id,
                f"✅ <b>{esc(format_user_short(target_user))}</b> підтвердив(ла) обмін (таблицю оновлено)!\n"
                f"Тепер твоя зміна: <b>{b2_fmt}</b>.",
                parse_mode="HTML",
            )
        except Exception as e:
            logger.warning(f"Не вдалося сповістити ініціатора обміну {req_id}: {e}")

        bot.answer_callback_query(call.id, "Обмін виконано!")

    @bot.callback_query_handler(func=lambda c: c.data.startswith("swap_no:"))
    def cb_swap_decline(call: CallbackQuery, data: dict):
        _, req_id_str, req_block, target_block = call.data.split(":")
        req_id = int(req_id_str)
        target_user = data["db_user"]
        d1 = repo.get_duty_by_date(req_block)
        d2 = repo.get_duty_by_date(target_block)
        b1_fmt = format_block_ua(d1["block_start"], d1["block_end"]) if d1 else req_block
        b2_fmt = format_block_ua(d2["block_start"], d2["block_end"]) if d2 else target_block

        safe_edit_message(
            bot,
            "❌ Ти відхилив(ла) запит на обмін змінами.",
            call.message.chat.id,
            call.message.message_id,
        )
        try:
            bot.send_message(
                req_id,
                f"❌ <b>{esc(format_user_short(target_user))}</b> відхилив(ла) запит на обмін "
                f"({b1_fmt} ↔ {b2_fmt}).",
                parse_mode="HTML",
            )
        except Exception as e:
            logger.warning(f"Не вдалося сповістити ініціатора відхилення {req_id}: {e}")

        bot.answer_callback_query(call.id)