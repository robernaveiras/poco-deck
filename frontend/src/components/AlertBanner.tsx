import React from "react";
import type { AlertItem, AlertsState } from "../types";
import { fmtAgo } from "../utils";

interface AlertBannerProps {
  alerts: AlertsState | null;
  serverTime?: number;
  onDismiss: (id: string) => void;
  onOpenDrawer: () => void;
}

export const AlertBanner: React.FC<AlertBannerProps> = ({
  alerts,
  serverTime,
  onDismiss,
  onOpenDrawer,
}) => {
  const top: AlertItem | undefined = alerts?.active[0];
  if (!top) return null;

  return (
    <div className={`alert-strip kind-${top.kind}`} role="alert">
      <button type="button" className="alert-strip-main" onClick={onOpenDrawer}>
        <span className="alert-tag">{top.kind === "attention" ? "ATENCIÓN" : top.kind === "done" ? "LISTO" : top.kind.toUpperCase()}</span>
        <span className="alert-title">{top.title}</span>
        <span className="alert-detail">{top.detail}</span>
        <span className="alert-time">{fmtAgo(top.created_at, serverTime)}</span>
        {(alerts?.active_count ?? 0) > 1 && (
          <span className="alert-more">+{(alerts?.active_count ?? 1) - 1}</span>
        )}
      </button>
      <button
        type="button"
        className="alert-dismiss-btn"
        onClick={() => onDismiss(top.id)}
      >
        OK
      </button>
    </div>
  );
};

interface AlertDrawerProps {
  open: boolean;
  alerts: AlertsState | null;
  serverTime?: number;
  onClose: () => void;
  onDismiss: (id: string) => void;
  onDismissAll: () => void;
  onTestAlert: () => void;
}

export const AlertDrawer: React.FC<AlertDrawerProps> = ({
  open,
  alerts,
  serverTime,
  onClose,
  onDismiss,
  onDismissAll,
  onTestAlert,
}) => {
  if (!open) return null;

  const recent = alerts?.recent ?? [];

  return (
    <div className="drawer-backdrop" onClick={onClose}>
      <aside className="alert-drawer" onClick={(e) => e.stopPropagation()}>
        <div className="drawer-head">
          <div className="drawer-title">
            <span>CENTRO DE ALERTAS</span>
            <span className="muted-count">{alerts?.active_count ?? 0} ACTIVAS</span>
          </div>
          <div className="drawer-actions">
            <button type="button" className="ctrl-btn" onClick={onTestAlert}>
              PROBAR
            </button>
            {(alerts?.active_count ?? 0) > 0 && (
              <button type="button" className="ctrl-btn on" onClick={onDismissAll}>
                LIMPIAR
              </button>
            )}
            <button type="button" className="ctrl-btn" onClick={onClose}>
              ✕
            </button>
          </div>
        </div>

        <div className="drawer-list">
          {recent.length === 0 ? (
            <div className="empty-state">
              Sin alertas recientes. Recibirás avisos cuando Antigravity o Hermes terminen una tarea o pidan tu atención.
            </div>
          ) : (
            recent.map((a) => (
              <div
                key={a.id}
                className={`drawer-item kind-${a.kind} ${a.dismissed ? "dismissed" : ""}`}
              >
                <div className="drawer-item-top">
                  <span className="alert-tag">{a.source.toUpperCase()}</span>
                  <span className="drawer-item-title">{a.title}</span>
                  <span className="alert-time">{fmtAgo(a.created_at, serverTime)}</span>
                </div>
                <div className="drawer-item-bottom">
                  <span className="drawer-item-detail">{a.detail}</span>
                  {!a.dismissed && (
                    <button
                      type="button"
                      className="mini-btn"
                      onClick={() => onDismiss(a.id)}
                    >
                      OK
                    </button>
                  )}
                </div>
              </div>
            ))
          )}
        </div>
      </aside>
    </div>
  );
};
