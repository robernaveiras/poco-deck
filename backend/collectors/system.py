from __future__ import annotations

import asyncio
import os
import time
from collections import deque
from pathlib import Path
from typing import Any

from backend.config import HISTORY_LEN

IGNORED_NET_PREFIXES = ("lo", "docker", "veth", "br-", "virbr", "tailscale", "wg")


def _read_cpu_totals() -> tuple[int, int] | None:
    try:
        line = Path("/proc/stat").read_text(encoding="utf-8").splitlines()[0]
        parts = [int(x) for x in line.split()[1:]]
        idle = parts[3] + (parts[4] if len(parts) > 4 else 0)
        total = sum(parts)
        return idle, total
    except (OSError, IndexError, ValueError):
        return None


def _read_ram() -> dict[str, Any]:
    info: dict[str, int] = {}
    try:
        for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
            parts = line.split()
            if len(parts) >= 2 and parts[0].endswith(":"):
                info[parts[0][:-1]] = int(parts[1])  # KiB
    except (OSError, ValueError):
        return {"used_gb": 0.0, "total_gb": 0.0, "percent": 0.0, "swap_used_gb": 0.0, "swap_total_gb": 0.0}

    total_kb = info.get("MemTotal", 0)
    avail_kb = info.get("MemAvailable", info.get("MemFree", 0))
    used_kb = max(0, total_kb - avail_kb)
    swap_total_kb = info.get("SwapTotal", 0)
    swap_used_kb = max(0, swap_total_kb - info.get("SwapFree", 0))

    return {
        "used_gb": round(used_kb / (1024 * 1024), 1),
        "total_gb": round(total_kb / (1024 * 1024), 1),
        "percent": round((used_kb / total_kb) * 100.0, 1) if total_kb > 0 else 0.0,
        "swap_used_gb": round(swap_used_kb / (1024 * 1024), 1),
        "swap_total_gb": round(swap_total_kb / (1024 * 1024), 1),
    }


def _read_net_counters() -> tuple[str, int, int]:
    best_iface = "net"
    best_total = -1
    rx_sum = 0
    tx_sum = 0
    try:
        for line in Path("/proc/net/dev").read_text(encoding="utf-8").splitlines()[2:]:
            if ":" not in line:
                continue
            iface, rest = line.split(":", 1)
            iface = iface.strip()
            if any(iface.startswith(p) for p in IGNORED_NET_PREFIXES):
                continue
            cols = rest.split()
            if len(cols) < 10:
                continue
            rx = int(cols[0])
            tx = int(cols[8])
            rx_sum += rx
            tx_sum += tx
            if (rx + tx) > best_total:
                best_total = rx + tx
                best_iface = iface
    except (OSError, ValueError):
        pass
    return best_iface, rx_sum, tx_sum


def _read_hwmon_temps() -> tuple[float | None, list[dict[str, Any]]]:
    cpu_temp: float | None = None
    nvme_temps: list[dict[str, Any]] = []
    hwmon_root = Path("/sys/class/hwmon")
    if not hwmon_root.is_dir():
        return None, []

    for hdir in sorted(hwmon_root.iterdir()):
        try:
            name = (hdir / "name").read_text(encoding="utf-8").strip().lower()
        except OSError:
            continue
        if name in ("coretemp", "k10temp", "zenpower", "cpu_thermal"):
            for inp in sorted(hdir.glob("temp*_input")):
                try:
                    val = int(inp.read_text(encoding="utf-8").strip()) / 1000.0
                    if 0.0 < val < 130.0:
                        cpu_temp = round(val, 1) if cpu_temp is None else round(max(cpu_temp, val), 1)
                        break
                except (OSError, ValueError):
                    continue
        elif name == "nvme":
            inp = hdir / "temp1_input"
            try:
                val = int(inp.read_text(encoding="utf-8").strip()) / 1000.0
                if 0.0 < val < 120.0:
                    nvme_temps.append({"name": f"NVMe {len(nvme_temps)}", "temp_c": round(val, 1)})
            except (OSError, ValueError):
                continue

    return cpu_temp, nvme_temps


def _read_disks() -> list[dict[str, Any]]:
    mounts = [("/", "Root")]
    home_path = Path.home()
    try:
        if os.stat(home_path).st_dev != os.stat("/").st_dev:
            mounts.append((str(home_path), "Home"))
    except OSError:
        pass

    disks: list[dict[str, Any]] = []
    for path, label in mounts:
        try:
            st = os.statvfs(path)
            total = st.f_blocks * st.f_frsize
            avail = st.f_bavail * st.f_frsize
            used = max(0, total - avail)
            disks.append(
                {
                    "mount": path,
                    "label": label,
                    "used_gb": round(used / (1024**3), 1),
                    "total_gb": round(total / (1024**3), 1),
                    "percent": round((used / total) * 100.0, 1) if total > 0 else 0.0,
                }
            )
        except OSError:
            continue
    return disks


def _read_top_processes(limit: int = 4) -> list[dict[str, Any]]:
    """Lightweight /proc scan for top RAM-consuming processes (no subprocess forks)."""
    page_kb = os.sysconf("SC_PAGE_SIZE") // 1024
    procs: list[dict[str, Any]] = []
    proc_root = Path("/proc")
    try:
        for entry in proc_root.iterdir():
            if not entry.name.isdigit():
                continue
            try:
                comm = (entry / "comm").read_text(encoding="utf-8", errors="replace").strip()
                statm = (entry / "statm").read_text(encoding="utf-8").split()
                rss_mb = round((int(statm[1]) * page_kb) / 1024.0, 1)
                if rss_mb >= 50.0:
                    procs.append({"pid": int(entry.name), "name": comm[:28], "ram_mb": rss_mb})
            except (OSError, IndexError, ValueError):
                continue
    except OSError:
        return []
    procs.sort(key=lambda p: p["ram_mb"], reverse=True)
    return procs[:limit]


class SystemCollector:
    """Zero-fork Linux system telemetry collector (/proc + /sys/class/hwmon)."""

    def __init__(self, history_len: int = HISTORY_LEN) -> None:
        self._prev_cpu: tuple[int, int] | None = _read_cpu_totals()
        _, rx0, tx0 = _read_net_counters()
        self._prev_net = (time.monotonic(), rx0, tx0)
        self._last_proc_scan = 0.0
        self._top_procs: list[dict[str, Any]] = []
        self._history: deque[dict[str, Any]] = deque(maxlen=history_len)

    def _collect_sync(self) -> dict[str, Any]:
        now_ts = round(time.time(), 1)
        now_mono = time.monotonic()

        # CPU %
        cur_cpu = _read_cpu_totals()
        cpu_pct = 0.0
        if cur_cpu and self._prev_cpu:
            d_idle = cur_cpu[0] - self._prev_cpu[0]
            d_total = cur_cpu[1] - self._prev_cpu[1]
            if d_total > 0:
                cpu_pct = round(max(0.0, min(100.0, (1.0 - d_idle / d_total) * 100.0)), 1)
        self._prev_cpu = cur_cpu

        try:
            load1, load5, load15 = os.getloadavg()
        except OSError:
            load1, load5, load15 = 0.0, 0.0, 0.0

        # Net MB/s
        iface, rx, tx = _read_net_counters()
        dt = max(0.1, now_mono - self._prev_net[0])
        rx_mbs = round(max(0.0, (rx - self._prev_net[1]) / dt / (1024 * 1024)), 2)
        tx_mbs = round(max(0.0, (tx - self._prev_net[2]) / dt / (1024 * 1024)), 2)
        self._prev_net = (now_mono, rx, tx)

        ram = _read_ram()
        cpu_temp, nvme_temps = _read_hwmon_temps()
        disks = _read_disks()

        if (now_mono - self._last_proc_scan) >= 3.0:
            self._top_procs = _read_top_processes(limit=4)
            self._last_proc_scan = now_mono

        self._history.append(
            {
                "t": now_ts,
                "cpu_pct": cpu_pct,
                "ram_pct": ram["percent"],
                "net_rx_mbs": rx_mbs,
                "net_tx_mbs": tx_mbs,
            }
        )

        return {
            "available": True,
            "cpu": {
                "percent": cpu_pct,
                "cores": os.cpu_count() or 1,
                "temp_c": cpu_temp,
                "load_1m": round(load1, 2),
                "load_5m": round(load5, 2),
                "load_15m": round(load15, 2),
            },
            "ram": ram,
            "net": {
                "iface": iface,
                "rx_mbs": rx_mbs,
                "tx_mbs": tx_mbs,
            },
            "disks": disks,
            "nvme_temps": nvme_temps,
            "top_processes": self._top_procs,
            "history": list(self._history),
        }

    async def collect(self) -> dict[str, Any]:
        return await asyncio.to_thread(self._collect_sync)
