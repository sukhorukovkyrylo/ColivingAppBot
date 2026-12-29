from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton
from services.duty_service import format_block_ua, format_user_short


# ==================== DUTY ====================

def duty_menu_kb() -> InlineKeyboardMarkup:
    kb = InlineKeyboardMarkup(row_width=1)
    kb.add(
        InlineKeyboardButton("📅 Найближчі чергування", callback_data="duty:table"),
        InlineKeyboardButton("⏳ Коли моє наступне чергування?", callback_data="duty:my"),
        InlineKeyboardButton("📜 Графік із таблиці (усі зміни)", callback_data="duty:history"),
        InlineKeyboardButton("🔄 Помінятися зміною", callback_data="duty:swap_start"),
    )
    return kb


def swap_my_blocks_kb(my_blocks: list[dict]) -> InlineKeyboardMarkup:
    kb = InlineKeyboardMarkup(row_width=2)
    buttons = [
        InlineKeyboardButton(
            format_block_ua(b["block_start"], b["block_end"]),
            callback_data=f"swap_my:{b['block_start']}",
        )
        for b in my_blocks
    ]
    kb.add(*buttons)
    kb.add(InlineKeyboardButton("❌ Скасувати", callback_data="duty:back"))
    return kb


def swap_target_users_kb(users: list[dict], my_block: str) -> InlineKeyboardMarkup:
    kb = InlineKeyboardMarkup(row_width=2)
    buttons = [
        InlineKeyboardButton(
            format_user_short(u),
            callback_data=f"swap_user:{my_block}:{u['telegram_id']}",
        )
        for u in users
    ]
    kb.add(*buttons)
    kb.add(InlineKeyboardButton("❌ Скасувати", callback_data="duty:back"))
    return kb


def swap_target_blocks_kb(target_blocks: list[dict], my_block: str, target_user_id: int) -> InlineKeyboardMarkup:
    kb = InlineKeyboardMarkup(row_width=2)
    buttons = [
        InlineKeyboardButton(
            format_block_ua(b["block_start"], b["block_end"]),
            callback_data=f"swap_req:{my_block}:{target_user_id}:{b['block_start']}",
        )
        for b in target_blocks
    ]
    kb.add(*buttons)
    kb.add(InlineKeyboardButton("❌ Скасувати", callback_data="duty:back"))
    return kb


def swap_confirm_kb(requester_id: int, req_block: str, target_block: str) -> InlineKeyboardMarkup:
    kb = InlineKeyboardMarkup(row_width=2)
    kb.add(
        InlineKeyboardButton("✅ Підтвердити", callback_data=f"swap_ok:{requester_id}:{req_block}:{target_block}"),
        InlineKeyboardButton("❌ Відхилити", callback_data=f"swap_no:{requester_id}:{req_block}:{target_block}"),
    )
    return kb


# ==================== DOSSIER ====================

def dossier_list_kb(users: list[dict]) -> InlineKeyboardMarkup:
    kb = InlineKeyboardMarkup(row_width=2)
    buttons = [
        InlineKeyboardButton(
            format_user_short(u),
            callback_data=f"dossier:view:{u['telegram_id']}",
        )
        for u in users
    ]
    kb.add(*buttons)
    return kb


def dossier_view_kb(is_own: bool) -> InlineKeyboardMarkup:
    kb = InlineKeyboardMarkup(row_width=1)
    if is_own:
        kb.add(InlineKeyboardButton("✏️ Редагувати моє досьє", callback_data="dossier:edit_menu"))
    kb.add(InlineKeyboardButton("⬅️ До списку мешканців", callback_data="dossier:list"))
    return kb


def dossier_edit_fields_kb() -> InlineKeyboardMarkup:
    kb = InlineKeyboardMarkup(row_width=2)
    kb.add(
        InlineKeyboardButton("🎓 Програма навчання", callback_data="dossier:edit:study_program"),
        InlineKeyboardButton("🎂 День народження", callback_data="dossier:edit:birthday"),
        InlineKeyboardButton("📱 Контакти", callback_data="dossier:edit:contacts"),
        InlineKeyboardButton("💳 Банківські картки", callback_data="dossier:edit:bank_cards"),
    )
    kb.add(InlineKeyboardButton("⬅️ Назад до профілю", callback_data="dossier:my"))
    return kb


# ==================== INFO ====================

def info_sections_kb(sections: list[dict]) -> InlineKeyboardMarkup:
    kb = InlineKeyboardMarkup(row_width=1)
    for sec in sections:
        kb.add(InlineKeyboardButton(sec["title"], callback_data=f"info:view:{sec['id']}"))
    return kb


def info_back_kb() -> InlineKeyboardMarkup:
    kb = InlineKeyboardMarkup(row_width=1)
    kb.add(InlineKeyboardButton("⬅️ До списку розділів", callback_data="info:list"))
    return kb


# ==================== POWER & ECOFLOW ====================

def _power_notify_btn(is_subscribed: bool, view: str) -> InlineKeyboardButton:
    label = (
        "🔕 Вимкнути сповіщення про світло"
        if is_subscribed
        else "🔔 Увімкнути сповіщення про світло"
    )
    return InlineKeyboardButton(label, callback_data=f"pwr:toggle:{view}")


def power_status_kb(is_subscribed: bool = False) -> InlineKeyboardMarkup:
    kb = InlineKeyboardMarkup(row_width=1)
    kb.add(
        InlineKeyboardButton("🔋 Показати стан EcoFlow", callback_data="power:ecoflow"),
        InlineKeyboardButton("🔄 Оновити", callback_data="power:refresh"),
        _power_notify_btn(is_subscribed, "status"),
    )
    return kb


def ecoflow_details_kb(is_subscribed: bool = False) -> InlineKeyboardMarkup:
    kb = InlineKeyboardMarkup(row_width=1)
    kb.add(
        InlineKeyboardButton("🔄 Оновити стан EcoFlow", callback_data="power:ecoflow"),
        InlineKeyboardButton("⬅️ Назад (чи є світло)", callback_data="power:refresh"),
        _power_notify_btn(is_subscribed, "details"),
    )
    return kb


# ==================== ADMIN ====================

def admin_main_kb(role: str) -> InlineKeyboardMarkup:
    kb = InlineKeyboardMarkup(row_width=1)
    kb.add(
        InlineKeyboardButton("📥 Оновити чергування з таблиці", callback_data="adm:sync_duty"),
        InlineKeyboardButton("📥 Оновити вкладку з таблиці", callback_data="adm:sync_pay"),
        InlineKeyboardButton("✏️ Замінити чергового на зміну", callback_data="adm:duty_single"),
        InlineKeyboardButton("📌 Редагувати важливу інформацію", callback_data="adm:info_menu"),
        InlineKeyboardButton("💾 Завантажити базу даних (.db)", callback_data="adm:db_backup"),
    )
    if role == "superadmin":
        kb.add(
            InlineKeyboardButton("👥 Мешканці (Whitelist / Видалення)", callback_data="adm:users_menu"),
            InlineKeyboardButton("👑 Призначити / зняти Сотника", callback_data="adm:sotnyk_menu"),
        )
    return kb

def admin_pick_block_kb(blocks: list[dict]) -> InlineKeyboardMarkup:
    kb = InlineKeyboardMarkup(row_width=1)
    for b in blocks:
        label = f"{format_block_ua(b['block_start'], b['block_end'])} — {format_user_short(b)}"
        kb.add(InlineKeyboardButton(label, callback_data=f"adm:duty_pick:{b['block_start']}"))
    kb.add(InlineKeyboardButton("⬅️ В адмін-панель", callback_data="adm:main"))
    return kb

def power_notify_kb(is_subscribed: bool) -> InlineKeyboardMarkup:
    kb = InlineKeyboardMarkup(row_width=1)
    if is_subscribed:
        kb.add(
            InlineKeyboardButton(
                "🔕 Вимкнути сповіщення про світло",
                callback_data="pwr:toggle",
            )
        )
    else:
        kb.add(
            InlineKeyboardButton(
                "🔔 Увімкнути сповіщення про світло",
                callback_data="pwr:toggle",
            )
        )
    return kb