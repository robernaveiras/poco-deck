import React, { useEffect, useState } from "react";
import type { TelemetrySnapshot, ViewTab } from "../types";
import { fmtCountdown } from "../utils";

interface DeskViewProps {
  snapshot: TelemetrySnapshot;
  onNavigate: (tab: ViewTab) => void;
}

function weatherGlyph(icon: string): string {
  switch (icon) {
    case "sun":
      return "☀";
    case "partly":
      return "⛅";
    case "rain":
      return "☂";
    case "storm":
      return "⚡";
    case "snow":
      return "❄";
    case "fog":
      return "≋";
    default:
      return "☁";
  }
}

export const DeskView: React.FC<DeskViewProps> = ({ snapshot, onNavigate }) => {
  const [now, setNow] = useState(() => new Date());

  useEffect(() => {
    const t = window.setInterval(() => setNow(new Date()), 5000);
    return () => clearInterval(t);
  }, []);

  const timeStr = now.toLocaleTimeString("es-ES", { hour: "2-digit", minute: "2-digit", hour12: false });
  const dateStr = now.toLocaleDateString("es-ES", { weekday: "long", day: "numeric", month: "short" });

  const w = snapshot.weather;
  const cal = snapshot.calendar;
  const nextEv = cal?.next_event ?? null;
  const todayEvents = (cal?.events_today ?? []).filter((e) => !e.passed);

  const allSessions = [...snapshot.antigravity.sessions, ...snapshot.hermes.sessions];
  const runningCount = allSessions.filter((s) => s.status === "running").length;
  const attentionCount = allSessions.filter((s) => s.status === "attention").length;
  const sessionQuota = snapshot.antigravity.quota?.limits?.[0]?.percent;

  return (
    <div className="screen-stack">
      <div className="desk-two-col">
        {/* Left: Giant Clock + Expanded Weather (Gijón) */}
        <section className="panel desk-left-card">
          <div className="desk-clock-block">
            <div className="desk-big-clock">{timeStr}</div>
            <div className="desk-date-wrap">
              <div className="desk-date">{dateStr.toUpperCase()}</div>
              {w?.sunrise && w?.sunset && (
                <div className="desk-sun-times">
                  ☀ {w.sunrise} · ☾ {w.sunset}
                </div>
              )}
            </div>
          </div>

          <div className="desk-weather-box">
            <div className="desk-weather-top">
              <div className="weather-main-left">
                <span className="weather-glyph" aria-hidden="true">
                  {weatherGlyph(w?.icon ?? "cloud")}
                </span>
                <span className="weather-temp">
                  {w?.temp_c != null ? `${Math.round(w.temp_c)}°` : "—"}
                </span>
                <div className="weather-cond-wrap">
                  <span className="weather-loc">{w?.location ?? "Gijón"}</span>
                  <span className="weather-cond">
                    {w?.condition ?? "Sin datos"}
                    {w?.feels_like_c != null ? ` · Sens. ${Math.round(w.feels_like_c)}°` : ""}
                  </span>
                </div>
              </div>
              <div className="weather-range">
                <span>
                  {w?.today_min_c != null && w?.today_max_c != null
                    ? `${Math.round(w.today_min_c)}° / ${Math.round(w.today_max_c)}°`
                    : "—"}
                </span>
                <span className="weather-sub">
                  {w?.precip_prob_pct != null ? `☂ ${w.precip_prob_pct}%` : ""}
                  {w?.humidity_pct != null ? ` · 💧${w.humidity_pct}%` : ""}
                  {w?.wind_kmh != null ? ` · ${Math.round(w.wind_kmh)} km/h` : ""}
                </span>
              </div>
            </div>

            {w?.hourly && w.hourly.length > 0 && (
              <div className="weather-hourly-row">
                {w.hourly.slice(0, 6).map((h) => (
                  <div key={h.hour} className="weather-hour-pill">
                    <span className="wh-time">{h.hour}</span>
                    <span className="wh-temp">
                      {weatherGlyph(h.icon)} {h.temp_c != null ? `${Math.round(h.temp_c)}°` : "—"}
                    </span>
                    <span className="wh-rain">{h.precip_prob > 0 ? `☂${h.precip_prob}%` : "·"}</span>
                  </div>
                ))}
              </div>
            )}

            {w?.daily && w.daily.length > 0 && (
              <div className="weather-daily-row">
                {w.daily.slice(0, 3).map((d) => (
                  <div key={d.day} className="weather-day-pill">
                    <span className="wd-day">{d.day}</span>
                    <span className="wd-icon">{weatherGlyph(d.icon)}</span>
                    <span className="wd-temps">
                      {d.min_c != null ? `${Math.round(d.min_c)}°` : "—"}/
                      <strong>{d.max_c != null ? `${Math.round(d.max_c)}°` : "—"}</strong>
                    </span>
                    <span className="wd-rain">{d.precip_prob > 0 ? `☂${d.precip_prob}%` : ""}</span>
                  </div>
                ))}
              </div>
            )}
          </div>
        </section>

        {/* Right: Calendar Agenda + Next Event */}
        <section className="panel desk-calendar-card">
          <div className="card-label-row">
            <span className="section-heading">AGENDA DE HOY</span>
            {nextEv && (
              <span className={`state-pill ${nextEv.ongoing ? "running" : "ready"}`}>
                {nextEv.ongoing ? "EN CURSO" : fmtCountdown(nextEv.start_ts, snapshot.server_time).toUpperCase()}
              </span>
            )}
          </div>

          {!cal?.configured ? (
            <div className="key-hint-box">
              <strong>Calendario sin configurar</strong>
              <span>
                Pega tu dirección secreta iCal en <code>CALENDAR_ICS_URL=...</code> dentro de{" "}
                <code>~/Projects/poco-deck/.env</code> (se carga automáticamente sin reiniciar).
              </span>
            </div>
          ) : cal.error ? (
            <div className="inspector-error">Error leyendo calendario: {cal.error}</div>
          ) : todayEvents.length === 0 ? (
            <div className="desk-cal-empty">
              <div className="cal-free-title">Sin más eventos hoy</div>
              {cal.events_tomorrow.length > 0 && (
                <div className="cal-tomorrow-hint">
                  Mañana: {cal.events_tomorrow[0].start_label} · {cal.events_tomorrow[0].title}
                </div>
              )}
            </div>
          ) : (
            <div className="cal-event-list">
              {todayEvents.slice(0, 5).map((ev) => {
                const idx = (ev.calendar_idx ?? 0) % 5;
                return (
                  <div
                    key={ev.uid}
                    className={`cal-event-row cal-c-${idx} ${ev.ongoing ? "ongoing" : ""} ${nextEv?.uid === ev.uid ? "next" : ""}`}
                  >
                    <span className="cal-time">{ev.start_label}</span>
                    <div className="cal-event-info">
                      <span className="cal-title">{ev.title}</span>
                      {(ev.location || (ev.calendar && (cal.calendar_count ?? 1) > 1)) && (
                        <span className="cal-loc">
                          {ev.calendar && (cal.calendar_count ?? 1) > 1 ? `[${ev.calendar}] ` : ""}
                          {ev.location ?? ""}
                        </span>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </section>
      </div>

      {/* Bottom quick status strip */}
      <div className="desk-status-strip">
        <button type="button" className="desk-chip" onClick={() => onNavigate("gpus")}>
          <span>GPUS</span>
          <strong>
            {Math.round(snapshot.gpu.totals.max_temp_c)}°C · {Math.round(snapshot.gpu.totals.power_w)}W
          </strong>
        </button>
        <button type="button" className="desk-chip" onClick={() => onNavigate("strata")}>
          <span>STRATA</span>
          <strong>
            {snapshot.strata.online
              ? `${(snapshot.strata.rates.answer_tok_s ?? 0).toFixed(1)} t/s`
              : "OFF"}
          </strong>
        </button>
        <button type="button" className="desk-chip" onClick={() => onNavigate("system")}>
          <span>PC</span>
          <strong>
            CPU {Math.round(snapshot.system?.cpu?.percent ?? 0)}% · RAM {Math.round(snapshot.system?.ram?.percent ?? 0)}%
          </strong>
        </button>
        <button
          type="button"
          className={`desk-chip ${attentionCount > 0 ? "urgent" : ""}`}
          onClick={() => onNavigate("sessions")}
        >
          <span>IA</span>
          <strong>
            {attentionCount > 0 ? `${attentionCount} ATN` : `${runningCount} ACT`}
          </strong>
        </button>
        <button type="button" className="desk-chip" onClick={() => onNavigate("usage")}>
          <span>CUOTA 5H</span>
          <strong>{sessionQuota != null ? `${Math.round(sessionQuota)}%` : "—"}</strong>
        </button>
      </div>
    </div>
  );
};
