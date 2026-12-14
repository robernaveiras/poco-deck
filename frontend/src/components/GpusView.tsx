import React, { useState } from "react";
import { useHistoryWindow } from "../hooks/useHistoryWindow";
import type { GpuHistoryPoint, HistoryWindow, TelemetrySnapshot } from "../types";
import { fmtGb } from "../utils";
import { Sparkline } from "./Sparkline";

type MetricKey = "util" | "mem_pct" | "temp_c" | "power_w";

interface GpusViewProps {
  snapshot: TelemetrySnapshot;
  gpuHistory: Record<string, GpuHistoryPoint[]>;
}

function tempColor(temp: number): string {
  if (temp >= 80) return "var(--bright-red)";
  if (temp >= 70) return "var(--bright-yellow)";
  return "var(--bright-cyan)";
}

export const GpusView: React.FC<GpusViewProps> = ({ snapshot, gpuHistory }) => {
  const [metric, setMetric] = useState<MetricKey>("util");
  const [windowKey, setWindowKey] = useState<HistoryWindow>("10m");
  const persistent = useHistoryWindow(windowKey);
  const gpuRoles = snapshot.strata.topology.gpu_roles ?? {};
  const totals = snapshot.gpu.totals;

  const metricConfig: Record<MetricKey, { label: string; color: string; max?: number }> = {
    util: { label: "CORE %", color: "var(--accent)", max: 100 },
    mem_pct: { label: "VRAM %", color: "var(--bright-cyan)", max: 100 },
    temp_c: { label: "TEMP", color: "var(--bright-red)", max: 95 },
    power_w: { label: "WATTS", color: "var(--bright-yellow)", max: 230 },
  };
  const cfg = metricConfig[metric];

  return (
    <div className="screen-stack">
      <div className="screen-header">
        <div className="header-stats">
          <span className="stat-chip">
            VRAM <strong>{fmtGb(totals.mem_used_mb)} / {fmtGb(totals.mem_total_mb)} GB</strong>
          </span>
          <span className="stat-chip">
            POTENCIA <strong>{Math.round(totals.power_w)} W</strong>
          </span>
          <span className="stat-chip">
            MAX <strong style={{ color: tempColor(totals.max_temp_c) }}>{Math.round(totals.max_temp_c)}°C</strong>
          </span>
        </div>

        <div className="header-stats">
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
          <div className="pill-group">
            {(["util", "mem_pct", "temp_c", "power_w"] as MetricKey[]).map((m) => (
              <button
                key={m}
                type="button"
                className={`pill-btn ${metric === m ? "active" : ""}`}
                onClick={() => setMetric(m)}
              >
                {metricConfig[m].label}
              </button>
            ))}
          </div>
        </div>
      </div>

      <div className="gpus-two-col">
        {snapshot.gpu.gpus.map((gpu) => {
          const pts =
            windowKey === "10m"
              ? (gpuHistory[String(gpu.index)] ?? []).slice(-180)
              : (persistent?.gpu[String(gpu.index)] ?? []);
          const series = pts.map((p) => p[metric]);
          const role = gpuRoles[String(gpu.index)];
          const topProc = gpu.processes[0];

          return (
            <section key={gpu.index} className="panel gpu-big-card">
              <div className="gpu-big-head">
                <div className="gpu-title-wrap">
                  <span className="idx-tag">GPU{gpu.index}</span>
                  <span className="gpu-big-name">{gpu.short_name}</span>
                </div>
                <div className="gpu-head-right">
                  {role && <span className="role-tag">{role.toUpperCase()}</span>}
                  {gpu.fan_pct != null && <span className="fan-tag">FAN {gpu.fan_pct}%</span>}
                </div>
              </div>

              <div className="gpu-kpi-grid">
                <div className="kpi-tile">
                  <span className="kpi-label">CORE</span>
                  <span className="kpi-value" style={{ color: "var(--accent)" }}>
                    {gpu.util_gpu}<small>%</small>
                  </span>
                </div>
                <div className="kpi-tile">
                  <span className="kpi-label">TEMP</span>
                  <span className="kpi-value" style={{ color: tempColor(gpu.temp_c) }}>
                    {Math.round(gpu.temp_c)}<small>°C</small>
                  </span>
                </div>
                <div className="kpi-tile">
                  <span className="kpi-label">WATTS</span>
                  <span className="kpi-value" style={{ color: "var(--bright-yellow)" }}>
                    {gpu.power_w != null ? Math.round(gpu.power_w) : "—"}<small>W</small>
                  </span>
                </div>
              </div>

              <div className="vram-big-block">
                <div className="vram-big-labels">
                  <span>VRAM</span>
                  <span className="vram-big-nums">
                    <strong>{fmtGb(gpu.mem_used_mb)}</strong> / {fmtGb(gpu.mem_total_mb)} GB ({Math.round(gpu.mem_pct)}%)
                  </span>
                </div>
                <div className="bar-track thick">
                  <div
                    className="bar-fill vram"
                    style={{ width: `${Math.min(100, gpu.mem_pct)}%` }}
                  />
                </div>
              </div>

              <div className="gpu-chart-wrap">
                <Sparkline
                  values={series}
                  max={metric === "power_w" ? (gpu.power_limit_w ?? 220) : cfg.max}
                  color={cfg.color}
                  height={62}
                  showGrid
                />
              </div>

              <div className="gpu-proc-bar">
                {topProc ? (
                  <>
                    <span className="proc-label">{topProc.label}</span>
                    <span className="proc-mem">
                      {fmtGb(topProc.used_mb)} GB
                      {gpu.processes.length > 1 ? ` · +${gpu.processes.length - 1}` : ""}
                    </span>
                  </>
                ) : (
                  <span className="proc-empty">Sin procesos CUDA activos</span>
                )}
              </div>
            </section>
          );
        })}
      </div>
    </div>
  );
};
