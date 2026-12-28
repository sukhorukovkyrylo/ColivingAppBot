# ColivingAppBot

A Telegram bot for day-to-day coliving house management: duty schedule synchronization, shared fund/payment tracking, live power status monitoring via EcoFlow Open API, house reference info, and role-based administration tools.

## Features

### Resident Features
* **Power & Electricity Status (`💡 Чи є світло?`)** — checks grid availability and power-station telemetry through the EcoFlow Open API, safely handling missing or unavailable API fields.
* **Duty Schedule (`🧹 Чергування`)** — displays active shifts synced from Google Sheets (calculating shift durations up to the next start date minus one day), respects owner overrides/notes, and keeps historical records in SQLite while showing only active sheet entries.
* **Payments / Shared Fund (`💰 Вкладка`)** — parses the finance/contribution tab from a public Google Sheets CSV export (tracking minimum positive amounts `> 0`, ignoring users outside the whitelist, and refreshing automatically every 2 hours).
* **Important House Info** — centralized reference sections managed directly from Telegram.
* **Whitelist Access Control** — middleware restricts bot access strictly by `telegram_id`.

### Admin & Sotnyk Panel (`🛡 Адмін-панель`)
Available to **Superadmin** and **Sotnyk** roles:
* **Manual Sync** — pull updates immediately from Google Sheets for duty schedules (`📥 Оновити чергування з таблиці`) and payments (`📥 Оновити вкладку з таблиці`).
* **Single-Shift Duty Reassignment (`✏️ Замінити чергового на зміну`)** — updates the shift directly back in Google Sheets.
* **Info Section Management (`📌 Редагувати важливу інформацію`)** — add, edit, or organize house info sections.
* **Hot Database Backup (`💾 Завантажити базу даних (.db)`)** — creates a safe live snapshot using `sqlite3.Connection.backup()`, reports row counts and file size, and sends the `.db` file strictly to the requester's private DM chat.

Available to **Superadmin** only:
* **Resident Management (`👥 Мешканці (Whitelist / Видалення)`)** — add or deactivate whitelisted members.
* **Sotnyk Role Management (`👑 Призначити / зняти Сотника`)** — grant or revoke Sotnyk permissions.

## Tech Stack
* **Language:** Python 3.12 (compatible with Python 3.10+)
* **Telegram Bot Framework:** `pyTelegramBotAPI` (long polling via `infinity_polling`)
* **Scheduling:** `APScheduler` with `pytz` timezone handling (`Europe/Kyiv`)
* **Database:** SQLite (`coliving.db`)
* **Integrations:** Google Sheets API (`gspread`), public Google Sheets CSV export, EcoFlow Open API (`requests`)
* **Configuration:** `python-dotenv`

## Key Files
```text
ColivingAppBot/
├── main.py                  # Entry point and polling startup
├── config.py                # Environment variable loading and settings
├── handlers/
│   └── admin.py             # Admin & Sotnyk panel handlers (incl. DB backup)
├── keyboards/
│   └── inline.py            # Inline keyboards
├── services/
│   └── ecoflow.py           # EcoFlow Open API client & telemetry parser
├── requirements.txt         # Python dependencies
├── .env                     # Secrets & configuration (gitignored)
├── google_credentials.json  # Google Service Account key (gitignored)
└── coliving.db              # SQLite database (gitignored)
```

*(Additional handlers, services, and database modules may live alongside the files above.)*

## Local Setup

### Prerequisites
* Python 3.10+ with `venv`
* A Telegram bot token from `@BotFather`
* A Google Cloud Service Account JSON key with access to your target Google Sheet (for duty schedule writes/sync)
* A public CSV export URL for the payments sheet (if using automated finance sync)
* EcoFlow Open API credentials (for power monitoring)

### Installation
1. Clone the repository:
   ```bash
   git clone [https://github.com/sukhorukovkyrylo/ColivingAppBot.git](https://github.com/sukhorukovkyrylo/ColivingAppBot.git)
   cd ColivingAppBot
   ```
2. Create a virtual environment and install dependencies:
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   ```
3. Create `.env` in the project root and place your `google_credentials.json` alongside it. Set paths and timezone along with the bot, Google Sheets, and EcoFlow keys defined in `config.py`:
   ```env
   DB_PATH=coliving.db
   GOOGLE_CREDENTIALS_PATH=google_credentials.json
   TIMEZONE=Europe/Kyiv
   # Add Telegram, Google Sheets, admin ID, and EcoFlow variables expected by config.py
   ```
4. Start the bot:
   ```bash
   python main.py
   ```

## Deployment Notes
* For 24/7 hosting on Linux, run `.venv/bin/python main.py` as a `systemd` service with `Restart=always` and `PYTHONUNBUFFERED=1`.
* No inbound ports need to be opened for the bot itself—it uses outbound polling only.
* Run **only one instance** per bot token at a time; running a local copy alongside a deployed server will trigger Telegram `409 Conflict` errors.
* Ensure the host clock is NTP-synchronized (`timedatectl status`) so EcoFlow HMAC request signatures and scheduled jobs stay accurate.

## Security
Never commit the following files to version control:
* `.env`
* `google_credentials.json`
* `coliving.db`
* Any private infrastructure notes (e.g., `SERVER.md`)

On Linux servers, restrict secret and database file permissions:
```bash
chmod 600 .env google_credentials.json coliving.db
```

Database backups triggered from the admin panel are intentionally delivered only to `call.from_user.id` (private chat) to avoid leaking resident data into group chats.