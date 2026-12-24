import csv
import io
import logging
import re
from datetime import datetime, timedelta
from typing import Optional
import gspread
import requests
from config import (
    GOOGLE_SHEET_ID,
    GOOGLE_CREDENTIALS_PATH,
    PAYMENTS_SHEET_URL,
    DEFAULT_LAST_BLOCK_DAYS,
)
from database import repository as repo

logger = logging.getLogger(__name__)

# Підтримує як '05.01.2027', так і '5.01.2027', із необов'язковими дужками
CELL_PATTERN = re.compile(r"^(\d{1,2}\.\d{1,2}\.\d{4})(?:\s*\(([^)]+)\))?$")
# Заголовки місяців у таблиці вкладки: '9.26', '12.26', '1.27', '01.2027'
MONTH_HEADER_PATTERN = re.compile(r"^(\d{1,2})\.(\d{2}|\d{4})$")


def is_duty_sheet_configured() -> bool:
    return bool(GOOGLE_SHEET_ID)


def is_payments_sheet_configured() -> bool:
    return bool(PAYMENTS_SHEET_URL)


def _get_duty_worksheet():
    gc = gspread.service_account(filename=GOOGLE_CREDENTIALS_PATH)
    sh = gc.open_by_key(GOOGLE_SHEET_ID)
    return sh.sheet1


def _parse_date_ua(date_str: str):
    return datetime.strptime(date_str, "%d.%m.%Y").date()


def _match_surname_in_parens(paren_text: str, surname_to_id: dict[str, int]) -> Optional[tuple[int, str]]:
    """
    Шукає прізвище з білого списку в тексті дужок.
    Повертає (telegram_id, оригінальний_ключ_або_прізвище) або None.
    """
    low = paren_text.strip().lower()
    if low in surname_to_id:
        return surname_to_id[low], low

    for surname_low in sorted(surname_to_id.keys(), key=len, reverse=True):
        if re.search(rf"(?<!\w){re.escape(surname_low)}(?!\w)", low):
            return surname_to_id[surname_low], surname_low
    return None


def _build_note_and_owner(
    base_uid: int,
    base_surname: str,
    paren_text: Optional[str],
    surname_to_id: dict[str, int],
) -> tuple[int, Optional[str]]:
    if not paren_text:
        return base_uid, None

    clean_paren = paren_text.strip()
    if not clean_paren:
        return base_uid, None

    match = _match_surname_in_parens(clean_paren, surname_to_id)
    if match:
        override_uid, matched_surname = match
        remaining = re.sub(
            rf"(?<!\w){re.escape(matched_surname)}(?!\w)",
            "",
            clean_paren,
            count=1,
            flags=re.IGNORECASE,
        )
        remaining = re.sub(r"^[\s,;:—–\-/]+|[\s,;:—–\-/]+$", "", remaining)
        remaining = re.sub(r"\s{2,}", " ", remaining)

        if override_uid == base_uid:
            return base_uid, (f"коментар: {remaining}" if remaining else None)
        if remaining:
            return override_uid, f"заміняє {base_surname} — {remaining}"
        return override_uid, f"заміняє {base_surname}"

    return base_uid, f"коментар: {clean_paren}"

def _parse_duty_cells(rows: list[list[str]], surname_to_id: dict[str, int]) -> list[dict]:
    items = []
    for r_idx, row in enumerate(rows[1:], start=2):
        if not row or not row[0].strip():
            continue

        base_surname = row[0].strip()
        base_uid = surname_to_id.get(base_surname.lower())
        if not base_uid:
            logger.warning(f"У таблиці чергувань пропущено прізвище поза білим списком: '{base_surname}'")
            continue

        for c_idx, cell in enumerate(row[1:], start=2):
            cell_text = cell.strip()
            if not cell_text or cell_text in ("-", "—", "–"):
                continue

            match = CELL_PATTERN.match(cell_text)
            if not match:
                continue

            date_str_ua, paren_text = match.groups()
            try:
                start_date = _parse_date_ua(date_str_ua)
            except ValueError:
                continue

            items.append({
                "r_idx": r_idx,
                "c_idx": c_idx,
                "row_order": r_idx - 1,
                "base_uid": base_uid,
                "base_surname": base_surname,
                "date_str_ua": date_str_ua,
                "paren_text": paren_text,
                "start_date": start_date,
                "start_iso": start_date.strftime("%Y-%m-%d"),
            })
    return items


# ==================== DUTY SHEET PULL / PUSH ====================

def pull_from_sheet_to_db() -> int:
    """
    Завантажує графік чергувань із Google Таблиці.
    Тривалість кожної зміни = до наступної дати початку мінус 1 день.
    Старі записи залишаються в SQLite з in_sheet = 0.
    """
    if not is_duty_sheet_configured():
        return 0

    ws = _get_duty_worksheet()
    rows = ws.get_all_values()
    if len(rows) < 2:
        return 0

    users = repo.get_all_active_users()
    surname_to_id = {u["last_name"].strip().lower(): u["telegram_id"] for u in users}

    items = _parse_duty_cells(rows, surname_to_id)
    if not items:
        return 0

    # Оновлюємо порядок мешканців згідно з рядками таблиці
    seen_uids = set()
    for it in items:
        if it["base_uid"] not in seen_uids:
            repo.set_single_user_order(it["base_uid"], it["row_order"])
            seen_uids.add(it["base_uid"])

    items.sort(key=lambda x: x["start_date"])
    entries = []

    for i, it in enumerate(items):
        start_date = it["start_date"]
        if i + 1 < len(items):
            end_date = items[i + 1]["start_date"] - timedelta(days=1)
            if end_date < start_date:
                end_date = start_date
        else:
            end_date = start_date + timedelta(days=DEFAULT_LAST_BLOCK_DAYS - 1)

        actual_uid, note = _build_note_and_owner(
            it["base_uid"], it["base_surname"], it["paren_text"], surname_to_id
        )

        block_start_iso = start_date.strftime("%Y-%m-%d")
        block_end_iso = end_date.strftime("%Y-%m-%d")

        cur = start_date
        while cur <= end_date:
            entries.append((cur.strftime("%Y-%m-%d"), actual_uid, note, block_start_iso, block_end_iso))
            cur += timedelta(days=1)

    repo.replace_sheet_schedule(entries)
    return len(items)


def _format_cell_and_note_for_owner(
    item: dict,
    new_uid: int,
    id_to_surname: dict[int, str],
) -> tuple[str, Optional[str]]:
    if new_uid == item["base_uid"]:
        return item["date_str_ua"], None

    new_surname = id_to_surname[new_uid]
    return f"{item['date_str_ua']} ({new_surname})", f"заміняє {item['base_surname']}"


def push_swap_to_sheet(
    block1_start: str,
    new_uid1: int,
    block2_start: str,
    new_uid2: int,
) -> tuple[Optional[str], Optional[str]]:
    """
    Оновлює одразу 2 клітинки в Google Таблиці при обміні змінами.
    Повертає (note1, note2) для збереження у SQLite.
    """
    if not is_duty_sheet_configured():
        raise RuntimeError("GOOGLE_SHEET_ID не налаштовано у .env")

    ws = _get_duty_worksheet()
    rows = ws.get_all_values()

    users = repo.get_all_active_users()
    surname_to_id = {u["last_name"].strip().lower(): u["telegram_id"] for u in users}
    id_to_surname = {u["telegram_id"]: u["last_name"].strip() for u in users}

    items = _parse_duty_cells(rows, surname_to_id)
    by_start = {it["start_iso"]: it for it in items}

    it1 = by_start.get(block1_start)
    it2 = by_start.get(block2_start)
    if not it1 or not it2:
        raise RuntimeError("Одна зі змін уже відсутня в Google Таблиці. Онови дані.")

    val1, note1 = _format_cell_and_note_for_owner(it1, new_uid1, id_to_surname)
    val2, note2 = _format_cell_and_note_for_owner(it2, new_uid2, id_to_surname)

    updates = [
        {"range": gspread.utils.rowcol_to_a1(it1["r_idx"], it1["c_idx"]), "values": [[val1]]},
        {"range": gspread.utils.rowcol_to_a1(it2["r_idx"], it2["c_idx"]), "values": [[val2]]},
    ]
    ws.batch_update(updates)
    return note1, note2


def push_single_block_to_sheet(block_start: str, new_uid: int) -> Optional[str]:
    """
    Оновлює 1 клітинку в Google Таблиці при заміні чергового адміном.
    Повертає note для збереження у SQLite.
    """
    if not is_duty_sheet_configured():
        raise RuntimeError("GOOGLE_SHEET_ID не налаштовано у .env")

    ws = _get_duty_worksheet()
    rows = ws.get_all_values()

    users = repo.get_all_active_users()
    surname_to_id = {u["last_name"].strip().lower(): u["telegram_id"] for u in users}
    id_to_surname = {u["telegram_id"]: u["last_name"].strip() for u in users}

    items = _parse_duty_cells(rows, surname_to_id)
    it = next((x for x in items if x["start_iso"] == block_start), None)
    if not it:
        raise RuntimeError("Ця зміна вже відсутня в Google Таблиці. Онови дані.")

    val, note = _format_cell_and_note_for_owner(it, new_uid, id_to_surname)
    cell_a1 = gspread.utils.rowcol_to_a1(it["r_idx"], it["c_idx"])
    ws.batch_update([{"range": cell_a1, "values": [[val]]}])
    return note


# ==================== PAYMENTS CSV PULL ====================

def _to_csv_export_url(url_or_id: str) -> str:
    raw = url_or_id.strip()
    if "format=csv" in raw or "output=csv" in raw:
        return raw

    id_match = re.search(r"/spreadsheets/d/([a-zA-Z0-9-_]+)", raw)
    sheet_id = id_match.group(1) if id_match else raw
    gid_match = re.search(r"[#?&]gid=(\d+)", raw)

    export_url = f"https://docs.google.com/spreadsheets/d/{sheet_id}/export?format=csv"
    if gid_match:
        export_url += f"&gid={gid_match.group(1)}"
    return export_url


def _parse_month_header(header: str) -> Optional[str]:
    match = MONTH_HEADER_PATTERN.match(header.strip())
    if not match:
        return None
    month = int(match.group(1))
    year = int(match.group(2))
    if year < 100:
        year += 2000
    if not (1 <= month <= 12):
        return None
    return f"{year:04d}-{month:02d}"


def _parse_positive_number(cell: str) -> Optional[float]:
    if not cell:
        return None
    cleaned = cell.strip().replace("\u00a0", "").replace(" ", "").replace(",", ".")
    if not cleaned or cleaned in ("-", "—", "–"):
        return None
    try:
        val = float(cleaned)
    except ValueError:
        return None
    return val if val > 0 else None


def pull_payments_from_sheet_to_db() -> int:
    """
    Завантажує публічну таблицю вкладки (CSV).
    Ігнорує людей поза білим списком.
    Оплата = число > 0 (і >= мінімального додатного числа в стовпці серед мешканців з whitelist).
    Повертає кількість синхронізованих місяців.
    """
    if not is_payments_sheet_configured():
        return 0

    csv_url = _to_csv_export_url(PAYMENTS_SHEET_URL)
    resp = requests.get(csv_url, timeout=15)
    resp.raise_for_status()
    resp.encoding = "utf-8"

    rows = list(csv.reader(io.StringIO(resp.text)))
    if len(rows) < 2:
        return 0

    header_row = rows[0]
    month_cols: list[tuple[int, str]] = []
    for c_idx, cell in enumerate(header_row[1:], start=1):
        month_key = _parse_month_header(cell)
        if month_key:
            month_cols.append((c_idx, month_key))

    if not month_cols:
        return 0

    users = repo.get_all_active_users()
    surname_to_id = {u["last_name"].strip().lower(): u["telegram_id"] for u in users}
    all_active_ids = {u["telegram_id"] for u in users}

    # Збираємо рядки лише для мешканців із білого списку
    matched_rows: list[tuple[int, list[str]]] = []
    for row in rows[1:]:
        if not row or not row[0].strip():
            continue
        uid = surname_to_id.get(row[0].strip().lower())
        if uid is not None:
            matched_rows.append((uid, row))

    for c_idx, month_key in month_cols:
        user_amounts: dict[int, Optional[float]] = {}
        for uid, row in matched_rows:
            cell_val = row[c_idx] if c_idx < len(row) else ""
            user_amounts[uid] = _parse_positive_number(cell_val)

        positive_vals = [v for v in user_amounts.values() if v is not None]
        min_positive = min(positive_vals) if positive_vals else None

        status_map: dict[int, int] = {}
        for uid in all_active_ids:
            val = user_amounts.get(uid)
            status_map[uid] = 1 if (val is not None and min_positive is not None and val >= min_positive) else 0

        repo.sync_month_payments(month_key, status_map)

    return len(month_cols)