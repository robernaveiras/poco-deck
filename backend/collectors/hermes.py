from __future__ import annotations

import asyncio
import json
import sqlite3
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from backend.config import HERMES_DIR


def _read_json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _start_of_local_day_ts() -> float:
    return datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp()


def _project_label(cwd: str | None, git_repo_root: str | None) -> str | None:
    target = git_repo_root or cwd
    if not target:
        return None
    name = Path(target).name
    return name or target


class HermesCollector:
    """Read-only collector for Hermes sessions, live phases, gateway, and token usage."""

    def __init__(self, hermes_dir: Path = HERMES_DIR) -> None:
        self.hermes_dir = hermes_dir

    def _collect_sync(self) -> dict[str, Any]:
        now = time.time()
        db_path = self.hermes_dir / "state.db"
        live_raw = _read_json(self.hermes_dir / "conduit-live-steps.json")
        gateway_raw = _read_json(self.hermes_dir / "gateway_state.json")

        live_at = live_raw.get("at") if isinstance(live_raw.get("at"), (int, float)) else 0.0
        live_fresh = (now - live_at) <= 180.0
        live_steps = live_raw.get("steps") if (live_fresh and isinstance(live_raw.get("steps"), dict)) else {}

        gateway_platforms = gateway_raw.get("platforms") if isinstance(gateway_raw.get("platforms"), dict) else {}
        gateway_attention_reasons = [
            f"{name}: {info.get('error_message') or info.get('state') or 'requiere atención'}"
            for name, info in gateway_platforms.items()
            if isinstance(info, dict) and bool(info.get("needs_attention"))
        ]
        gateway_needs_attention = bool(gateway_attention_reasons)
        gateway_info = {
            "state": gateway_raw.get("gateway_state") or "unknown",
            "active_agents": int(gateway_raw.get("active_agents") or 0),
            "active_work": gateway_raw.get("active_work"),
            "needs_attention": gateway_needs_attention,
            "attention_reason": "; ".join(gateway_attention_reasons)[:160] if gateway_attention_reasons else None,
            "platforms": {
                name: {
                    "state": info.get("state"),
                    "needs_attention": bool(info.get("needs_attention")),
                    "error_message": info.get("error_message"),
                }
                for name, info in gateway_platforms.items()
                if isinstance(info, dict)
            },
        }

        if not db_path.exists():
            return {
                "available": False,
                "gateway": gateway_info,
                "sessions": [],
                "usage_today": _empty_usage(),
                "usage_7d": _empty_usage(),
                "models_today": [],
                "models_7d": [],
            }

        sessions: list[dict[str, Any]] = []
        usage_today = _empty_usage()
        usage_7d = _empty_usage()
        models_today: list[dict[str, Any]] = []
        models_7d: list[dict[str, Any]] = []

        try:
            conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=0.5)
            conn.row_factory = sqlite3.Row
            try:
                rows = conn.execute(
                    """
                    SELECT
                        id, source, display_name, model, started_at, ended_at,
                        end_reason, message_count, tool_call_count,
                        input_tokens, output_tokens, cache_read_tokens,
                        cache_write_tokens, reasoning_tokens,
                        cwd, git_branch, git_repo_root,
                        billing_provider, estimated_cost_usd, actual_cost_usd,
                        title, last_activity_at, last_activity_description,
                        api_call_count, handoff_state, handoff_error, archived
                    FROM sessions
                    WHERE COALESCE(hidden, 0) = 0
                    ORDER BY COALESCE(last_activity_at, started_at) DESC
                    LIMIT 25
                    """
                ).fetchall()

                for row in rows:
                    sid = row["id"]
                    ended_at = row["ended_at"]
                    last_at = row["last_activity_at"] or row["started_at"] or 0.0
                    live = live_steps.get(sid) if isinstance(live_steps.get(sid), dict) else None
                    live_phase = live.get("phase") if (live and ended_at is None) else None
                    live_tool = live.get("tool") if (live and ended_at is None) else None

                    if row["handoff_error"]:
                        status = "attention"
                    elif live_phase:
                        status = "running"
                    elif ended_at is None and (now - last_at) <= 20.0:
                        status = "running"
                    elif ended_at is None:
                        status = "idle"
                    else:
                        status = "completed"

                    in_tok = int(row["input_tokens"] or 0)
                    out_tok = int(row["output_tokens"] or 0)
                    cache_r = int(row["cache_read_tokens"] or 0)
                    cache_w = int(row["cache_write_tokens"] or 0)
                    reason_tok = int(row["reasoning_tokens"] or 0)
                    cost = row["actual_cost_usd"] if row["actual_cost_usd"] is not None else row["estimated_cost_usd"]

                    attention_reason: str | None = None
                    if status == "attention":
                        attention_reason = str(row["handoff_error"]).strip()[:140]
                        if not attention_reason:
                            try:
                                mrow = conn.execute(
                                    "SELECT content, tool_name FROM messages WHERE session_id = ? ORDER BY id DESC LIMIT 1",
                                    (sid,),
                                ).fetchone()
                                if mrow and mrow["content"]:
                                    first = next((ln.strip() for ln in str(mrow["content"]).splitlines() if ln.strip()), "")
                                    attention_reason = first[:140] or None
                            except sqlite3.Error:
                                pass

                    sessions.append(
                        {
                            "id": f"hermes:{sid}",
                            "raw_id": sid,
                            "provider": "hermes",
                            "title": (row["title"] or row["display_name"] or sid[:16]).strip(),
                            "status": status,
                            "attention_reason": attention_reason,
                            "phase": live_phase,
                            "tool": live_tool,
                            "source": row["source"] or "local",
                            "model": row["model"],
                            "project": _project_label(row["cwd"], row["git_repo_root"]),
                            "git_branch": row["git_branch"],
                            "started_at": row["started_at"],
                            "ended_at": ended_at,
                            "updated_at": last_at,
                            "last_activity": row["last_activity_description"],
                            "message_count": int(row["message_count"] or 0),
                            "tool_call_count": int(row["tool_call_count"] or 0),
                            "api_call_count": int(row["api_call_count"] or 0),
                            "tokens": {
                                "input": in_tok,
                                "output": out_tok,
                                "cache_read": cache_r,
                                "cache_write": cache_w,
                                "reasoning": reason_tok,
                                "total": in_tok + out_tok,
                            },
                            "cost_usd": round(float(cost), 4) if cost is not None else 0.0,
                            "billing_provider": row["billing_provider"],
                            "error": row["handoff_error"],
                        }
                    )

                day_start = _start_of_local_day_ts()
                week_start = now - 7 * 86400.0

                usage_today = _query_usage_since(conn, day_start)
                usage_7d = _query_usage_since(conn, week_start)
                models_today = _query_models_since(conn, day_start)
                models_7d = _query_models_since(conn, week_start)
            finally:
                conn.close()
        except sqlite3.Error:
            pass

        return {
            "available": True,
            "gateway": gateway_info,
            "sessions": sessions,
            "usage_today": usage_today,
            "usage_7d": usage_7d,
            "models_today": models_today,
            "models_7d": models_7d,
        }

    async def collect(self) -> dict[str, Any]:
        return await asyncio.to_thread(self._collect_sync)


def _empty_usage() -> dict[str, Any]:
    return {
        "sessions": 0,
        "api_calls": 0,
        "input_tokens": 0,
        "output_tokens": 0,
        "cache_read_tokens": 0,
        "reasoning_tokens": 0,
        "total_tokens": 0,
        "cost_usd": 0.0,
    }


def _query_usage_since(conn: sqlite3.Connection, since_ts: float) -> dict[str, Any]:
    row = conn.execute(
        """
        SELECT
            COUNT(*) AS sessions,
            COALESCE(SUM(api_call_count), 0) AS api_calls,
            COALESCE(SUM(input_tokens), 0) AS input_tokens,
            COALESCE(SUM(output_tokens), 0) AS output_tokens,
            COALESCE(SUM(cache_read_tokens), 0) AS cache_read_tokens,
            COALESCE(SUM(reasoning_tokens), 0) AS reasoning_tokens,
            COALESCE(SUM(COALESCE(actual_cost_usd, estimated_cost_usd, 0.0)), 0.0) AS cost_usd
        FROM sessions
        WHERE COALESCE(last_activity_at, started_at) >= ?
        """,
        (since_ts,),
    ).fetchone()
    if not row:
        return _empty_usage()
    in_tok = int(row["input_tokens"] or 0)
    out_tok = int(row["output_tokens"] or 0)
    return {
        "sessions": int(row["sessions"] or 0),
        "api_calls": int(row["api_calls"] or 0),
        "input_tokens": in_tok,
        "output_tokens": out_tok,
        "cache_read_tokens": int(row["cache_read_tokens"] or 0),
        "reasoning_tokens": int(row["reasoning_tokens"] or 0),
        "total_tokens": in_tok + out_tok,
        "cost_usd": round(float(row["cost_usd"] or 0.0), 4),
    }


def _query_models_since(conn: sqlite3.Connection, since_ts: float) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT
            COALESCE(model, 'unknown') AS model,
            COUNT(*) AS sessions,
            COALESCE(SUM(api_call_count), 0) AS api_calls,
            COALESCE(SUM(input_tokens), 0) AS input_tokens,
            COALESCE(SUM(output_tokens), 0) AS output_tokens,
            COALESCE(SUM(cache_read_tokens), 0) AS cache_read_tokens,
            COALESCE(SUM(reasoning_tokens), 0) AS reasoning_tokens
        FROM sessions
        WHERE COALESCE(last_activity_at, started_at) >= ?
        GROUP BY COALESCE(model, 'unknown')
        ORDER BY (COALESCE(SUM(input_tokens), 0) + COALESCE(SUM(output_tokens), 0)) DESC
        LIMIT 6
        """,
        (since_ts,),
    ).fetchall()
    return [
        {
            "model": r["model"],
            "sessions": int(r["sessions"]),
            "api_calls": int(r["api_calls"]),
            "input_tokens": int(r["input_tokens"]),
            "output_tokens": int(r["output_tokens"]),
            "cache_read_tokens": int(r["cache_read_tokens"]),
            "reasoning_tokens": int(r["reasoning_tokens"]),
            "total_tokens": int(r["input_tokens"]) + int(r["output_tokens"]),
        }
        for r in rows
    ]
