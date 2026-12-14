from __future__ import annotations

import time
from typing import Any

from backend.config import AUTO_SWITCH_IDLE_S, AUTO_SWITCH_MANUAL_HOLD_S


class AutoSwitchEngine:
    """Context-aware view switcher with hysteresis and manual-override respect."""

    def __init__(
        self,
        *,
        enabled: bool = True,
        idle_after_s: float = AUTO_SWITCH_IDLE_S,
        manual_hold_s: float = AUTO_SWITCH_MANUAL_HOLD_S,
        strata_debounce_s: float = 2.0,
        min_dwell_s: float = 6.0,
    ) -> None:
        self.enabled = enabled
        self.idle_after_s = idle_after_s
        self.manual_hold_s = manual_hold_s
        self.strata_debounce_s = strata_debounce_s
        self.min_dwell_s = min_dwell_s

        self._manual_until = 0.0
        self._last_auto_switch = 0.0
        self._strata_busy_since: float | None = None
        self._idle_since: float | None = None
        self.last_reason: str | None = None

    def set_enabled(self, enabled: bool) -> None:
        self.enabled = enabled
        if not enabled:
            self.last_reason = None

    def record_manual_override(self, now: float | None = None) -> None:
        t = now if now is not None else time.time()
        self._manual_until = t + self.manual_hold_s

    def state(self, now: float | None = None) -> dict[str, Any]:
        t = now if now is not None else time.time()
        paused_s = max(0, int(round(self._manual_until - t)))
        return {
            "enabled": self.enabled,
            "paused_s": paused_s,
            "reason": self.last_reason,
        }

    def evaluate(
        self,
        *,
        current_view: str,
        strata_data: dict[str, Any],
        hermes_data: dict[str, Any],
        antigravity_data: dict[str, Any],
        calendar_data: dict[str, Any],
        now: float | None = None,
    ) -> str | None:
        if not self.enabled:
            return None

        t = now if now is not None else time.time()
        if t < self._manual_until:
            return None

        all_sessions = list(antigravity_data.get("sessions", [])) + list(hermes_data.get("sessions", []))
        has_attention = any(s.get("status") == "attention" for s in all_sessions) or bool(
            hermes_data.get("gateway", {}).get("needs_attention")
        )
        has_running = any(s.get("status") == "running" for s in all_sessions)
        strata_active = int((strata_data.get("work") or {}).get("active") or 0) > 0

        # Track continuous Strata inference duration
        if strata_active:
            if self._strata_busy_since is None:
                self._strata_busy_since = t
        else:
            self._strata_busy_since = None

        # Track continuous idle duration
        if not has_attention and not has_running and not strata_active:
            if self._idle_since is None:
                self._idle_since = t
        else:
            self._idle_since = None

        # Priority 1: Attention required -> jump immediately to sessions
        if has_attention:
            if current_view != "sessions":
                self._last_auto_switch = t
                self.last_reason = "attention"
                return "sessions"
            return None

        # Enforce minimum dwell for non-urgent transitions
        if (t - self._last_auto_switch) < self.min_dwell_s:
            return None

        # Priority 2: Active Strata local inference (>= debounce) -> jump to strata
        if self._strata_busy_since is not None and (t - self._strata_busy_since) >= self.strata_debounce_s:
            if current_view != "strata":
                self._last_auto_switch = t
                self.last_reason = "strata_inference"
                return "strata"
            return None

        # Priority 3: Upcoming calendar event within 5 minutes -> desk
        next_ev = calendar_data.get("next_event")
        if isinstance(next_ev, dict) and not next_ev.get("all_day"):
            mins = next_ev.get("minutes_until")
            if isinstance(mins, (int, float)) and 0 <= mins <= 5.0:
                if current_view != "desk":
                    self._last_auto_switch = t
                    self.last_reason = "calendar_soon"
                    return "desk"
                return None

        # Priority 4: Everything idle for idle_after_s -> return to desk
        if self._idle_since is not None and (t - self._idle_since) >= self.idle_after_s:
            if current_view != "desk":
                self._last_auto_switch = t
                self.last_reason = "idle_standby"
                return "desk"

        return None
