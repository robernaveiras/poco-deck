from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any

from backend.config import OMARCHY_CURRENT_DIR

# Emberglade fallback matching this PC's active Omarchy theme
FALLBACK_COLORS: dict[str, str] = {
    "accent": "#e8944a",
    "selection": "#31473a",
    "muted": "#87977c",
    "background": "#0d1a12",
    "dark_background": "#09130d",
    "darker_background": "#050b08",
    "lighter_background": "#16281d",
    "foreground": "#e9dcc0",
    "dark_foreground": "#5c7259",
    "light_foreground": "#cfc3a6",
    "bright_foreground": "#faf3df",
    "red": "#d95f45",
    "yellow": "#e3b25c",
    "orange": "#e8944a",
    "green": "#8fb35f",
    "cyan": "#4f9e78",
    "blue": "#6d8f93",
    "magenta": "#8a6389",
    "brown": "#a06a3f",
    "bright_red": "#f08a6a",
    "bright_yellow": "#f2cf7f",
    "bright_green": "#b2d183",
    "bright_cyan": "#74c79f",
    "bright_blue": "#8fb6ba",
    "bright_magenta": "#b184a7",
}


class ThemeCollector:
    """Reads the live Omarchy theme from ~/.local/state/omarchy/current."""

    def __init__(self, current_dir: Path = OMARCHY_CURRENT_DIR) -> None:
        self.current_dir = current_dir
        self._cache_key: tuple[str, float] | None = None
        self._cached: dict[str, Any] = {
            "name": "Emberglade",
            "mode": "dark",
            "generation": "fallback",
            "colors": dict(FALLBACK_COLORS),
        }

    def collect(self) -> dict[str, Any]:
        colors_path = self.current_dir / "theme" / "colors.toml"
        name_path = self.current_dir / "theme.name"
        gen_path = self.current_dir / "theme.generation"

        try:
            mtime = colors_path.stat().st_mtime
            gen = gen_path.read_text(encoding="utf-8").strip() if gen_path.exists() else str(mtime)
            key = (gen, mtime)
            if self._cache_key == key:
                return self._cached

            raw = tomllib.loads(colors_path.read_text(encoding="utf-8"))
            raw_name = name_path.read_text(encoding="utf-8").strip() if name_path.exists() else "Omarchy"
            display_name = " ".join(part.capitalize() for part in raw_name.replace("_", "-").split("-") if part)

            merged = dict(FALLBACK_COLORS)
            for k in FALLBACK_COLORS:
                val = raw.get(k)
                if isinstance(val, str) and val.startswith("#"):
                    merged[k] = val

            self._cached = {
                "name": display_name or "Omarchy",
                "mode": raw.get("mode", "dark") if isinstance(raw.get("mode"), str) else "dark",
                "generation": gen,
                "colors": merged,
            }
            self._cache_key = key
        except OSError:
            pass
        except tomllib.TOMLDecodeError:
            pass

        return self._cached
