from __future__ import annotations

import asyncio
import contextlib
import hashlib
import time
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from backend.adb_bridge import AdbBridge
from backend.alerts import AlertEngine
from backend.collectors.antigravity import AntigravityCollector
from backend.collectors.gpu import GpuCollector
from backend.collectors.hermes import HermesCollector
from backend.collectors.strata import StrataCollector
from backend.collectors.theme import ThemeCollector
from backend.config import FRONTEND_DIST, HOST, POLL_INTERVAL_S, PORT


def _frontend_build_id() -> str:
    idx = FRONTEND_DIST / "index.html"
    try:
        return hashlib.sha256(idx.read_bytes()).hexdigest()[:12]
    except OSError:
        return "dev"


VALID_VIEWS = ("gpus", "strata", "sessions", "usage")
VIEW_ALIASES = {
    "gpu": "gpus",
    "gpus": "gpus",
    "hardware": "gpus",
    "strata": "strata",
    "llm": "strata",
    "sessions": "sessions",
    "sesiones": "sessions",
    "ia": "sessions",
    "usage": "usage",
    "uso": "usage",
    "quota": "usage",
    "cuota": "usage",
}


class ViewRequest(BaseModel):
    view: str


class TelemetryHub:
    """Runs collectors on a 1 Hz loop and fans snapshots out to WebSocket clients."""

    def __init__(self) -> None:
        self.theme_collector = ThemeCollector()
        self.gpu_collector = GpuCollector()
        self.strata_collector = StrataCollector()
        self.hermes_collector = HermesCollector()
        self.antigravity_collector = AntigravityCollector()
        self.alerts = AlertEngine()
        self.adb = AdbBridge(port=PORT)

        self.clients: set[WebSocket] = set()
        self.latest_full: dict[str, Any] | None = None
        self.current_view: str = "gpus"
        self._stop_event = asyncio.Event()
        self._tasks: list[asyncio.Task[Any]] = []

    def resolve_view(self, target: str) -> str | None:
        key = target.strip().lower()
        if key == "next":
            idx = VALID_VIEWS.index(self.current_view)
            return VALID_VIEWS[(idx + 1) % len(VALID_VIEWS)]
        if key == "prev":
            idx = VALID_VIEWS.index(self.current_view)
            return VALID_VIEWS[(idx - 1) % len(VALID_VIEWS)]
        return VIEW_ALIASES.get(key)

    async def set_view(self, target: str, *, broadcast: bool = True) -> str | None:
        resolved = self.resolve_view(target)
        if resolved is None:
            return None
        self.current_view = resolved
        if self.latest_full is not None:
            self.latest_full["current_view"] = resolved
        if broadcast:
            await self.broadcast({"type": "set_view", "view": resolved})
        return resolved

    async def start(self) -> None:
        await self._collect_once()
        self._tasks = [
            asyncio.create_task(self._telemetry_loop(), name="telemetry-loop"),
            asyncio.create_task(self.adb.run_forever(self._stop_event), name="adb-bridge"),
        ]

    async def stop(self) -> None:
        self._stop_event.set()
        for t in self._tasks:
            t.cancel()
        for t in self._tasks:
            with contextlib.suppress(asyncio.CancelledError):
                await t
        await self.strata_collector.close()

    async def _collect_once(self) -> tuple[dict[str, Any], dict[str, Any]]:
        gpu_data, strata_data, hermes_data, ag_data = await asyncio.gather(
            self.gpu_collector.collect(),
            self.strata_collector.collect(),
            self.hermes_collector.collect(),
            self.antigravity_collector.collect(),
        )
        theme_data = self.theme_collector.collect()
        new_alerts = self.alerts.evaluate(
            gpu_data=gpu_data,
            strata_data=strata_data,
            hermes_data=hermes_data,
            antigravity_data=ag_data,
        )
        alerts_snap = self.alerts.snapshot()
        now = time.time()

        build_id = _frontend_build_id()
        full_payload: dict[str, Any] = {
            "type": "snapshot",
            "build_id": build_id,
            "current_view": self.current_view,
            "server_time": now,
            "theme": theme_data,
            "device": dict(self.adb.state),
            "gpu": gpu_data,
            "strata": strata_data,
            "hermes": hermes_data,
            "antigravity": ag_data,
            "alerts": alerts_snap,
            "new_alerts": new_alerts,
        }
        self.latest_full = full_payload

        # Compact 1 Hz tick without resending full 600-point arrays
        gpu_latest_points = {
            idx: pts[-1]
            for idx, pts in gpu_data.get("history", {}).items()
            if pts
        }
        strata_hist = strata_data.get("history", [])
        strata_latest_point = strata_hist[-1] if strata_hist else None

        tick_payload: dict[str, Any] = {
            "type": "tick",
            "build_id": build_id,
            "current_view": self.current_view,
            "server_time": now,
            "theme": theme_data,
            "device": dict(self.adb.state),
            "gpu": {k: v for k, v in gpu_data.items() if k != "history"},
            "gpu_points": gpu_latest_points,
            "strata": {k: v for k, v in strata_data.items() if k != "history"},
            "strata_point": strata_latest_point,
            "hermes": hermes_data,
            "antigravity": ag_data,
            "alerts": alerts_snap,
            "new_alerts": new_alerts,
        }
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
        if self.latest_full is not None:
            self.latest_full["alerts"] = self.alerts.snapshot()
        await self.broadcast(
            {
                "type": "alerts_update",
                "alerts": self.alerts.snapshot(),
                "new_alerts": new_alerts or [],
            }
        )

    async def _telemetry_loop(self) -> None:
        while not self._stop_event.is_set():
            t0 = time.monotonic()
            try:
                _, tick = await self._collect_once()
                await self.broadcast(tick)
            except Exception:
                pass
            elapsed = time.monotonic() - t0
            sleep_s = max(0.2, POLL_INTERVAL_S - elapsed)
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


app = FastAPI(title="Poco Deck", version="0.1.0", lifespan=lifespan)


@app.get("/api/health")
async def api_health() -> dict[str, Any]:
    return {"ok": True, "port": PORT, "clients": len(hub.clients)}


@app.get("/api/snapshot")
async def api_snapshot() -> JSONResponse:
    if hub.latest_full is None:
        full, _ = await hub._collect_once()
        return JSONResponse(full)
    return JSONResponse(hub.latest_full)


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


@app.get("/api/view")
async def api_get_view() -> dict[str, Any]:
    return {"view": hub.current_view, "views": list(VALID_VIEWS)}


@app.post("/api/view")
async def api_set_view(body: ViewRequest) -> dict[str, Any]:
    resolved = await hub.set_view(body.view, broadcast=True)
    if resolved is None:
        raise HTTPException(status_code=400, detail=f"Invalid view. Choose from: {', '.join(VALID_VIEWS)}, next, prev")
    return {"ok": True, "view": resolved}


@app.post("/api/view/{view_name}")
async def api_set_view_path(view_name: str) -> dict[str, Any]:
    resolved = await hub.set_view(view_name, broadcast=True)
    if resolved is None:
        raise HTTPException(status_code=400, detail=f"Invalid view. Choose from: {', '.join(VALID_VIEWS)}, next, prev")
    return {"ok": True, "view": resolved}


@app.post("/api/usage/refresh")
async def api_refresh_usage() -> dict[str, Any]:
    asyncio.create_task(hub.antigravity_collector.refresh_quota())
    return {"ok": True, "refreshing": True}


@app.get("/api/notification-sound")
async def api_notification_sound() -> Response:
    if hub.adb.notification_sound_bytes is None:
        return JSONResponse({"error": "notification sound unavailable"}, status_code=404)
    return Response(
        content=hub.adb.notification_sound_bytes,
        media_type=hub.adb.notification_sound_mime,
        headers={"Cache-Control": "no-cache"},
    )


@app.post("/api/alerts/test")
async def api_test_alert() -> dict[str, Any]:
    alert = hub.alerts.trigger_test()
    await hub.broadcast_alerts_update(new_alerts=[alert])
    return {"ok": True, "alert": alert}


@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket) -> None:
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
                await hub.set_view(msg["view"], broadcast=True)
            elif action == "refresh_usage":
                asyncio.create_task(hub.antigravity_collector.refresh_quota())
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
