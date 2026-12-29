import logging
import telebot
from config import *
from database.db import init_db
from services.sheets_sync import (
    pull_from_sheet_to_db,
    pull_payments_from_sheet_to_db,
    is_duty_sheet_configured,
    is_payments_sheet_configured,
)
from services.scheduler import start_scheduler
from handlers.middlewares import WhitelistMiddleware
from handlers.common import register_common_handlers
from handlers.finance import register_finance_handlers
from handlers.duty import register_duty_handlers
from handlers.dossier import register_dossier_handlers
from handlers.info import register_info_handlers
from handlers.power import register_power_handlers
from handlers.admin import register_admin_handlers
from services.ecoflow import EcoFlowClient
from services.power_monitor import PowerMonitor

ecoflow_client = EcoFlowClient(
    access_key=ECOFLOW_ACCESS_KEY,
    secret_key=ECOFLOW_SECRET_KEY,
    sn=ECOFLOW_SN,
    host=ECOFLOW_HOST,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


def main() -> None:
    init_db()
    logger.info("Базу даних ініціалізовано.")

    if is_duty_sheet_configured():
        try:
            duty_count = pull_from_sheet_to_db()
            logger.info(f"Імпортовано {duty_count} змін із таблиці чергувань.")
        except Exception as e:
            logger.error(f"Не вдалося завантажити чергування при старті: {e}")

    if is_payments_sheet_configured():
        try:
            months_count = pull_payments_from_sheet_to_db()
            logger.info(f"Імпортовано {months_count} місяців із таблиці вкладки.")
        except Exception as e:
            logger.error(f"Не вдалося завантажити вкладку при старті: {e}")

    bot = telebot.TeleBot(BOT_TOKEN, parse_mode="HTML", use_class_middlewares=True)
    bot.setup_middleware(WhitelistMiddleware(bot))

    register_common_handlers(bot)
    register_finance_handlers(bot)
    register_duty_handlers(bot)
    register_dossier_handlers(bot)
    register_info_handlers(bot)
    register_power_handlers(bot)
    register_admin_handlers(bot)

    scheduler = start_scheduler(bot)
    logger.info("Планувальник запущено.")

    power_monitor = PowerMonitor(bot, ecoflow_client)
    power_monitor.start()  # Runs init_power_tables() even if POWER_NOTIFY_ENABLED=false

    logger.info("Бот колівінгу запущено!")
    try:
        bot.infinity_polling(timeout=60, long_polling_timeout=60)
    finally:
        scheduler.shutdown()


if __name__ == "__main__":
    main()