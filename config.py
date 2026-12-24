import os
from dotenv import load_dotenv

load_dotenv()



BOT_TOKEN = os.getenv("BOT_TOKEN")
SUPERADMIN_ID = int(os.getenv("SUPERADMIN_ID", 0))
SUPERADMIN_FIRST_NAME = os.getenv("SUPERADMIN_FIRST_NAME", "Admin")
SUPERADMIN_LAST_NAME = os.getenv("SUPERADMIN_LAST_NAME", "Super")
TIMEZONE = os.getenv("TIMEZONE", "Europe/Kyiv")
DB_PATH = os.getenv("DB_PATH", "coliving.db")
DEFAULT_LAST_BLOCK_DAYS = 3

GOOGLE_SHEET_ID = os.getenv("GOOGLE_SHEET_ID", "").strip()
GOOGLE_CREDENTIALS_PATH = os.getenv("GOOGLE_CREDENTIALS_PATH", "google_credentials.json").strip()
PAYMENTS_SHEET_URL = os.getenv("PAYMENTS_SHEET_URL", "").strip()

ECOFLOW_ACCESS_KEY = os.getenv("ECOFLOW_ACCESS_KEY_PUBLIC", "").strip()
ECOFLOW_SECRET_KEY = os.getenv("ECOFLOW_ACCESS_KEY_PRIVATE", "").strip()
ECOFLOW_SN = os.getenv("ECOFLOW_SERIAL_NUMBER", "").strip()
ECOFLOW_HOST = os.getenv("ECOFLOW_HOST", "").strip() or "https://api.ecoflow.com"

if not all([
    BOT_TOKEN, SUPERADMIN_ID, SUPERADMIN_FIRST_NAME, SUPERADMIN_LAST_NAME,
    TIMEZONE, DB_PATH, GOOGLE_SHEET_ID, GOOGLE_CREDENTIALS_PATH, PAYMENTS_SHEET_URL,
    ECOFLOW_ACCESS_KEY, ECOFLOW_SECRET_KEY, ECOFLOW_SN, ECOFLOW_HOST]):
    raise ValueError("Помилка: не всі параметри наявні у файлі .env")