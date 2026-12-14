import React, { useEffect, useState } from "react";
import type { AlertsState, AutoSwitchState, DeviceInfo, ViewTab } from "../types";
import { fmtClock } from "../utils";

interface TopBarProps {
  tab: ViewTab;
  onSelectTab: (tab: ViewTab) => void;
  connected: boolean;
  alerts: AlertsState | null;
  device: DeviceInfo | null;
  themeName: string;
  autoSwitch: AutoSwitchState | null;
  onToggleAutoSwitch: () => void;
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
  device,
  themeName,
  autoSwitch,
  onToggleAutoSwitch,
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
  const [menuOpen, setMenuOpen] = useState(false);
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
    setMenuOpen(false);
    if (!document.fullscreenElement) {
      void document.documentElement.requestFullscreen?.().catch(() => {});
    } else {
      void document.exitFullscreen?.().catch(() => {});
    }
  };

  const activeAlerts = alerts?.active_count ?? 0;
  const autoOn = Boolean(autoSwitch?.enabled);

  return (
    <header className="topbar">
      <div className="topbar-left">
        <span className={`status-dot ${connected ? "online" : "offline"}`} />
        <nav className="topbar-tabs" aria-label="Pantallas">
          <button
            type="button"
            className={`tab-btn ${tab === "desk" ? "active" : ""}`}
            onClick={() => onSelectTab("desk")}
          >
            DESK
          </button>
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
            className={`tab-btn ${tab === "system" ? "active" : ""}`}
            onClick={() => onSelectTab("system")}
          >
            SYS
          </button>
          <button
            type="button"
            className={`tab-btn ${tab === "sessions" ? "active" : ""}`}
            onClick={() => onSelectTab("sessions")}
          >
            IA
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
            USO
          </button>
          <button
            type="button"
            className={`tab-btn ${tab === "hn" ? "active" : ""}`}
            onClick={() => onSelectTab("hn")}
          >
            HN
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
        <div className="settings-anchor">
          <button
            type="button"
            className={`ctrl-btn ${menuOpen || autoOn ? "on" : ""}`}
            onClick={() => setMenuOpen((v) => !v)}
            title="Ajustes rápidos"
          >
            ⚙
          </button>
          {menuOpen && (
            <>
              <div className="popover-backdrop" onClick={() => setMenuOpen(false)} />
              <div className="settings-popover">
                <div className="popover-row">
                  <span>Auto-pantalla</span>
                  <button
                    type="button"
                    className={`ctrl-btn ${autoOn ? "on" : ""}`}
                    onClick={onToggleAutoSwitch}
                  >
                    {autoOn
                      ? autoSwitch?.paused_s
                        ? `PAUSA ${autoSwitch.paused_s}s`
                        : "ON"
                      : "OFF"}
                  </button>
                </div>
                <div className="popover-row">
                  <span>Negro AMOLED</span>
                  <button
                    type="button"
                    className={`ctrl-btn ${amoledMode ? "on" : ""}`}
                    onClick={onToggleAmoled}
                  >
                    {amoledMode ? "ON" : "OFF"}
                  </button>
                </div>
                <div className="popover-row">
                  <span>Modo noche</span>
                  <button
                    type="button"
                    className={`ctrl-btn ${dimMode ? "on" : ""}`}
                    onClick={() => {
                      onToggleDim();
                      setMenuOpen(false);
                    }}
                  >
                    {dimMode ? "ON" : "OFF"}
                  </button>
                </div>
                <div className="popover-row">
                  <span>Pantalla completa</span>
                  <button
                    type="button"
                    className={`ctrl-btn ${isFullscreen ? "on" : ""}`}
                    onClick={toggleFullscreen}
                  >
                    {isFullscreen ? "SALIR" : "FS"}
                  </button>
                </div>
                <div className="popover-meta">
                  <span>{themeName}</span>
                  <span>
                    {device?.battery_pct != null ? `BAT ${device.battery_pct}%` : "USB"}
                    {device?.battery_temp_c != null ? ` · ${device.battery_temp_c}°C` : ""}
                  </span>
                </div>
              </div>
            </>
          )}
        </div>
        <span className="clock-readout">{clock}</span>
      </div>
    </header>
  );
};
