from __future__ import annotations

import asyncio
import json
import re
import shutil
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

from backend.config import ANTIGRAVITY_BRAIN_DIRS, ANTIGRAVITY_DB, OMARCHY_AGENT_USAGE_DIR

_FRAC_RE = re.compile(r"(\.\d{6})\d+")


def parse_ag_timestamp(raw: str | None) -> float | None:
    if not raw or not isinstance(raw, str):
        return None
    s = raw.strip().replace(" ", "T")
    s = _FRAC_RE.sub(r"\1", s)
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except ValueError:
        return None


def classify_ag_status(raw_status: str | None, not_fully_idle: Any) -> str:
    upper = (raw_status or "").upper()
    if any(k in upper for k in ("WAITING", "INPUT", "CONFIRM", "APPROVAL", "BLOCKED", "PERMISSION")):
        return "attention"
    if any(k in upper for k in ("RUNNING", "EXECUTING", "STREAMING", "PENDING", "CANCELLING")):
        return "running"
    if bool(not_fully_idle):
        return "running"
    return "idle"


def _extract_workspace(raw: str | None) -> str | None:
    if not raw:
        return None
    candidates: list[str] = []
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, list):
            candidates = [str(x) for x in parsed if x]
        elif isinstance(parsed, str):
            candidates = [parsed]
    except ValueError:
        candidates = [raw]

    for item in candidates:
        if item.startswith("file://"):
            p = unquote(urlparse(item).path)
        else:
            p = item
        name = Path(p.rstrip("/")).name
        if name:
            return name
    return None


def _friendly_source(raw: str | None) -> str:
    if not raw:
        return "CLI"
    s = raw.replace("CORTEX_TRAJECTORY_SOURCE_", "").replace("_", " ").strip()
    return s or "CLI"


def _clean_preview(preview: str | None, fallback_id: str) -> str:
    if not preview:
        return f"Session {fallback_id[:8]}"
    first_line = next((line.strip() for line in preview.splitlines() if line.strip()), "")
    if not first_line:
        return f"Session {fallback_id[:8]}"
    return first_line[:90] + ("…" if len(first_line) > 90 else "")


def _empty_usage() -> dict[str, Any]:
    return {
        "sessions": 0,
        "api_calls": 0,
        "tool_calls": 0,
        "input_tokens": 0,
        "output_tokens": 0,
        "cache_read_tokens": 0,
        "reasoning_tokens": 0,
        "total_tokens": 0,
        "cost_usd": 0.0,
    }


def _summarize_attention_entry(entry: dict[str, Any]) -> str | None:
    """Extract a concise human-readable reason why an Antigravity turn awaits user input."""
    tool_calls = entry.get("tool_calls")
    if isinstance(tool_calls, list) and tool_calls:
        for tc in reversed(tool_calls):
            if not isinstance(tc, dict):
                continue
            name = str(tc.get("name") or "")
            args = tc.get("args") if isinstance(tc.get("args"), dict) else {}
            if name == "ask_question":
                qs = args.get("questions")
                if isinstance(qs, list) and qs and isinstance(qs[0], dict) and qs[0].get("question"):
                    return f"Pregunta: {str(qs[0]['question']).strip()}"[:140]
                return "Esperando respuesta a pregunta"
            if name == "run_command":
                summary = str(args.get("toolSummary") or args.get("CommandLine") or "").strip().strip('"')
                if summary:
                    return f"Permiso comando: {summary}"[:140]
                return "Permiso requerido para ejecutar comando"
            if name:
                return f"Esperando confirmación ({name})"[:140]

    content = entry.get("content") or entry.get("text")
    if isinstance(content, str) and content.strip():
        lines = [ln.strip() for ln in content.splitlines() if ln.strip()]
        if lines:
            # Prefer a line with a question mark if present near the end
            for ln in reversed(lines[-4:]):
                if "?" in ln or "¿" in ln:
                    return ln[:140]
            return lines[-1][:140]
    return None


def parse_transcript_usage(path: Path) -> dict[str, Any]:
    """Parse a single Antigravity transcript.jsonl for token, model, and attention reason."""
    input_tok = 0
    output_tok = 0
    cache_read_tok = 0
    api_calls = 0
    tool_calls = 0
    last_model: str | None = None
    last_attention_reason: str | None = None
    turns: list[dict[str, Any]] = []

    try:
        with path.open("r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                line = line.strip()
                if not line or '"PLANNER_RESPONSE"' not in line:
                    continue
                try:
                    entry = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(entry, dict):
                    continue
                in_t = int(entry.get("input_tokens") or 0)
                out_t = int(entry.get("output_tokens") or 0)
                cr_t = int(entry.get("cache_read_tokens") or 0)
                tc = len(entry.get("tool_calls")) if isinstance(entry.get("tool_calls"), list) else 0
                model = entry.get("model") if isinstance(entry.get("model"), str) else None
                ts = parse_ag_timestamp(entry.get("created_at"))

                if model:
                    last_model = model
                reason = _summarize_attention_entry(entry)
                if reason:
                    last_attention_reason = reason

                input_tok += in_t
                output_tok += out_t
                cache_read_tok += cr_t
                api_calls += 1
                tool_calls += tc
                turns.append(
                    {
                        "ts": ts,
                        "model": model or "antigravity",
                        "in": in_t,
                        "out": out_t,
                        "cache": cr_t,
                        "tools": tc,
                    }
                )
    except OSError:
        pass

    return {
        "model": last_model,
        "api_calls": api_calls,
        "tool_calls": tool_calls,
        "last_reason": last_attention_reason,
        "tokens": {
            "input": input_tok,
            "output": output_tok,
            "cache_read": cache_read_tok,
            "cache_write": 0,
            "reasoning": 0,
            "total": input_tok + output_tok,
        },
        "turns": turns,
    }


class AntigravityCollector:
    """Read-only collector for local Antigravity sessions, run state, and transcript token usage."""

    def __init__(
        self,
        db_path: Path = ANTIGRAVITY_DB,
        brain_dirs: tuple[Path, ...] = ANTIGRAVITY_BRAIN_DIRS,
        usage_json_path: Path = OMARCHY_AGENT_USAGE_DIR / "agy.json",
    ) -> None:
        self.db_path = db_path
        self.brain_dirs = brain_dirs
        self.usage_json_path = usage_json_path
        self._transcript_cache: dict[str, tuple[int, float, dict[str, Any]]] = {}
        self._refreshing = False
        self._refresh_lock = asyncio.Lock()

    async def refresh_quota(self) -> bool:
        if self._refresh_lock.locked():
            return False
        async with self._refresh_lock:
            self._refreshing = True
            try:
                exe = shutil.which("omarchy-agent-usage-update") or "/usr/share/omarchy/bin/omarchy-agent-usage-update"
                proc = await asyncio.create_subprocess_exec(
                    exe,
                    "--limits-only",
                    "agy",
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )
                try:
                    await asyncio.wait_for(proc.communicate(), timeout=25.0)
                except TimeoutError:
                    proc.kill()
                    return False
                return proc.returncode == 0
            except FileNotFoundError:
                return False
            finally:
                self._refreshing = False

    def _read_quota(self) -> dict[str, Any]:
        if not self.usage_json_path.is_file():
            return {"available": False, "stale": False, "refreshing": self._refreshing, "limits": [], "today_prompts": 0, "today_total_tokens": 0, "recent_days": []}
        try:
            raw = json.loads(self.usage_json_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {"available": False, "stale": False, "refreshing": self._refreshing, "limits": [], "today_prompts": 0, "today_total_tokens": 0, "recent_days": []}

        limits_out: list[dict[str, Any]] = []
        for item in raw.get("limits") or []:
            if not isinstance(item, dict):
                continue
            pct_raw = item.get("percent")
            pct = round(float(pct_raw) * 100.0, 1) if isinstance(pct_raw, (int, float)) else 0.0
            limits_out.append(
                {
                    "title": str(item.get("title") or item.get("label") or "Limit"),
                    "label": str(item.get("label") or item.get("title") or "Limit"),
                    "percent": pct,
                    "resets_at": parse_ag_timestamp(item.get("resetsAt")),
                }
            )

        recent_days = [
            {"date": str(d.get("date") or ""), "tokens": int(d.get("messageCount") or 0)}
            for d in (raw.get("recentDays") or [])[-7:]
            if isinstance(d, dict)
        ]

        return {
            "available": bool(limits_out) or bool(raw.get("ready")),
            "stale": bool(raw.get("limitsStale")),
            "refreshing": self._refreshing,
            "updated_at": parse_ag_timestamp(raw.get("updatedAt")),
            "limits": limits_out,
            "today_prompts": int(raw.get("todayPrompts") or 0),
            "today_sessions": int(raw.get("todaySessions") or 0),
            "today_total_tokens": int(raw.get("todayTotalTokens") or 0),
            "recent_days": recent_days,
        }

    def _discover_transcripts(self, min_mtime: float) -> dict[str, tuple[Path, int, float]]:
        """Map conversation_id -> (transcript_path, size, mtime) across brain dirs."""
        found: dict[str, tuple[Path, int, float]] = {}
        for brain_dir in self.brain_dirs:
            if not brain_dir.is_dir():
                continue
            try:
                for entry in brain_dir.iterdir():
                    if not entry.is_dir():
                        continue
                    tpath = entry / ".system_generated" / "logs" / "transcript.jsonl"
                    try:
                        st = tpath.stat()
                    except OSError:
                        continue
                    if st.st_mtime < min_mtime:
                        continue
                    cid = entry.name
                    prev = found.get(cid)
                    if prev is None or st.st_mtime > prev[2]:
                        found[cid] = (tpath, st.st_size, st.st_mtime)
            except OSError:
                continue
        return found

    def _get_transcript_stats(self, path: Path, size: int, mtime: float) -> dict[str, Any]:
        key = str(path)
        cached = self._transcript_cache.get(key)
        if cached and cached[0] == size and cached[1] == mtime:
            return cached[2]
        parsed = parse_transcript_usage(path)
        self._transcript_cache[key] = (size, mtime, parsed)
        return parsed

    def _aggregate_usage(
        self,
        transcripts: dict[str, tuple[Path, int, float]],
        since_ts: float,
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        totals = _empty_usage()
        session_ids_seen: set[str] = set()
        by_model: dict[str, dict[str, Any]] = {}

        for cid, (path, size, mtime) in transcripts.items():
            if mtime < since_ts:
                continue
            parsed = self._get_transcript_stats(path, size, mtime)
            sess_counted = False
            sess_models: set[str] = set()
            for turn in parsed["turns"]:
                ts = turn["ts"]
                if ts is not None and ts < since_ts:
                    continue
                sess_counted = True
                totals["api_calls"] += 1
                totals["tool_calls"] += turn["tools"]
                totals["input_tokens"] += turn["in"]
                totals["output_tokens"] += turn["out"]
                totals["cache_read_tokens"] += turn["cache"]

                mname = turn["model"]
                sess_models.add(mname)
                m = by_model.setdefault(
                    mname,
                    {
                        "model": mname,
                        "sessions": 0,
                        "api_calls": 0,
                        "input_tokens": 0,
                        "output_tokens": 0,
                        "cache_read_tokens": 0,
                        "reasoning_tokens": 0,
                        "total_tokens": 0,
                    },
                )
                m["api_calls"] += 1
                m["input_tokens"] += turn["in"]
                m["output_tokens"] += turn["out"]
                m["cache_read_tokens"] += turn["cache"]
                m["total_tokens"] += turn["in"] + turn["out"]

            if sess_counted:
                session_ids_seen.add(cid)
                for mname in sess_models:
                    by_model[mname]["sessions"] += 1

        totals["sessions"] = len(session_ids_seen)
        totals["total_tokens"] = totals["input_tokens"] + totals["output_tokens"]
        models_list = sorted(by_model.values(), key=lambda x: x["total_tokens"], reverse=True)[:6]
        return totals, models_list

    def _collect_sync(self) -> dict[str, Any]:
        now = time.time()
        day_start = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
        week_start = now - 7 * 86400.0

        # Discover transcripts touched in last 30 days (fast stat loop)
        transcripts = self._discover_transcripts(min_mtime=now - 30 * 86400.0)
        usage_today, models_today = self._aggregate_usage(transcripts, day_start)
        usage_7d, models_7d = self._aggregate_usage(transcripts, week_start)
        quota = self._read_quota()

        if not self.db_path.exists():
            return {
                "available": bool(transcripts) or quota["available"],
                "sessions": [],
                "summary": {
                    "running": 0,
                    "attention": 0,
                    "sessions_today": usage_today["sessions"],
                    "steps_today": 0,
                },
                "quota": quota,
                "usage_today": usage_today,
                "usage_7d": usage_7d,
                "models_today": models_today,
                "models_7d": models_7d,
            }

        sessions: list[dict[str, Any]] = []
        running_count = 0
        attention_count = 0
        sessions_today = 0
        steps_today = 0

        try:
            conn = sqlite3.connect(f"file:{self.db_path}?mode=ro", uri=True, timeout=0.5)
            conn.row_factory = sqlite3.Row
            try:
                rows = conn.execute(
                    """
                    SELECT
                        conversation_id, title, preview, step_count,
                        last_modified_time, workspace_uris, status,
                        source, agent_name, parent_conversation_id,
                        not_fully_idle, killed, last_user_input_time
                    FROM conversation_summaries
                    WHERE COALESCE(killed, 0) = 0
                      AND COALESCE(parent_conversation_id, '') = ''
                    ORDER BY last_modified_time DESC
                    LIMIT 25
                    """
                ).fetchall()

                for row in rows:
                    cid = row["conversation_id"]
                    status = classify_ag_status(row["status"], row["not_fully_idle"])
                    updated_at = parse_ag_timestamp(row["last_modified_time"])
                    last_input_at = parse_ag_timestamp(row["last_user_input_time"])
                    steps = int(row["step_count"] or 0)

                    if status == "running":
                        running_count += 1
                    elif status == "attention":
                        attention_count += 1

                    if updated_at and updated_at >= day_start:
                        sessions_today += 1
                        steps_today += steps

                    # Attach exact transcript token & model metrics when available
                    t_info = transcripts.get(cid)
                    t_stats = self._get_transcript_stats(*t_info) if t_info else None
                    tokens = t_stats["tokens"] if (t_stats and t_stats["api_calls"] > 0) else None
                    model_name = (t_stats["model"] if t_stats and t_stats["model"] else None) or row["agent_name"] or "Antigravity"

                    title = (row["title"] or "").strip() or _clean_preview(row["preview"], cid)
                    attention_reason: str | None = None
                    if status == "attention":
                        attention_reason = (
                            (t_stats.get("last_reason") if t_stats else None)
                            or _clean_preview(row["preview"], cid)
                        )
                    sessions.append(
                        {
                            "id": f"antigravity:{cid}",
                            "raw_id": cid,
                            "provider": "antigravity",
                            "title": title,
                            "preview": (row["preview"] or "").strip()[:160] or None,
                            "status": status,
                            "raw_status": row["status"],
                            "attention_reason": attention_reason,
                            "phase": "waiting_input" if status == "attention" else ("running" if status == "running" else None),
                            "tool": None,
                            "source": _friendly_source(row["source"]),
                            "model": model_name,
                            "project": _extract_workspace(row["workspace_uris"]),
                            "step_count": steps,
                            "api_call_count": t_stats["api_calls"] if t_stats else 0,
                            "tool_call_count": t_stats["tool_calls"] if t_stats else 0,
                            "updated_at": updated_at,
                            "last_user_input_at": last_input_at,
                            "tokens": tokens,
                            "cost_usd": None,
                        }
                    )
            finally:
                conn.close()
        except sqlite3.Error:
            pass

        return {
            "available": True,
            "sessions": sessions,
            "summary": {
                "running": running_count,
                "attention": attention_count,
                "sessions_today": max(sessions_today, usage_today["sessions"]),
                "steps_today": steps_today,
            },
            "quota": quota,
            "usage_today": usage_today,
            "usage_7d": usage_7d,
            "models_today": models_today,
            "models_7d": models_7d,
        }

    async def collect(self) -> dict[str, Any]:
        return await asyncio.to_thread(self._collect_sync)
