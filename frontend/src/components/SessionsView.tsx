import React, { useMemo, useState } from "react";
import type { AiSession, TelemetrySnapshot } from "../types";
import { fmtAgo, fmtTokens, sortSessions, statusLabel } from "../utils";

type FilterKey = "all" | "active" | "antigravity" | "hermes";

interface SessionsViewProps {
  snapshot: TelemetrySnapshot;
  selectedId: string | null;
  onSelectId: (id: string | null) => void;
}

export const SessionsView: React.FC<SessionsViewProps> = ({
  snapshot,
  selectedId,
  onSelectId,
}) => {
  const [filter, setFilter] = useState<FilterKey>("all");

  const allSessions = useMemo(
    () => sortSessions([...snapshot.antigravity.sessions, ...snapshot.hermes.sessions]),
    [snapshot.antigravity.sessions, snapshot.hermes.sessions],
  );

  const runningCount = allSessions.filter((s) => s.status === "running").length;
  const attentionCount = allSessions.filter((s) => s.status === "attention").length;

  const filtered = useMemo(() => {
    if (filter === "antigravity") return allSessions.filter((s) => s.provider === "antigravity");
    if (filter === "hermes") return allSessions.filter((s) => s.provider === "hermes");
    if (filter === "active") return allSessions.filter((s) => s.status === "running" || s.status === "attention");
    return allSessions;
  }, [allSessions, filter]);

  const selected: AiSession | null = selectedId
    ? allSessions.find((s) => s.id === selectedId) ?? null
    : null;

  // Full-screen readable detail inspector when a session is tapped
  if (selected) {
    return (
      <div className="screen-stack">
        <div className="screen-header">
          <div className="header-stats">
            <button
              type="button"
              className="back-btn"
              onClick={() => onSelectId(null)}
            >
              ← VOLVER
            </button>
            <span className={`prov-tag big prov-${selected.provider}`}>
              {selected.provider.toUpperCase()}
            </span>
            <span className={`state-badge big st-${selected.status}`}>
              {statusLabel(selected)}
            </span>
          </div>
          <span className="stat-chip">
            ACTUALIZADA <strong>{fmtAgo(selected.updated_at, snapshot.server_time)}</strong>
          </span>
        </div>

        <section className="panel session-detail-full">
          <div className="session-detail-title">{selected.title}</div>

          {selected.attention_reason && (
            <div className="attention-reason-box">
              <strong>MOTIVO DE ATENCIÓN:</strong> {selected.attention_reason}
            </div>
          )}

          <div className="detail-meta-grid">
            <div className="kpi-tile">
              <span className="kpi-label">MODELO</span>
              <span className="detail-meta-val">{selected.model ?? "—"}</span>
            </div>
            <div className="kpi-tile">
              <span className="kpi-label">PROYECTO / FUENTE</span>
              <span className="detail-meta-val">
                {selected.project ?? selected.source}
                {selected.git_branch ? ` (${selected.git_branch})` : ""}
              </span>
            </div>
            <div className="kpi-tile">
              <span className="kpi-label">
                {selected.provider === "hermes" ? "MENSAJES / TOOLS" : "PASOS / TOOLS"}
              </span>
              <span className="detail-meta-val">
                {selected.provider === "hermes"
                  ? `${selected.message_count ?? 0} msg · ${selected.tool_call_count ?? 0} tools`
                  : `${selected.step_count ?? 0} pasos · ${selected.tool_call_count ?? 0} tools`}
              </span>
            </div>
            <div className="kpi-tile">
              <span className="kpi-label">TURNOS API</span>
              <span className="detail-meta-val">
                {selected.api_call_count ?? 0}
                {selected.provider === "hermes" && selected.cost_usd
                  ? ` · $${selected.cost_usd.toFixed(3)}`
                  : ""}
              </span>
            </div>
          </div>

          {selected.tokens ? (
            <div className="detail-tokens-grid">
              <div className="kpi-tile">
                <span className="kpi-label">INPUT</span>
                <span className="kpi-value accent">{fmtTokens(selected.tokens.input)}</span>
              </div>
              <div className="kpi-tile">
                <span className="kpi-label">OUTPUT</span>
                <span className="kpi-value accent">{fmtTokens(selected.tokens.output)}</span>
              </div>
              <div className="kpi-tile">
                <span className="kpi-label">CACHE READ</span>
                <span className="kpi-value">{fmtTokens(selected.tokens.cache_read)}</span>
              </div>
              <div className="kpi-tile">
                <span className="kpi-label">
                  {selected.provider === "hermes" ? "REASONING" : "TOTAL IN+OUT"}
                </span>
                <span className="kpi-value">
                  {fmtTokens(
                    selected.provider === "hermes"
                      ? selected.tokens.reasoning
                      : selected.tokens.total,
                  )}
                </span>
              </div>
            </div>
          ) : (
            <div className="inspector-note">
              Sin registro local de tokens para esta sesión.
            </div>
          )}

          {selected.last_activity && (
            <div className="inspector-note">Última actividad: {selected.last_activity}</div>
          )}
          {selected.error && (
            <div className="inspector-error">Error: {selected.error}</div>
          )}
        </section>
      </div>
    );
  }

  // Full-width, super-legible session list
  return (
    <div className="screen-stack">
      <div className="screen-header">
        <div className="pill-group">
          {(
            [
              ["all", "TODAS"],
              ["active", "ACTIVAS"],
              ["antigravity", "ANTIGRAVITY"],
              ["hermes", "HERMES"],
            ] as Array<[FilterKey, string]>
          ).map(([key, label]) => (
            <button
              key={key}
              type="button"
              className={`pill-btn ${filter === key ? "active" : ""}`}
              onClick={() => setFilter(key)}
            >
              {label}
            </button>
          ))}
        </div>

        <div className="header-stats">
          {attentionCount > 0 && (
            <span className="count-pill big attention">{attentionCount} ATENCIÓN</span>
          )}
          <span className={`count-pill big ${runningCount > 0 ? "running" : "idle"}`}>
            {runningCount} ACTIVAS
          </span>
          <span className="stat-chip">
            GW <strong>{snapshot.hermes.gateway.state.toUpperCase()}</strong>
          </span>
        </div>
      </div>

      <div className="session-list full-width">
        {filtered.length === 0 ? (
          <div className="panel empty-state">No hay sesiones en este filtro.</div>
        ) : (
          filtered.map((sess) => (
            <button
              key={sess.id}
              type="button"
              className={`session-card status-${sess.status}`}
              onClick={() => onSelectId(sess.id)}
            >
              <div className="session-card-left">
                <span className={`prov-tag big prov-${sess.provider}`}>
                  {sess.provider === "antigravity" ? "AGY" : "HRM"}
                </span>
                <div className="session-card-text">
                  <span className="session-card-title">{sess.title}</span>
                  {sess.attention_reason ? (
                    <span className="session-card-reason">▸ {sess.attention_reason}</span>
                  ) : (
                    <span className="session-card-sub">
                      {sess.model ?? sess.source}
                      {sess.project ? ` · ${sess.project}` : ""}
                    </span>
                  )}
                </div>
              </div>

              <div className="session-card-right">
                <span className="session-card-metric">
                  {sess.tokens
                    ? `${fmtTokens(sess.tokens.total)} tok`
                    : `${sess.step_count ?? 0} pasos`}
                </span>
                <span className="session-card-time">
                  {fmtAgo(sess.updated_at, snapshot.server_time)}
                </span>
                <span className={`state-badge big st-${sess.status}`}>
                  {statusLabel(sess)}
                </span>
              </div>
            </button>
          ))
        )}
      </div>
    </div>
  );
};
