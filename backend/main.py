from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import os
import shutil
import time
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from backend.adb_bridge import AdbBridge
from backend.alerts import AlertEngine
from backend.auto_switch import AutoSwitchEngine
from backend.collectors.antigravity import AntigravityCollector
from backend.collectors.calendar import CalendarCollector
from backend.collectors.gpu import GpuCollector
from backend.collectors.hackernews import HackerNewsCollector
from backend.collectors.hermes import HermesCollector
from backend.collectors.strata import StrataCollector
from backend.collectors.system import SystemCollector
from backend.collectors.theme import ThemeCollector
from backend.collectors.weather import WeatherCollector
from backend.config import (
    ENV_FILE,
    FRONTEND_DIST,
    HOST,
    IDLE_POLL_INTERVAL_S,
    POLL_INTERVAL_S,
    PORT,
)
from backend.history import HistoryStore
from backend.lock_sync import LockSyncWatcher
from backend.security import LocalOriginMiddleware, validate_ws_headers


def _frontend_build_id() -> str:
    idx = FRONTEND_DIST / "index.html"
    try:
        return hashlib.sha256(idx.read_bytes()).hexdigest()[:12]
    except OSError:
        return "dev"


def _section_hash(obj: Any) -> str:
    raw = json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
    return hashlib.blake2b(raw, digest_size=8).hexdigest()


VALID_VIEWS = ("desk", "gpus", "strata", "system", "sessions", "usage", "hn")
VIEW_ALIASES = {
    "desk": "desk",
    "home": "desk",
    "clima": "desk",
    "weather": "desk",
    "calendar": "desk",
    "calendario": "desk",
    "gpu": "gpus",
    "gpus": "gpus",
    "hardware": "gpus",
    "strata": "strata",
    "llm": "strata",
    "sys": "system",
    "system": "system",
    "sistema": "system",
    "pc": "system",
    "sessions": "sessions",
    "sesiones": "sessions",
    "ia": "sessions",
    "usage": "usage",
    "uso": "usage",
    "quota": "usage",
    "cuota": "usage",
    "hn": "hn",
    "news": "hn",
    "hackernews": "hn",
}


class ViewRequest(BaseModel):
    view: str


class AutoRequest(BaseModel):
    enabled: bool | None = None


class TelemetryHub:
    """Runs tiered collectors, SQLite history, auto-switch, and diff WebSocket fan-out."""

    def __init__(self) -> None:
        self.theme_collector = ThemeCollector()
        self.gpu_collector = GpuCollector()
        self.strata_collector = StrataCollector()
        self.system_collector = SystemCollector()
        self.hermes_collector = HermesCollector()
        self.antigravity_collector = AntigravityCollector()
        self.weather_collector = WeatherCollector()
        self.calendar_collector = CalendarCollector()
        self.hn_collector = HackerNewsCollector()

        self.history = HistoryStore()
        self.alerts = AlertEngine()
        self.auto_switch = AutoSwitchEngine()
        self.adb = AdbBridge(port=PORT)
        self.lock_sync = LockSyncWatcher(self.adb)

        self.clients: set[WebSocket] = set()
        self.latest_full: dict[str, Any] | None = None
        self.current_view: str = "gpus"

        # Tiered collector caches & diff hashes
        self._last_medium_poll = 0.0
        self._last_slow_poll = 0.0
        self._last_usage_refresh = 0.0
        self._cached_hermes: dict[str, Any] = {}
        self._cached_ag: dict[str, Any] = {}
        self._cached_weather: dict[str, Any] = {}
        self._cached_calendar: dict[str, Any] = {}
        self._cached_hn: dict[str, Any] = {}
        self._section_hashes: dict[str, str] = {}

        self._stop_event = asyncio.Event()
        self._tasks: list[asyncio.Task[Any]] = []

    def _warn_env_permissions(self) -> None:
        try:
            mode = ENV_FILE.stat().st_mode & 0o777
            if mode & 0o077:
                os.chmod(ENV_FILE, 0o600)
        except OSError:
            pass

    async def start(self) -> None:
        self._warn_env_permissions()
        await self._collect_once(force_all=True)
        self._tasks = [
            asyncio.create_task(self._telemetry_loop(), name="telemetry-loop"),
            asyncio.create_task(self.adb.run_forever(self._stop_event), name="adb-bridge"),
            asyncio.create_task(self.lock_sync.run_forever(self._stop_event), name="lock-sync"),
        ]

    async def stop(self) -> None:
        self._stop_event.set()
        for t in self._tasks:
            t.cancel()
        for t in self._tasks:
            with contextlib.suppress(asyncio.CancelledError):
                await t
        self.gpu_collector.close()
        await asyncio.gather(
            self.strata_collector.close(),
            self.weather_collector.close(),
            self.calendar_collector.close(),
            self.hn_collector.close(),
        )

    def resolve_view(self, target: str) -> str | None:
        key = target.strip().lower()
        if key == "next":
            idx = VALID_VIEWS.index(self.current_view)
            return VALID_VIEWS[(idx + 1) % len(VALID_VIEWS)]
        if key == "prev":
            idx = VALID_VIEWS.index(self.current_view)
            return VALID_VIEWS[(idx - 1) % len(VALID_VIEWS)]
        return VIEW_ALIASES.get(key)

    async def set_view(self, target: str, *, broadcast: bool = True, manual: bool = True) -> str | None:
        resolved = self.resolve_view(target)
        if resolved is None:
            return None
        if manual:
            self.auto_switch.record_manual_override()
        self.current_view = resolved
        if self.latest_full is not None:
            self.latest_full["current_view"] = resolved
            self.latest_full["auto_switch"] = self.auto_switch.state()
        if broadcast:
            await self.broadcast(
                {
                    "type": "set_view",
                    "view": resolved,
                    "auto_switch": self.auto_switch.state(),
                }
            )
        return resolved

    async def _collect_once(self, *, force_all: bool = False) -> tuple[dict[str, Any], dict[str, Any]]:
        now = time.time()
        now_mono = time.monotonic()

        # Fast tier (1s when active, 4s when idle): GPU (NVML), Strata, System (/proc)
        gpu_data, strata_data, sys_data = await asyncio.gather(
            self.gpu_collector.collect(),
            self.strata_collector.collect(),
            self.system_collector.collect(),
        )

        # Medium tier (2.5s): Hermes SQLite, Antigravity SQLite/transcripts
        if force_all or (now_mono - self._last_medium_poll) >= 2.5:
            self._last_medium_poll = now_mono
            self._cached_hermes, self._cached_ag = await asyncio.gather(
                self.hermes_collector.collect(),
                self.antigravity_collector.collect(),
            )

        # Slow tier (checked every 15s, collectors cache 5–10m internally; calendar countdowns stay fresh)
        if force_all or (now_mono - self._last_slow_poll) >= 15.0:
            self._last_slow_poll = now_mono
            self._cached_weather, self._cached_calendar, self._cached_hn = await asyncio.gather(
                self.weather_collector.collect(),
                self.calendar_collector.collect(),
                self.hn_collector.collect(),
            )

        theme_data = self.theme_collector.collect()
        device_data = dict(self.adb.state)

        # Persist 5s samples + 1m rollups into SQLite history.db
        await self.history.record(
            ts=now,
            gpus=gpu_data.get("gpus", []),
            strata_rates=strata_data.get("rates", {}),
            strata_active=int((strata_data.get("work") or {}).get("active") or 0),
            sys_data=sys_data,
        )

        new_alerts = self.alerts.evaluate(
            gpu_data=gpu_data,
            strata_data=strata_data,
            hermes_data=self._cached_hermes,
            antigravity_data=self._cached_ag,
            device_data=device_data,
            calendar_data=self._cached_calendar,
        )
        alerts_snap = self.alerts.snapshot()

        # Context-aware auto-switch
        auto_target = self.auto_switch.evaluate(
            current_view=self.current_view,
            strata_data=strata_data,
            hermes_data=self._cached_hermes,
            antigravity_data=self._cached_ag,
            calendar_data=self._cached_calendar,
            now=now,
        )
        if auto_target is not None:
            self.current_view = auto_target

        auto_state = self.auto_switch.state(now)
        build_id = _frontend_build_id()

        full_payload: dict[str, Any] = {
            "type": "snapshot",
            "build_id": build_id,
            "current_view": self.current_view,
            "auto_switch": auto_state,
            "lock_sync": self.lock_sync.status(),
            "server_time": now,
            "theme": theme_data,
            "device": device_data,
            "gpu": gpu_data,
            "strata": strata_data,
            "system": sys_data,
            "hermes": self._cached_hermes,
            "antigravity": self._cached_ag,
            "weather": self._cached_weather,
            "calendar": self._cached_calendar,
            "hn": self._cached_hn,
            "alerts": alerts_snap,
            "new_alerts": new_alerts,
        }
        self.latest_full = full_payload

        # Compact diff-based 1 Hz tick: always send fast-changing metrics + only changed sections
        gpu_latest_points = {
            idx: pts[-1]
            for idx, pts in gpu_data.get("history", {}).items()
            if pts
        }
        strata_hist = strata_data.get("history", [])
        sys_hist = sys_data.get("history", [])

        tick_payload: dict[str, Any] = {
            "type": "tick",
            "build_id": build_id,
            "current_view": self.current_view,
            "auto_switch": auto_state,
            "server_time": now,
            "gpu": {k: v for k, v in gpu_data.items() if k != "history"},
            "gpu_points": gpu_latest_points,
            "strata": {k: v for k, v in strata_data.items() if k != "history"},
            "strata_point": strata_hist[-1] if strata_hist else None,
            "system": {k: v for k, v in sys_data.items() if k != "history"},
            "system_point": sys_hist[-1] if sys_hist else None,
            "new_alerts": new_alerts,
        }

        diffable = {
            "theme": theme_data,
            "device": device_data,
            "hermes": self._cached_hermes,
            "antigravity": self._cached_ag,
            "weather": self._cached_weather,
            "calendar": self._cached_calendar,
            "hn": self._cached_hn,
            "alerts": alerts_snap,
        }
        for key, value in diffable.items():
            h = _section_hash(value)
            if self._section_hashes.get(key) != h:
                self._section_hashes[key] = h
                tick_payload[key] = value

        return full_payload, tick_payload

    async def broadcast(self, payload: dict[str, Any]) -> None:
        if not self.clients:
            return
        dead: list[WebSocket] = []
        for ws in list(self.clients):
            try:
                await ws.send_json(payload)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.clients.discard(ws)

    async def broadcast_alerts_update(self, new_alerts: list[dict[str, Any]] | None = None) -> None:
        snap = self.alerts.snapshot()
        self._section_hashes["alerts"] = _section_hash(snap)
        if self.latest_full is not None:
            self.latest_full["alerts"] = snap
        await self.broadcast(
            {
                "type": "alerts_update",
                "alerts": snap,
                "new_alerts": new_alerts or [],
            }
        )

    async def trigger_usage_refresh(self) -> bool:
        now = time.monotonic()
        if (now - self._last_usage_refresh) < 15.0:
            return False
        self._last_usage_refresh = now

        async def _run() -> None:
            await self.antigravity_collector.refresh_quota()
            self._last_medium_poll = 0.0

        asyncio.create_task(_run())
        return True

    async def _telemetry_loop(self) -> None:
        while not self._stop_event.is_set():
            t0 = time.monotonic()
            try:
                _, tick = await self._collect_once()
                if self.clients:
                    await self.broadcast(tick)
            except Exception:
                pass
            elapsed = time.monotonic() - t0
            target_interval = POLL_INTERVAL_S if self.clients else IDLE_POLL_INTERVAL_S
            sleep_s = max(0.2, target_interval - elapsed)
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=sleep_s)
            except TimeoutError:
                continue


hub = TelemetryHub()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    await hub.start()
    try:
        yield
    finally:
        await hub.stop()


app = FastAPI(title="Poco Deck", version="0.2.0", lifespan=lifespan)
app.add_middleware(LocalOriginMiddleware, port=PORT)


@app.get("/api/health")
async def api_health() -> dict[str, Any]:
    return {
        "ok": True,
        "version": "0.2.0",
        "port": PORT,
        "clients": len(hub.clients),
        "view": hub.current_view,
        "auto_switch": hub.auto_switch.state(),
    }


@app.get("/api/snapshot")
async def api_snapshot() -> JSONResponse:
    if hub.latest_full is None:
        full, _ = await hub._collect_once(force_all=True)
        return JSONResponse(full)
    return JSONResponse(hub.latest_full)


@app.get("/api/history")
async def api_history(window: str = Query("1h", pattern="^(10m|1h|24h)$")) -> JSONResponse:
    data = await hub.history.query(window)
    return JSONResponse(data)


@app.get("/api/view")
async def api_get_view() -> dict[str, Any]:
    return {"view": hub.current_view, "views": list(VALID_VIEWS), "auto_switch": hub.auto_switch.state()}


@app.post("/api/view")
async def api_set_view(body: ViewRequest) -> dict[str, Any]:
    resolved = await hub.set_view(body.view, broadcast=True, manual=True)
    if resolved is None:
        raise HTTPException(status_code=400, detail=f"Invalid view. Choose from: {', '.join(VALID_VIEWS)}, next, prev")
    return {"ok": True, "view": resolved}


@app.post("/api/view/{view_name}")
async def api_set_view_path(view_name: str) -> dict[str, Any]:
    resolved = await hub.set_view(view_name, broadcast=True, manual=True)
    if resolved is None:
        raise HTTPException(status_code=400, detail=f"Invalid view. Choose from: {', '.join(VALID_VIEWS)}, next, prev")
    return {"ok": True, "view": resolved}


@app.post("/api/auto")
async def api_set_auto(body: AutoRequest) -> dict[str, Any]:
    next_state = (not hub.auto_switch.enabled) if body.enabled is None else bool(body.enabled)
    hub.auto_switch.set_enabled(next_state)
    state = hub.auto_switch.state()
    await hub.broadcast({"type": "auto_update", "auto_switch": state})
    return {"ok": True, "auto_switch": state}


@app.post("/api/usage/refresh")
async def api_refresh_usage() -> dict[str, Any]:
    started = await hub.trigger_usage_refresh()
    return {"ok": True, "refreshing": started}


@app.post("/api/hn/refresh")
async def api_refresh_hn() -> dict[str, Any]:
    hub._cached_hn = await hub.hn_collector.collect(force=True)
    return {"ok": True, "available": hub._cached_hn.get("available", False)}


@app.post("/api/hn/{item_id}/open")
async def api_open_hn_item(item_id: int) -> dict[str, Any]:
    url = hub.hn_collector.get_safe_url(item_id)
    if not url:
        raise HTTPException(status_code=404, detail="HN item not found in cached feed")
    opener = shutil.which("xdg-open")
    if not opener:
        raise HTTPException(status_code=500, detail="xdg-open not available")
    await asyncio.create_subprocess_exec(
        opener,
        url,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.DEVNULL,
        start_new_session=True,
    )
    return {"ok": True, "url": url}


@app.get("/api/notification-sound")
async def api_notification_sound() -> Response:
    if hub.adb.notification_sound_bytes is None:
        return JSONResponse({"error": "notification sound unavailable"}, status_code=404)
    return Response(
        content=hub.adb.notification_sound_bytes,
        media_type=hub.adb.notification_sound_mime,
        headers={"Cache-Control": "no-cache"},
    )


@app.post("/api/alerts/{alert_id}/dismiss")
async def api_dismiss_alert(alert_id: str) -> dict[str, Any]:
    ok = hub.alerts.dismiss(alert_id)
    await hub.broadcast_alerts_update()
    return {"ok": ok}


@app.post("/api/alerts/dismiss-all")
async def api_dismiss_all() -> dict[str, Any]:
    hub.alerts.dismiss_all()
    await hub.broadcast_alerts_update()
    return {"ok": True}


@app.post("/api/alerts/test")
async def api_test_alert() -> dict[str, Any]:
    alert = hub.alerts.trigger_test()
    await hub.broadcast_alerts_update(new_alerts=[alert])
    return {"ok": True, "alert": alert}


@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket) -> None:
    if not validate_ws_headers(ws, port=PORT):
        await ws.close(code=1008)
        return
    await ws.accept()
    hub.clients.add(ws)
    try:
        if hub.latest_full is not None:
            await ws.send_json(hub.latest_full)
        while True:
            msg = await ws.receive_json()
            if not isinstance(msg, dict):
                continue
            action = msg.get("action")
            if action == "ping":
                await ws.send_json({"type": "pong", "ts": msg.get("ts")})
            elif action == "dismiss_alert" and isinstance(msg.get("id"), str):
                hub.alerts.dismiss(msg["id"])
                await hub.broadcast_alerts_update()
            elif action == "dismiss_all":
                hub.alerts.dismiss_all()
                await hub.broadcast_alerts_update()
            elif action == "test_alert":
                alert = hub.alerts.trigger_test()
                await hub.broadcast_alerts_update(new_alerts=[alert])
            elif action == "set_view" and isinstance(msg.get("view"), str):
                await hub.set_view(msg["view"], broadcast=True, manual=True)
            elif action == "set_auto":
                val = msg.get("enabled")
                next_val = (not hub.auto_switch.enabled) if val is None else bool(val)
                hub.auto_switch.set_enabled(next_val)
                await hub.broadcast({"type": "auto_update", "auto_switch": hub.auto_switch.state()})
            elif action == "refresh_usage":
                await hub.trigger_usage_refresh()
            elif action == "refresh_hn":
                hub._cached_hn = await hub.hn_collector.collect(force=True)
                hub._section_hashes.pop("hn", None)
    except WebSocketDisconnect:
        pass
    except Exception:
        pass
    finally:
        hub.clients.discard(ws)


# Static frontend assets (built by Vite into frontend/dist)
if (FRONTEND_DIST / "assets").exists():
    app.mount("/assets", StaticFiles(directory=FRONTEND_DIST / "assets"), name="assets")


@app.get("/{full_path:path}")
async def serve_spa(full_path: str):
    if full_path.startswith("api/"):
        return JSONResponse({"error": "not found"}, status_code=404)
    if FRONTEND_DIST.exists():
        candidate = (FRONTEND_DIST / full_path).resolve()
        if full_path and candidate.is_file() and FRONTEND_DIST.resolve() in candidate.parents:
            headers = {"Cache-Control": "no-store"} if candidate.suffix in (".html", ".json") else None
            return FileResponse(candidate, headers=headers)
        index = FRONTEND_DIST / "index.html"
        if index.is_file():
            return FileResponse(index, headers={"Cache-Control": "no-store, no-cache, must-revalidate"})
    return JSONResponse(
        {"status": "backend_running", "message": "Frontend not built yet. Run npm run build in frontend/."},
        status_code=200,
    )


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("backend.main:app", host=HOST, port=PORT, log_level="info")
