"""
Aqara Cloud API v3.0 client.

Handles OAuth token lifecycle, request signing, device discovery,
and resource value queries for temperature/humidity sensors.
"""

import hashlib
import json
import math
import os
import random
import string
import time
from pathlib import Path
from typing import Optional

import requests

# Regional API endpoints
REGION_ENDPOINTS = {
    "cn": "https://open-cn.aqara.com",
    "us": "https://open-us.aqara.com",
    "eu": "https://open-eu.aqara.com",
    "kr": "https://open-kr.aqara.com",
    "ru": "https://open-ru.aqara.com",
    "sg": "https://open-sg.aqara.com",
}

API_PATH = "/v3.0/open/api"
AUTH_PATH = "/v3.0/open/authorize"

# Known resource IDs for temperature/humidity sensors
# Values are returned as integers (multiply by 0.01 to get °C or %)
TEMP_RESOURCE_IDS = ["0.1.85", "4.1.85"]
HUMIDITY_RESOURCE_IDS = ["0.2.85", "4.2.85"]

TOKEN_FILE = Path(__file__).parent / "tokens.json"


def dew_point(temp_c: float, humidity_pct: float) -> float:
    """
    Magnus-Tetens approximation for dew point temperature.
    temp_c: temperature in °C
    humidity_pct: relative humidity in % (0–100)
    Returns dew point in °C.
    """
    a = 17.625
    b = 243.04
    rh = max(0.01, min(100.0, humidity_pct))
    gamma = math.log(rh / 100.0) + (a * temp_c) / (b + temp_c)
    return (b * gamma) / (a - gamma)


class AqaraClient:
    def __init__(self, app_id: str, app_key: str, key_id: str, region: str = "us"):
        self.app_id = app_id
        self.app_key = app_key
        self.key_id = key_id
        region = region.lower()
        if region not in REGION_ENDPOINTS:
            raise ValueError(f"Unknown region '{region}'. Choose from: {list(REGION_ENDPOINTS)}")
        self.base_url = REGION_ENDPOINTS[region]
        self.api_url = self.base_url + API_PATH
        self._access_token: Optional[str] = None
        self._refresh_token: Optional[str] = None
        self._token_expires_at: float = 0.0
        self._load_tokens()

    # ------------------------------------------------------------------ auth

    def get_auth_url(self, redirect_uri: str, state: str = "dewy") -> str:
        """Return the URL the user must visit to authorise this app."""
        return (
            f"{self.base_url}{AUTH_PATH}"
            f"?response_type=code"
            f"&client_id={self.app_id}"
            f"&redirect_uri={redirect_uri}"
            f"&state={state}"
        )

    def exchange_auth_code(self, auth_code: str) -> dict:
        """Exchange an OAuth auth code for access + refresh tokens."""
        resp = self._call({"intent": "config.auth.getToken", "data": {"code": auth_code}})
        self._store_tokens(resp)
        return resp

    def refresh_access_token(self) -> dict:
        """Use the refresh token to obtain a new access token."""
        if not self._refresh_token:
            raise RuntimeError("No refresh token available. Re-authorise via /setup.")
        resp = self._call(
            {"intent": "config.auth.refreshToken", "data": {"refreshToken": self._refresh_token}},
            use_token=False,
        )
        self._store_tokens(resp)
        return resp

    @property
    def is_authenticated(self) -> bool:
        return bool(self._access_token or self._refresh_token)

    def _ensure_token(self):
        """Refresh the access token if it is expired or close to expiry."""
        if self._refresh_token and time.time() >= self._token_expires_at - 60:
            self.refresh_access_token()

    # --------------------------------------------------------------- devices

    def get_devices(self) -> list[dict]:
        """Return all devices associated with the account."""
        self._ensure_token()
        page, all_devices = 1, []
        while True:
            resp = self._call({
                "intent": "query.device.info",
                "data": {"pageNum": page, "pageSize": 100},
            })
            devices = resp.get("data", {}).get("data", [])
            all_devices.extend(devices)
            if len(devices) < 100:
                break
            page += 1
        return all_devices

    def get_resource_values(self, subject_ids: list[str], resource_ids: list[str]) -> list[dict]:
        """Batch-query resource values for the given device IDs and resource IDs."""
        self._ensure_token()
        resources = [
            {"subjectId": sid, "resourceId": rid}
            for sid in subject_ids
            for rid in resource_ids
        ]
        # API limit: 50 resources per call
        results = []
        for i in range(0, len(resources), 50):
            chunk = resources[i : i + 50]
            resp = self._call({"intent": "query.resource.value", "data": {"resources": chunk}})
            results.extend(resp.get("data", []) or [])
        return results

    # ------------------------------------------------------- sensor readings

    def get_sensor_readings(self) -> list[dict]:
        """
        Discover all temperature/humidity sensors and return their readings
        with a calculated dew point.
        """
        devices = self.get_devices()

        # Filter: keep only devices that carry temperature/humidity resources.
        # We'll query temp+humidity for every device; non-sensors will simply
        # return no data for those resource IDs.
        device_ids = [d["did"] for d in devices]
        if not device_ids:
            return []

        all_resource_ids = TEMP_RESOURCE_IDS + HUMIDITY_RESOURCE_IDS
        raw = self.get_resource_values(device_ids, all_resource_ids)

        # Group by device ID
        by_device: dict[str, dict] = {}
        for entry in raw:
            sid = entry.get("subjectId")
            rid = entry.get("resourceId")
            val = entry.get("value")
            if sid is None or val is None:
                continue
            by_device.setdefault(sid, {})[rid] = val

        # Build a lookup from did → device info
        device_info = {d["did"]: d for d in devices}

        readings = []
        for did, resources in by_device.items():
            temp_raw = next(
                (resources.get(r) for r in TEMP_RESOURCE_IDS if r in resources), None
            )
            hum_raw = next(
                (resources.get(r) for r in HUMIDITY_RESOURCE_IDS if r in resources), None
            )
            if temp_raw is None or hum_raw is None:
                continue  # Not a T/H sensor

            try:
                temp_c = float(temp_raw) / 100.0
                humidity = float(hum_raw) / 100.0
                dp = dew_point(temp_c, humidity)
            except (ValueError, ZeroDivisionError):
                continue

            info = device_info.get(did, {})
            readings.append({
                "device_id": did,
                "name": info.get("deviceName") or info.get("model") or did,
                "model": info.get("model", ""),
                "location": info.get("positionName", ""),
                "temp_c": round(temp_c, 1),
                "temp_f": round(temp_c * 9 / 5 + 32, 1),
                "humidity": round(humidity, 1),
                "dew_point_c": round(dp, 1),
                "dew_point_f": round(dp * 9 / 5 + 32, 1),
                "margin_c": round(temp_c - dp, 1),  # higher = drier
            })

        readings.sort(key=lambda r: r["name"])
        return readings

    # -------------------------------------------------------- request helpers

    def _call(self, body: dict, use_token: bool = True) -> dict:
        nonce = _random_nonce()
        timestamp = int(time.time() * 1000)
        token = self._access_token if use_token else None
        headers = {
            "Content-Type": "application/json",
            "Lang": "en",
            "Appid": self.app_id,
            "Keyid": self.key_id,
            "Nonce": nonce,
            "Time": str(timestamp),
            "Sign": self._sign(nonce, timestamp, token),
        }
        if token:
            headers["Accesstoken"] = token

        response = requests.post(self.api_url, json=body, headers=headers, timeout=15)
        response.raise_for_status()
        data = response.json()
        code = data.get("code", -1)
        if code != 0:
            msg = data.get("message") or data.get("msg") or "Unknown Aqara API error"
            raise AqaraAPIError(f"[{code}] {msg}", code=code, response=data)
        return data.get("result") or {}

    def _sign(self, nonce: str, timestamp: int, access_token: Optional[str] = None) -> str:
        params = {
            "Appid": self.app_id,
            "Keyid": self.key_id,
            "Nonce": nonce,
            "Time": str(timestamp),
        }
        if access_token:
            params["Accesstoken"] = access_token
        sorted_keys = sorted(params.keys(), key=str.lower)
        sign_str = "&".join(f"{k}={params[k]}" for k in sorted_keys)
        sign_str += f"&{self.app_key}"
        return hashlib.md5(sign_str.encode("utf-8")).hexdigest().lower()

    # --------------------------------------------------------- token storage

    def _store_tokens(self, result: dict):
        self._access_token = result.get("accessToken")
        self._refresh_token = result.get("refreshToken")
        expires_in = int(result.get("expiresIn", 7776000))  # default 90 days
        self._token_expires_at = time.time() + expires_in
        TOKEN_FILE.write_text(
            json.dumps({
                "access_token": self._access_token,
                "refresh_token": self._refresh_token,
                "expires_at": self._token_expires_at,
            }),
            encoding="utf-8",
        )

    def _load_tokens(self):
        if not TOKEN_FILE.exists():
            return
        try:
            data = json.loads(TOKEN_FILE.read_text(encoding="utf-8"))
            self._access_token = data.get("access_token")
            self._refresh_token = data.get("refresh_token")
            self._token_expires_at = float(data.get("expires_at", 0))
        except (json.JSONDecodeError, KeyError):
            pass


class AqaraAPIError(Exception):
    def __init__(self, message: str, code: int = -1, response: dict = None):
        super().__init__(message)
        self.code = code
        self.response = response or {}


def _random_nonce(length: int = 16) -> str:
    chars = string.ascii_letters + string.digits
    return "".join(random.choices(chars, k=length))
