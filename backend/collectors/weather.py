from __future__ import annotations

import os
import time
from datetime import datetime
from typing import Any

import httpx
from dotenv import dotenv_values

from backend.config import ENV_FILE, WEATHER_LAT, WEATHER_LOCATION, WEATHER_LON

CACHE_TTL_S = 600.0  # 10 minutes

# Default coordinates for Gijón, Asturias (Spain)
DEFAULT_COORDS = (43.5322, -5.6611)

WMO_MAP: dict[int, tuple[str, str]] = {
    0: ("Despejado", "sun"),
    1: ("Poco nuboso", "partly"),
    2: ("Parcialmente nuboso", "partly"),
    3: ("Nublado", "cloud"),
    45: ("Niebla", "fog"),
    48: ("Niebla helada", "fog"),
    51: ("Llovizna débil", "rain"),
    53: ("Llovizna", "rain"),
    55: ("Llovizna intensa", "rain"),
    61: ("Lluvia débil", "rain"),
    63: ("Lluvia moderada", "rain"),
    65: ("Lluvia fuerte", "rain"),
    66: ("Lluvia helada", "rain"),
    67: ("Lluvia helada fuerte", "rain"),
    71: ("Nieve débil", "snow"),
    73: ("Nieve", "snow"),
    75: ("Nieve intensa", "snow"),
    77: ("Granizo fino", "snow"),
    80: ("Chubascos débiles", "rain"),
    81: ("Chubascos", "rain"),
    82: ("Chubascos fuertes", "rain"),
    85: ("Chubascos de nieve", "snow"),
    86: ("Nieve fuerte", "snow"),
    95: ("Tormenta", "storm"),
    96: ("Tormenta con granizo", "storm"),
    99: ("Tormenta fuerte", "storm"),
}


def decode_wmo(code: int | None) -> tuple[str, str]:
    if code is None:
        return ("Sin datos", "cloud")
    return WMO_MAP.get(int(code), (f"Tiempo ({code})", "cloud"))


class WeatherCollector:
    """Open-Meteo weather collector (free, no API key, 10-minute cache)."""

    def __init__(self, location: str = WEATHER_LOCATION) -> None:
        self.default_location = location
        self._client = httpx.AsyncClient(timeout=6.0)
        self._coords_cache: dict[str, tuple[float, float, str]] = {
            "gijón": (DEFAULT_COORDS[0], DEFAULT_COORDS[1], "Gijón"),
            "gijon": (DEFAULT_COORDS[0], DEFAULT_COORDS[1], "Gijón"),
        }
        self._last_fetch = 0.0
        self._env_mtime: float | None = None
        self._env_vals: dict[str, str | None] = {}
        self._cached: dict[str, Any] = {
            "available": False,
            "location": location,
            "temp_c": None,
            "feels_like_c": None,
            "humidity_pct": None,
            "wind_kmh": None,
            "condition": "Cargando…",
            "icon": "cloud",
            "today_min_c": None,
            "today_max_c": None,
            "precip_prob_pct": None,
            "sunrise": None,
            "sunset": None,
            "uv_max": None,
            "hourly": [],
            "daily": [],
            "updated_at": None,
            "error": None,
        }

    async def close(self) -> None:
        await self._client.aclose()

    def _read_config(self) -> tuple[str, float | None, float | None]:
        try:
            st = ENV_FILE.stat()
            if self._env_mtime != st.st_mtime:
                self._env_vals = dict(dotenv_values(ENV_FILE))
                self._env_mtime = st.st_mtime
                self._last_fetch = 0.0  # Force refresh on .env change
        except OSError:
            pass

        loc = (
            (self._env_vals.get("WEATHER_LOCATION") or "").strip()
            or os.environ.get("WEATHER_LOCATION")
            or self.default_location
        )
        lat_raw = (self._env_vals.get("WEATHER_LAT") or "").strip() or WEATHER_LAT
        lon_raw = (self._env_vals.get("WEATHER_LON") or "").strip() or WEATHER_LON
        try:
            lat = float(lat_raw) if lat_raw else None
            lon = float(lon_raw) if lon_raw else None
        except ValueError:
            lat, lon = None, None
        return loc, lat, lon

    async def _resolve_coords(self, location: str, lat: float | None, lon: float | None) -> tuple[float, float, str]:
        if lat is not None and lon is not None:
            return lat, lon, location
        key = location.strip().lower()
        if key in self._coords_cache:
            return self._coords_cache[key]
        try:
            r = await self._client.get(
                "https://geocoding-api.open-meteo.com/v1/search",
                params={"name": location, "count": 1, "language": "es", "format": "json"},
            )
            if r.status_code == 200:
                results = r.json().get("results") or []
                if results:
                    top = results[0]
                    resolved = (float(top["latitude"]), float(top["longitude"]), str(top.get("name") or location))
                    self._coords_cache[key] = resolved
                    return resolved
        except Exception:
            pass
        return DEFAULT_COORDS[0], DEFAULT_COORDS[1], location

    async def collect(self, *, force: bool = False) -> dict[str, Any]:
        loc, lat_cfg, lon_cfg = self._read_config()
        now = time.time()
        if not force and self._cached.get("available") and (now - self._last_fetch) < CACHE_TTL_S:
            return self._cached
        if not force and self._last_fetch > 0 and (now - self._last_fetch) < 60.0:
            return self._cached

        self._last_fetch = now
        lat, lon, display_loc = await self._resolve_coords(loc, lat_cfg, lon_cfg)

        try:
            r = await self._client.get(
                "https://api.open-meteo.com/v1/forecast",
                params={
                    "latitude": lat,
                    "longitude": lon,
                    "current": "temperature_2m,relative_humidity_2m,apparent_temperature,weather_code,wind_speed_10m",
                    "hourly": "temperature_2m,precipitation_probability,weather_code",
                    "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max,sunrise,sunset,uv_index_max",
                    "timezone": "auto",
                    "forecast_days": 4,
                },
            )
            if r.status_code != 200:
                self._cached["error"] = f"HTTP {r.status_code}"
                return self._cached

            data = r.json()
            cur = data.get("current") or {}
            daily = data.get("daily") or {}
            hourly = data.get("hourly") or {}

            code = cur.get("weather_code")
            condition, icon = decode_wmo(code)

            now_local = datetime.now()
            times = hourly.get("time") or []
            temps = hourly.get("temperature_2m") or []
            probs = hourly.get("precipitation_probability") or []
            codes = hourly.get("weather_code") or []

            next_hours: list[dict[str, Any]] = []
            for idx, ts_str in enumerate(times):
                try:
                    dt = datetime.fromisoformat(str(ts_str))
                except ValueError:
                    continue
                if dt <= now_local:
                    continue
                _, h_icon = decode_wmo(codes[idx] if idx < len(codes) else None)
                next_hours.append(
                    {
                        "hour": dt.strftime("%H:%M"),
                        "temp_c": round(float(temps[idx]), 1) if idx < len(temps) and temps[idx] is not None else None,
                        "precip_prob": int(probs[idx]) if idx < len(probs) and probs[idx] is not None else 0,
                        "icon": h_icon,
                    }
                )
                if len(next_hours) >= 6:
                    break

            mins = daily.get("temperature_2m_min") or []
            maxs = daily.get("temperature_2m_max") or []
            pmax = daily.get("precipitation_probability_max") or []
            d_times = daily.get("time") or []
            d_codes = daily.get("weather_code") or []
            sunrises = daily.get("sunrise") or []
            sunsets = daily.get("sunset") or []
            uvs = daily.get("uv_index_max") or []

            day_names = ("LUN", "MAR", "MIÉ", "JUE", "VIE", "SÁB", "DOM")
            next_days: list[dict[str, Any]] = []
            for idx in range(1, min(len(d_times), 4)):
                try:
                    dt = datetime.fromisoformat(str(d_times[idx]))
                    day_lbl = day_names[dt.weekday()]
                except ValueError:
                    day_lbl = str(d_times[idx])[-5:]
                _, d_icon = decode_wmo(d_codes[idx] if idx < len(d_codes) else None)
                next_days.append(
                    {
                        "day": day_lbl,
                        "min_c": round(float(mins[idx]), 1) if idx < len(mins) and mins[idx] is not None else None,
                        "max_c": round(float(maxs[idx]), 1) if idx < len(maxs) and maxs[idx] is not None else None,
                        "precip_prob": int(pmax[idx]) if idx < len(pmax) and pmax[idx] is not None else 0,
                        "icon": d_icon,
                    }
                )

            def _fmt_hhmm(raw_ts: Any) -> str | None:
                if not isinstance(raw_ts, str) or "T" not in raw_ts:
                    return None
                return raw_ts.split("T", 1)[1][:5]

            self._cached = {
                "available": True,
                "location": display_loc,
                "temp_c": round(float(cur["temperature_2m"]), 1) if cur.get("temperature_2m") is not None else None,
                "feels_like_c": round(float(cur["apparent_temperature"]), 1) if cur.get("apparent_temperature") is not None else None,
                "humidity_pct": int(cur["relative_humidity_2m"]) if cur.get("relative_humidity_2m") is not None else None,
                "wind_kmh": round(float(cur["wind_speed_10m"]), 1) if cur.get("wind_speed_10m") is not None else None,
                "code": code,
                "condition": condition,
                "icon": icon,
                "today_min_c": round(float(mins[0]), 1) if mins else None,
                "today_max_c": round(float(maxs[0]), 1) if maxs else None,
                "precip_prob_pct": int(pmax[0]) if pmax and pmax[0] is not None else None,
                "sunrise": _fmt_hhmm(sunrises[0]) if sunrises else None,
                "sunset": _fmt_hhmm(sunsets[0]) if sunsets else None,
                "uv_max": round(float(uvs[0]), 1) if uvs and uvs[0] is not None else None,
                "hourly": next_hours,
                "daily": next_days,
                "updated_at": now,
                "error": None,
            }
        except Exception as exc:
            self._cached["error"] = type(exc).__name__

        return self._cached
