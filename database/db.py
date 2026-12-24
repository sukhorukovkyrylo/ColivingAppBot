import sqlite3
from config import DB_PATH, SUPERADMIN_ID, SUPERADMIN_FIRST_NAME, SUPERADMIN_LAST_NAME


def get_connection() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def init_db() -> None:
    conn = get_connection()
    with conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS users (
                telegram_id INTEGER PRIMARY KEY,
                username TEXT,
                first_name TEXT NOT NULL,
                last_name TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'user',
                duty_order INTEGER,
                study_program TEXT,
                birthday TEXT,
                contacts TEXT,
                bank_cards TEXT,
                is_active INTEGER NOT NULL DEFAULT 1
            );
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS duty_schedule (
                duty_date TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL,
                note TEXT,
                block_start TEXT,
                block_end TEXT,
                in_sheet INTEGER NOT NULL DEFAULT 1,
                FOREIGN KEY (user_id) REFERENCES users(telegram_id)
            );
        """)

        # Безпечні міграції для вже існуючої бази coliving.db
        cols = [r["name"] for r in conn.execute("PRAGMA table_info(duty_schedule)").fetchall()]
        if "block_start" not in cols:
            conn.execute("ALTER TABLE duty_schedule ADD COLUMN block_start TEXT;")
        if "block_end" not in cols:
            conn.execute("ALTER TABLE duty_schedule ADD COLUMN block_end TEXT;")
        if "in_sheet" not in cols:
            conn.execute("ALTER TABLE duty_schedule ADD COLUMN in_sheet INTEGER NOT NULL DEFAULT 1;")

        conn.execute("""
            CREATE TABLE IF NOT EXISTS payments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                month_key TEXT NOT NULL,
                is_paid INTEGER NOT NULL DEFAULT 0,
                paid_at TEXT,
                UNIQUE(user_id, month_key),
                FOREIGN KEY (user_id) REFERENCES users(telegram_id)
            );
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS info_sections (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                content TEXT NOT NULL
            );
        """)

        cur = conn.execute("SELECT telegram_id FROM users WHERE telegram_id = ?", (SUPERADMIN_ID,))
        if not cur.fetchone():
            conn.execute("""
                INSERT INTO users (telegram_id, first_name, last_name, role, duty_order, is_active)
                VALUES (?, ?, ?, 'superadmin', 1, 1)
            """, (SUPERADMIN_ID, SUPERADMIN_FIRST_NAME, SUPERADMIN_LAST_NAME))

        cur_info = conn.execute("SELECT COUNT(*) as cnt FROM info_sections")
        if cur_info.fetchone()["cnt"] == 0:
            conn.execute("""
                INSERT INTO info_sections (title, content)
                VALUES ('💳 Реквізити для вкладки', 'Тут сотник або адмін може вказати номер картки/банки та суму щомісячної вкладки.')
            """)
    conn.close()