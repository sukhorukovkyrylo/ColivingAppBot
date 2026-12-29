import hashlib
import hmac
import json
import logging
import random
import ssl
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Optional

import paho.mqtt.client as mqtt
import requests

from config import ECOFLOW_AC_IN_VOL_SCALE, POWER_GRID_ON_MIN_VOLTS

logger = logging.getLogger(__name__)


def _first_not_none(data: Dict[str, Any], *keys: str) -> Any:
    for key in keys:
        val = data.get(key)
        if val is not None and val != "":
            return val
    return None


def _to_int(val: Any, default: Optional[int] = None) -> Optional[int]:
    if val is None or val == "":
        return default
    try:
        return int(round(float(val)))
    except (TypeError, ValueError):
        return default


def _to_float(val: Any, default: Optional[float] = None) -> Optional[float]:
    if val is None or val == "":
        return default
    try:
        return float(val)
    except (TypeError, ValueError):
        return default


def _format_minutes(minutes: Optional[int]) -> str:
    if minutes is None or minutes <= 0 or minutes >= 5999:
        return "—"
    days, rem = divmod(minutes, 1440)
    hours, mins = divmod(rem, 60)
    parts = []
    if days:
        parts.append(f"{days} дн")
    if hours:
        parts.append(f"{hours} год")
    if mins or not parts:
        parts.append(f"{mins} хв")
    return " ".join(parts)


def parse_ac_in_vol(raw_value: Any) -> tuple[Optional[float], Optional[bool]]:
    """
    Returns (voltage_in_volts, grid_online).
    Missing or invalid values return (None, None) so API hiccups never look like an outage.
    """
    if raw_value is None or raw_value == "":
        return None, None
    try:
        volts = float(raw_value) / ECOFLOW_AC_IN_VOL_SCALE
    except (TypeError, ValueError):
        return None, None
    return round(volts, 1), volts >= POWER_GRID_ON_MIN_VOLTS


@dataclass
class EcoFlowStatus:
    has_grid_power: Optional[bool] = None
    grid_voltage: Optional[float] = None
    soc: Optional[float] = None
    min_discharge_soc: Optional[int] = None
    max_charge_soc: Optional[int] = None
    state: str = "Невідомо"
    remain_time_formatted: str = "—"
    watts_in: int = 0
    ac_in_watts: int = 0
    watts_out: int = 0
    ac_out_watts: int = 0
    ac_enabled: bool = False
    ac_out_voltage: float = 0.0
    battery_temp: Optional[float] = None
    inverter_temp: Optional[float] = None
    soh: Optional[int] = None
    cycles: Optional[int] = None
    errors: Dict[str, Any] = field(default_factory=dict)

    @property
    def grid_online(self) -> Optional[bool]:
        """Alias used by services/power_monitor.py."""
        return self.has_grid_power

    @property
    def has_errors(self) -> bool:
        return bool(self.errors)

    @classmethod
    def from_quota_data(cls, data: Dict[str, Any]) -> "EcoFlowStatus":
        grid_voltage, has_grid_power = parse_ac_in_vol(data.get("inv.acInVol"))

        soc = _to_float(
            _first_not_none(data, "bmsMaster.f32ShowSoc", "bms_bmsStatus.f32ShowSoc", "pd.soc")
        )
        min_dsg = _to_int(_first_not_none(data, "ems.minDsgSoc", "bms_emsStatus.minDsgSoc"))
        max_chg = _to_int(_first_not_none(data, "ems.maxChargeSoc", "bms_emsStatus.maxChargeSoc"))

        watts_in = _to_int(_first_not_none(data, "pd.wattsInSum", "inv.inputWatts"), 0) or 0
        ac_in_watts = _to_int(_first_not_none(data, "inv.inputWatts"), 0) or 0
        watts_out = _to_int(_first_not_none(data, "pd.wattsOutSum", "inv.outputWatts"), 0) or 0
        ac_out_watts = _to_int(_first_not_none(data, "inv.outputWatts"), 0) or 0

        ac_enabled_raw = _to_int(
            _first_not_none(data, "inv.cfgAcEnabled", "mppt.cfgAcEnabled"), 0
        )
        ac_enabled = bool(ac_enabled_raw)

        ac_out_vol_raw = _to_float(_first_not_none(data, "inv.invOutVol", "inv.acOutVol"), 0.0) or 0.0
        ac_out_voltage = round(ac_out_vol_raw / ECOFLOW_AC_IN_VOL_SCALE, 1)

        battery_temp = _to_float(_first_not_none(data, "bmsMaster.temp", "bms_bmsStatus.temp"))
        inverter_temp = _to_float(_first_not_none(data, "inv.outTemp", "inv.temp"))
        soh = _to_int(_first_not_none(data, "bmsMaster.soh", "bms_bmsStatus.soh"))
        cycles = _to_int(_first_not_none(data, "bmsMaster.cycles", "bms_bmsStatus.cycles"))

        chg_remain = _to_int(_first_not_none(data, "ems.chgRemainTime", "bms_emsStatus.chgRemainTime"))
        dsg_remain = _to_int(_first_not_none(data, "ems.dsgRemainTime", "bms_emsStatus.dsgRemainTime"))

        if watts_in > watts_out:
            state = "Заряджання"
            remain_str = _format_minutes(chg_remain)
        elif watts_out > watts_in:
            state = "Розряджання"
            remain_str = _format_minutes(dsg_remain)
        elif has_grid_power:
            state = "Очікування (байпас)" if watts_out > 0 else "Очікування (від мережі)"
            remain_str = "—"
        else:
            state = "Очікування"
            remain_str = "—"

        errors = {
            k: v
            for k, v in data.items()
            if k.endswith(("errCode", "faultCode")) and v not in (None, 0, "0", "")
        }

        return cls(
            has_grid_power=has_grid_power,
            grid_voltage=grid_voltage,
            soc=round(soc, 1) if soc is not None else None,
            min_discharge_soc=min_dsg,
            max_charge_soc=max_chg,
            state=state,
            remain_time_formatted=remain_str,
            watts_in=watts_in,
            ac_in_watts=ac_in_watts,
            watts_out=watts_out,
            ac_out_watts=ac_out_watts,
            ac_enabled=ac_enabled,
            ac_out_voltage=ac_out_voltage,
            battery_temp=round(battery_temp, 1) if battery_temp is not None else None,
            inverter_temp=round(inverter_temp, 1) if inverter_temp is not None else None,
            soh=soh,
            cycles=cycles,
            errors=errors,
        )


class EcoFlowClient:
    def __init__(
        self,
        access_key: str,
        secret_key: str,
        sn: str,
        host: str = "https://api-e.ecoflow.com",
        timeout: int = 15,
    ):
        self.access_key = access_key
        self.secret_key = secret_key
        self.sn = sn
        clean_host = (host or "https://api-e.ecoflow.com").strip().rstrip("/")
        if not clean_host.startswith(("http://", "https://")):
            clean_host = f"https://{clean_host}"
        self.host = clean_host
        self.timeout = timeout

    @staticmethod
    def _flatten_params(data: Any, prefix: str = "") -> Dict[str, Any]:
        items: Dict[str, Any] = {}
        if isinstance(data, dict):
            for k, v in data.items():
                key = f"{prefix}.{k}" if prefix else str(k)
                items.update(EcoFlowClient._flatten_params(v, key))
        elif isinstance(data, list):
            for idx, v in enumerate(data):
                key = f"{prefix}[{idx}]"
                items.update(EcoFlowClient._flatten_params(v, key))
        elif data is not None:
            items[prefix] = str(data).lower() if isinstance(data, bool) else data
        return items

    def _build_headers(
        self,
        params: Optional[Dict[str, Any]] = None,
        include_content_type: bool = False,
    ) -> Dict[str, str]:
        nonce = str(random.randint(100000, 999999))
        timestamp = str(int(time.time() * 1000))

        parts = []
        if params:
            flattened = self._flatten_params(params)
            for k in sorted(flattened.keys()):
                parts.append(f"{k}={flattened[k]}")

        parts.extend(
            [
                f"accessKey={self.access_key}",
                f"nonce={nonce}",
                f"timestamp={timestamp}",
            ]
        )
        sign_str = "&".join(parts)
        sign = hmac.new(
            self.secret_key.encode("utf-8"),
            sign_str.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()

        headers = {
            "accessKey": self.access_key,
            "nonce": nonce,
            "timestamp": timestamp,
            "sign": sign,
        }
        # Keep Content-Type off GET requests to avoid EcoFlow error 8521
        if include_content_type:
            headers["Content-Type"] = "application/json;charset=UTF-8"
        return headers

    def _request_json(
        self,
        method: str,
        path: str,
        params: Optional[Dict[str, Any]] = None,
        body: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        url = f"{self.host}{path}"
        is_put = method.upper() == "PUT"
        sign_input = body if is_put else params
        headers = self._build_headers(sign_input, include_content_type=is_put)

        resp = requests.request(
            method=method.upper(),
            url=url,
            headers=headers,
            params=None if is_put else params,
            json=body if is_put else None,
            timeout=self.timeout,
        )
        resp.raise_for_status()
        payload = resp.json()

        code = str(payload.get("code", ""))
        if code != "0":
            raise RuntimeError(f"EcoFlow API error {code}: {payload.get('message')}")
        return payload

    def get_devices(self) -> list[Dict[str, Any]]:
        payload = self._request_json("GET", "/iot-open/sign/device/list")
        return payload.get("data") or []

    def get_status(self) -> Optional[EcoFlowStatus]:
        try:
            payload = self._request_json(
                "GET",
                "/iot-open/sign/device/quota/all",
                params={"sn": self.sn},
            )
            data = payload.get("data")
            if not isinstance(data, dict):
                return None
            return EcoFlowStatus.from_quota_data(data)
        except Exception as e:
            logger.warning(f"EcoFlow get_status failed: {e}")
            return None

    def get_mqtt_certification(self) -> Dict[str, Any]:
        payload = self._request_json("GET", "/iot-open/sign/certification")
        data = payload.get("data") or {}
        for key in ("certificateAccount", "certificatePassword", "url", "port"):
            if not data.get(key):
                raise RuntimeError(f"Incomplete EcoFlow MQTT certification (missing {key})")
        return data

    def _send_command(self, body: Dict[str, Any]) -> Dict[str, Any]:
        return self._request_json("PUT", "/iot-open/sign/device/quota", body=body)


class EcoFlowMQTTClient:
    """Persistent TLS MQTT subscriber pushing grid-power changes without polling."""

    def __init__(
        self,
        ecoflow_client: EcoFlowClient,
        on_grid_update: Callable[[bool], None],
        on_packet: Optional[Callable[[], None]] = None,
    ):
        self._ecoflow = ecoflow_client
        self._on_grid_update = on_grid_update
        self._on_packet = on_packet
        self._client: Optional[mqtt.Client] = None
        self._topic: str = ""
        self._logged_raw_once = False

    def start(self) -> None:
        if self._client is not None:
            return

        cert = self._ecoflow.get_mqtt_certification()
        account = cert["certificateAccount"]
        password = cert["certificatePassword"]
        host = cert["url"]
        port = int(cert["port"])
        self._topic = f"/open/{account}/{self._ecoflow.sn}/quota"

        # Static client_id across restarts avoids daily unique-client limits
        client_id = f"coliving-{account[:16]}"

        client = mqtt.Client(
            callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
            client_id=client_id,
        )
        client.username_pw_set(username=account, password=password)
        client.tls_set(cert_reqs=ssl.CERT_REQUIRED)
        client.reconnect_delay_set(min_delay=5, max_delay=120)

        client.on_connect = self._on_connect
        client.on_disconnect = self._on_disconnect
        client.on_message = self._on_message

        client.connect_async(host, port, keepalive=60)
        client.loop_start()
        self._client = client

    def stop(self) -> None:
        if self._client is None:
            return
        try:
            self._client.disconnect()
            self._client.loop_stop()
        except Exception as e:
            logger.debug(f"Error stopping EcoFlow MQTT client: {e}")
        finally:
            self._client = None

    def _on_connect(self, client, userdata, flags, reason_code, properties) -> None:
        if reason_code == 0:
            client.subscribe(self._topic)
            logger.info(f"EcoFlow MQTT connected; subscribed to {self._topic}")
        else:
            logger.error(f"EcoFlow MQTT connect failed: reason_code={reason_code}")

    def _on_disconnect(
        self, client, userdata, disconnect_flags, reason_code, properties
    ) -> None:
        if reason_code != 0:
            logger.warning(f"EcoFlow MQTT disconnected unexpectedly: {reason_code}")

    def _on_message(self, client, userdata, msg) -> None:
        if self._on_packet is not None:
            self._on_packet()

        try:
            payload = json.loads(msg.payload.decode("utf-8"))
        except Exception as e:
            logger.warning(f"Invalid EcoFlow MQTT payload: {e}")
            return

        params = payload.get("params") if isinstance(payload, dict) else None
        if not isinstance(params, dict):
            return

        # Only react when inv.acInVol is explicitly included in this packet
        if "inv.acInVol" in params:
            raw_val = params["inv.acInVol"]
            if not self._logged_raw_once:
                logger.info(f"Sample EcoFlow MQTT inv.acInVol raw value: {raw_val!r}")
                self._logged_raw_once = True

            _, grid_online = parse_ac_in_vol(raw_val)
            if grid_online is not None:
                self._on_grid_update(grid_online)