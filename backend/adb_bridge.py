from __future__ import annotations

import asyncio
import mimetypes
import os
import re
import time
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

from backend.security import is_safe_phone_audio_path

_ADB_ENV_PASSTHROUGH = (
    "PATH",
    "HOME",
    "USER",
    "LANG",
    "LC_ALL",
    "XDG_RUNTIME_DIR",
    "ANDROID_HOME",
    "ANDROID_USER_HOME",
    "ADB_VENDOR_KEYS",
    "ADB_SERVER_SOCKET",
)


def build_adb_env(base_env: dict[str, str] | None = None) -> dict[str, str]:
    """Build a minimal environment for adb without leaking app secrets (e.g. CALENDAR_ICS_URL)."""
    src = os.environ if base_env is None else base_env
    env = {k: src[k] for k in _ADB_ENV_PASSTHROUGH if k in src}
    # Disable mDNS discovery by default: poco-deck uses USB only, and mDNS startup
    # can exceed short poll timeouts and trigger adb fork-server SIGABRT crashes.
    env["ADB_MDNS"] = src.get("ADB_MDNS", "0")
    return env

KNOWN_MODELS = {
    "M2012K11AG": "POCO F3",
    "M2012K11AC": "Redmi K40",
    "alioth": "POCO F3",
}


def parse_adb_devices(output: str) -> list[dict[str, str]]:
    devices: list[dict[str, str]] = []
    for line in output.splitlines()[1:]:
        line = line.strip()
        if not line:
            continue
        parts = line.split()
        if len(parts) < 2:
            continue
        serial, state = parts[0], parts[1]
        meta: dict[str, str] = {"serial": serial, "state": state}
        for token in parts[2:]:
            if ":" in token:
                k, v = token.split(":", 1)
                meta[k] = v
        raw_model = meta.get("model") or meta.get("device") or "Android"
        meta["friendly_model"] = KNOWN_MODELS.get(raw_model, raw_model.replace("_", " "))
        devices.append(meta)
    return devices


def parse_battery_dumpsys(output: str) -> dict[str, Any]:
    level_m = re.search(r"^\s*level:\s*(\d+)", output, re.MULTILINE)
    temp_m = re.search(r"^\s*temperature:\s*(\d+)", output, re.MULTILINE)
    usb_m = re.search(r"^\s*USB powered:\s*(true|false)", output, re.MULTILINE | re.IGNORECASE)
    ac_m = re.search(r"^\s*AC powered:\s*(true|false)", output, re.MULTILINE | re.IGNORECASE)
    return {
        "battery_pct": int(level_m.group(1)) if level_m else None,
        "battery_temp_c": round(int(temp_m.group(1)) / 10.0, 1) if temp_m else None,
        "charging": (
            (usb_m is not None and usb_m.group(1).lower() == "true")
            or (ac_m is not None and ac_m.group(1).lower() == "true")
        ),
    }


class AdbBridge:
    """Maintains `adb reverse` USB tunnel and reads Poco F3 status."""

    def __init__(self, port: int) -> None:
        self.port = port
        self._last_battery_check = 0.0
        self._sound_serial: str | None = None
        self._server_ready: bool = False
        self._consecutive_errors: int = 0
        self.notification_sound_bytes: bytes | None = None
        self.notification_sound_mime: str = "audio/ogg"
        self.state: dict[str, Any] = {
            "connected": False,
            "state": "checking",
            "serial": None,
            "model": None,
            "reverse_active": False,
            "battery_pct": None,
            "battery_temp_c": None,
            "charging": None,
            "notification_sound": None,
            "error": None,
        }

    async def _run_adb_bytes(self, *args: str, timeout: float = 4.0) -> tuple[int, bytes]:
        try:
            proc = await asyncio.create_subprocess_exec(
                "adb",
                *args,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                env=build_adb_env(),
            )
        except FileNotFoundError:
            return 127, b""
        try:
            out, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout)
        except TimeoutError:
            proc.kill()
            await proc.wait()
            return 124, b""
        return proc.returncode or 0, out

    async def _load_notification_sound(self, serial: str) -> None:
        rc, uri_out, _ = await self._run_adb("-s", serial, "shell", "settings", "get", "system", "notification_sound")
        if rc != 0:
            return
        uri = uri_out.strip()
        if not uri or uri == "null":
            return

        file_path: str | None = None
        if uri.startswith("file://"):
            file_path = unquote(urlparse(uri).path)
        elif uri.startswith("/"):
            file_path = uri
        elif uri.startswith("content://"):
            qrc, qout, _ = await self._run_adb("-s", serial, "shell", "content", "query", "--uri", uri, "--projection", "_data")
            if qrc == 0:
                m = re.search(r"_data=([^\s,]+)", qout)
                if m:
                    file_path = m.group(1)

        if not file_path or not is_safe_phone_audio_path(file_path):
            return

        brc, data = await self._run_adb_bytes("-s", serial, "exec-out", "cat", file_path)
        if brc == 0 and 128 <= len(data) <= 2_500_000:
            mime, _ = mimetypes.guess_type(file_path)
            self.notification_sound_bytes = data
            self.notification_sound_mime = mime or "audio/ogg"
            self._sound_serial = serial
            self.state["notification_sound"] = Path(file_path).name

    async def _run_adb(self, *args: str, timeout: float = 5.0) -> tuple[int, str, str]:
        try:
            proc = await asyncio.create_subprocess_exec(
                "adb",
                *args,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                env=build_adb_env(),
            )
        except FileNotFoundError:
            return 127, "", "adb not installed"

        try:
            out, err = await asyncio.wait_for(proc.communicate(), timeout=timeout)
        except TimeoutError:
            proc.kill()
            await proc.wait()
            return 124, "", "adb timeout"
        return (
            proc.returncode or 0,
            out.decode("utf-8", errors="replace"),
            err.decode("utf-8", errors="replace").strip(),
        )

    async def _ensure_server(self) -> tuple[bool, str]:
        if self._server_ready:
            return True, ""
        # Give adb fork-server ample time to finish its startup handshake so we never
        # kill the client mid-ACK (which causes adb server SIGABRT / Broken pipe).
        rc, _, err = await self._run_adb("start-server", timeout=10.0)
        if rc == 0:
            self._server_ready = True
            return True, ""
        return False, err or f"adb start-server exit {rc}"

    async def poll_once(self) -> dict[str, Any]:
        ok, start_err = await self._ensure_server()
        if not ok:
            self._consecutive_errors += 1
            self.state.update(
                {
                    "connected": False,
                    "state": "error",
                    "reverse_active": False,
                    "error": start_err,
                }
            )
            return self.state

        rc, out, err = await self._run_adb("devices", "-l", timeout=5.0)
        if rc != 0:
            self._server_ready = False
            self._consecutive_errors += 1
            self.state.update(
                {
                    "connected": False,
                    "state": "error",
                    "reverse_active": False,
                    "error": err or f"adb exit {rc}",
                }
            )
            return self.state

        self._consecutive_errors = 0

        devices = parse_adb_devices(out)
        if not devices:
            self.state.update(
                {
                    "connected": False,
                    "state": "disconnected",
                    "serial": None,
                    "model": None,
                    "reverse_active": False,
                    "error": None,
                }
            )
            return self.state

        dev = next((d for d in devices if d["state"] == "device"), devices[0])
        serial = dev["serial"]
        dev_state = dev["state"]
        model = dev["friendly_model"]

        if dev_state != "device":
            self.state.update(
                {
                    "connected": False,
                    "state": dev_state,
                    "serial": serial,
                    "model": model,
                    "reverse_active": False,
                    "error": "Acepta la depuración USB en el Poco F3" if dev_state == "unauthorized" else dev_state,
                }
            )
            return self.state

        # Ensure adb reverse tcp:<port> tcp:<port>
        rev_rc, rev_out, _ = await self._run_adb("-s", serial, "reverse", "--list")
        target_spec = f"tcp:{self.port}"
        reverse_ok = rev_rc == 0 and f"{target_spec} {target_spec}" in rev_out
        if not reverse_ok:
            set_rc, _, set_err = await self._run_adb("-s", serial, "reverse", target_spec, target_spec)
            reverse_ok = set_rc == 0
            if not reverse_ok:
                self.state["error"] = set_err or "adb reverse failed"
            else:
                self.state["error"] = None
        else:
            self.state["error"] = None

        now = time.time()
        if (now - self._last_battery_check) >= 25.0:
            self._last_battery_check = now
            b_rc, b_out, _ = await self._run_adb("-s", serial, "shell", "dumpsys", "battery")
            if b_rc == 0:
                self.state.update(parse_battery_dumpsys(b_out))

        if self._sound_serial != serial or self.notification_sound_bytes is None:
            await self._load_notification_sound(serial)

        self.state.update(
            {
                "connected": True,
                "state": "connected",
                "serial": serial,
                "model": model,
                "reverse_active": reverse_ok,
            }
        )
        return self.state

    async def sleep_screen(self) -> bool:
        serial = self.state.get("serial")
        if not serial or not self.state.get("connected"):
            return False
        rc, _, _ = await self._run_adb("-s", serial, "shell", "input", "keyevent", "223")
        return rc == 0

    async def wake_screen(self) -> bool:
        serial = self.state.get("serial")
        if not serial or not self.state.get("connected"):
            return False
        rc, _, _ = await self._run_adb("-s", serial, "shell", "input", "keyevent", "224")
        # Ensure reverse tunnel is intact right after PC wake/unlock
        target_spec = f"tcp:{self.port}"
        await self._run_adb("-s", serial, "reverse", target_spec, target_spec)
        return rc == 0

    def _poll_interval(self) -> float:
        if self._consecutive_errors <= 0:
            return 5.0
        return min(30.0, 5.0 * (2 ** min(self._consecutive_errors - 1, 3)))

    async def run_forever(self, stop_event: asyncio.Event) -> None:
        while not stop_event.is_set():
            await self.poll_once()
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=self._poll_interval())
            except TimeoutError:
                continue
