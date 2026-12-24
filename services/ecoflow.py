from dataclasses import dataclass
import hashlib
import hmac
import random
import time
import requests


@dataclass
class EcoFlowStatus:
    raw: dict

    def _num(self, key: str, default: float = 0) -> float:
        val = self.raw.get(key)
        if val is None or val == "":
            return default
        try:
            return float(val)
        except (TypeError, ValueError):
            return default

    # --- Мережа 220 В та виходи ---
    @property
    def has_grid_power(self) -> bool:
        return self._num("inv.acInVol", 0) > 0

    @property
    def grid_voltage(self) -> float:
        return round(self._num("inv.acInVol", 0) / 1000, 1)

    @property
    def ac_out_voltage(self) -> float:
        return round(self._num("inv.invOutVol", 0) / 1000, 1)

    @property
    def ac_enabled(self) -> bool:
        return int(self._num("inv.cfgAcEnabled", 0)) == 1

    # --- Заряд та стан батареї ---
    @property
    def soc(self) -> float:
        val = self.raw.get("ems.f32LcdShowSoc")
        return float(val) if val is not None else float(self.soc_int)

    @property
    def soc_int(self) -> int:
        return int(self._num("pd.soc", 0))

    @property
    def max_charge_soc(self) -> int:
        return int(self._num("ems.maxChargeSoc", 100))

    @property
    def min_discharge_soc(self) -> int:
        return int(self._num("ems.minDsgSoc", 0))

    @property
    def battery_temp(self) -> int:
        return int(self._num("bmsMaster.temp", 0))

    @property
    def inverter_temp(self) -> int:
        return int(self._num("inv.outTemp", 0))

    @property
    def cycles(self) -> int:
        return int(self._num("bmsMaster.cycles", 0))

    @property
    def soh(self) -> int:
        return int(self._num("bmsMaster.soh", 0))

    # --- Потужність та час роботи ---
    @property
    def watts_in(self) -> int:
        return int(self._num("pd.wattsInSum", 0))

    @property
    def watts_out(self) -> int:
        return int(self._num("pd.wattsOutSum", 0))

    @property
    def ac_in_watts(self) -> int:
        return int(self._num("inv.inputWatts", 0))

    @property
    def ac_out_watts(self) -> int:
        return int(self._num("inv.outputWatts", 0))

    @property
    def state(self) -> str:
        states = {0: "простій", 1: "розряд", 2: "заряд"}
        return states.get(self.raw.get("pd.sysChgDsgState"), "невідомо")

    @property
    def remain_minutes(self) -> int:
        return int(self._num("pd.remainTime", 0))

    @property
    def remain_time_formatted(self) -> str:
        total = self.remain_minutes
        if total <= 0 or total >= 5999:
            return "—"
        hours, minutes = divmod(total, 60)
        return f"{hours} год {minutes} хв" if hours else f"{minutes} хв"

    # --- Діагностика ---
    @property
    def errors(self) -> dict[str, int]:
        error_fields = (
            "pd.errCode",
            "inv.errCode",
            "bmsMaster.errCode",
            "bmsMaster.allBmsFault",
            "mppt.faultCode",
        )
        result = {}
        for k in error_fields:
            val = self.raw.get(k)
            if val is not None and val != 0:
                result[k] = val
        return result

    @property
    def has_errors(self) -> bool:
        return bool(self.errors)


class EcoFlowClient:
    def __init__(
        self,
        access_key: str,
        secret_key: str,
        sn: str,
        host: str = "https://api.ecoflow.com",
    ):
        self.access_key = access_key.strip()
        self.secret_key = secret_key.strip()
        self.sn = sn.strip()
        self.host = host.strip().rstrip("/")

    def _sign(self, params_str: str) -> str:
        return hmac.new(
            self.secret_key.encode("utf-8"),
            params_str.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()

    @staticmethod
    def _flatten_params(data: dict, prefix: str = "") -> dict:
        flat = {}
        for k, v in data.items():
            key = f"{prefix}.{k}" if prefix else k
            if isinstance(v, dict):
                flat.update(EcoFlowClient._flatten_params(v, key))
            elif isinstance(v, list):
                for i, item in enumerate(v):
                    item_key = f"{key}[{i}]"
                    if isinstance(item, dict):
                        flat.update(EcoFlowClient._flatten_params(item, item_key))
                    else:
                        flat[item_key] = str(item).lower() if isinstance(item, bool) else item
            else:
                flat[key] = str(v).lower() if isinstance(v, bool) else v
        return flat

    def _build_headers(self, params: dict, include_content_type: bool = False) -> dict:
        nonce = str(random.randint(100000, 999999))
        timestamp = str(int(time.time() * 1000))

        flat = self._flatten_params(params)
        sorted_params = "&".join(f"{k}={v}" for k, v in sorted(flat.items()))

        auth_part = f"accessKey={self.access_key}&nonce={nonce}&timestamp={timestamp}"
        sign_str = f"{sorted_params}&{auth_part}" if sorted_params else auth_part

        headers = {
            "accessKey": self.access_key,
            "nonce": nonce,
            "timestamp": timestamp,
            "sign": self._sign(sign_str),
        }
        if include_content_type:
            headers["Content-Type"] = "application/json;charset=UTF-8"
        return headers

    def get_devices(self) -> list[dict]:
        """Повертає список пристроїв, доступних для цього API-ключа."""
        headers = self._build_headers({})
        response = requests.get(
            f"{self.host}/iot-open/sign/device/list",
            headers=headers,
            timeout=10,
        )
        response.raise_for_status()
        payload = response.json()
        if str(payload.get("code")) != "0":
            raise RuntimeError(f"EcoFlow API error {payload.get('code')}: {payload.get('message')}")
        return payload.get("data") or []

    def get_raw_status(self) -> dict:
        headers = self._build_headers({"sn": self.sn})
        response = requests.get(
            f"{self.host}/iot-open/sign/device/quota/all",
            params={"sn": self.sn},
            headers=headers,
            timeout=10,
        )
        response.raise_for_status()
        payload = response.json()

        if str(payload.get("code")) != "0":
            raise RuntimeError(f"EcoFlow API error {payload.get('code')}: {payload.get('message')}")

        raw = payload.get("data")
        return raw if isinstance(raw, dict) else {}

    def get_status(self) -> EcoFlowStatus:
        return EcoFlowStatus(raw=self.get_raw_status())

    def _send_command(self, cmd_set: int, cmd_id: int, params: dict) -> dict:
        body = {
            "sn": self.sn,
            "cmdSet": cmd_set,
            "id": cmd_id,
            "params": params,
        }
        headers = self._build_headers(body, include_content_type=True)
        response = requests.put(
            f"{self.host}/iot-open/sign/device/quota",
            headers=headers,
            json=body,
            timeout=10,
        )
        response.raise_for_status()
        payload = response.json()

        if str(payload.get("code")) != "0":
            raise RuntimeError(f"EcoFlow API error {payload.get('code')}: {payload.get('message')}")

        return payload

    def set_ac(self, enabled: bool) -> dict:
        return self._send_command(32, 66, {"enabled": int(enabled)})

    def set_dc(self, enabled: bool) -> dict:
        return self._send_command(32, 81, {"enabled": int(enabled)})

    def set_max_charge_soc(self, soc: int) -> dict:
        return self._send_command(32, 49, {"maxChgSoc": soc})

    def set_min_discharge_soc(self, soc: int) -> dict:
        return self._send_command(32, 51, {"minDsgSoc": soc})

if __name__ == "__main__":
    from config import ECOFLOW_ACCESS_KEY, ECOFLOW_SECRET_KEY, ECOFLOW_SN, ECOFLOW_HOST
    ecoflow = EcoFlowClient(ECOFLOW_ACCESS_KEY, ECOFLOW_SECRET_KEY, ECOFLOW_SN, ECOFLOW_HOST)
    print(ecoflow.get_raw_status())