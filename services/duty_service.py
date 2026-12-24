from datetime import datetime, date, timedelta
from typing import Optional
import pytz
from config import TIMEZONE, DEFAULT_LAST_BLOCK_DAYS

tz = pytz.timezone(TIMEZONE)

UA_WEEKDAYS = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Нд"]


def get_today() -> date:
    return datetime.now(tz).date()


def get_today_str() -> str:
    return get_today().strftime("%Y-%m-%d")


def get_current_month_key() -> str:
    return datetime.now(tz).strftime("%Y-%m")


def format_user_short(user: dict) -> str:
    last_name = (user.get("last_name") or "").strip()
    first_name = (user.get("first_name") or "").strip()
    if first_name:
        return f"{last_name} {first_name[0]}."
    return last_name


def format_date_ua(date_str: str) -> str:
    dt = datetime.strptime(date_str, "%Y-%m-%d").date()
    wd = UA_WEEKDAYS[dt.weekday()]
    return f"{dt.strftime('%d.%m')} ({wd})"


def format_block_ua(block_start_str: str, block_end_str: Optional[str] = None) -> str:
    start_dt = datetime.strptime(block_start_str, "%Y-%m-%d").date()
    if block_end_str:
        end_dt = datetime.strptime(block_end_str, "%Y-%m-%d").date()
    else:
        end_dt = start_dt + timedelta(days=DEFAULT_LAST_BLOCK_DAYS - 1)
    if start_dt == end_dt:
        return start_dt.strftime("%d.%m")
    return f"{start_dt.strftime('%d.%m')} – {end_dt.strftime('%d.%m')}"


def is_block_current(block_start_str: str, block_end_str: Optional[str] = None) -> bool:
    today = get_today()
    start_dt = datetime.strptime(block_start_str, "%Y-%m-%d").date()
    if block_end_str:
        end_dt = datetime.strptime(block_end_str, "%Y-%m-%d").date()
    else:
        end_dt = start_dt + timedelta(days=DEFAULT_LAST_BLOCK_DAYS - 1)
    return start_dt <= today <= end_dt