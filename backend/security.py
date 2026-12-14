from __future__ import annotations

from urllib.parse import urlparse

from fastapi import Request, WebSocket
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from backend.config import PORT


def is_allowed_host(host: str | None, port: int = PORT) -> bool:
    if not host:
        return True
    h = host.strip().lower()
    allowed = {
        f"localhost:{port}",
        f"127.0.0.1:{port}",
        f"[::1]:{port}",
        "localhost",
        "127.0.0.1",
        "testserver",  # FastAPI TestClient
    }
    # Allow Vite dev server proxy in development
    if h.startswith("localhost:") or h.startswith("127.0.0.1:"):
        return True
    return h in allowed


def is_allowed_origin(origin: str | None, port: int = PORT) -> bool:
    """Validate browser Origin header to prevent CSWSH and cross-site local CSRF.

    Non-browser clients (CLI curl, scripts) omit Origin and are permitted on loopback.
    """
    if not origin:
        return True
    parsed = urlparse(origin.strip())
    if parsed.scheme not in ("http", "https"):
        return False
    hostname = (parsed.hostname or "").lower()
    if hostname not in ("localhost", "127.0.0.1", "::1"):
        return False
    # Allow Poco Deck port or local Vite dev server (5173)
    if parsed.port is not None and parsed.port not in (port, 5173):
        return False
    return True


def is_safe_phone_audio_path(path: str) -> bool:
    """Ensure notification sound paths read via ADB stay inside safe audio directories."""
    if not path or "\x00" in path or ".." in path:
        return False
    safe_prefixes = (
        "/system/",
        "/product/",
        "/vendor/",
        "/system_ext/",
        "/mi_ext/",
        "/storage/",
        "/sdcard/",
    )
    return path.startswith(safe_prefixes)


def validate_ws_headers(ws: WebSocket, port: int = PORT) -> bool:
    host = ws.headers.get("host")
    origin = ws.headers.get("origin")
    return is_allowed_host(host, port) and is_allowed_origin(origin, port)


class LocalOriginMiddleware(BaseHTTPMiddleware):
    """Blocks cross-origin browser requests to mutating /api/* endpoints."""

    def __init__(self, app, port: int = PORT) -> None:
        super().__init__(app)
        self.port = port

    async def dispatch(self, request: Request, call_next):
        if not is_allowed_host(request.headers.get("host"), self.port):
            return JSONResponse({"error": "forbidden host"}, status_code=403)
        if request.url.path.startswith("/api/") and request.method not in ("GET", "HEAD", "OPTIONS"):
            if not is_allowed_origin(request.headers.get("origin"), self.port):
                return JSONResponse({"error": "forbidden origin"}, status_code=403)
        return await call_next(request)
