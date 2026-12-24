from datetime import datetime
import logging
import pytz
from telebot import TeleBot
from telebot.types import Message, CallbackQuery
from config import (
    ECOFLOW_ACCESS_KEY,
    ECOFLOW_SECRET_KEY,
    ECOFLOW_SN,
    ECOFLOW_HOST,
    TIMEZONE,
)
from services.ecoflow import EcoFlowClient, EcoFlowStatus
from keyboards.reply import BTN_POWER
from keyboards import inline
from handlers.utils import esc, safe_edit_message

logger = logging.getLogger(__name__)
tz = pytz.timezone(TIMEZONE)


def _get_ecoflow_status() -> EcoFlowStatus:
    if not (ECOFLOW_ACCESS_KEY and ECOFLOW_SECRET_KEY and ECOFLOW_SN):
        raise ValueError("Ключі EcoFlow API не налаштовані у .env")
    client = EcoFlowClient(
        access_key=ECOFLOW_ACCESS_KEY,
        secret_key=ECOFLOW_SECRET_KEY,
        sn=ECOFLOW_SN,
        host=ECOFLOW_HOST,
    )
    return client.get_status()


def _now_time_str() -> str:
    return datetime.now(tz).strftime("%H:%M:%S")


def _format_grid_message(status: EcoFlowStatus) -> str:
    if status.has_grid_power:
        header = "💡 <b>Світло Є!</b>"
        details = f"🔌 Напруга в мережі: <b>{status.grid_voltage} В</b>"
    else:
        header = "🕯 <b>Світла НЕМАЄ</b>"
        details = "🔌 Живлення від міської мережі відсутнє (0 В)"

    return (
        f"{header}\n\n"
        f"{details}\n"
        f"🔋 Заряд EcoFlow: <b>{status.soc:.0f}%</b>\n\n"
        f"🕒 <i>Оновлено о {_now_time_str()}</i>"
    )


def _format_ecoflow_details(status: EcoFlowStatus) -> str:
    grid_str = f"💡 Є ({status.grid_voltage} В)" if status.has_grid_power else "🕯 Немає (0 В)"
    ac_out_str = f"увімкнено ({status.ac_out_voltage} В)" if status.ac_enabled else "вимкнено"

    lines = [
        "🔋 <b>Детальний стан EcoFlow</b>\n",
        f"⚡ <b>Мережа 220 В:</b> {grid_str}",
        f"🔋 <b>Заряд батареї:</b> {status.soc:.1f}% (ліміти: {status.min_discharge_soc}% – {status.max_charge_soc}%)",
        f"⚙️ <b>Режим роботи:</b> {esc(status.state)}",
        f"⏳ <b>Залишок часу:</b> {esc(status.remain_time_formatted)}",
        f"📥 <b>Вхідна потужність:</b> {status.watts_in} Вт (від мережі: {status.ac_in_watts} Вт)",
        f"📤 <b>Вихідна потужність:</b> {status.watts_out} Вт (розетки 220 В: {status.ac_out_watts} Вт)",
        f"🔌 <b>Інвертор 220 В:</b> {ac_out_str}",
        f"🌡 <b>Температура:</b> батарея {status.battery_temp}°C | інвертор {status.inverter_temp}°C",
        f"🩺 <b>Здоров'я батареї (SOH):</b> {status.soh}% (циклів: {status.cycles})",
    ]

    if status.has_errors:
        err_list = ", ".join(f"{k}={v}" for k, v in status.errors.items())
        lines.append(f"⚠️ <b>Помилки:</b> <code>{esc(err_list)}</code>")

    lines.append(f"\n🕒 <i>Оновлено о {_now_time_str()}</i>")
    return "\n".join(lines)


def register_power_handlers(bot: TeleBot) -> None:
    @bot.message_handler(func=lambda m: m.text == BTN_POWER)
    def handle_power_check(message: Message, data: dict):
        bot.clear_step_handler_by_chat_id(message.chat.id)
        bot.send_chat_action(message.chat.id, "typing")
        try:
            status = _get_ecoflow_status()
            bot.send_message(
                message.chat.id,
                _format_grid_message(status),
                parse_mode="HTML",
                reply_markup=inline.power_status_kb(),
            )
        except Exception as e:
            logger.error(f"Помилка отримання статусу EcoFlow: {e}")
            bot.send_message(
                message.chat.id,
                f"⚠️ Не вдалося перевірити стан електромережі та EcoFlow:\n<code>{esc(e)}</code>",
                parse_mode="HTML",
            )

    @bot.callback_query_handler(func=lambda c: c.data == "power:refresh")
    def cb_power_refresh(call: CallbackQuery, data: dict):
        try:
            status = _get_ecoflow_status()
            safe_edit_message(
                bot,
                _format_grid_message(status),
                call.message.chat.id,
                call.message.message_id,
                reply_markup=inline.power_status_kb(),
            )
            bot.answer_callback_query(call.id, "Дані оновлено")
        except Exception as e:
            logger.error(f"Помилка оновлення статусу світла: {e}")
            bot.answer_callback_query(call.id, f"Помилка: {e}", show_alert=True)

    @bot.callback_query_handler(func=lambda c: c.data == "power:ecoflow")
    def cb_power_ecoflow(call: CallbackQuery, data: dict):
        try:
            status = _get_ecoflow_status()
            safe_edit_message(
                bot,
                _format_ecoflow_details(status),
                call.message.chat.id,
                call.message.message_id,
                reply_markup=inline.ecoflow_details_kb(),
            )
            bot.answer_callback_query(call.id, "Стан EcoFlow оновлено")
        except Exception as e:
            logger.error(f"Помилка отримання деталей EcoFlow: {e}")
            bot.answer_callback_query(call.id, f"Помилка: {e}", show_alert=True)