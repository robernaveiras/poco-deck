from __future__ import annotations

import json
import os
import time
from collections import deque
from pathlib import Path
from typing import Any

import httpx

from dotenv import dotenv_values

from backend.config import ENV_FILE, HISTORY_LEN, STRATA_INSTALL_DIR, STRATA_URL_OVERRIDE


def _num(val: Any) -> float | None:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return None
    return float(val)


def discover_install_configs(install_dir: Path = STRATA_INSTALL_DIR) -> list[dict[str, Any]]:
    if not install_dir.exists():
        return []
    configs: list[tuple[float, dict[str, Any]]] = []
    for path in install_dir.glob("*.json"):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and ("port" in data or "model_name" in data):
                configs.append((path.stat().st_mtime, data))
        except (OSError, ValueError):
            continue
    configs.sort(key=lambda item: item[0], reverse=True)
    return [cfg for _, cfg in configs]


def normalize_strata_telemetry(
    raw: dict[str, Any],
    *,
    url: str,
    install_meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Normalize Strata /v1/telemetry (schema v1) or legacy /metrics+/v1/status."""
    if raw.get("schema_version") == 1 or ("work" in raw and "rates" in raw):
        model_obj = raw.get("model") if isinstance(raw.get("model"), dict) else {}
        work_obj = raw.get("work") if isinstance(raw.get("work"), dict) else {}
        rates_obj = raw.get("rates") if isinstance(raw.get("rates"), dict) else {}
        topo_obj = raw.get("topology") if isinstance(raw.get("topology"), dict) else {}
        totals_obj = raw.get("totals") if isinstance(raw.get("totals"), dict) else {}
        inst_obj = raw.get("instance") if isinstance(raw.get("instance"), dict) else {}

        slots = work_obj.get("slots") if isinstance(work_obj.get("slots"), list) else []
        recent = raw.get("recent") if isinstance(raw.get("recent"), list) else []

        answer_tok_s = _num(rates_obj.get("answer_tok_s"))
        prefill_tok_s = _num(rates_obj.get("prefill_tok_s"))
        active = int(_num(work_obj.get("active")) or 0)
        queued = int(_num(work_obj.get("queued")) or 0)
        waiting = int(_num(work_obj.get("waiting")) or 0)
        slots_effective = _num(work_obj.get("slots_effective"))
        occupied_slots = _num(work_obj.get("occupied_slots"))

        return {
            "online": True,
            "auth_required": False,
            "url": url,
            "state": inst_obj.get("state") or "ready",
            "boot_time": _num(inst_obj.get("boot_time")),
            "model": model_obj.get("id") or (install_meta or {}).get("model_name"),
            "shape_title": (install_meta or {}).get("shape_title"),
            "loaded": model_obj.get("loaded") if isinstance(model_obj.get("loaded"), bool) else True,
            "context": int(_num(model_obj.get("context")) or 0) or None,
            "rates": {
                "answer_tok_s": round(answer_tok_s, 1) if answer_tok_s is not None else None,
                "prefill_tok_s": round(prefill_tok_s, 1) if prefill_tok_s is not None else None,
            },
            "work": {
                "active": active,
                "queued": queued,
                "waiting": waiting,
                "occupied_slots": int(occupied_slots) if occupied_slots is not None else None,
                "slots_effective": int(slots_effective) if slots_effective is not None else None,
                "slots": [
                    {
                        "slot": s.get("slot"),
                        "state": s.get("state"),
                        "prompt_tokens": s.get("prompt_tokens"),
                        "generated": s.get("generated"),
                        "held_tokens": s.get("held_tokens"),
                        "elapsed_s": s.get("elapsed_s"),
                        "tok_s": round(s["tok_s"], 1) if isinstance(s.get("tok_s"), (int, float)) else None,
                    }
                    for s in slots[:16]
                    if isinstance(s, dict)
                ],
            },
            "topology": {
                "mode": topo_obj.get("mode"),
                "configured_split": topo_obj.get("configured_split") or (install_meta or {}).get("layer_split"),
                "selected_devices": topo_obj.get("selected_devices") or [],
                "gpu_roles": (install_meta or {}).get("gpu_roles") or {},
                "stages": topo_obj.get("stages") or [],
            },
            "totals": {
                "since": _num(totals_obj.get("since")),
                "requests": int(_num(totals_obj.get("requests")) or 0),
                "prompt_tokens": int(_num(totals_obj.get("prompt_tokens")) or 0),
                "output_tokens": int(_num(totals_obj.get("output_tokens")) or 0),
            },
            "recent": [
                {
                    "id": r.get("id"),
                    "time": r.get("time"),
                    "duration_s": r.get("duration_s"),
                    "finish": r.get("finish"),
                    "prompt_tokens": r.get("prompt_tokens"),
                    "reused": r.get("reused"),
                    "output_tokens": r.get("output_tokens"),
                    "first_engine_token_s": r.get("first_engine_token_s"),
                }
                for r in recent[-8:]
                if isinstance(r, dict)
            ],
        }

    if raw.get("_health_only"):
        health = raw.get("health") if isinstance(raw.get("health"), dict) else {}
        return {
            "online": True,
            "auth_required": bool(raw.get("_auth_required")),
            "url": url,
            "state": "ready" if health.get("loaded", True) else "loading",
            "boot_time": None,
            "model": health.get("model") or (install_meta or {}).get("model_name"),
            "shape_title": (install_meta or {}).get("shape_title"),
            "loaded": health.get("loaded") if isinstance(health.get("loaded"), bool) else True,
            "context": int(_num(health.get("max_context")) or 0) or None,
            "rates": {"answer_tok_s": None, "prefill_tok_s": None},
            "work": {
                "active": 0,
                "queued": 0,
                "waiting": 0,
                "occupied_slots": None,
                "slots_effective": None,
                "slots": [],
            },
            "topology": {
                "mode": "split" if (install_meta or {}).get("layer_split") else None,
                "configured_split": (install_meta or {}).get("layer_split"),
                "selected_devices": (install_meta or {}).get("gpu") or [],
                "gpu_roles": (install_meta or {}).get("gpu_roles") or {},
                "stages": [],
            },
            "totals": {"since": None, "requests": 0, "prompt_tokens": 0, "output_tokens": 0},
            "recent": [],
        }

    # Legacy /metrics + /v1/status merged object
    metrics = raw.get("metrics") if isinstance(raw.get("metrics"), dict) else {}
    status = raw.get("status") if isinstance(raw.get("status"), dict) else raw
    live = metrics.get("live") if isinstance(metrics.get("live"), dict) else {}
    totals = metrics.get("totals") if isinstance(metrics.get("totals"), dict) else {}
    concurrency = status.get("concurrency") if isinstance(status.get("concurrency"), dict) else {}
    slots = live.get("slots") if isinstance(live.get("slots"), list) else []
    recent = metrics.get("requests") if isinstance(metrics.get("requests"), list) else []

    answer_tok_s = _num(live.get("tok_s"))
    prefill_tok_s = _num(live.get("prefill_tok_s_mean"))
    active = (
        int(_num(live.get("running")) or 0)
        if "running" in live
        else (1 if live.get("state") in ("reading", "generating") else 0)
    )

    return {
        "online": True,
        "auth_required": False,
        "url": url,
        "state": "ready" if status.get("loaded", True) else "loading",
        "boot_time": _num(status.get("started")),
        "model": status.get("model") or (install_meta or {}).get("model_name"),
        "shape_title": (install_meta or {}).get("shape_title"),
        "loaded": status.get("loaded") if isinstance(status.get("loaded"), bool) else True,
        "context": int(_num(status.get("cache_max_tokens")) or 0) or None,
        "rates": {
            "answer_tok_s": round(answer_tok_s, 1) if answer_tok_s is not None else None,
            "prefill_tok_s": round(prefill_tok_s, 1) if prefill_tok_s is not None else None,
        },
        "work": {
            "active": active,
            "queued": int(_num(live.get("queued")) or 0),
            "waiting": int(_num(live.get("waiting")) or 0),
            "occupied_slots": sum(1 for s in slots if isinstance(s, dict) and s.get("state") != "idle")
            if slots
            else None,
            "slots_effective": int(_num(concurrency.get("serving")) or 0) or None,
            "slots": [
                {
                    "slot": s.get("slot"),
                    "state": s.get("state"),
                    "prompt_tokens": s.get("prompt_tokens"),
                    "generated": s.get("generated"),
                    "held_tokens": s.get("held_tokens"),
                    "elapsed_s": s.get("elapsed_s"),
                    "tok_s": round(s["tok_s"], 1) if isinstance(s.get("tok_s"), (int, float)) else None,
                }
                for s in slots[:16]
                if isinstance(s, dict)
            ],
        },
        "topology": {
            "mode": "split" if (install_meta or {}).get("layer_split") else None,
            "configured_split": (install_meta or {}).get("layer_split"),
            "selected_devices": (install_meta or {}).get("gpu") or [],
            "gpu_roles": (install_meta or {}).get("gpu_roles") or {},
            "stages": [],
        },
        "totals": {
            "since": _num(totals.get("since")),
            "requests": int(_num(totals.get("requests")) or 0),
            "prompt_tokens": int(_num(totals.get("prompt_tokens")) or 0),
            "output_tokens": int(_num(totals.get("output_tokens")) or 0),
        },
        "recent": [
            {
                "id": r.get("id"),
                "time": r.get("time"),
                "duration_s": r.get("duration_s"),
                "finish": r.get("finish"),
                "prompt_tokens": r.get("prompt_tokens"),
                "reused": r.get("reused"),
                "output_tokens": r.get("output_tokens"),
                "first_engine_token_s": r.get("first_engine_token_s"),
            }
            for r in recent[-8:]
            if isinstance(r, dict)
        ],
    }


class StrataCollector:
    """Polls the local Strata inference server for live LLM telemetry."""

    def __init__(
        self,
        install_dir: Path = STRATA_INSTALL_DIR,
        url_override: str | None = STRATA_URL_OVERRIDE,
        history_len: int = HISTORY_LEN,
    ) -> None:
        self.install_dir = install_dir
        self.url_override = url_override
        self._active_url: str | None = None
        self._history: deque[dict[str, Any]] = deque(maxlen=history_len)
        self._client = httpx.AsyncClient(timeout=0.75)
        self._env_mtime: float | None = None
        self._env_key: str | None = None

    async def close(self) -> None:
        await self._client.aclose()

    def _candidate_urls(self, configs: list[dict[str, Any]]) -> list[str]:
        urls: list[str] = []
        if self._active_url:
            urls.append(self._active_url)
        if self.url_override:
            u = self.url_override.rstrip("/")
            if u not in urls:
                urls.append(u)
        for cfg in configs:
            port = cfg.get("port")
            if isinstance(port, int) and 1 <= port <= 65535:
                u = f"http://127.0.0.1:{port}"
                if u not in urls:
                    urls.append(u)
        for fallback in ("http://127.0.0.1:8080", "http://127.0.0.1:8095"):
            if fallback not in urls:
                urls.append(fallback)
        return urls

    def _read_key_from_env_file(self) -> str | None:
        try:
            st = ENV_FILE.stat()
            if self._env_mtime != st.st_mtime:
                vals = dotenv_values(ENV_FILE)
                key = (vals.get("STRATA_TELEMETRY_KEY") or vals.get("STRATA_API_KEY") or "").strip()
                self._env_key = key or None
                self._env_mtime = st.st_mtime
        except OSError:
            self._env_key = None
            self._env_mtime = None
        return self._env_key

    def _auth_headers(self) -> dict[str, str]:
        headers = {"Accept": "application/json"}
        key = (
            self._read_key_from_env_file()
            or os.environ.get("STRATA_TELEMETRY_KEY")
            or os.environ.get("STRATA_API_KEY")
        )
        if key:
            headers["Authorization"] = f"Bearer {key}"
        return headers

    async def _fetch_url(self, base_url: str) -> dict[str, Any] | None:
        headers = self._auth_headers()
        auth_failed = False

        try:
            r = await self._client.get(f"{base_url}/v1/telemetry", headers=headers)
            if r.status_code == 200:
                data = r.json()
                if isinstance(data, dict):
                    return data
            elif r.status_code in (401, 403):
                auth_failed = True
            elif r.status_code != 404:
                return None
        except (httpx.HTTPError, ValueError):
            return None

        if not auth_failed:
            # Legacy server fallback: /metrics + /v1/status
            metrics_data: dict[str, Any] = {}
            status_data: dict[str, Any] = {}
            try:
                mr = await self._client.get(f"{base_url}/metrics", headers=headers)
                if mr.status_code == 200 and isinstance(mr.json(), dict):
                    metrics_data = mr.json()
                elif mr.status_code in (401, 403):
                    auth_failed = True
            except (httpx.HTTPError, ValueError):
                pass

            if not auth_failed:
                try:
                    sr = await self._client.get(f"{base_url}/v1/status", headers=headers)
                    if sr.status_code == 200 and isinstance(sr.json(), dict):
                        status_data = sr.json()
                    elif sr.status_code in (401, 403):
                        auth_failed = True
                except (httpx.HTTPError, ValueError):
                    pass

            if status_data or metrics_data:
                return {"metrics": metrics_data, "status": status_data}

        # Unauthenticated /health fallback so Strata still reports online, model, context
        try:
            hr = await self._client.get(f"{base_url}/health")
            if hr.status_code == 200:
                hdata = hr.json()
                if isinstance(hdata, dict) and hdata.get("service") == "strata":
                    return {"_health_only": True, "_auth_required": auth_failed or bool(hdata.get("api_key")), "health": hdata}
        except (httpx.HTTPError, ValueError):
            pass

        return None

    async def collect(self) -> dict[str, Any]:
        now = round(time.time(), 1)
        configs = discover_install_configs(self.install_dir)
        primary_cfg = configs[0] if configs else None

        for url in self._candidate_urls(configs):
            raw = await self._fetch_url(url)
            if raw is not None:
                self._active_url = url
                live_model = (
                    raw.get("health", {}).get("model")
                    if raw.get("_health_only")
                    else (raw.get("model", {}).get("id") if isinstance(raw.get("model"), dict) else raw.get("status", {}).get("model"))
                )
                matched_cfg = primary_cfg
                for cfg in configs:
                    if live_model and cfg.get("model_name") == live_model:
                        matched_cfg = cfg
                        break
                else:
                    for cfg in configs:
                        if f":{cfg.get('port')}" in url:
                            matched_cfg = cfg
                            break
                snap = normalize_strata_telemetry(raw, url=url, install_meta=matched_cfg)
                self._history.append(
                    {
                        "t": now,
                        "tok_s": snap["rates"]["answer_tok_s"] or 0.0,
                        "prefill_tok_s": snap["rates"]["prefill_tok_s"] or 0.0,
                        "active": snap["work"]["active"],
                    }
                )
                snap["history"] = list(self._history)
                return snap

        self._active_url = None
        self._history.append({"t": now, "tok_s": 0.0, "prefill_tok_s": 0.0, "active": 0})
        return {
            "online": False,
            "auth_required": False,
            "url": None,
            "state": "offline",
            "boot_time": None,
            "model": (primary_cfg or {}).get("model_name"),
            "shape_title": (primary_cfg or {}).get("shape_title"),
            "loaded": False,
            "context": None,
            "rates": {"answer_tok_s": None, "prefill_tok_s": None},
            "work": {
                "active": 0,
                "queued": 0,
                "waiting": 0,
                "occupied_slots": 0,
                "slots_effective": None,
                "slots": [],
            },
            "topology": {
                "mode": None,
                "configured_split": (primary_cfg or {}).get("layer_split"),
                "selected_devices": (primary_cfg or {}).get("gpu") or [],
                "gpu_roles": (primary_cfg or {}).get("gpu_roles") or {},
                "stages": [],
            },
            "totals": {"since": None, "requests": 0, "prompt_tokens": 0, "output_tokens": 0},
            "recent": [],
            "history": list(self._history),
        }
