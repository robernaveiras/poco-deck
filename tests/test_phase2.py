from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path

from backend.alerts import AlertEngine
from backend.auto_switch import AutoSwitchEngine
from backend.collectors.antigravity import _summarize_attention_entry
from backend.collectors.calendar import parse_calendar_sources, parse_ics_events
from backend.collectors.hackernews import HackerNewsCollector
from backend.collectors.system import SystemCollector
from backend.collectors.weather import decode_wmo
from backend.history import HistoryStore
from backend.lock_sync import parse_prepare_for_sleep_line
from backend.security import is_allowed_host, is_allowed_origin, is_safe_phone_audio_path


def test_security_origin_host_and_audio_path() -> None:
    assert is_allowed_origin(None, 7777) is True
    assert is_allowed_origin("http://localhost:7777", 7777) is True
    assert is_allowed_origin("http://127.0.0.1:7777", 7777) is True
    assert is_allowed_origin("https://evil.example.com", 7777) is False
    assert is_allowed_origin("http://localhost:9999", 7777) is False

    assert is_allowed_host("127.0.0.1:7777", 7777) is True
    assert is_allowed_host("evil.com", 7777) is False

    assert is_safe_phone_audio_path("/system/media/audio/ui/WaterDrop_preview.ogg") is True
    assert is_safe_phone_audio_path("/etc/passwd") is False
    assert is_safe_phone_audio_path("/system/../etc/shadow") is False


def test_history_store_records_and_queries(tmp_path: Path) -> None:
    store = HistoryStore(db_path=tmp_path / "history.db")
    now = datetime.now().timestamp()
    gpus = [{"index": 0, "util_gpu": 55, "mem_pct": 80.0, "mem_used_mb": 9800, "temp_c": 61.0, "power_w": 140.0}]
    sys_data = {"cpu": {"percent": 22.5}, "ram": {"percent": 41.0}, "net": {"rx_mbs": 1.2, "tx_mbs": 0.4}}

    assert store.record_sync(ts=now - 65, gpus=gpus, strata_rates={"answer_tok_s": 32.0, "prefill_tok_s": 800.0}, strata_active=1, sys_data=sys_data) is True
    assert store.record_sync(ts=now, gpus=gpus, strata_rates={"answer_tok_s": 28.0, "prefill_tok_s": 700.0}, strata_active=1, sys_data=sys_data) is True

    h1 = store.query_sync("1h")
    assert len(h1["gpu"]["0"]) == 2
    assert len(h1["strata"]) == 2
    assert len(h1["system"]) == 2

    h24 = store.query_sync("24h")
    assert len(h24["gpu"]["0"]) >= 1
    assert len(h24["strata"]) >= 1


def test_auto_switch_priority_and_manual_hold() -> None:
    sw = AutoSwitchEngine(enabled=True, idle_after_s=60.0, manual_hold_s=90.0, strata_debounce_s=2.0, min_dwell_s=6.0)
    idle_strata = {"work": {"active": 0}}
    busy_strata = {"work": {"active": 1}}
    idle_ai = {"sessions": []}
    attn_ai = {"sessions": [{"status": "attention"}]}
    no_cal = {"next_event": None}

    # Strata active requires 2s debounce
    assert sw.evaluate(current_view="gpus", strata_data=busy_strata, hermes_data=idle_ai, antigravity_data=idle_ai, calendar_data=no_cal, now=100.0) is None
    assert sw.evaluate(current_view="gpus", strata_data=busy_strata, hermes_data=idle_ai, antigravity_data=idle_ai, calendar_data=no_cal, now=102.5) == "strata"

    # Attention overrides immediately even inside min_dwell
    assert sw.evaluate(current_view="strata", strata_data=busy_strata, hermes_data=idle_ai, antigravity_data=attn_ai, calendar_data=no_cal, now=103.0) == "sessions"

    # Manual override pauses auto-switch for 90s
    sw.record_manual_override(now=200.0)
    assert sw.evaluate(current_view="gpus", strata_data=busy_strata, hermes_data=idle_ai, antigravity_data=attn_ai, calendar_data=no_cal, now=210.0) is None

    # After manual hold + idle_after_s, returns to desk
    assert sw.evaluate(current_view="gpus", strata_data=idle_strata, hermes_data=idle_ai, antigravity_data=idle_ai, calendar_data=no_cal, now=300.0) is None
    assert sw.evaluate(current_view="gpus", strata_data=idle_strata, hermes_data=idle_ai, antigravity_data=idle_ai, calendar_data=no_cal, now=365.0) == "desk"


def test_attention_reason_extraction() -> None:
    ask_entry = {
        "tool_calls": [
            {"name": "ask_question", "args": {"questions": [{"question": "¿Público o privado?"}]}}
        ]
    }
    assert "Público o privado" in (_summarize_attention_entry(ask_entry) or "")

    cmd_entry = {
        "tool_calls": [
            {"name": "run_command", "args": {"toolSummary": "Sync Phase 2 deps"}}
        ]
    }
    assert "Permiso comando: Sync Phase 2 deps" == _summarize_attention_entry(cmd_entry)


def test_ics_calendar_parser() -> None:
    now = datetime.now().astimezone().replace(hour=10, minute=0, second=0, microsecond=0)
    ev_start = (now + timedelta(hours=2)).strftime("%Y%m%dT%H%M%S")
    ev_end = (now + timedelta(hours=3)).strftime("%Y%m%dT%H%M%S")
    ics = (
        "BEGIN:VCALENDAR\r\nVERSION:2.0\r\n"
        "BEGIN:VEVENT\r\n"
        "UID:test-ev-1\r\n"
        f"DTSTART:{ev_start}\r\n"
        f"DTEND:{ev_end}\r\n"
        "SUMMARY:Daily Standup\r\n"
        "LOCATION:Meet\r\n"
        "END:VEVENT\r\n"
        "END:VCALENDAR\r\n"
    ).encode("utf-8")
    events = parse_ics_events(ics, now_local=now)
    assert len(events) == 1
    assert events[0]["title"] == "Daily Standup"
    assert events[0]["location"] == "Meet"
    assert events[0]["is_today"] is True

    sources = parse_calendar_sources(
        {
            "CALENDAR_ICS_URL": "https://example.com/a.ics",
            "CALENDAR_ICS_URL_PERSONAL": "https://example.com/b.ics",
            "CALENDAR_ICS_URL_TRABAJO": "https://example.com/c.ics",
            "CALENDAR_ICS_URLS": "Festivos|https://example.com/d.ics,https://example.com/b.ics",
        }
    )
    assert sources == [
        (None, "https://example.com/a.ics"),
        ("Festivos", "https://example.com/d.ics"),
        (None, "https://example.com/b.ics"),
        ("Trabajo", "https://example.com/c.ics"),
    ]


def test_weather_wmo_and_hn_safe_urls_and_system() -> None:
    cond, icon = decode_wmo(61)
    assert icon == "rain"
    assert "Lluvia" in cond

    hn = HackerNewsCollector()
    hn._safe_urls = {123: "https://example.com/post", 999: "file:///etc/passwd"}
    assert hn.get_safe_url(123) == "https://example.com/post"
    assert hn.get_safe_url(999) is None
    assert hn.get_safe_url(404) is None

    sys_snap = SystemCollector()._collect_sync()
    assert sys_snap["available"] is True
    assert sys_snap["ram"]["total_gb"] > 0


def test_alerts_include_reason_phone_temp_and_calendar() -> None:
    engine = AlertEngine()
    base_gpu = {"gpus": [{"index": 0, "short_name": "RTX 4070 SUPER", "temp_c": 55.0}]}
    base_strata = {"online": True, "model": "qwen4"}
    base_hermes = {"gateway": {"needs_attention": False}, "sessions": []}
    ag1 = {"sessions": [{"id": "ag:1", "provider": "antigravity", "title": "Deploy", "status": "running"}]}

    engine.evaluate(gpu_data=base_gpu, strata_data=base_strata, hermes_data=base_hermes, antigravity_data=ag1, device_data={"battery_temp_c": 30.0}, calendar_data={})

    ag2 = {"sessions": [{"id": "ag:1", "provider": "antigravity", "title": "Deploy", "status": "attention", "attention_reason": "Permiso comando: git push"}]}
    emitted = engine.evaluate(
        gpu_data=base_gpu,
        strata_data=base_strata,
        hermes_data=base_hermes,
        antigravity_data=ag2,
        device_data={"battery_temp_c": 40.5},
        calendar_data={"next_event": {"uid": "ev1", "title": "Reunión", "all_day": False, "minutes_until": 3.0, "start_ts": 1000}},
    )
    kinds = {(a["source"], a["kind"]) for a in emitted}
    assert ("antigravity", "attention") in kinds
    assert ("device", "warning") in kinds
    assert ("calendar", "info") in kinds
    ag_alert = next(a for a in emitted if a["source"] == "antigravity")
    assert "Permiso comando: git push" in ag_alert["detail"]


def test_parse_prepare_for_sleep_line() -> None:
    assert parse_prepare_for_sleep_line("/org/freedesktop/login1: org.freedesktop.login1.Manager.PrepareForSleep (true,)") is True
    assert parse_prepare_for_sleep_line("/org/freedesktop/login1: org.freedesktop.login1.Manager.PrepareForSleep (false,)") is False
    assert parse_prepare_for_sleep_line("/org/freedesktop/login1: org.freedesktop.DBus.Properties.PropertiesChanged (true,)") is None
    assert parse_prepare_for_sleep_line("Monitoring signals on object /org/freedesktop/login1 owned by org.freedesktop.login1") is None
