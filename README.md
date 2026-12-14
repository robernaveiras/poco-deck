# Poco Deck

Wired USB telemetry cockpit for repurposing an Android phone (built for a landscape **Poco F3** AMOLED) as a live desk dashboard on Linux/Omarchy.

## Features

- **4 dedicated high-legibility screens** (swipeable on the phone or switchable from the PC):
  - **GPUs** — Live dual NVIDIA RTX telemetry (`nvidia-smi`): core %, VRAM, temp, power draw, fan %, rolling 10-minute graphs, and per-GPU CUDA processes.
  - **Strata** — Local LLM inference telemetry: decode & prefill `tok/s`, active/queued slots, context size, layer split, and recent requests.
  - **Sessions** — Active & recent AI sessions across **Antigravity** and **Hermes**, with full-screen session inspector (tokens, model, project, tools, steps).
  - **AI Usage** — Antigravity 5-hour session & 7-day weekly quota limits (with reset countdown and manual refresh button) plus daily/weekly token breakdowns for Antigravity and Hermes.
- **Live alerts** — Detects session transitions (`running` → `attention` / completed), GPU thermal warnings, and Strata status changes. Plays the phone's own native notification sound without vibration.
- **Live Omarchy theme sync** — Reads `~/.local/state/omarchy/current/theme/colors.toml` automatically, plus quick toggles for pure-black AMOLED, night dim, fullscreen, and periodic pixel-shift burn-in protection.
- **Zero-Wi-Fi USB bridge** — Maintains `adb reverse tcp:7777 tcp:7777` automatically in the background.

## Quick Start

```bash
# 1. Install backend & frontend dependencies
uv sync
npm --prefix frontend install
npm --prefix frontend run build

# 2. Optional: configure Strata telemetry key (hot-reloaded without restart)
cp .env.example .env
# Edit .env and set STRATA_TELEMETRY_KEY=... or STRATA_API_KEY=...

# 3. Start server and open on connected USB Android device
./scripts/start.sh --open
```

On the phone, open `http://localhost:7777` in Chrome and use **Add to Home screen / Install app** for fullscreen landscape PWA mode with Screen Wake Lock.

## Switching Screens from the PC

Link the CLI helper into `~/.local/bin`:

```bash
ln -sf "$PWD/scripts/poco-deck" ~/.local/bin/poco-deck
```

Then switch views from any terminal or Hyprland keybinding:

```bash
poco-deck gpus | strata | sessions | usage | next | prev | refresh | status
```

## Running as a `systemd --user` Service

```bash
mkdir -p ~/.config/systemd/user
ln -sf "$PWD/scripts/poco-deck.service" ~/.config/systemd/user/poco-deck.service
systemctl --user daemon-reload
systemctl --user enable --now poco-deck
```
