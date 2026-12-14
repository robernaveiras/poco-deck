# Poco Deck

Wired USB telemetry cockpit for repurposing an Android phone (built for a landscape **Poco F3** AMOLED) as a live desk dashboard on Linux/Omarchy.

## Features

- **7 dedicated high-legibility screens** (swipeable on the phone, switchable via PC CLI/Hyprland hotkeys, or driven by **Auto-Switch**):
  - **DESK** — Large desk clock, live weather (Open-Meteo, configurable city, zero API key), Google Calendar ICS agenda with next-event countdown, and clickable live status strip.
  - **GPUS** — Dual NVIDIA RTX telemetry via direct **NVML** (0 forks/s, `nvidia-smi` fallback) with `10M / 1H / 24H` SQLite history charts and per-GPU CUDA processes.
  - **STRATA** — Local LLM inference telemetry: decode & prefill `tok/s`, active/queued slots, context size, layer split, and `10M / 1H / 24H` history.
  - **SYS** — Zero-fork Linux system telemetry (`/proc` + `hwmon`): CPU % & temp, RAM, network MB/s, NVMe disk usage & temps, and top processes.
  - **IA (Sessions)** — Antigravity & Hermes sessions at full width with **exact attention reasons** and a full-screen token/detail inspector.
  - **USO (AI Usage)** — Antigravity 5-hour session & 7-day weekly quota gauges (with reset countdown and manual refresh button) + daily/weekly token totals for Antigravity & Hermes.
  - **HN (Hacker News)** — Top/Best/Show feeds with full-screen detail view and a strictly allowlisted **"Open on PC"** button.
- **Automation & Care:**
  - **Context Auto-Switch** (`AUTO` toggle in `⚙` or `poco-deck auto`): jumps to `IA` on attention, `STRATA` during local inference, `DESK` before calendar events or on idle — automatically pausing 90s on any manual interaction.
  - **PC Lock / Suspend Sync:** automatically puts the Poco F3 screen to sleep via ADB when locking or suspending the PC, and wakes it upon return.
  - **Native Notification Sound (Zero Vibration):** plays the phone's own configured notification sound via Web Audio without vibrating, plus Poco F3 battery thermal guard (≥39°C).
  - **Security & Performance:** strict `Origin`/`Host` validation (CSWSH/CSRF protection), tiered collector polling, differential WebSocket updates, and persistent SQLite WAL history (`~/.local/state/poco-deck/history.db`).

## Quick Start

```bash
# 1. Install backend & frontend dependencies
uv sync
npm --prefix frontend install
npm --prefix frontend run build

# 2. Configure optional keys, weather city, and private Google Calendar ICS URL
cp .env.example .env
# Edit .env (hot-reloaded without restart for STRATA_*, WEATHER_LOCATION, CALENDAR_ICS_URL)

# 3. Start server and open on connected USB Android device
./scripts/start.sh --open
```

## Switching Screens from the PC

```bash
ln -sf "$PWD/scripts/poco-deck" ~/.local/bin/poco-deck
poco-deck desk | gpus | strata | sys | sessions | usage | hn | next | prev | auto [on|off|toggle] | refresh | status
```

## Running as a `systemd --user` Service

```bash
mkdir -p ~/.config/systemd/user
ln -sf "$PWD/scripts/poco-deck.service" ~/.config/systemd/user/poco-deck.service
systemctl --user daemon-reload
systemctl --user enable --now poco-deck
```
