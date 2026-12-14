import { useCallback, useEffect, useRef, useState } from "react";
import type {
  AlertItem,
  AutoSwitchState,
  GpuHistoryPoint,
  StrataHistoryPoint,
  SystemHistoryPoint,
  TelemetrySnapshot,
  ThemeData,
  ViewTab,
} from "../types";

const MAX_HISTORY = 600;

function applyThemeCss(theme: ThemeData): void {
  const root = document.documentElement;
  const c = theme.colors;
  if (!c) return;
  const map: Record<string, string> = {
    "--bg": c.background,
    "--bg-dark": c.dark_background,
    "--bg-darker": c.darker_background,
    "--bg-light": c.lighter_background,
    "--fg": c.foreground,
    "--fg-dim": c.dark_foreground,
    "--fg-muted": c.muted,
    "--fg-light": c.light_foreground,
    "--fg-bright": c.bright_foreground,
    "--accent": c.accent,
    "--selection": c.selection,
    "--red": c.red,
    "--bright-red": c.bright_red,
    "--yellow": c.yellow,
    "--bright-yellow": c.bright_yellow,
    "--orange": c.orange,
    "--green": c.green,
    "--bright-green": c.bright_green,
    "--cyan": c.cyan,
    "--bright-cyan": c.bright_cyan,
    "--blue": c.blue,
    "--bright-blue": c.bright_blue,
    "--magenta": c.magenta,
  };
  for (const [k, v] of Object.entries(map)) {
    if (v) root.style.setProperty(k, v);
  }
  const metaTheme = document.querySelector('meta[name="theme-color"]');
  if (metaTheme && c.darker_background) {
    metaTheme.setAttribute("content", c.darker_background);
  }
}

export interface UseTelemetryResult {
  snapshot: TelemetrySnapshot | null;
  gpuHistory: Record<string, GpuHistoryPoint[]>;
  strataHistory: StrataHistoryPoint[];
  systemHistory: SystemHistoryPoint[];
  connected: boolean;
  latencyMs: number | null;
  dismissAlert: (id: string) => void;
  dismissAllAlerts: () => void;
  triggerTestAlert: () => void;
  sendSetView: (view: ViewTab) => void;
  toggleAutoSwitch: () => void;
  refreshUsage: () => void;
  refreshHn: () => void;
}

export function useTelemetry(
  onNewAlerts: (alerts: AlertItem[]) => void,
  onRemoteView: (view: ViewTab) => void,
): UseTelemetryResult {
  const [snapshot, setSnapshot] = useState<TelemetrySnapshot | null>(null);
  const [gpuHistory, setGpuHistory] = useState<Record<string, GpuHistoryPoint[]>>({});
  const [strataHistory, setStrataHistory] = useState<StrataHistoryPoint[]>([]);
  const [systemHistory, setSystemHistory] = useState<SystemHistoryPoint[]>([]);
  const [connected, setConnected] = useState(false);
  const [latencyMs, setLatencyMs] = useState<number | null>(null);

  const wsRef = useRef<WebSocket | null>(null);
  const lastServerViewRef = useRef<string | null>(null);
  const onNewAlertsRef = useRef(onNewAlerts);
  onNewAlertsRef.current = onNewAlerts;
  const onRemoteViewRef = useRef(onRemoteView);
  onRemoteViewRef.current = onRemoteView;

  const sendAction = useCallback((payload: Record<string, unknown>) => {
    const ws = wsRef.current;
    if (ws && ws.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify(payload));
    }
  }, []);

  const dismissAlert = useCallback((id: string) => sendAction({ action: "dismiss_alert", id }), [sendAction]);
  const dismissAllAlerts = useCallback(() => sendAction({ action: "dismiss_all" }), [sendAction]);
  const triggerTestAlert = useCallback(() => sendAction({ action: "test_alert" }), [sendAction]);
  const sendSetView = useCallback(
    (view: ViewTab) => {
      lastServerViewRef.current = view;
      sendAction({ action: "set_view", view });
    },
    [sendAction],
  );
  const toggleAutoSwitch = useCallback(() => sendAction({ action: "set_auto", enabled: null }), [sendAction]);
  const refreshUsage = useCallback(() => sendAction({ action: "refresh_usage" }), [sendAction]);
  const refreshHn = useCallback(() => sendAction({ action: "refresh_hn" }), [sendAction]);

  useEffect(() => {
    let closed = false;
    let reconnectTimer: number | null = null;
    let pingTimer: number | null = null;
    let appliedGen = "";
    let initialBuildId: string | null = null;

    const checkBuildId = (buildId: unknown) => {
      if (typeof buildId !== "string" || !buildId) return;
      if (initialBuildId === null) {
        initialBuildId = buildId;
      } else if (initialBuildId !== buildId) {
        window.location.reload();
      }
    };

    const maybeSyncServerView = (view: unknown) => {
      if (typeof view !== "string") return;
      if (lastServerViewRef.current !== view) {
        lastServerViewRef.current = view;
        onRemoteViewRef.current(view as ViewTab);
      }
    };

    const connect = () => {
      if (closed) return;
      const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
      const ws = new WebSocket(`${proto}//${window.location.host}/ws`);
      wsRef.current = ws;

      ws.onopen = () => {
        setConnected(true);
        ws.send(JSON.stringify({ action: "ping", ts: performance.now() }));
        pingTimer = window.setInterval(() => {
          if (ws.readyState === WebSocket.OPEN) {
            ws.send(JSON.stringify({ action: "ping", ts: performance.now() }));
          }
        }, 5000);
      };

      ws.onmessage = (event) => {
        let msg: Record<string, unknown>;
        try {
          msg = JSON.parse(event.data as string);
        } catch {
          return;
        }

        if (msg.type === "pong" && typeof msg.ts === "number") {
          setLatencyMs(Math.max(0, Math.round(performance.now() - msg.ts)));
          return;
        }

        if (msg.type === "set_view" && typeof msg.view === "string") {
          lastServerViewRef.current = msg.view;
          onRemoteViewRef.current(msg.view as ViewTab);
          if (msg.auto_switch) {
            const autoSw = msg.auto_switch as AutoSwitchState;
            setSnapshot((prev) => (prev ? { ...prev, current_view: msg.view as ViewTab, auto_switch: autoSw } : prev));
          }
          return;
        }

        if (msg.type === "auto_update" && msg.auto_switch) {
          const autoSw = msg.auto_switch as AutoSwitchState;
          setSnapshot((prev) => (prev ? { ...prev, auto_switch: autoSw } : prev));
          return;
        }

        if (msg.type === "alerts_update") {
          const alerts = msg.alerts as TelemetrySnapshot["alerts"];
          const newAlerts = (msg.new_alerts as AlertItem[] | undefined) ?? [];
          setSnapshot((prev) => (prev ? { ...prev, alerts } : prev));
          if (newAlerts.length > 0) onNewAlertsRef.current(newAlerts);
          return;
        }

        if (msg.type === "snapshot") {
          checkBuildId(msg.build_id);
          const snap = msg as unknown as TelemetrySnapshot & { new_alerts?: AlertItem[] };
          if (snap.theme && snap.theme.generation !== appliedGen) {
            appliedGen = snap.theme.generation;
            applyThemeCss(snap.theme);
          }
          maybeSyncServerView(snap.current_view);
          setSnapshot(snap);
          if (snap.gpu?.history) setGpuHistory(snap.gpu.history);
          if (snap.strata?.history) setStrataHistory(snap.strata.history);
          if (snap.system?.history) setSystemHistory(snap.system.history);
          if (snap.new_alerts && snap.new_alerts.length > 0) {
            onNewAlertsRef.current(snap.new_alerts);
          }
          return;
        }

        if (msg.type === "tick") {
          checkBuildId(msg.build_id);
          const tick = msg as Partial<TelemetrySnapshot> & {
            gpu_points?: Record<string, GpuHistoryPoint>;
            strata_point?: StrataHistoryPoint | null;
            system_point?: SystemHistoryPoint | null;
            new_alerts?: AlertItem[];
          };

          if (tick.theme && tick.theme.generation !== appliedGen) {
            appliedGen = tick.theme.generation;
            applyThemeCss(tick.theme);
          }
          maybeSyncServerView(tick.current_view);

          // Merge diffed sections cleanly onto previous snapshot
          setSnapshot((prev) => {
            if (!prev) return prev;
            return {
              ...prev,
              server_time: tick.server_time ?? prev.server_time,
              current_view: tick.current_view ?? prev.current_view,
              auto_switch: tick.auto_switch ?? prev.auto_switch,
              gpu: tick.gpu ?? prev.gpu,
              strata: tick.strata ?? prev.strata,
              system: tick.system ?? prev.system,
              theme: tick.theme ?? prev.theme,
              device: tick.device ?? prev.device,
              hermes: tick.hermes ?? prev.hermes,
              antigravity: tick.antigravity ?? prev.antigravity,
              weather: tick.weather ?? prev.weather,
              calendar: tick.calendar ?? prev.calendar,
              hn: tick.hn ?? prev.hn,
              alerts: tick.alerts ?? prev.alerts,
            };
          });

          if (tick.gpu_points) {
            const pts = tick.gpu_points;
            setGpuHistory((prev) => {
              const next: Record<string, GpuHistoryPoint[]> = { ...prev };
              for (const [idx, pt] of Object.entries(pts)) {
                const list = next[idx] ? [...next[idx], pt] : [pt];
                next[idx] = list.length > MAX_HISTORY ? list.slice(-MAX_HISTORY) : list;
              }
              return next;
            });
          }

          if (tick.strata_point) {
            const spt = tick.strata_point;
            setStrataHistory((prev) => {
              const list = [...prev, spt];
              return list.length > MAX_HISTORY ? list.slice(-MAX_HISTORY) : list;
            });
          }

          if (tick.system_point) {
            const syspt = tick.system_point;
            setSystemHistory((prev) => {
              const list = [...prev, syspt];
              return list.length > MAX_HISTORY ? list.slice(-MAX_HISTORY) : list;
            });
          }

          if (tick.new_alerts && tick.new_alerts.length > 0) {
            onNewAlertsRef.current(tick.new_alerts);
          }
        }
      };

      ws.onclose = () => {
        setConnected(false);
        setLatencyMs(null);
        if (pingTimer !== null) {
          clearInterval(pingTimer);
          pingTimer = null;
        }
        if (!closed) {
          reconnectTimer = window.setTimeout(connect, 1500);
        }
      };

      ws.onerror = () => {
        ws.close();
      };
    };

    connect();

    return () => {
      closed = true;
      if (pingTimer !== null) clearInterval(pingTimer);
      if (reconnectTimer !== null) clearTimeout(reconnectTimer);
      wsRef.current?.close();
    };
  }, []);

  return {
    snapshot,
    gpuHistory,
    strataHistory,
    systemHistory,
    connected,
    latencyMs,
    dismissAlert,
    dismissAllAlerts,
    triggerTestAlert,
    sendSetView,
    toggleAutoSwitch,
    refreshUsage,
    refreshHn,
  };
}
