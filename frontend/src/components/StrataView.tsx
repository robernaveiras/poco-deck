import React, { useState } from "react";
import { useHistoryWindow } from "../hooks/useHistoryWindow";
import type { HistoryWindow, StrataHistoryPoint, TelemetrySnapshot } from "../types";
import { fmtTokens } from "../utils";
import { Sparkline } from "./Sparkline";

interface StrataViewProps {
  snapshot: TelemetrySnapshot;
  strataHistory: StrataHistoryPoint[];
}

export const StrataView: React.FC<StrataViewProps> = ({ snapshot, strataHistory }) => {
  const [windowKey, setWindowKey] = useState<HistoryWindow>("10m");
  const persistent = useHistoryWindow(windowKey);

  const strata = snapshot.strata;
  const pts = windowKey === "10m" ? strataHistory.slice(-180) : (persistent?.strata ?? []);
  const tokSeries = pts.map((p) => p.tok_s);
  const maxTok = Math.max(...tokSeries, 40);
  const activeSlots = strata.work.slots.filter((s) => s.state && s.state !== "idle");
  const busy = strata.work.active > 0;
  const needsKey = Boolean(strata.auth_required && strata.rates.answer_tok_s == null);

  return (
    <div className="screen-stack">
      <div className="screen-header">
        <div className="header-stats">
          <span className={`state-pill big ${strata.online ? (busy ? "running" : "ready") : "offline"}`}>
            {strata.online ? (busy ? "INFERENCIA" : "ONLINE") : "OFFLINE"}
          </span>
          <span className="strata-header-model">{strata.model ?? "Sin modelo cargado"}</span>
        </div>
        <div className="header-stats">
          {strata.topology.configured_split && (
            <span className="role-tag">SPLIT {strata.topology.configured_split}</span>
          )}
          <span className="stat-chip">
            CTX <strong>{strata.context ? fmtTokens(strata.context) : "—"}</strong>
          </span>
          <span className="stat-chip">
            <strong>{strata.url ? strata.url.replace("http://", "") : "—"}</strong>
          </span>
        </div>
      </div>

      <div className="strata-two-col">
        {/* Left: Giant focal tok/s + clean 2x2 KPIs */}
        <section className={`panel strata-hero-card ${busy ? "busy" : ""}`}>
          <div className="strata-hero-speed">
            <span className="kpi-label">VELOCIDAD DE GENERACIÓN</span>
            <div className="hero-speed-row">
              <span className="hero-number">
                {strata.rates.answer_tok_s != null
                  ? strata.rates.answer_tok_s.toFixed(1)
                  : needsKey
                    ? "KEY"
                    : "0.0"}
              </span>
              <span className="hero-unit">{needsKey ? "req" : "tok/s"}</span>
            </div>
          </div>

          <div className="strata-kpi-2x2">
            <div className="kpi-tile">
              <span className="kpi-label">PREFILL</span>
              <span className="kpi-value">
                {strata.rates.prefill_tok_s != null ? Math.round(strata.rates.prefill_tok_s) : "—"}
                <small> t/s</small>
              </span>
            </div>
            <div className="kpi-tile">
              <span className="kpi-label">SLOTS ACTIVOS</span>
              <span className="kpi-value">
                {strata.work.active}
                <small>/{strata.work.slots_effective ?? "—"}</small>
              </span>
            </div>
            <div className="kpi-tile">
              <span className="kpi-label">PETICIONES</span>
              <span className="kpi-value">{strata.totals.requests}</span>
            </div>
            <div className="kpi-tile">
              <span className="kpi-label">TOKENS OUT</span>
              <span className="kpi-value">{fmtTokens(strata.totals.output_tokens)}</span>
            </div>
          </div>
        </section>

        {/* Right: Big live tok/s chart + slots / recent requests */}
        <section className="panel strata-activity-card">
          <div className="card-label-row">
            <span>HISTORIAL TOK/S ({windowKey.toUpperCase()})</span>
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

          <div className="gpu-chart-wrap">
            <Sparkline
              values={tokSeries}
              max={maxTok}
              color="var(--bright-green)"
              height={76}
              showGrid
            />
          </div>

          <div className="strata-activity-list">
            {needsKey ? (
              <div className="key-hint-box">
                <strong>Falta la clave de telemetría de Strata</strong>
                <span>
                  Pega <code>STRATA_TELEMETRY_KEY=...</code> o <code>STRATA_API_KEY=...</code> en{" "}
                  <code>~/Projects/poco-deck/.env</code> (recarga automática en 1s).
                </span>
              </div>
            ) : (
              <>
                {activeSlots.map((s, i) => (
                  <div key={`slot-${i}`} className="activity-row active-slot">
                    <strong>SLOT {s.slot ?? i} · {(s.state ?? "").toUpperCase()}</strong>
                    <span>
                      GEN {fmtTokens(s.generated)} · {s.tok_s != null ? `${s.tok_s.toFixed(1)} t/s` : "—"}
                    </span>
                  </div>
                ))}

                {strata.recent.length === 0 && activeSlots.length === 0 ? (
                  <div className="empty-state">Servidor listo. Esperando inferencia…</div>
                ) : (
                  strata.recent.slice(-4).reverse().map((r, i) => (
                    <div key={r.id ?? i} className="activity-row">
                      <span>REQ {r.id ? r.id.slice(0, 8) : `#${i + 1}`}</span>
                      <span>
                        IN {fmtTokens(r.prompt_tokens)} → OUT {fmtTokens(r.output_tokens)}
                        {r.duration_s != null ? ` · ${r.duration_s.toFixed(1)}s` : ""}
                      </span>
                    </div>
                  ))
                )}
              </>
            )}
          </div>
        </section>
      </div>
    </div>
  );
};
