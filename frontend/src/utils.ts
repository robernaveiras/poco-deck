import type { AiSession } from "./types";

export function fmtGb(mb: number): string {
  return (mb / 1024).toFixed(1);
}

export function fmtTokens(n: number | null | undefined): string {
  if (n == null || !Number.isFinite(n)) return "—";
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(2)}M`;
  if (n >= 10_000) return `${(n / 1_000).toFixed(0)}k`;
  if (n >= 1_000) return `${(n / 1_000).toFixed(1)}k`;
  return String(Math.round(n));
}

export function fmtAgo(tsSeconds: number | null | undefined, nowSeconds?: number): string {
  if (!tsSeconds) return "—";
  const now = nowSeconds ?? Date.now() / 1000;
  const diff = Math.max(0, Math.floor(now - tsSeconds));
  if (diff < 10) return "ahora";
  if (diff < 60) return `${diff}s`;
  const mins = Math.floor(diff / 60);
  if (mins < 60) return `${mins}m`;
  const hrs = Math.floor(mins / 60);
  if (hrs < 24) return `${hrs}h ${mins % 60}m`;
  const days = Math.floor(hrs / 24);
  return `${days}d`;
}

export function fmtClock(date: Date): string {
  return date.toLocaleTimeString("es-ES", { hour: "2-digit", minute: "2-digit", hour12: false });
}

export function fmtCountdown(targetTsSeconds: number | null | undefined, nowSeconds?: number): string {
  if (!targetTsSeconds) return "—";
  const now = nowSeconds ?? Date.now() / 1000;
  const diff = Math.floor(targetTsSeconds - now);
  if (diff <= 0) return "reiniciando…";
  const mins = Math.floor(diff / 60);
  if (mins < 60) return `en ${mins}m`;
  const hrs = Math.floor(mins / 60);
  if (hrs < 24) return `en ${hrs}h ${mins % 60}m`;
  const days = Math.floor(hrs / 24);
  return `en ${days}d ${hrs % 24}h`;
}

export function statusPriority(status: AiSession["status"]): number {
  switch (status) {
    case "attention":
      return 0;
    case "running":
      return 1;
    case "idle":
      return 2;
    case "completed":
      return 3;
  }
}

export function sortSessions(sessions: AiSession[]): AiSession[] {
  return [...sessions].sort((a, b) => {
    const pDiff = statusPriority(a.status) - statusPriority(b.status);
    if (pDiff !== 0) return pDiff;
    return (b.updated_at ?? 0) - (a.updated_at ?? 0);
  });
}

export function statusLabel(s: AiSession): string {
  if (s.status === "attention") return "ATENCIÓN";
  if (s.status === "running") {
    if (s.tool) return `TOOL:${s.tool}`;
    if (s.phase && s.phase !== "running") return s.phase.toUpperCase();
    return "ACTIVA";
  }
  if (s.status === "idle") return "IDLE";
  return "FIN";
}
