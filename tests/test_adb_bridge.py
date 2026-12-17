from __future__ import annotations

from backend.adb_bridge import AdbBridge, build_adb_env


def test_adb_env_strips_secrets_and_disables_mdns() -> None:
    env = build_adb_env(
        {
            "PATH": "/usr/bin",
            "HOME": "/home/test",
            "CALENDAR_ICS_URL": "https://calendar.google.com/private-secret/basic.ics",
            "API_KEY": "super-secret",
        }
    )
    assert env["PATH"] == "/usr/bin"
    assert env["HOME"] == "/home/test"
    assert env["ADB_MDNS"] == "0"
    assert "CALENDAR_ICS_URL" not in env
    assert "API_KEY" not in env

    bridge = AdbBridge(port=7777)
    assert bridge._poll_interval() == 5.0
    bridge._consecutive_errors = 1
    assert bridge._poll_interval() == 5.0
    bridge._consecutive_errors = 2
    assert bridge._poll_interval() == 10.0
    bridge._consecutive_errors = 3
    assert bridge._poll_interval() == 20.0
    bridge._consecutive_errors = 5
    assert bridge._poll_interval() == 30.0
