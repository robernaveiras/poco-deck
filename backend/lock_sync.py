from __future__ import annotations

import asyncio
import os
from typing import Any

from backend.adb_bridge import AdbBridge
from backend.config import LOCK_SYNC_ENABLED


def parse_prepare_for_sleep_line(line: str) -> bool | None:
    """Parse `gdbus monitor` output for org.freedesktop.login1.Manager.PrepareForSleep."""
    if "PrepareForSleep" not in line:
        return None
    if "(true," in line or "(true)" in line:
        return True
    if "(false," in line or "(false)" in line:
        return False
    return None


class LockSyncWatcher:
    """Syncs Poco F3 screen sleep/wake with PC lock screen and suspend/resume."""

    def __init__(self, adb: AdbBridge, enabled: bool = LOCK_SYNC_ENABLED) -> None:
        self.adb = adb
        self.enabled = enabled
        self.pc_locked = False
        self.pc_sleeping = False
        self._phone_asleep = False
        self._session_id = os.environ.get("XDG_SESSION_ID")

    async def _run_cmd(self, *args: str, timeout: float = 2.0) -> tuple[int, str]:
        try:
            proc = await asyncio.create_subprocess_exec(
                *args,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
            )
        except FileNotFoundError:
            return 127, ""
        try:
            out, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout)
        except TimeoutError:
            proc.kill()
            return 124, ""
        return proc.returncode or 0, out.decode("utf-8", errors="replace").strip()

    async def _resolve_session_id(self) -> str | None:
        if self._session_id:
            return self._session_id
        rc, out = await self._run_cmd("loginctl", "list-sessions", "--no-legend")
        if rc != 0 or not out:
            return None
        user = os.environ.get("USER", "")
        for line in out.splitlines():
            parts = line.split()
            if len(parts) >= 3 and (not user or parts[2] == user):
                self._session_id = parts[0]
                return self._session_id
        return None

    async def _check_locked(self) -> bool:
        sid = await self._resolve_session_id()
        if sid:
            rc, out = await self._run_cmd("loginctl", "show-session", sid, "-p", "LockedHint", "--value")
            if rc == 0 and out.lower() in ("yes", "true", "1"):
                return True
        # Also detect standalone Wayland lock screen process if running
        rc2, _ = await self._run_cmd("pgrep", "-x", "hyprlock")
        return rc2 == 0

    async def _apply_state(self) -> None:
        should_sleep = self.pc_locked or self.pc_sleeping
        if should_sleep and not self._phone_asleep:
            ok = await self.adb.sleep_screen()
            if ok:
                self._phone_asleep = True
        elif not should_sleep and self._phone_asleep:
            ok = await self.adb.wake_screen()
            if ok:
                self._phone_asleep = False

    async def _watch_sleep_dbus(self, stop_event: asyncio.Event) -> None:
        """Listen to systemd-logind PrepareForSleep D-Bus signal."""
        while not stop_event.is_set():
            try:
                proc = await asyncio.create_subprocess_exec(
                    "gdbus",
                    "monitor",
                    "--system",
                    "--dest",
                    "org.freedesktop.login1",
                    "--object-path",
                    "/org/freedesktop/login1",
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.DEVNULL,
                )
            except FileNotFoundError:
                return

            try:
                assert proc.stdout is not None
                while not stop_event.is_set():
                    line_bytes = await proc.stdout.readline()
                    if not line_bytes:
                        break
                    line = line_bytes.decode("utf-8", errors="replace").strip()
                    sleeping = parse_prepare_for_sleep_line(line)
                    if sleeping is True:
                        self.pc_sleeping = True
                        await self._apply_state()
                    elif sleeping is False:
                        self.pc_sleeping = False
                        await asyncio.sleep(1.0)  # Let USB bus re-enumerate after resume
                        await self.adb.poll_once()
                        await self._apply_state()
            finally:
                if proc.returncode is None:
                    proc.kill()
                    await proc.wait()
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=5.0)
            except TimeoutError:
                continue

    async def _watch_lock_poll(self, stop_event: asyncio.Event) -> None:
        while not stop_event.is_set():
            try:
                self.pc_locked = await self._check_locked()
                await self._apply_state()
            except Exception:
                pass
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=2.5)
            except TimeoutError:
                continue

    async def run_forever(self, stop_event: asyncio.Event) -> None:
        if not self.enabled:
            return
        await asyncio.gather(
            self._watch_sleep_dbus(stop_event),
            self._watch_lock_poll(stop_event),
        )

    def status(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "pc_locked": self.pc_locked,
            "pc_sleeping": self.pc_sleeping,
            "phone_asleep": self._phone_asleep,
        }
