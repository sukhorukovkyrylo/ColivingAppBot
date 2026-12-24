from datetime import datetime
from typing import Optional
import pytz
from config import TIMEZONE
from database.db import get_connection

tz = pytz.timezone(TIMEZONE)


def _now_str() -> str:
    return datetime.now(tz).strftime("%Y-%m-%d %H:%M:%S")


# ==================== USERS & DOSSIER ====================

def get_user(telegram_id: int) -> Optional[dict]:
    conn = get_connection()
    row = conn.execute(
        "SELECT * FROM users WHERE telegram_id = ? AND is_active = 1",
        (telegram_id,)
    ).fetchone()
    conn.close()
    return dict(row) if row else None


def get_all_active_users() -> list[dict]:
    conn = get_connection()
    rows = conn.execute("""
        SELECT * FROM users
        WHERE is_active = 1
        ORDER BY COALESCE(duty_order, 999) ASC, last_name ASC, first_name ASC
    """).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def update_username_if_changed(telegram_id: int, username: Optional[str]) -> None:
    if not username:
        return
    clean_username = username.lstrip("@")
    conn = get_connection()
    with conn:
        conn.execute(
            "UPDATE users SET username = ? WHERE telegram_id = ? AND (username IS NULL OR username != ?)",
            (clean_username, telegram_id, clean_username)
        )
    conn.close()


def add_or_reactivate_user(telegram_id: int, first_name: str, last_name: str, username: Optional[str] = None) -> None:
    clean_username = username.lstrip("@") if username else None
    conn = get_connection()
    with conn:
        max_order_row = conn.execute(
            "SELECT COALESCE(MAX(duty_order), 0) as m FROM users WHERE is_active = 1"
        ).fetchone()
        next_order = max_order_row["m"] + 1

        existing = conn.execute("SELECT telegram_id FROM users WHERE telegram_id = ?", (telegram_id,)).fetchone()
        if existing:
            conn.execute("""
                UPDATE users
                SET first_name = ?, last_name = ?, username = COALESCE(?, username), is_active = 1, duty_order = ?
                WHERE telegram_id = ?
            """, (first_name, last_name, clean_username, next_order, telegram_id))
        else:
            conn.execute("""
                INSERT INTO users (telegram_id, username, first_name, last_name, role, duty_order, is_active)
                VALUES (?, ?, ?, ?, 'user', ?, 1)
            """, (telegram_id, clean_username, first_name, last_name, next_order))
    conn.close()


def deactivate_user(telegram_id: int) -> None:
    conn = get_connection()
    with conn:
        conn.execute("UPDATE users SET is_active = 0, duty_order = NULL WHERE telegram_id = ?", (telegram_id,))
    conn.close()
    normalize_duty_orders()


def set_user_role(telegram_id: int, role: str) -> None:
    conn = get_connection()
    with conn:
        conn.execute("UPDATE users SET role = ? WHERE telegram_id = ?", (role, telegram_id))
    conn.close()


def update_dossier_field(telegram_id: int, field: str, value: Optional[str]) -> None:
    allowed_fields = {"study_program", "birthday", "contacts", "bank_cards"}
    if field not in allowed_fields:
        raise ValueError(f"Недозволене поле: {field}")
    conn = get_connection()
    with conn:
        conn.execute(f"UPDATE users SET {field} = ? WHERE telegram_id = ?", (value, telegram_id))
    conn.close()


def normalize_duty_orders() -> None:
    users = get_all_active_users()
    conn = get_connection()
    with conn:
        for idx, u in enumerate(users, start=1):
            conn.execute("UPDATE users SET duty_order = ? WHERE telegram_id = ?", (idx, u["telegram_id"]))
    conn.close()


def set_single_user_order(telegram_id: int, order: int) -> None:
    conn = get_connection()
    with conn:
        conn.execute("UPDATE users SET duty_order = ? WHERE telegram_id = ?", (order, telegram_id))
    conn.close()


# ==================== PAYMENTS ====================

def get_month_payments_status(month_key: str) -> list[dict]:
    conn = get_connection()
    rows = conn.execute("""
        SELECT
            u.telegram_id,
            u.first_name,
            u.last_name,
            u.username,
            COALESCE(p.is_paid, 0) as is_paid,
            p.paid_at
        FROM users u
        LEFT JOIN payments p ON u.telegram_id = p.user_id AND p.month_key = ?
        WHERE u.is_active = 1
        ORDER BY u.last_name ASC, u.first_name ASC
    """, (month_key,)).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_user_payment(telegram_id: int, month_key: str) -> dict:
    conn = get_connection()
    row = conn.execute(
        "SELECT is_paid, paid_at FROM payments WHERE user_id = ? AND month_key = ?",
        (telegram_id, month_key)
    ).fetchone()
    conn.close()
    if row:
        return dict(row)
    return {"is_paid": 0, "paid_at": None}


def sync_month_payments(month_key: str, statuses: dict[int, int]) -> None:
    """
    Оновлює статуси оплат за month_key зі словника {telegram_id: 0 або 1},
    зберігаючи існуючу дату paid_at для вже оплачених записів.
    """
    conn = get_connection()
    now_str = _now_str()
    with conn:
        for uid, is_paid in statuses.items():
            row = conn.execute(
                "SELECT is_paid, paid_at FROM payments WHERE user_id = ? AND month_key = ?",
                (uid, month_key)
            ).fetchone()
            if is_paid:
                paid_at = row["paid_at"] if (row and row["is_paid"] and row["paid_at"]) else now_str
            else:
                paid_at = None

            conn.execute("""
                INSERT INTO payments (user_id, month_key, is_paid, paid_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(user_id, month_key) DO UPDATE SET
                    is_paid = excluded.is_paid,
                    paid_at = excluded.paid_at
            """, (uid, month_key, int(bool(is_paid)), paid_at))
    conn.close()


def get_unpaid_users(month_key: str) -> list[dict]:
    all_status = get_month_payments_status(month_key)
    return [u for u in all_status if not u["is_paid"]]


# ==================== DUTY SCHEDULE ====================

def replace_sheet_schedule(entries: list[tuple]) -> None:
    """
    Старі записи залишає в БД з in_sheet = 0 (архів),
    а актуальні з таблиці записує з in_sheet = 1.
    entries: [(duty_date, user_id, note, block_start, block_end), ...]
    """
    conn = get_connection()
    with conn:
        conn.execute("UPDATE duty_schedule SET in_sheet = 0")
        conn.executemany("""
            INSERT INTO duty_schedule (duty_date, user_id, note, block_start, block_end, in_sheet)
            VALUES (?, ?, ?, ?, ?, 1)
            ON CONFLICT(duty_date) DO UPDATE SET
                user_id = excluded.user_id,
                note = excluded.note,
                block_start = excluded.block_start,
                block_end = excluded.block_end,
                in_sheet = 1
        """, entries)
    conn.close()


def get_duty_by_date(date_str: str) -> Optional[dict]:
    conn = get_connection()
    row = conn.execute("""
        SELECT
            ds.duty_date, ds.user_id, ds.note,
            COALESCE(ds.block_start, ds.duty_date) AS block_start,
            COALESCE(ds.block_end, ds.duty_date) AS block_end,
            u.first_name, u.last_name, u.username
        FROM duty_schedule ds
        JOIN users u ON ds.user_id = u.telegram_id
        WHERE ds.duty_date = ? AND ds.in_sheet = 1
    """, (date_str,)).fetchone()
    conn.close()
    return dict(row) if row else None


def get_duty_blocks_from_date(today_str: str, limit: int = 15) -> list[dict]:
    conn = get_connection()
    rows = conn.execute("""
        SELECT
            COALESCE(ds.block_start, ds.duty_date) AS block_start,
            MAX(COALESCE(ds.block_end, ds.duty_date)) AS block_end,
            ds.user_id,
            ds.note,
            u.first_name,
            u.last_name,
            u.username
        FROM duty_schedule ds
        JOIN users u ON ds.user_id = u.telegram_id
        WHERE ds.in_sheet = 1 AND ds.duty_date >= ?
        GROUP BY COALESCE(ds.block_start, ds.duty_date)
        ORDER BY block_start ASC
        LIMIT ?
    """, (today_str, limit)).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_all_duty_blocks() -> list[dict]:
    """Повертає лише ті зміни, які зараз присутні в Google Таблиці (in_sheet = 1)."""
    conn = get_connection()
    rows = conn.execute("""
        SELECT
            COALESCE(ds.block_start, ds.duty_date) AS block_start,
            MAX(COALESCE(ds.block_end, ds.duty_date)) AS block_end,
            ds.user_id,
            ds.note,
            u.first_name,
            u.last_name,
            u.username
        FROM duty_schedule ds
        JOIN users u ON ds.user_id = u.telegram_id
        WHERE ds.in_sheet = 1
        GROUP BY COALESCE(ds.block_start, ds.duty_date)
        ORDER BY block_start ASC
    """).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_user_upcoming_duty_blocks(telegram_id: int, today_str: str, limit: int = 6) -> list[dict]:
    conn = get_connection()
    rows = conn.execute("""
        SELECT
            COALESCE(block_start, duty_date) AS block_start,
            MAX(COALESCE(block_end, duty_date)) AS block_end,
            note
        FROM duty_schedule
        WHERE in_sheet = 1 AND user_id = ? AND duty_date >= ?
        GROUP BY COALESCE(block_start, duty_date)
        ORDER BY block_start ASC
        LIMIT ?
    """, (telegram_id, today_str, limit)).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_user_upcoming_blocks(telegram_id: int, tomorrow_str: str, limit: int = 6) -> list[dict]:
    conn = get_connection()
    rows = conn.execute("""
        SELECT
            COALESCE(block_start, duty_date) AS block_start,
            MAX(COALESCE(block_end, duty_date)) AS block_end
        FROM duty_schedule
        WHERE in_sheet = 1 AND user_id = ? AND COALESCE(block_start, duty_date) >= ?
        GROUP BY COALESCE(block_start, duty_date)
        ORDER BY block_start ASC
        LIMIT ?
    """, (telegram_id, tomorrow_str, limit)).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def update_block_owner(block_start: str, new_user_id: int, new_note: Optional[str]) -> None:
    conn = get_connection()
    with conn:
        conn.execute("""
            UPDATE duty_schedule
            SET user_id = ?, note = ?
            WHERE in_sheet = 1 AND COALESCE(block_start, duty_date) = ?
        """, (new_user_id, new_note, block_start))
    conn.close()


# ==================== INFO SECTIONS ====================

def get_all_info_sections() -> list[dict]:
    conn = get_connection()
    rows = conn.execute("SELECT * FROM info_sections ORDER BY id ASC").fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_info_section(section_id: int) -> Optional[dict]:
    conn = get_connection()
    row = conn.execute("SELECT * FROM info_sections WHERE id = ?", (section_id,)).fetchone()
    conn.close()
    return dict(row) if row else None


def create_info_section(title: str, content: str) -> None:
    conn = get_connection()
    with conn:
        conn.execute("INSERT INTO info_sections (title, content) VALUES (?, ?)", (title, content))
    conn.close()


def update_info_section(section_id: int, title: str, content: str) -> None:
    conn = get_connection()
    with conn:
        conn.execute("UPDATE info_sections SET title = ?, content = ? WHERE id = ?", (title, content, section_id))
    conn.close()


def delete_info_section(section_id: int) -> None:
    conn = get_connection()
    with conn:
        conn.execute("DELETE FROM info_sections WHERE id = ?", (section_id,))
    conn.close()