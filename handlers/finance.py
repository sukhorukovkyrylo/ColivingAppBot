from telebot import TeleBot
from telebot.types import Message
from database import repository as repo
from services.duty_service import get_current_month_key, format_user_short
from keyboards.reply import BTN_PAYMENT
from handlers.utils import esc


def register_finance_handlers(bot: TeleBot) -> None:
    @bot.message_handler(func=lambda m: m.text == BTN_PAYMENT)
    def handle_payment_menu(message: Message, data: dict):
        bot.clear_step_handler_by_chat_id(message.chat.id)
        user = data["db_user"]
        month_key = get_current_month_key()

        my_pay = repo.get_user_payment(user["telegram_id"], month_key)
        all_statuses = repo.get_month_payments_status(month_key)

        if my_pay["is_paid"]:
            my_status_line = f"✅ <b>Твій статус за {month_key}:</b> Оплачено"
        else:
            my_status_line = f"❌ <b>Твій статус за {month_key}:</b> Не оплачено"

        lines = [
            f"💰 <b>Вкладка за {month_key}</b>\n",
            my_status_line,
            "\n<b>Загальна таблиця мешканців:</b>",
        ]

        paid_count = 0
        for idx, item in enumerate(all_statuses, start=1):
            mark = "✅" if item["is_paid"] else "❌"
            if item["is_paid"]:
                paid_count += 1
            lines.append(f"{idx}. {mark} {esc(format_user_short(item))}")

        lines.append(f"\nРазом оплатили: <b>{paid_count} / {len(all_statuses)}</b>")

        if not my_pay["is_paid"]:
            for sec in repo.get_all_info_sections():
                if "реквізит" in sec["title"].lower() or "вкладк" in sec["title"].lower():
                    lines.append(f"\n📌 <b>{esc(sec['title'])}:</b>\n{esc(sec['content'])}")
                    break

        bot.send_message(message.chat.id, "\n".join(lines), parse_mode="HTML")