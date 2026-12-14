#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PORT="${POCO_DECK_PORT:-7777}"
OPEN_PHONE="${1:-}"

if command -v adb >/dev/null 2>&1; then
  if adb devices | awk 'NR>1 && $2=="device" {found=1} END{exit !found}'; then
    adb reverse "tcp:${PORT}" "tcp:${PORT}" || true
    echo "[poco-deck] USB tunnel ready: phone http://localhost:${PORT} -> PC 127.0.0.1:${PORT}"
    if [[ "$OPEN_PHONE" == "--open" ]]; then
      (
        for _ in $(seq 1 20); do
          if curl -fsS "http://127.0.0.1:${PORT}/api/health" >/dev/null 2>&1; then
            adb shell am start -a android.intent.action.VIEW -d "http://localhost:${PORT}/?r=$(date +%s)" >/dev/null 2>&1 || true
            echo "[poco-deck] Opened http://localhost:${PORT} on phone"
            break
          fi
          sleep 0.3
        done
      ) &
    fi
  else
    echo "[poco-deck] No authorized Android device found yet; backend will auto-bind ADB once plugged in."
  fi
fi

cd "$ROOT"
exec uv run uvicorn backend.main:app --host 127.0.0.1 --port "$PORT"
