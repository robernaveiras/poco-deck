import React, { useState } from "react";
import type { HnStory, TelemetrySnapshot } from "../types";
import { fmtAgo } from "../utils";

type FeedKey = "top" | "best" | "show";

interface HackerNewsViewProps {
  snapshot: TelemetrySnapshot;
  onRefresh: () => void;
}

export const HackerNewsView: React.FC<HackerNewsViewProps> = ({ snapshot, onRefresh }) => {
  const [feed, setFeed] = useState<FeedKey>("top");
  const [selected, setSelected] = useState<HnStory | null>(null);
  const [openStatus, setOpenStatus] = useState<string | null>(null);

  const hn = snapshot.hn;
  const stories: HnStory[] = hn?.feeds?.[feed] ?? [];

  const handleOpenOnPc = async (story: HnStory) => {
    setOpenStatus("ABRIENDO…");
    try {
      const res = await fetch(`/api/hn/${story.id}/open`, { method: "POST" });
      setOpenStatus(res.ok ? "ABIERTO EN PC ✓" : "ERROR AL ABRIR");
    } catch {
      setOpenStatus("ERROR DE CONEXIÓN");
    }
    window.setTimeout(() => setOpenStatus(null), 2500);
  };

  if (selected) {
    return (
      <div className="screen-stack">
        <div className="screen-header">
          <div className="header-stats">
            <button
              type="button"
              className="back-btn"
              onClick={() => {
                setSelected(null);
                setOpenStatus(null);
              }}
            >
              ← VOLVER
            </button>
            <span className="prov-tag big prov-antigravity">HN</span>
            <span className="stat-chip">
              <strong>{selected.domain}</strong>
            </span>
          </div>

          <button
            type="button"
            className="open-pc-btn"
            onClick={() => void handleOpenOnPc(selected)}
          >
            {openStatus ?? "↗ ABRIR EN PC"}
          </button>
        </div>

        <section className="panel hn-detail-card">
          <div className="hn-detail-title">{selected.title}</div>

          <div className="detail-meta-grid">
            <div className="kpi-tile">
              <span className="kpi-label">PUNTOS</span>
              <span className="kpi-value accent">{selected.score}</span>
            </div>
            <div className="kpi-tile">
              <span className="kpi-label">COMENTARIOS</span>
              <span className="kpi-value">{selected.comments}</span>
            </div>
            <div className="kpi-tile">
              <span className="kpi-label">AUTOR</span>
              <span className="detail-meta-val">{selected.by || "—"}</span>
            </div>
            <div className="kpi-tile">
              <span className="kpi-label">PUBLICADO</span>
              <span className="detail-meta-val">
                {fmtAgo(selected.time, snapshot.server_time)}
              </span>
            </div>
          </div>

          <div className="inspector-note">{selected.url}</div>
        </section>
      </div>
    );
  }

  return (
    <div className="screen-stack">
      <div className="screen-header">
        <div className="pill-group">
          {(
            [
              ["top", "TOP"],
              ["best", "BEST"],
              ["show", "SHOW HN"],
            ] as Array<[FeedKey, string]>
          ).map(([key, label]) => (
            <button
              key={key}
              type="button"
              className={`pill-btn ${feed === key ? "active" : ""}`}
              onClick={() => setFeed(key)}
            >
              {label}
            </button>
          ))}
        </div>

        <div className="header-stats">
          {hn?.updated_at && (
            <span className="stat-chip">
              <strong>{fmtAgo(hn.updated_at, snapshot.server_time)}</strong>
            </span>
          )}
          <button type="button" className="refresh-btn" onClick={onRefresh}>
            ↻ REFRESCAR
          </button>
        </div>
      </div>

      <div className="session-list full-width">
        {!hn?.available || stories.length === 0 ? (
          <div className="panel empty-state">
            {hn?.error ? `Error cargando Hacker News: ${hn.error}` : "Cargando Hacker News…"}
          </div>
        ) : (
          stories.map((story, idx) => (
            <button
              key={story.id}
              type="button"
              className="hn-row"
              onClick={() => setSelected(story)}
            >
              <div className="hn-row-left">
                <span className="hn-rank">{idx + 1}</span>
                <div className="session-card-text">
                  <span className="session-card-title">{story.title}</span>
                  <span className="session-card-sub">
                    {story.domain} · por {story.by} · {fmtAgo(story.time, snapshot.server_time)}
                  </span>
                </div>
              </div>
              <div className="hn-row-right">
                <span className="hn-score">▲ {story.score}</span>
                <span className="hn-comments">💬 {story.comments}</span>
              </div>
            </button>
          ))
        )}
      </div>
    </div>
  );
};
