import React, { useEffect, useState } from "react";
import type { QuotaLimitItem, TelemetrySnapshot } from "../types";
import { fmtAgo, fmtCountdown, fmtTokens } from "../utils";

interface UsageViewProps {
  snapshot: TelemetrySnapshot;
  onRefreshUsage: () => void;
}

function quotaColor(pct: number): string {
  if (pct >= 85) return "var(--bright-red)";
  if (pct >= 65) return "var(--bright-yellow)";
  return "var(--bright-green)";
}

export const UsageView: React.FC<UsageViewProps> = ({ snapshot, onRefreshUsage }) => {
  const quota = snapshot.antigravity.quota;
  const [optimisticRefreshing, setOptimisticRefreshing] = useState(false);

  useEffect(() => {
    if (quota?.refreshing) {
      setOptimisticRefreshing(false);
    }
  }, [quota?.refreshing]);

  useEffect(() => {
    if (!optimisticRefreshing) return;
    const t = window.setTimeout(() => setOptimisticRefreshing(false), 3000);
    return () => clearTimeout(t);
  }, [optimisticRefreshing]);

  const isRefreshing = Boolean(quota?.refreshing || optimisticRefreshing);

  const handleRefresh = () => {
    if (isRefreshing) return;
    setOptimisticRefreshing(true);
    onRefreshUsage();
  };

  const limits: QuotaLimitItem[] = quota?.limits ?? [];
  const sessionLimit = limits.find((l) => l.title.toLowerCase().includes("session")) ?? limits[0] ?? null;
  const weeklyLimit = limits.find((l) => l.title.toLowerCase().includes("week")) ?? limits[1] ?? null;

  const agToday = snapshot.antigravity.usage_today;
  const ag7d = snapshot.antigravity.usage_7d;
  const agTopModel = snapshot.antigravity.models_today[0]?.model ?? snapshot.antigravity.models_7d[0]?.model ?? "—";

  const hToday = snapshot.hermes.usage_today;
  const h7d = snapshot.hermes.usage_7d;
  const hTopModel = snapshot.hermes.models_today[0]?.model ?? snapshot.hermes.models_7d[0]?.model ?? "—";

  const renderGauge = (title: string, subtitle: string, item: QuotaLimitItem | null) => {
    const pct = item ? item.percent : 0;
    const color = item ? quotaColor(pct) : "var(--fg-muted)";
    return (
      <section className="panel quota-gauge-card">
        <div className="quota-gauge-top">
          <div>
            <div className="quota-title">{title}</div>
            <div className="quota-sub">{subtitle}</div>
          </div>
          <div className="quota-big-pct" style={{ color }}>
            {item ? `${Math.round(pct)}%` : "—"}
          </div>
        </div>

        <div className="bar-track xl">
          <div
            className="bar-fill"
            style={{ width: `${Math.min(100, Math.max(0, pct))}%`, background: color }}
          />
        </div>

        <div className="quota-gauge-foot">
          <span>
            {item ? `Disponible: ${Math.max(0, Math.round(100 - pct))}%` : "Sin datos de cuota"}
          </span>
          <span className="quota-reset">
            {item?.resets_at ? `Reinicia ${fmtCountdown(item.resets_at, snapshot.server_time)}` : "—"}
          </span>
        </div>
      </section>
    );
  };

  return (
    <div className="screen-stack">
      <div className="screen-header">
        <div className="header-stats">
          <span className="prov-tag big prov-antigravity">ANTIGRAVITY</span>
          <span className="section-heading">LÍMITES DE CUOTA</span>
          {quota?.stale && <span className="count-pill attention">STALE</span>}
        </div>
        <div className="header-stats">
          <span className="stat-chip">
            PROMPTS <strong>{quota?.today_prompts ?? agToday.api_calls}</strong>
          </span>
          {quota?.updated_at && (
            <span className="stat-chip">
              <strong>{fmtAgo(quota.updated_at, snapshot.server_time)}</strong>
            </span>
          )}
          <span className="stat-chip">
            <strong>{agTopModel}</strong>
          </span>
          <button
            type="button"
            className={`refresh-btn ${isRefreshing ? "busy" : ""}`}
            onClick={handleRefresh}
            disabled={isRefreshing}
          >
            {isRefreshing ? "↻ ACTUALIZANDO…" : "↻ REFRESCAR"}
          </button>
        </div>
      </div>

      {/* Main row: Big Session (5h) & Weekly (7d) quota gauges */}
      <div className="quota-two-col">
        {renderGauge("LÍMITE SESIÓN", "Ventana 5 horas", sessionLimit)}
        {renderGauge("LÍMITE SEMANAL", "Ventana 7 días", weeklyLimit)}
      </div>

      {/* Bottom row: Clean scannable token summaries for Antigravity & Hermes */}
      <div className="usage-summary-two-col">
        <section className="panel usage-compact-card">
          <div className="card-label-row">
            <span className="prov-tag prov-antigravity">ANTIGRAVITY TOKENS</span>
            <span>{agToday.sessions}s hoy · {ag7d.sessions}s 7d</span>
          </div>
          <div className="compact-kpi-row">
            <div className="kpi-tile">
              <span className="kpi-label">HOY (IN+OUT)</span>
              <span className="kpi-value accent">{fmtTokens(agToday.total_tokens)}</span>
            </div>
            <div className="kpi-tile">
              <span className="kpi-label">CACHÉ HOY</span>
              <span className="kpi-value">{fmtTokens(agToday.cache_read_tokens)}</span>
            </div>
            <div className="kpi-tile">
              <span className="kpi-label">7 DÍAS</span>
              <span className="kpi-value">{fmtTokens(ag7d.total_tokens)}</span>
            </div>
          </div>
        </section>

        <section className="panel usage-compact-card">
          <div className="card-label-row">
            <span className="prov-tag prov-hermes">HERMES LOCAL</span>
            <span className="model-trim">{hTopModel}</span>
          </div>
          <div className="compact-kpi-row">
            <div className="kpi-tile">
              <span className="kpi-label">HOY (IN+OUT)</span>
              <span className="kpi-value cyan">{fmtTokens(hToday.total_tokens)}</span>
            </div>
            <div className="kpi-tile">
              <span className="kpi-label">REASONING</span>
              <span className="kpi-value">{fmtTokens(hToday.reasoning_tokens)}</span>
            </div>
            <div className="kpi-tile">
              <span className="kpi-label">7 DÍAS</span>
              <span className="kpi-value">{fmtTokens(h7d.total_tokens)}</span>
            </div>
          </div>
        </section>
      </div>
    </div>
  );
};
