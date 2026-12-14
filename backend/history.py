from __future__ import annotations

import asyncio
import sqlite3
import time
from pathlib import Path
from typing import Any

from backend.config import HISTORY_DB

RAW_SAMPLE_INTERVAL_S = 5.0
RAW_RETENTION_S = 3600.0        # 1 hour at 5s resolution (720 pts)
ROLLUP_RETENTION_S = 86400.0    # 24 hours at 60s resolution (1440 pts)


class HistoryStore:
    """Lightweight SQLite WAL store for 1h (5s) and 24h (1m) telemetry history."""

    def __init__(self, db_path: Path = HISTORY_DB) -> None:
        self.db_path = db_path
        self._last_raw_write = 0.0
        self._last_rollup_min = 0
        self._last_prune = 0.0
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.db_path, timeout=2.0)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        conn = self._connect()
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS gpu_samples (
                    ts REAL NOT NULL,
                    gpu_index INTEGER NOT NULL,
                    util REAL NOT NULL,
                    mem_pct REAL NOT NULL,
                    mem_used_mb REAL NOT NULL,
                    temp_c REAL NOT NULL,
                    power_w REAL NOT NULL,
                    PRIMARY KEY (gpu_index, ts)
                ) WITHOUT ROWID;

                CREATE TABLE IF NOT EXISTS gpu_rollup_1m (
                    ts REAL NOT NULL,
                    gpu_index INTEGER NOT NULL,
                    util REAL NOT NULL,
                    mem_pct REAL NOT NULL,
                    mem_used_mb REAL NOT NULL,
                    temp_c REAL NOT NULL,
                    power_w REAL NOT NULL,
                    PRIMARY KEY (gpu_index, ts)
                ) WITHOUT ROWID;

                CREATE TABLE IF NOT EXISTS strata_samples (
                    ts REAL PRIMARY KEY,
                    tok_s REAL NOT NULL,
                    prefill_tok_s REAL NOT NULL,
                    active INTEGER NOT NULL
                ) WITHOUT ROWID;

                CREATE TABLE IF NOT EXISTS strata_rollup_1m (
                    ts REAL PRIMARY KEY,
                    tok_s REAL NOT NULL,
                    prefill_tok_s REAL NOT NULL,
                    active REAL NOT NULL
                ) WITHOUT ROWID;

                CREATE TABLE IF NOT EXISTS sys_samples (
                    ts REAL PRIMARY KEY,
                    cpu_pct REAL NOT NULL,
                    ram_pct REAL NOT NULL,
                    net_rx_mbs REAL NOT NULL,
                    net_tx_mbs REAL NOT NULL
                ) WITHOUT ROWID;

                CREATE TABLE IF NOT EXISTS sys_rollup_1m (
                    ts REAL PRIMARY KEY,
                    cpu_pct REAL NOT NULL,
                    ram_pct REAL NOT NULL,
                    net_rx_mbs REAL NOT NULL,
                    net_tx_mbs REAL NOT NULL
                ) WITHOUT ROWID;
                """
            )
            conn.commit()
        finally:
            conn.close()

    def record_sync(
        self,
        *,
        ts: float,
        gpus: list[dict[str, Any]],
        strata_rates: dict[str, Any],
        strata_active: int,
        sys_data: dict[str, Any],
    ) -> bool:
        if (ts - self._last_raw_write) < RAW_SAMPLE_INTERVAL_S:
            return False
        self._last_raw_write = ts

        conn = self._connect()
        try:
            for g in gpus:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO gpu_samples
                    (ts, gpu_index, util, mem_pct, mem_used_mb, temp_c, power_w)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        ts,
                        int(g["index"]),
                        float(g.get("util_gpu") or 0.0),
                        float(g.get("mem_pct") or 0.0),
                        float(g.get("mem_used_mb") or 0.0),
                        float(g.get("temp_c") or 0.0),
                        float(g.get("power_w") or 0.0),
                    ),
                )

            conn.execute(
                """
                INSERT OR REPLACE INTO strata_samples (ts, tok_s, prefill_tok_s, active)
                VALUES (?, ?, ?, ?)
                """,
                (
                    ts,
                    float(strata_rates.get("answer_tok_s") or 0.0),
                    float(strata_rates.get("prefill_tok_s") or 0.0),
                    int(strata_active or 0),
                ),
            )

            cpu = sys_data.get("cpu") if isinstance(sys_data.get("cpu"), dict) else {}
            ram = sys_data.get("ram") if isinstance(sys_data.get("ram"), dict) else {}
            net = sys_data.get("net") if isinstance(sys_data.get("net"), dict) else {}
            conn.execute(
                """
                INSERT OR REPLACE INTO sys_samples (ts, cpu_pct, ram_pct, net_rx_mbs, net_tx_mbs)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    ts,
                    float(cpu.get("percent") or 0.0),
                    float(ram.get("percent") or 0.0),
                    float(net.get("rx_mbs") or 0.0),
                    float(net.get("tx_mbs") or 0.0),
                ),
            )

            # 1-minute rollup every minute boundary
            current_min = int(ts // 60)
            if current_min > self._last_rollup_min:
                bucket_ts = float(current_min * 60)
                window_start = bucket_ts - 60.0
                conn.execute(
                    """
                    INSERT OR REPLACE INTO gpu_rollup_1m
                    (ts, gpu_index, util, mem_pct, mem_used_mb, temp_c, power_w)
                    SELECT ?, gpu_index, AVG(util), AVG(mem_pct), AVG(mem_used_mb), MAX(temp_c), AVG(power_w)
                    FROM gpu_samples
                    WHERE ts >= ? AND ts <= ?
                    GROUP BY gpu_index
                    """,
                    (bucket_ts, window_start, ts),
                )
                conn.execute(
                    """
                    INSERT OR REPLACE INTO strata_rollup_1m (ts, tok_s, prefill_tok_s, active)
                    SELECT ?, MAX(tok_s), MAX(prefill_tok_s), AVG(active)
                    FROM strata_samples
                    WHERE ts >= ? AND ts <= ?
                    HAVING COUNT(*) > 0
                    """,
                    (bucket_ts, window_start, ts),
                )
                conn.execute(
                    """
                    INSERT OR REPLACE INTO sys_rollup_1m (ts, cpu_pct, ram_pct, net_rx_mbs, net_tx_mbs)
                    SELECT ?, AVG(cpu_pct), AVG(ram_pct), AVG(net_rx_mbs), AVG(net_tx_mbs)
                    FROM sys_samples
                    WHERE ts >= ? AND ts <= ?
                    HAVING COUNT(*) > 0
                    """,
                    (bucket_ts, window_start, ts),
                )
                self._last_rollup_min = current_min

            # Prune expired rows every 10 minutes
            if (ts - self._last_prune) >= 600.0:
                raw_cutoff = ts - RAW_RETENTION_S
                rollup_cutoff = ts - ROLLUP_RETENTION_S
                conn.execute("DELETE FROM gpu_samples WHERE ts < ?", (raw_cutoff,))
                conn.execute("DELETE FROM strata_samples WHERE ts < ?", (raw_cutoff,))
                conn.execute("DELETE FROM sys_samples WHERE ts < ?", (raw_cutoff,))
                conn.execute("DELETE FROM gpu_rollup_1m WHERE ts < ?", (rollup_cutoff,))
                conn.execute("DELETE FROM strata_rollup_1m WHERE ts < ?", (rollup_cutoff,))
                conn.execute("DELETE FROM sys_rollup_1m WHERE ts < ?", (rollup_cutoff,))
                self._last_prune = ts

            conn.commit()
            return True
        except sqlite3.Error:
            return False
        finally:
            conn.close()

    async def record(
        self,
        *,
        ts: float,
        gpus: list[dict[str, Any]],
        strata_rates: dict[str, Any],
        strata_active: int,
        sys_data: dict[str, Any],
    ) -> bool:
        return await asyncio.to_thread(
            self.record_sync,
            ts=ts,
            gpus=gpus,
            strata_rates=strata_rates,
            strata_active=strata_active,
            sys_data=sys_data,
        )

    def query_sync(self, window: str) -> dict[str, Any]:
        now = time.time()
        w = window.strip().lower()
        if w == "24h":
            since = now - ROLLUP_RETENTION_S
            gpu_table, strata_table, sys_table = "gpu_rollup_1m", "strata_rollup_1m", "sys_rollup_1m"
        elif w == "1h":
            since = now - RAW_RETENTION_S
            gpu_table, strata_table, sys_table = "gpu_samples", "strata_samples", "sys_samples"
        else:
            w = "10m"
            since = now - 600.0
            gpu_table, strata_table, sys_table = "gpu_samples", "strata_samples", "sys_samples"

        conn = self._connect()
        try:
            gpu_hist: dict[str, list[dict[str, Any]]] = {}
            for r in conn.execute(
                f"SELECT ts, gpu_index, util, mem_pct, mem_used_mb, temp_c, power_w FROM {gpu_table} WHERE ts >= ? ORDER BY ts ASC",
                (since,),
            ).fetchall():
                idx = str(r["gpu_index"])
                gpu_hist.setdefault(idx, []).append(
                    {
                        "t": round(float(r["ts"]), 1),
                        "util": round(float(r["util"]), 1),
                        "mem_pct": round(float(r["mem_pct"]), 1),
                        "mem_used_mb": round(float(r["mem_used_mb"])),
                        "temp_c": round(float(r["temp_c"]), 1),
                        "power_w": round(float(r["power_w"]), 1),
                    }
                )

            strata_hist = [
                {
                    "t": round(float(r["ts"]), 1),
                    "tok_s": round(float(r["tok_s"]), 1),
                    "prefill_tok_s": round(float(r["prefill_tok_s"]), 1),
                    "active": int(round(float(r["active"]))),
                }
                for r in conn.execute(
                    f"SELECT ts, tok_s, prefill_tok_s, active FROM {strata_table} WHERE ts >= ? ORDER BY ts ASC",
                    (since,),
                ).fetchall()
            ]

            sys_hist = [
                {
                    "t": round(float(r["ts"]), 1),
                    "cpu_pct": round(float(r["cpu_pct"]), 1),
                    "ram_pct": round(float(r["ram_pct"]), 1),
                    "net_rx_mbs": round(float(r["net_rx_mbs"]), 2),
                    "net_tx_mbs": round(float(r["net_tx_mbs"]), 2),
                }
                for r in conn.execute(
                    f"SELECT ts, cpu_pct, ram_pct, net_rx_mbs, net_tx_mbs FROM {sys_table} WHERE ts >= ? ORDER BY ts ASC",
                    (since,),
                ).fetchall()
            ]

            return {
                "window": w,
                "gpu": gpu_hist,
                "strata": strata_hist,
                "system": sys_hist,
            }
        finally:
            conn.close()

    async def query(self, window: str) -> dict[str, Any]:
        return await asyncio.to_thread(self.query_sync, window)
