from __future__ import annotations

import asyncio
import csv
import io
import time
from collections import deque
from pathlib import Path
from typing import Any

from backend.config import HISTORY_LEN

try:
    import pynvml  # type: ignore[import-untyped]
except Exception:  # pragma: no cover
    pynvml = None

GPU_QUERY_FIELDS = (
    "index",
    "uuid",
    "name",
    "utilization.gpu",
    "utilization.memory",
    "memory.used",
    "memory.total",
    "temperature.gpu",
    "power.draw",
    "power.limit",
    "fan.speed",
    "clocks.gr",
    "clocks.mem",
    "pstate",
)

APPS_QUERY_FIELDS = (
    "gpu_uuid",
    "pid",
    "process_name",
    "used_memory",
)


def _to_float(val: str) -> float | None:
    s = val.strip()
    if not s or s.upper() in ("[N/A]", "N/A", "[NOT SUPPORTED]", "NOT SUPPORTED"):
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _to_int(val: str) -> int | None:
    f = _to_float(val)
    return int(round(f)) if f is not None else None


def _short_gpu_name(name: str) -> str:
    return name.replace("NVIDIA GeForce ", "").replace("NVIDIA ", "").strip()


def _friendly_process_label(pid: int, raw_name: str) -> str:
    first_tok = raw_name.strip().split()[0] if raw_name.strip() else ""
    base = Path(first_tok).name if first_tok else f"pid-{pid}"
    if base.startswith("renderD") or len(base) > 32:
        base = base[:28]
    try:
        raw_cmd = Path(f"/proc/{pid}/cmdline").read_bytes()
        parts = [p.decode("utf-8", errors="ignore") for p in raw_cmd.split(b"\x00") if p]
        if not parts:
            return base
        exe_name = Path(parts[0]).name or base
        joined = " ".join(parts)
        lower = joined.lower()
        if "strata" in lower:
            return f"Strata ({exe_name})"
        if "llama" in lower:
            return f"llama ({exe_name})"
        if "vllm" in lower:
            return "vLLM"
        if "ollama" in lower:
            return "Ollama"
        if "chrome" in exe_name.lower() or "chromium" in exe_name.lower():
            return "Chromium"
        if exe_name.startswith("python") and len(parts) > 1:
            script = Path(parts[1]).name
            return f"{exe_name} · {script}"[:36]
        return exe_name[:36]
    except OSError:
        pass
    return base[:36]


def parse_gpu_csv(text: str) -> list[dict[str, Any]]:
    gpus: list[dict[str, Any]] = []
    reader = csv.reader(io.StringIO(text.strip()))
    for row in reader:
        if len(row) < len(GPU_QUERY_FIELDS):
            continue
        idx = _to_int(row[0])
        if idx is None:
            continue
        mem_used = _to_float(row[5]) or 0.0
        mem_total = _to_float(row[6]) or 0.0
        mem_pct = round((mem_used / mem_total) * 100.0, 1) if mem_total > 0 else 0.0
        power_draw = _to_float(row[8])
        power_limit = _to_float(row[9])
        power_pct = (
            round((power_draw / power_limit) * 100.0, 1)
            if power_draw is not None and power_limit and power_limit > 0
            else 0.0
        )
        full_name = row[2].strip()
        gpus.append(
            {
                "index": idx,
                "uuid": row[1].strip(),
                "name": full_name,
                "short_name": _short_gpu_name(full_name),
                "util_gpu": _to_int(row[3]) or 0,
                "util_mem": _to_int(row[4]) or 0,
                "mem_used_mb": round(mem_used),
                "mem_total_mb": round(mem_total),
                "mem_pct": mem_pct,
                "temp_c": round(_to_float(row[7]) or 0.0, 1),
                "power_w": round(power_draw, 1) if power_draw is not None else None,
                "power_limit_w": round(power_limit, 1) if power_limit is not None else None,
                "power_pct": power_pct,
                "fan_pct": _to_int(row[10]),
                "clock_gr_mhz": _to_int(row[11]),
                "clock_mem_mhz": _to_int(row[12]),
                "pstate": row[13].strip(),
                "processes": [],
            }
        )
    return gpus


def parse_apps_csv(text: str) -> dict[str, list[dict[str, Any]]]:
    by_uuid: dict[str, list[dict[str, Any]]] = {}
    if not text.strip():
        return by_uuid
    reader = csv.reader(io.StringIO(text.strip()))
    for row in reader:
        if len(row) < len(APPS_QUERY_FIELDS):
            continue
        uuid = row[0].strip()
        pid = _to_int(row[1])
        if not uuid or pid is None:
            continue
        raw_name = row[2].strip()
        used_mb = _to_int(row[3]) or 0
        by_uuid.setdefault(uuid, []).append(
            {
                "pid": pid,
                "name": Path(raw_name.split()[0]).name if raw_name.split() else raw_name,
                "label": _friendly_process_label(pid, raw_name),
                "used_mb": used_mb,
            }
        )
    for procs in by_uuid.values():
        procs.sort(key=lambda p: p["used_mb"], reverse=True)
    return by_uuid


class GpuCollector:
    """Polls dual NVIDIA RTX cards via direct NVML (0 forks) with nvidia-smi fallback."""

    def __init__(self, history_len: int = HISTORY_LEN) -> None:
        self.history_len = history_len
        self._history: dict[int, deque[dict[str, Any]]] = {}
        self._nvml_ready = False
        self._init_nvml()

    def _init_nvml(self) -> None:
        if pynvml is None:
            return
        try:
            pynvml.nvmlInit()
            self._nvml_ready = True
        except Exception:
            self._nvml_ready = False

    def close(self) -> None:
        if self._nvml_ready and pynvml is not None:
            try:
                pynvml.nvmlShutdown()
            except Exception:
                pass
            self._nvml_ready = False

    def _collect_nvml_sync(self) -> list[dict[str, Any]] | None:
        if not self._nvml_ready or pynvml is None:
            return None
        try:
            count = pynvml.nvmlDeviceGetCount()
            gpus: list[dict[str, Any]] = []
            for idx in range(count):
                handle = pynvml.nvmlDeviceGetHandleByIndex(idx)
                name_raw = pynvml.nvmlDeviceGetName(handle)
                full_name = name_raw.decode("utf-8", errors="replace") if isinstance(name_raw, bytes) else str(name_raw)
                uuid_raw = pynvml.nvmlDeviceGetUUID(handle)
                uuid = uuid_raw.decode("utf-8", errors="replace") if isinstance(uuid_raw, bytes) else str(uuid_raw)

                try:
                    util = pynvml.nvmlDeviceGetUtilizationRates(handle)
                    util_gpu, util_mem = int(util.gpu), int(util.memory)
                except Exception:
                    util_gpu, util_mem = 0, 0

                mem = pynvml.nvmlDeviceGetMemoryInfo(handle)
                mem_used = mem.used / (1024 * 1024)
                mem_total = mem.total / (1024 * 1024)
                mem_pct = round((mem_used / mem_total) * 100.0, 1) if mem_total > 0 else 0.0

                try:
                    temp_c = float(pynvml.nvmlDeviceGetTemperature(handle, pynvml.NVML_TEMPERATURE_GPU))
                except Exception:
                    temp_c = 0.0

                try:
                    power_w: float | None = round(pynvml.nvmlDeviceGetPowerUsage(handle) / 1000.0, 1)
                except Exception:
                    power_w = None

                try:
                    power_limit: float | None = round(pynvml.nvmlDeviceGetEnforcedPowerLimit(handle) / 1000.0, 1)
                except Exception:
                    power_limit = None

                power_pct = (
                    round((power_w / power_limit) * 100.0, 1)
                    if power_w is not None and power_limit and power_limit > 0
                    else 0.0
                )

                try:
                    fan_pct: int | None = int(pynvml.nvmlDeviceGetFanSpeed(handle))
                except Exception:
                    fan_pct = None

                try:
                    clock_gr: int | None = int(pynvml.nvmlDeviceGetClockInfo(handle, pynvml.NVML_CLOCK_GRAPHICS))
                except Exception:
                    clock_gr = None

                try:
                    clock_mem: int | None = int(pynvml.nvmlDeviceGetClockInfo(handle, pynvml.NVML_CLOCK_MEM))
                except Exception:
                    clock_mem = None

                try:
                    pstate = f"P{int(pynvml.nvmlDeviceGetPerformanceState(handle))}"
                except Exception:
                    pstate = "P?"

                procs: list[dict[str, Any]] = []
                seen_pids: set[int] = set()
                for getter in ("nvmlDeviceGetComputeRunningProcesses", "nvmlDeviceGetGraphicsRunningProcesses"):
                    fn = getattr(pynvml, getter, None)
                    if fn is None:
                        continue
                    try:
                        for p in fn(handle):
                            pid = int(p.pid)
                            if pid in seen_pids:
                                continue
                            seen_pids.add(pid)
                            used_raw = getattr(p, "usedGpuMemory", 0) or 0
                            used_mb = int(round(used_raw / (1024 * 1024))) if used_raw > 0 else 0
                            if used_mb <= 0:
                                continue
                            try:
                                pname_raw = pynvml.nvmlSystemGetProcessName(pid)
                                raw_name = pname_raw.decode("utf-8", errors="replace") if isinstance(pname_raw, bytes) else str(pname_raw)
                            except Exception:
                                raw_name = f"pid-{pid}"
                            procs.append(
                                {
                                    "pid": pid,
                                    "name": Path(raw_name.split()[0]).name if raw_name.split() else raw_name,
                                    "label": _friendly_process_label(pid, raw_name),
                                    "used_mb": used_mb,
                                }
                            )
                    except Exception:
                        continue
                procs.sort(key=lambda x: x["used_mb"], reverse=True)

                gpus.append(
                    {
                        "index": idx,
                        "uuid": uuid,
                        "name": full_name,
                        "short_name": _short_gpu_name(full_name),
                        "util_gpu": util_gpu,
                        "util_mem": util_mem,
                        "mem_used_mb": round(mem_used),
                        "mem_total_mb": round(mem_total),
                        "mem_pct": mem_pct,
                        "temp_c": round(temp_c, 1),
                        "power_w": power_w,
                        "power_limit_w": power_limit,
                        "power_pct": power_pct,
                        "fan_pct": fan_pct,
                        "clock_gr_mhz": clock_gr,
                        "clock_mem_mhz": clock_mem,
                        "pstate": pstate,
                        "processes": procs,
                    }
                )
            return gpus
        except Exception:
            self._nvml_ready = False
            return None

    async def _run_nvidia_smi(self, query_flag: str, fields: tuple[str, ...]) -> str:
        proc = await asyncio.create_subprocess_exec(
            "nvidia-smi",
            f"--{query_flag}={','.join(fields)}",
            "--format=csv,noheader,nounits",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=2.5)
        except TimeoutError:
            proc.kill()
            return ""
        if proc.returncode != 0:
            return ""
        return stdout.decode("utf-8", errors="replace")

    async def collect(self) -> dict[str, Any]:
        now = round(time.time(), 1)
        gpus = await asyncio.to_thread(self._collect_nvml_sync)
        backend_kind = "nvml"

        if gpus is None:
            backend_kind = "nvidia-smi"
            try:
                gpu_csv, apps_csv = await asyncio.gather(
                    self._run_nvidia_smi("query-gpu", GPU_QUERY_FIELDS),
                    self._run_nvidia_smi("query-compute-apps", APPS_QUERY_FIELDS),
                )
            except FileNotFoundError:
                return {
                    "available": False,
                    "backend": "none",
                    "error": "nvidia-smi not found",
                    "gpus": [],
                    "totals": {
                        "mem_used_mb": 0,
                        "mem_total_mb": 0,
                        "mem_pct": 0.0,
                        "power_w": 0.0,
                        "power_limit_w": 0.0,
                        "max_temp_c": 0.0,
                    },
                    "history": {},
                }

            gpus = parse_gpu_csv(gpu_csv)
            apps_by_uuid = parse_apps_csv(apps_csv)
            for gpu in gpus:
                gpu["processes"] = apps_by_uuid.get(gpu["uuid"], [])

        for gpu in gpus:
            hist = self._history.setdefault(gpu["index"], deque(maxlen=self.history_len))
            hist.append(
                {
                    "t": now,
                    "util": gpu["util_gpu"],
                    "mem_pct": gpu["mem_pct"],
                    "mem_used_mb": gpu["mem_used_mb"],
                    "temp_c": gpu["temp_c"],
                    "power_w": gpu["power_w"] or 0.0,
                }
            )

        total_used = sum(g["mem_used_mb"] for g in gpus)
        total_vram = sum(g["mem_total_mb"] for g in gpus)
        total_power = round(sum((g["power_w"] or 0.0) for g in gpus), 1)
        total_limit = round(sum((g["power_limit_w"] or 0.0) for g in gpus), 1)
        max_temp = round(max((g["temp_c"] for g in gpus), default=0.0), 1)

        return {
            "available": bool(gpus),
            "backend": backend_kind,
            "error": None if gpus else "No NVIDIA GPUs detected",
            "gpus": gpus,
            "totals": {
                "mem_used_mb": total_used,
                "mem_total_mb": total_vram,
                "mem_pct": round((total_used / total_vram) * 100.0, 1) if total_vram > 0 else 0.0,
                "power_w": total_power,
                "power_limit_w": total_limit,
                "max_temp_c": max_temp,
            },
            "history": {str(idx): list(h) for idx, h in self._history.items()},
        }
