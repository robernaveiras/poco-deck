import React, { useEffect, useState } from "react";
import type { AlertsState, ViewTab } from "../types";
import { fmtClock } from "../utils";

interface TopBarProps {
  tab: ViewTab;
  onSelectTab: (tab: ViewTab) => void;
  connected: boolean;
  alerts: AlertsState | null;
  runningCount: number;
  attentionCount: number;
  strataBusy: boolean;
  soundEnabled: boolean;
  onToggleSound: () => void;
  amoledMode: boolean;
  onToggleAmoled: () => void;
  dimMode: boolean;
  onToggleDim: () => void;
  onOpenAlerts: () => void;
}

export const TopBar: React.FC<TopBarProps> = ({
  tab,
  onSelectTab,
  connected,
  alerts,
  runningCount,
  attentionCount,
  strataBusy,
  soundEnabled,
  onToggleSound,
  amoledMode,
  onToggleAmoled,
  dimMode,
  onToggleDim,
  onOpenAlerts,
}) => {
  const [clock, setClock] = useState(() => fmtClock(new Date()));
  const [isFullscreen, setIsFullscreen] = useState(Boolean(document.fullscreenElement));

  useEffect(() => {
    const t = window.setInterval(() => setClock(fmtClock(new Date())), 5000);
    return () => clearInterval(t);
  }, []);

  useEffect(() => {
    const onFs = () => setIsFullscreen(Boolean(document.fullscreenElement));
    document.addEventListener("fullscreenchange", onFs);
    return () => document.removeEventListener("fullscreenchange", onFs);
  }, []);

  const toggleFullscreen = () => {
    if (!document.fullscreenElement) {
      void document.documentElement.requestFullscreen?.().catch(() => {});
    } else {
      void document.exitFullscreen?.().catch(() => {});
    }
  };

  const activeAlerts = alerts?.active_count ?? 0;

  return (
    <header className="topbar">
      <div className="topbar-left">
        <span className={`status-dot ${connected ? "online" : "offline"}`} />
        <nav className="topbar-tabs" aria-label="Pantallas">
          <button
            type="button"
            className={`tab-btn ${tab === "gpus" ? "active" : ""}`}
            onClick={() => onSelectTab("gpus")}
          >
            GPUS
          </button>
          <button
            type="button"
            className={`tab-btn ${tab === "strata" ? "active" : ""}`}
            onClick={() => onSelectTab("strata")}
          >
            STRATA
            {strataBusy && <span className="tab-badge running">●</span>}
          </button>
          <button
            type="button"
            className={`tab-btn ${tab === "sessions" ? "active" : ""}`}
            onClick={() => onSelectTab("sessions")}
          >
            SESIONES
            {attentionCount > 0 ? (
              <span className="tab-badge attention">{attentionCount}</span>
            ) : runningCount > 0 ? (
              <span className="tab-badge running">{runningCount}</span>
            ) : null}
          </button>
          <button
            type="button"
            className={`tab-btn ${tab === "usage" ? "active" : ""}`}
            onClick={() => onSelectTab("usage")}
          >
            USO IA
          </button>
        </nav>
      </div>

      <div className="topbar-right">
        <button
          type="button"
          className={`ctrl-btn alert-btn ${activeAlerts > 0 ? "has-alerts" : ""}`}
          onClick={onOpenAlerts}
          title="Centro de alertas"
        >
          ALRT{activeAlerts > 0 ? `:${activeAlerts}` : ""}
        </button>
        <button
          type="button"
          className={`ctrl-btn ${soundEnabled ? "on" : ""}`}
          onClick={onToggleSound}
          title="Sonido de notificación (sin vibración)"
        >
          {soundEnabled ? "SFX" : "MUTE"}
        </button>
        <button
          type="button"
          className={`ctrl-btn ${amoledMode ? "on" : ""}`}
          onClick={onToggleAmoled}
          title="Negro puro AMOLED"
        >
          OLED
        </button>
        <button
          type="button"
          className={`ctrl-btn ${dimMode ? "on" : ""}`}
          onClick={onToggleDim}
          title="Modo noche"
        >
          DIM
        </button>
        <button
          type="button"
          className={`ctrl-btn ${isFullscreen ? "on" : ""}`}
          onClick={toggleFullscreen}
          title="Pantalla completa"
        >
          FS
        </button>
        <span className="clock-readout">{clock}</span>
      </div>
    </header>
  );
};
