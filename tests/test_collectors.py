from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from backend.adb_bridge import parse_adb_devices, parse_battery_dumpsys
from backend.alerts import AlertEngine
from backend.collectors.antigravity import AntigravityCollector, classify_ag_status, parse_ag_timestamp
from backend.collectors.gpu import parse_apps_csv, parse_gpu_csv
from backend.collectors.hermes import HermesCollector
from backend.collectors.strata import normalize_strata_telemetry
from backend.collectors.theme import ThemeCollector


def test_theme_collector_reads_omarchy_toml(tmp_path: Path) -> None:
    theme_dir = tmp_path / "theme"
    theme_dir.mkdir()
    (tmp_path / "theme.name").write_text("emberglade\n", encoding="utf-8")
    (tmp_path / "theme.generation").write_text("gen-42\n", encoding="utf-8")
    (theme_dir / "colors.toml").write_text(
        'mode = "dark"\naccent = "#e8944a"\nbackground = "#0d1a12"\n',
        encoding="utf-8",
    )
    collector = ThemeCollector(current_dir=tmp_path)
    data = collector.collect()
    assert data["name"] == "Emberglade"
    assert data["generation"] == "gen-42"
    assert data["colors"]["accent"] == "#e8944a"
    assert data["colors"]["background"] == "#0d1a12"


def test_gpu_csv_parsers() -> None:
    gpu_csv = (
        "0, GPU-AAA, NVIDIA GeForce RTX 4070 SUPER, 45, 30, 10901, 12282, 62.5, 140.2, 220.0, 48, 2500, 10500, P0\n"
        "1, GPU-BBB, NVIDIA GeForce RTX 3070, 12, 10, 7248, 8192, 51.0, 88.0, 170.0, [N/A], 1800, 7000, P2\n"
    )
    gpus = parse_gpu_csv(gpu_csv)
    assert len(gpus) == 2
    assert gpus[0]["short_name"] == "RTX 4070 SUPER"
    assert gpus[0]["mem_pct"] == 88.8
    assert gpus[1]["fan_pct"] is None

    apps = parse_apps_csv("GPU-AAA, 12345, /usr/bin/strata-q4-lite, 9800\n")
    assert apps["GPU-AAA"][0]["used_mb"] == 9800
    assert apps["GPU-AAA"][0]["name"] == "strata-q4-lite"


def test_strata_normalizer_v1() -> None:
    raw = {
        "schema_version": 1,
        "instance": {"state": "ready", "boot_time": 1000},
        "model": {"id": "qwen4-35b-a3b-ud-q5_k_xl", "loaded": True, "context": 131072},
        "rates": {"answer_tok_s": 42.34, "prefill_tok_s": 512.7},
        "work": {"active": 1, "queued": 0, "slots_effective": 4, "occupied_slots": 1, "slots": []},
        "topology": {"mode": "split", "configured_split": "19", "selected_devices": [1, 0]},
        "totals": {"requests": 14, "prompt_tokens": 50000, "output_tokens": 12000},
    }
    snap = normalize_strata_telemetry(raw, url="http://127.0.0.1:8080", install_meta={"gpu_roles": {"0": "main", "1": "helper"}})
    assert snap["online"] is True
    assert snap["rates"]["answer_tok_s"] == 42.3
    assert snap["topology"]["gpu_roles"]["0"] == "main"
    assert snap["totals"]["output_tokens"] == 12000


def test_antigravity_helpers_and_collector(tmp_path: Path) -> None:
    assert classify_ag_status("CASCADE_RUN_STATUS_RUNNING", 0) == "running"
    assert classify_ag_status("CASCADE_RUN_STATUS_WAITING_FOR_USER", 0) == "attention"
    assert classify_ag_status("CASCADE_RUN_STATUS_IDLE", 1) == "running"
    assert classify_ag_status("CASCADE_RUN_STATUS_IDLE", 0) == "idle"
    assert parse_ag_timestamp("2026-12-14 09:23:52.488596734+00:00") is not None

    db = tmp_path / "conversation_summaries.db"
    conn = sqlite3.connect(db)
    conn.execute(
        """
        CREATE TABLE conversation_summaries (
            conversation_id text PRIMARY KEY, title text, preview text, step_count integer,
            last_modified_time datetime, workspace_uris text, status text, source text,
            agent_name text, parent_conversation_id text, not_fully_idle numeric, killed numeric,
            last_user_input_time datetime
        )
        """
    )
    conn.execute(
        "INSERT INTO conversation_summaries VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            "abc-123",
            "",
            "Implementar dashboard Poco F3",
            12,
            "2026-12-14 09:23:52.488596734+00:00",
            '["file:///home/user/Projects/poco-deck"]',
            "CASCADE_RUN_STATUS_RUNNING",
            "CORTEX_TRAJECTORY_SOURCE_CLI",
            "Gemini",
            "",
            0,
            0,
            "2026-12-14 09:20:00+00:00",
        ),
    )
    conn.commit()
    conn.close()

    brain = tmp_path / "brain" / "abc-123" / ".system_generated" / "logs"
    brain.mkdir(parents=True)
    import datetime as _dt
    now_iso = _dt.datetime.now(_dt.timezone.utc).isoformat().replace("+00:00", "Z")
    (brain / "transcript.jsonl").write_text(
        json.dumps(
            {
                "type": "PLANNER_RESPONSE",
                "created_at": now_iso,
                "model": "gemini-4-neon-high",
                "input_tokens": 12000,
                "output_tokens": 800,
                "cache_read_tokens": 4500,
                "tool_calls": [{"name": "read_file"}],
            }
        )
        + "\n",
        encoding="utf-8",
    )

    agy_json = tmp_path / "agy.json"
    agy_json.write_text(
        json.dumps(
            {
                "ready": True,
                "limitsStale": False,
                "todayPrompts": 17,
                "todayTotalTokens": 25000000,
                "limits": [
                    {"title": "Session", "label": "Session (5-hour)", "percent": 0.3434, "resetsAt": "2026-12-14T12:10:01+00:00"},
                    {"title": "Weekly", "label": "Weekly (7-day)", "percent": 0.2429, "resetsAt": "2026-12-19T22:19:32+00:00"},
                ],
            }
        ),
        encoding="utf-8",
    )

    res = AntigravityCollector(db_path=db, brain_dirs=(tmp_path / "brain",), usage_json_path=agy_json)._collect_sync()
    assert res["available"] is True
    assert len(res["sessions"]) == 1
    assert res["sessions"][0]["status"] == "running"
    assert res["sessions"][0]["project"] == "poco-deck"
    assert res["sessions"][0]["title"] == "Implementar dashboard Poco F3"
    assert res["sessions"][0]["model"] == "gemini-4-neon-high"
    assert res["sessions"][0]["tokens"]["input"] == 12000
    assert res["sessions"][0]["tokens"]["output"] == 800
    assert res["usage_today"]["total_tokens"] == 12800
    assert res["usage_today"]["cache_read_tokens"] == 4500
    assert res["models_today"][0]["model"] == "gemini-4-neon-high"
    assert res["quota"]["available"] is True
    assert res["quota"]["limits"][0]["percent"] == 34.3
    assert res["quota"]["limits"][1]["percent"] == 24.3


def test_hermes_collector(tmp_path: Path) -> None:
    db = tmp_path / "state.db"
    conn = sqlite3.connect(db)
    conn.execute(
        """
        CREATE TABLE sessions (
            id TEXT PRIMARY KEY, source TEXT, display_name TEXT, model TEXT,
            started_at REAL, ended_at REAL, end_reason TEXT,
            message_count INTEGER, tool_call_count INTEGER,
            input_tokens INTEGER, output_tokens INTEGER,
            cache_read_tokens INTEGER, cache_write_tokens INTEGER, reasoning_tokens INTEGER,
            cwd TEXT, git_branch TEXT, git_repo_root TEXT,
            billing_provider TEXT, estimated_cost_usd REAL, actual_cost_usd REAL,
            title TEXT, last_activity_at REAL, last_activity_description TEXT,
            api_call_count INTEGER, handoff_state TEXT, handoff_error TEXT,
            archived INTEGER, hidden INTEGER
        )
        """
    )
    import time

    now = time.time()
    conn.execute(
        "INSERT INTO sessions VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            "sess-1", "local", "Dev", "qwen4-35b", now - 60, None, None,
            5, 2, 1000, 400, 2000, 0, 150,
            "/home/user/Projects/poco-deck", "main", "/home/user/Projects/poco-deck",
            "custom", 0.0, 0.0, "Fix GPU split", now - 2, "Running pytest",
            3, None, None, 0, 0,
        ),
    )
    conn.commit()
    conn.close()
    (tmp_path / "conduit-live-steps.json").write_text(
        json.dumps({"at": now, "steps": {"sess-1": {"phase": "thinking", "since": now - 5, "tool": None}}}),
        encoding="utf-8",
    )
    (tmp_path / "gateway_state.json").write_text(
        json.dumps({"gateway_state": "running", "active_agents": 1, "platforms": {"telegram": {"state": "connected", "needs_attention": False}}}),
        encoding="utf-8",
    )

    res = HermesCollector(hermes_dir=tmp_path)._collect_sync()
    assert res["available"] is True
    assert res["sessions"][0]["status"] == "running"
    assert res["sessions"][0]["phase"] == "thinking"
    assert res["usage_today"]["total_tokens"] == 1400


def test_alert_engine_transitions() -> None:
    engine = AlertEngine()
    base_gpu = {"gpus": [{"index": 0, "short_name": "RTX 4070 SUPER", "temp_c": 55.0}]}
    base_strata = {"online": True, "model": "qwen4"}
    base_hermes = {"gateway": {"needs_attention": False}, "sessions": []}
    ag_running = {
        "sessions": [{"id": "antigravity:1", "provider": "antigravity", "title": "Build UI", "status": "running"}]
    }
    # First tick warms up without alert spam
    assert engine.evaluate(gpu_data=base_gpu, strata_data=base_strata, hermes_data=base_hermes, antigravity_data=ag_running) == []

    # Running -> attention fires alert
    ag_attn = {
        "sessions": [{"id": "antigravity:1", "provider": "antigravity", "title": "Build UI", "status": "attention"}]
    }
    emitted = engine.evaluate(gpu_data=base_gpu, strata_data=base_strata, hermes_data=base_hermes, antigravity_data=ag_attn)
    assert len(emitted) == 1
    assert emitted[0]["kind"] == "attention"

    # Back to running auto-dismisses
    engine.evaluate(gpu_data=base_gpu, strata_data=base_strata, hermes_data=base_hermes, antigravity_data=ag_running)
    assert engine.snapshot()["active_count"] == 0

    # Running -> idle emits done alert
    ag_idle = {
        "sessions": [{"id": "antigravity:1", "provider": "antigravity", "title": "Build UI", "status": "idle"}]
    }
    emitted_done = engine.evaluate(gpu_data=base_gpu, strata_data=base_strata, hermes_data=base_hermes, antigravity_data=ag_idle)
    assert len(emitted_done) == 1
    assert emitted_done[0]["kind"] == "done"


def test_adb_parsers() -> None:
    devs = parse_adb_devices(
        "List of devices attached\n1234abcd device usb:1-2 product:alioth model:M2012K11AG device:alioth\n"
    )
    assert len(devs) == 1
    assert devs[0]["friendly_model"] == "POCO F3"

    batt = parse_battery_dumpsys("  AC powered: false\n  USB powered: true\n  level: 82\n  temperature: 315\n")
    assert batt == {"battery_pct": 82, "battery_temp_c": 31.5, "charging": True}
