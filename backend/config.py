from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

HOME = Path.home()
PROJECT_ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = PROJECT_ROOT / ".env"
FRONTEND_DIST = PROJECT_ROOT / "frontend" / "dist"

# Load project .env without overriding explicit shell env vars
load_dotenv(ENV_FILE, override=False)

HOST = os.environ.get("POCO_DECK_HOST", "127.0.0.1")
PORT = int(os.environ.get("POCO_DECK_PORT", "7777"))

POLL_INTERVAL_S = float(os.environ.get("POCO_DECK_POLL_S", "1.0"))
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

GPU_TEMP_WARN_C = float(os.environ.get("POCO_DECK_GPU_WARN_C", "83.0"))
GPU_TEMP_CLEAR_C = GPU_TEMP_WARN_C - 5.0
