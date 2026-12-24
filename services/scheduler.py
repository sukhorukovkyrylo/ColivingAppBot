import logging
import pytz
from apscheduler.schedulers.background import BackgroundScheduler
from telebot import TeleBot
from config import TIMEZONE
from database import repository as repo
from services import duty_service, sheets_sync
from handlers.utils import esc

logger = logging.getLogger(__name__)
tz = pytz.timezone(TIMEZONE)


def _sync_all_sheets_job() -> None:
    try:
        duty_count = sheets_sync.pull_from_sheet_to_db()
        if duty_count:
            logger.info(f"Автосинхронізація чергувань: оновлено {duty_count} змін.")
    except Exception as e:
        logger.error(f"Помилка автосинхронізації чергувань: {e}")

    try:
        pay_months = sheets_sync.pull_payments_from_sheet_to_db()
        if pay_months:
            logger.info(f"Автосинхронізація вкладки: оновлено {pay_months} місяців.")
    except Exception as e:
        logger.error(f"Помилка автосинхронізації вкладки: {e}")


def _send_duty_reminder(bot: TeleBot, period: str) -> None:
    today_str = duty_service.get_today_str()
    duty = repo.get_duty_by_date(today_str)
    if not duty:
        logger.info(f"Немає актуального чергування на {today_str} — нагадування пропущено.")
        return

    note_part = f" ({esc(duty['note'])})" if duty.get("note") else ""
    if period == "morning":
        text = (
            f"☀️ <b>Доброго ранку, {esc(duty['first_name'])}!</b>\n\n"
            f"Нагадую, що сьогодні (<b>{duty_service.format_date_ua(today_str)}</b>) "
            f"твоє чергування по колівінгу{note_part}."
        )
    else:
        text = (
            f"🌙 <b>Вечірнє нагадування, {esc(duty['first_name'])}!</b>\n\n"
            f"Перевір, будь ласка, чи все прибрано та закрито за твоє сьогоднішнє чергування{note_part}."
        )

    try:
        bot.send_message(duty["user_id"], text, parse_mode="HTML")
    except Exception as e:
        logger.error(f"Не вдалося надіслати нагадування про чергування {duty['user_id']}: {e}")


def _send_payment_reminders(bot: TeleBot) -> None:
    month_key = duty_service.get_current_month_key()
    unpaid_users = repo.get_unpaid_users(month_key)
    if not unpaid_users:
        return

    sections = repo.get_all_info_sections()
    requisites_text = ""
    for sec in sections:
        if "реквізит" in sec["title"].lower() or "вкладк" in sec["title"].lower():
            requisites_text = f"\n\n<b>{esc(sec['title'])}:</b>\n{esc(sec['content'])}"
            break

    for user in unpaid_users:
        text = (
            f"💰 <b>Нагадування про вкладку ({month_key})</b>\n\n"
            f"Привіт, {esc(user['first_name'])}! За цей місяць твоя оплата ще не відмічена в таблиці."
            f"{requisites_text}"
        )
        try:
            bot.send_message(user["telegram_id"], text, parse_mode="HTML")
        except Exception as e:
            logger.error(f"Не вдалося надіслати нагадування про оплату {user['telegram_id']}: {e}")


def start_scheduler(bot: TeleBot) -> BackgroundScheduler:
    scheduler = BackgroundScheduler(timezone=tz)

    # Кожні 2 години (та за 10 хв до нагадувань о 10:00, 12:00 і 20:00)
    scheduler.add_job(
        _sync_all_sheets_job,
        trigger="cron",
        hour="1,3,5,7,9,11,13,15,17,19,21,23",
        minute=50,
        id="sheets_auto_pull",
    )

    scheduler.add_job(
        _send_duty_reminder,
        trigger="cron",
        hour=10,
        minute=0,
        args=[bot, "morning"],
        id="duty_morning",
    )

    scheduler.add_job(
        _send_payment_reminders,
        trigger="cron",
        hour=12,
        minute=0,
        args=[bot],
        id="payment_reminder",
    )

    scheduler.add_job(
        _send_duty_reminder,
        trigger="cron",
        hour=20,
        minute=0,
        args=[bot, "evening"],
        id="duty_evening",
    )

    scheduler.start()
    return scheduler