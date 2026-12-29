import logging
import sqlite3
import threading
import time
from datetime import datetime
from typing import Optional

import pytz
from telebot.apihelper import ApiTelegramException

from config import (
    DB_PATH,
    POWER_CONFIRM_DELAY_SECONDS,
    POWER_FALLBACK_SECONDS,
    POWER_NOTIFY_CHAT_ID,
    POWER_NOTIFY_ENABLED,
    TIMEZONE,
)
from services.ecoflow import EcoFlowClient, EcoFlowMQTTClient

logger = logging.getLogger(__name__)
local_tz = pytz.timezone(TIMEZONE)


# ==================== SQLITE STORAGE ====================

def init_power_tables() -> None:
    conn = sqlite3.connect(DB_PATH, timeout=10)
    try:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS power_state (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                last_state INTEGER,
                last_changed_at TEXT
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS power_subscribers (
                telegram_id INTEGER PRIMARY KEY,
                is_enabled INTEGER NOT NULL DEFAULT 1,
                updated_at TEXT NOT NULL
            )
            """
        )
        conn.commit()
    finally:
        conn.close()


def is_power_subscribed(telegram_id: int) -> bool:
    conn = sqlite3.connect(DB_PATH, timeout=10)
    try:
        row = conn.execute(
            "SELECT is_enabled FROM power_subscribers WHERE telegram_id = ?",
            (telegram_id,),
        ).fetchone()
        return bool(row and row[0] == 1)
    finally:
        conn.close()


def set_power_subscription(telegram_id: int, enabled: bool) -> None:
    now_iso = datetime.now(pytz.UTC).isoformat()
    conn = sqlite3.connect(DB_PATH, timeout=10)
    try:
        conn.execute(
            """
            INSERT INTO power_subscribers (telegram_id, is_enabled, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(telegram_id) DO UPDATE SET
                is_enabled = excluded.is_enabled,
                updated_at = excluded.updated_at
            """,
            (telegram_id, 1 if enabled else 0, now_iso),
        )
        conn.commit()
    finally:
        conn.close()


def toggle_power_subscription(telegram_id: int) -> bool:
    new_state = not is_power_subscribed(telegram_id)
    set_power_subscription(telegram_id, new_state)
    return new_state


def get_power_subscriber_ids() -> list[int]:
    conn = sqlite3.connect(DB_PATH, timeout=10)
    try:
        rows = conn.execute(
            "SELECT telegram_id FROM power_subscribers WHERE is_enabled = 1"
        ).fetchall()
        targets = {int(r[0]) for r in rows}
    finally:
        conn.close()

    if POWER_NOTIFY_CHAT_ID:
        targets.add(POWER_NOTIFY_CHAT_ID)
    return list(targets)


def _get_saved_state() -> tuple[Optional[int], Optional[str]]:
    conn = sqlite3.connect(DB_PATH, timeout=10)
    try:
        row = conn.execute(
            "SELECT last_state, last_changed_at FROM power_state WHERE id = 1"
        ).fetchone()
        return (row[0], row[1]) if row else (None, None)
    finally:
        conn.close()


def _save_state(state: int, changed_at_utc: datetime) -> None:
    conn = sqlite3.connect(DB_PATH, timeout=10)
    try:
        conn.execute(
            """
            INSERT INTO power_state (id, last_state, last_changed_at)
            VALUES (1, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                last_state = excluded.last_state,
                last_changed_at = excluded.last_changed_at
            """,
            (state, changed_at_utc.isoformat()),
        )
        conn.commit()
    finally:
        conn.close()


def _format_duration(seconds: float) -> str:
    total_minutes = int(max(0, seconds) // 60)
    if total_minutes < 1:
        return "менше хвилини"
    days, rem = divmod(total_minutes, 1440)
    hours, minutes = divmod(rem, 60)
    parts = []
    if days:
        parts.append(f"{days} дн")
    if hours:
        parts.append(f"{hours} год")
    if minutes:
        parts.append(f"{minutes} хв")
    return " ".join(parts)


# ==================== MONITOR SERVICE ====================

class PowerMonitor:
    def __init__(self, bot, ecoflow_client: EcoFlowClient):
        self._bot = bot
        self._ecoflow = ecoflow_client
        self._mqtt: Optional[EcoFlowMQTTClient] = None
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._pending_state: Optional[int] = None
        self._pending_timer: Optional[threading.Timer] = None
        self._last_mqtt_at: Optional[datetime] = None

    def start(self) -> None:
        init_power_tables()
        if not POWER_NOTIFY_ENABLED:
            logger.info("Power notifications disabled via POWER_NOTIFY_ENABLED")
            return

        self._stop_event.clear()
        # Seed baseline quietly if DB is empty
        if _get_saved_state()[0] is None:
            status = self._ecoflow.get_status()
            if status and status.grid_online is not None:
                _save_state(1 if status.grid_online else 0, datetime.now(pytz.UTC))
                logger.info(
                    f"Power monitor baseline saved: {'ON' if status.grid_online else 'OFF'}"
                )
        self._try_start_mqtt()

    def stop(self) -> None:
        self._stop_event.set()
        with self._lock:
            if self._pending_timer is not None:
                self._pending_timer.cancel()
                self._pending_timer = None
            self._pending_state = None
            mqtt_client = self._mqtt
            self._mqtt = None

        if mqtt_client is not None:
            mqtt_client.stop()

    def _try_start_mqtt(self) -> None:
        with self._lock:
            if self._mqtt is not None or self._stop_event.is_set():
                return
            candidate = EcoFlowMQTTClient(
                ecoflow_client=self._ecoflow,
                on_grid_update=lambda online: self.handle_grid_reading(online, "mqtt"),
                on_packet=self._mark_mqtt_alive,
            )
            self._mqtt = candidate

        try:
            candidate.start()
        except Exception as e:
            logger.warning(f"Failed to start EcoFlow MQTT (will retry on fallback tick): {e}")
            with self._lock:
                if self._mqtt is candidate:
                    self._mqtt = None

    def _mark_mqtt_alive(self) -> None:
        with self._lock:
            self._last_mqtt_at = datetime.now(pytz.UTC)

    def fallback_check(self) -> None:
        """Called by APScheduler every POWER_FALLBACK_SECONDS; silent if MQTT is healthy."""
        if not POWER_NOTIFY_ENABLED or self._stop_event.is_set():
            return

        self._try_start_mqtt()

        with self._lock:
            last_pkt = self._last_mqtt_at

        now_utc = datetime.now(pytz.UTC)
        if last_pkt is not None and (now_utc - last_pkt).total_seconds() < POWER_FALLBACK_SECONDS:
            return

        logger.debug("EcoFlow MQTT silent past threshold; running HTTP fallback check")
        status = self._ecoflow.get_status()
        if status and status.grid_online is not None:
            self.handle_grid_reading(status.grid_online, "http_fallback")

    def handle_grid_reading(self, is_online: bool, source: str = "mqtt") -> None:
        current = 1 if is_online else 0
        now_utc = datetime.now(pytz.UTC)

        with self._lock:
            last_state, _ = _get_saved_state()
            if last_state is None:
                _save_state(current, now_utc)
                logger.info(
                    f"Power monitor initialized ({source}): {'ON' if current else 'OFF'}"
                )
                return

            if current == last_state:
                if self._pending_timer is not None:
                    self._pending_timer.cancel()
                    self._pending_timer = None
                    logger.info(
                        f"Pending power flip canceled ({source}): stayed {'ON' if last_state else 'OFF'}"
                    )
                self._pending_state = None
                return

            # Already waiting to confirm this exact new state
            if self._pending_state == current and self._pending_timer is not None:
                return

            if self._pending_timer is not None:
                self._pending_timer.cancel()

            self._pending_state = current
            timer = threading.Timer(
                POWER_CONFIRM_DELAY_SECONDS,
                self._confirm_transition,
                args=[current],
            )
            timer.daemon = True
            self._pending_timer = timer
            timer.start()
            logger.info(
                f"Detected power change -> {'ON' if current else 'OFF'} ({source}); "
                f"verifying in {POWER_CONFIRM_DELAY_SECONDS}s"
            )

    def _confirm_transition(self, expected_state: int) -> None:
        if self._stop_event.is_set():
            return

        with self._lock:
            if self._pending_state != expected_state:
                return
            self._pending_timer = None

        # Verify outside lock via a single HTTP call
        status = self._ecoflow.get_status()
        if status is None or status.grid_online is None:
            logger.warning("Could not verify pending power change (API unavailable)")
            with self._lock:
                self._pending_state = None
            return

        confirmed_state = 1 if status.grid_online else 0
        if confirmed_state != expected_state:
            logger.info("Power flip did not persist on HTTP verification; skipping alert")
            with self._lock:
                self._pending_state = None
            return

        now_utc = datetime.now(pytz.UTC)
        with self._lock:
            last_state, last_changed_iso = _get_saved_state()
            self._pending_state = None
            if last_state == confirmed_state:
                return

            duration_text = ""
            if last_changed_iso:
                try:
                    prev_utc = datetime.fromisoformat(last_changed_iso)
                    duration_text = _format_duration((now_utc - prev_utc).total_seconds())
                except ValueError:
                    pass

            _save_state(confirmed_state, now_utc)

        self._broadcast(confirmed_state, now_utc, duration_text)

    def _broadcast(self, state: int, now_utc: datetime, duration_text: str) -> None:
        now_local = now_utc.astimezone(local_tz).strftime("%H:%M")
        if state == 1:
            text = f"🟢 <b>Світло з'явилося!</b> ({now_local})"
            if duration_text:
                text += f"\n🌑 Світла не було: <b>{duration_text}</b>"
        else:
            text = f"🔴 <b>Світло зникло!</b> ({now_local})"
            if duration_text:
                text += f"\n💡 Світло було: <b>{duration_text}</b>"

        targets = get_power_subscriber_ids()
        if not targets:
            logger.info(f"Power changed to {'ON' if state else 'OFF'}, no subscribers")
            return

        sent = 0
        for chat_id in targets:
            try:
                self._bot.send_message(chat_id, text, parse_mode="HTML", timeout=15)
                sent += 1
            except ApiTelegramException as e:
                if e.error_code == 403 and chat_id != POWER_NOTIFY_CHAT_ID:
                    set_power_subscription(chat_id, False)
                    logger.info(f"Auto-disabled power alerts for blocked user {chat_id}")
                else:
                    logger.warning(f"Failed sending power alert to {chat_id}: {e}")
            except Exception as e:
                logger.warning(f"Failed sending power alert to {chat_id}: {e}")
            time.sleep(0.05)

        logger.info(
            f"Broadcasted power {'ON' if state else 'OFF'} to {sent}/{len(targets)} chat(s)"
        )