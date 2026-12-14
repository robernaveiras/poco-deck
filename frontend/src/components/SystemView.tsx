import React, { useState } from "react";
import { useHistoryWindow } from "../hooks/useHistoryWindow";
import type { HistoryWindow, SystemHistoryPoint, TelemetrySnapshot } from "../types";
import { Sparkline } from "./Sparkline";

interface SystemViewProps {
  snapshot: TelemetrySnapshot;
  systemHistory: SystemHistoryPoint[];
}

export const SystemView: React.FC<SystemViewProps> = ({ snapshot, systemHistory }) => {
  const [windowKey, setWindowKey] = useState<HistoryWindow>("10m");
  const persistent = useHistoryWindow(windowKey);

  const sys = snapshot.system;
  const activeHistory = windowKey === "10m" ? systemHistory.slice(-180) : (persistent?.system ?? []);
  const cpuSeries = activeHistory.map((p) => p.cpu_pct);
  const netSeries = activeHistory.map((p) => p.net_rx_mbs + p.net_tx_mbs);
  const maxNet = Math.max(...netSeries, 5);

  const rootDisk =
    sys?.disks?.find((d) => d.mount === "/" && d.used_gb > 0) ??
    sys?.disks?.find((d) => d.used_gb > 0) ??
    sys?.disks?.[0];

  return (
    <div className="screen-stack">
      <div className="screen-header">
        <div className="header-stats">
          <span className="section-heading">SISTEMA PC</span>
          <span className="stat-chip">
            LOAD <strong>{sys?.cpu?.load_1m?.toFixed(2) ?? "—"}</strong> · {sys?.cpu?.load_5m?.toFixed(2) ?? "—"}
          </span>
          <span className="stat-chip">
            RED <strong>{sys?.net?.iface ?? "—"}</strong>
          </span>
        </div>

        <div className="pill-group">
          {(["10m", "1h", "24h"] as HistoryWindow[]).map((w) => (
            <button
              key={w}
              type="button"
              className={`pill-btn ${windowKey === w ? "active" : ""}`}
              onClick={() => setWindowKey(w)}
            >
              {w.toUpperCase()}
            </button>
          ))}
        </div>
      </div>

      <div className="sys-two-col">
        {/* Left: CPU & RAM */}
        <section className="panel sys-card">
          <div className="sys-kpi-row">
            <div className="kpi-tile">
              <span className="kpi-label">CPU ({sys?.cpu?.cores ?? "—"} HILOS)</span>
              <span className="kpi-value accent">
                {Math.round(sys?.cpu?.percent ?? 0)}<small>%</small>
              </span>
            </div>
            <div className="kpi-tile">
              <span className="kpi-label">CPU TEMP</span>
              <span className="kpi-value">
                {sys?.cpu?.temp_c != null ? Math.round(sys.cpu.temp_c) : "—"}<small>°C</small>
              </span>
            </div>
          </div>

          <div className="gpu-chart-wrap">
            <Sparkline values={cpuSeries} max={100} color="var(--accent)" height={58} showGrid />
          </div>

          <div className="vram-big-block">
            <div className="vram-big-labels">
              <span>RAM</span>
              <span className="vram-big-nums">
                <strong>{sys?.ram?.used_gb?.toFixed(1) ?? "0"}</strong> / {sys?.ram?.total_gb?.toFixed(1) ?? "0"} GB ({Math.round(sys?.ram?.percent ?? 0)}%)
              </span>
            </div>
            <div className="bar-track thick">
              <div className="bar-fill vram" style={{ width: `${Math.min(100, sys?.ram?.percent ?? 0)}%` }} />
            </div>
          </div>

          {rootDisk && (
            <div className="vram-big-block">
              <div className="vram-big-labels">
                <span>
                  DISCO {rootDisk.mount}
                  {sys.nvme_temps?.length > 0
                    ? ` · ${sys.nvme_temps.map((n) => `${n.name} ${Math.round(n.temp_c)}°C`).join(" · ")}`
                    : ""}
                </span>
                <span className="vram-big-nums">
                  <strong>{Math.round(rootDisk.used_gb)}</strong> / {Math.round(rootDisk.total_gb)} GB ({Math.round(rootDisk.percent)}%)
                </span>
              </div>
              <div className="bar-track thick">
                <div
                  className="bar-fill"
                  style={{ width: `${Math.min(100, rootDisk.percent)}%`, background: "var(--bright-green)" }}
                />
              </div>
            </div>
          )}
        </section>

        {/* Right: Network + Top Processes */}
        <section className="panel sys-card">
          <div className="sys-kpi-row">
            <div className="kpi-tile">
              <span className="kpi-label">↓ DESCARGA</span>
              <span className="kpi-value cyan">
                {(sys?.net?.rx_mbs ?? 0).toFixed(1)}<small> MB/s</small>
              </span>
            </div>
            <div className="kpi-tile">
              <span className="kpi-label">↑ SUBIDA</span>
              <span className="kpi-value">
                {(sys?.net?.tx_mbs ?? 0).toFixed(1)}<small> MB/s</small>
              </span>
            </div>
          </div>

          <div className="gpu-chart-wrap">
            <Sparkline values={netSeries} max={maxNet} color="var(--bright-cyan)" height={52} showGrid />
          </div>

          <div className="card-label-row">
            <span>TOP PROCESOS (RAM)</span>
            <span>SWAP {(sys?.ram?.swap_used_gb ?? 0).toFixed(1)}G</span>
          </div>

          <div className="strata-activity-list">
            {(sys?.top_processes ?? []).map((p) => (
              <div key={p.pid} className="activity-row">
                <strong>{p.name}</strong>
                <span>{(p.ram_mb / 1024).toFixed(2)} GB</span>
              </div>
            ))}
          </div>
        </section>
      </div>
    </div>
  );
};
