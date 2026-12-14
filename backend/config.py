from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

HOME = Path.home()
PROJECT_ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = PROJECT_ROOT / ".env"
FRONTEND_DIST = PROJECT_ROOT / "frontend" / "dist"
STATE_DIR = Path(os.environ.get("XDG_STATE_HOME", str(HOME / ".local" / "state"))) / "poco-deck"
HISTORY_DB = STATE_DIR / "history.db"

# Load project .env without overriding explicit shell env vars
load_dotenv(ENV_FILE, override=False)

HOST = os.environ.get("POCO_DECK_HOST", "127.0.0.1")
PORT = int(os.environ.get("POCO_DECK_PORT", "7777"))

POLL_INTERVAL_S = float(os.environ.get("POCO_DECK_POLL_S", "1.0"))
IDLE_POLL_INTERVAL_S = float(os.environ.get("POCO_DECK_IDLE_POLL_S", "4.0"))
HISTORY_LEN = int(os.environ.get("POCO_DECK_HISTORY_LEN", "600"))

OMARCHY_CURRENT_DIR = HOME / ".local" / "state" / "omarchy" / "current"
OMARCHY_AGENT_USAGE_DIR = HOME / ".local" / "state" / "omarchy" / "agents" / "usage"
HERMES_DIR = HOME / ".hermes"
ANTIGRAVITY_DB = HOME / ".gemini" / "antigravity" / "conversation_summaries.db"
ANTIGRAVITY_BRAIN_DIRS = (
    HOME / ".gemini" / "antigravity-cli" / "brain",
    HOME / ".gemini" / "antigravity" / "brain",
)
STRATA_INSTALL_DIR = HOME / ".local" / "share" / "strata" / "install"
STRATA_URL_OVERRIDE = os.environ.get("STRATA_URL")

WEATHER_LOCATION = os.environ.get("WEATHER_LOCATION", "Gijón")
WEATHER_LAT = os.environ.get("WEATHER_LAT")
WEATHER_LON = os.environ.get("WEATHER_LON")
CALENDAR_ICS_URL = os.environ.get("CALENDAR_ICS_URL", "")

GPU_TEMP_WARN_C = float(os.environ.get("POCO_DECK_GPU_WARN_C", "83.0"))
GPU_TEMP_CLEAR_C = GPU_TEMP_WARN_C - 5.0
PHONE_BATT_TEMP_WARN_C = float(os.environ.get("POCO_DECK_PHONE_TEMP_WARN_C", "39.0"))
PHONE_BATT_TEMP_CLEAR_C = PHONE_BATT_TEMP_WARN_C - 2.5

AUTO_SWITCH_IDLE_S = float(os.environ.get("POCO_DECK_AUTO_IDLE_S", "60.0"))
AUTO_SWITCH_MANUAL_HOLD_S = float(os.environ.get("POCO_DECK_AUTO_MANUAL_HOLD_S", "90.0"))
LOCK_SYNC_ENABLED = os.environ.get("POCO_DECK_LOCK_SYNC", "1").strip().lower() not in ("0", "false", "no")
