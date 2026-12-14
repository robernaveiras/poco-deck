from __future__ import annotations

import time
import uuid
from collections import deque
from typing import Any

from backend.config import (
    GPU_TEMP_CLEAR_C,
    GPU_TEMP_WARN_C,
    PHONE_BATT_TEMP_CLEAR_C,
    PHONE_BATT_TEMP_WARN_C,
)


class AlertEngine:
    """Detects meaningful state transitions and manages active/recent alerts."""

    def __init__(self, max_history: int = 40) -> None:
        self._warmed_up = False
        self._prev_sessions: dict[str, str] = {}
        self._prev_gpu_hot: dict[int, bool] = {}
        self._prev_phone_hot = False
        self._prev_strata_online: bool | None = None
        self._prev_gateway_attention = False
        self._notified_events: set[str] = set()
        self._alerts: deque[dict[str, Any]] = deque(maxlen=max_history)

    def _emit(
        self,
        *,
        kind: str,
        source: str,
        title: str,
        detail: str,
        session_id: str | None = None,
    ) -> dict[str, Any]:
        alert = {
            "id": uuid.uuid4().hex[:10],
            "kind": kind,  # attention | done | warning | info
            "source": source,  # antigravity | hermes | strata | gpu | calendar | device | system
            "title": title,
            "detail": detail,
            "session_id": session_id,
            "created_at": time.time(),
            "dismissed": False,
        }
        self._alerts.appendleft(alert)
        return alert

    def _auto_dismiss_for_session(self, session_id: str) -> None:
        for alert in self._alerts:
            if alert["session_id"] == session_id and not alert["dismissed"]:
                alert["dismissed"] = True

    def evaluate(
        self,
        *,
        gpu_data: dict[str, Any],
        strata_data: dict[str, Any],
        hermes_data: dict[str, Any],
        antigravity_data: dict[str, Any],
        device_data: dict[str, Any] | None = None,
        calendar_data: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        newly_emitted: list[dict[str, Any]] = []

        all_sessions = list(antigravity_data.get("sessions", [])) + list(hermes_data.get("sessions", []))
        current_statuses: dict[str, str] = {}

        for sess in all_sessions:
            sid = sess["id"]
            status = sess["status"]
            provider = sess["provider"]
            title = sess.get("title") or sid
            reason = sess.get("attention_reason")
            current_statuses[sid] = status

            if not self._warmed_up:
                continue

            prev = self._prev_sessions.get(sid)
            if status == "running" and prev != "running":
                self._auto_dismiss_for_session(sid)
            elif status == "attention" and prev != "attention":
                detail_text = f"{title} — {reason}" if reason and reason != title else title
                newly_emitted.append(
                    self._emit(
                        kind="attention",
                        source=provider,
                        title=f"{provider.capitalize()} requiere atención",
                        detail=detail_text[:180],
                        session_id=sid,
                    )
                )
            elif prev == "running" and status in ("idle", "completed"):
                newly_emitted.append(
                    self._emit(
                        kind="done",
                        source=provider,
                        title=f"{provider.capitalize()} terminó tarea",
                        detail=title[:180],
                        session_id=sid,
                    )
                )

        # Hermes gateway platform attention
        gw = hermes_data.get("gateway", {})
        gw_attention = bool(gw.get("needs_attention"))
        if self._warmed_up and gw_attention and not self._prev_gateway_attention:
            newly_emitted.append(
                self._emit(
                    kind="attention",
                    source="hermes",
                    title="Hermes Gateway requiere atención",
                    detail=gw.get("attention_reason") or "Una plataforma conectada reporta alerta",
                )
            )
        self._prev_gateway_attention = gw_attention

        # GPU thermal warning with hysteresis
        for gpu in gpu_data.get("gpus", []):
            idx = gpu["index"]
            temp = float(gpu.get("temp_c") or 0.0)
            was_hot = self._prev_gpu_hot.get(idx, False)
            if temp >= GPU_TEMP_WARN_C and not was_hot:
                self._prev_gpu_hot[idx] = True
                if self._warmed_up:
                    newly_emitted.append(
                        self._emit(
                            kind="warning",
                            source="gpu",
                            title=f"GPU {idx} temperatura alta ({temp:.0f}°C)",
                            detail=gpu.get("short_name") or f"GPU {idx}",
                        )
                    )
            elif temp <= GPU_TEMP_CLEAR_C and was_hot:
                self._prev_gpu_hot[idx] = False

        # Poco F3 battery thermal guard (24/7 USB desk protection)
        batt_temp = (device_data or {}).get("battery_temp_c")
        if isinstance(batt_temp, (int, float)):
            if batt_temp >= PHONE_BATT_TEMP_WARN_C and not self._prev_phone_hot:
                self._prev_phone_hot = True
                if self._warmed_up:
                    newly_emitted.append(
                        self._emit(
                            kind="warning",
                            source="device",
                            title=f"Batería Poco F3 caliente ({batt_temp:.1f}°C)",
                            detail="Considera activar DIM/OLED o desconectar un momento",
                        )
                    )
            elif batt_temp <= PHONE_BATT_TEMP_CLEAR_C and self._prev_phone_hot:
                self._prev_phone_hot = False

        # Upcoming calendar event within 5 minutes
        next_ev = (calendar_data or {}).get("next_event")
        if isinstance(next_ev, dict) and not next_ev.get("all_day"):
            ev_id = str(next_ev.get("uid") or f"{next_ev.get('title')}:{next_ev.get('start_ts')}")
            mins_until = next_ev.get("minutes_until")
            if isinstance(mins_until, (int, float)) and 0 <= mins_until <= 5 and ev_id not in self._notified_events:
                self._notified_events.add(ev_id)
                if len(self._notified_events) > 100:
                    self._notified_events.clear()
                    self._notified_events.add(ev_id)
                if self._warmed_up:
                    newly_emitted.append(
                        self._emit(
                            kind="info",
                            source="calendar",
                            title=f"Evento en {int(round(mins_until))} min",
                            detail=str(next_ev.get("title") or "Evento de calendario")[:160],
                        )
                    )

        # Strata online/offline transition
        strata_online = bool(strata_data.get("online"))
        if self._warmed_up and self._prev_strata_online is not None and strata_online != self._prev_strata_online:
            if strata_online:
                newly_emitted.append(
                    self._emit(
                        kind="info",
                        source="strata",
                        title="Strata online",
                        detail=strata_data.get("model") or "Servidor local listo",
                    )
                )
            else:
                newly_emitted.append(
                    self._emit(
                        kind="warning",
                        source="strata",
                        title="Strata desconectado",
                        detail="El servidor LLM local dejó de responder",
                    )
                )
        self._prev_strata_online = strata_online

        self._prev_sessions = current_statuses
        self._warmed_up = True
        return newly_emitted

    def dismiss(self, alert_id: str) -> bool:
        for alert in self._alerts:
            if alert["id"] == alert_id:
                alert["dismissed"] = True
                return True
        return False

    def dismiss_all(self) -> None:
        for alert in self._alerts:
            alert["dismissed"] = True

    def trigger_test(self) -> dict[str, Any]:
        return self._emit(
            kind="attention",
            source="system",
            title="Alerta de prueba · Poco Deck",
            detail="Verificación de banner y sonido de notificación (sin vibración)",
        )

    def snapshot(self) -> dict[str, Any]:
        items = list(self._alerts)
        active = [a for a in items if not a["dismissed"]]
        return {
            "active_count": len(active),
            "active": active,
            "recent": items[:20],
        }
