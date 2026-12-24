from telebot.types import ReplyKeyboardMarkup, KeyboardButton

BTN_PAYMENT = "💰 Вкладка"
BTN_DUTY = "🧹 Чергування"
BTN_DOSSIER = "🗂 Досьє"
BTN_INFO = "📌 Важлива інформація"
BTN_POWER = "💡 Чи є світло?"
BTN_ADMIN = "🛡 Адмін-панель"

ALL_MENU_BUTTONS = {
    BTN_PAYMENT,
    BTN_DUTY,
    BTN_DOSSIER,
    BTN_INFO,
    BTN_POWER,
    BTN_ADMIN,
}


def main_menu_kb(role: str) -> ReplyKeyboardMarkup:
    kb = ReplyKeyboardMarkup(resize_keyboard=True, row_width=2)
    kb.add(
        KeyboardButton(BTN_PAYMENT),
        KeyboardButton(BTN_DUTY),
        KeyboardButton(BTN_DOSSIER),
        KeyboardButton(BTN_INFO),
    )
    kb.add(KeyboardButton(BTN_POWER))
    if role in ("sotnyk", "superadmin"):
        kb.add(KeyboardButton(BTN_ADMIN))
    return kb