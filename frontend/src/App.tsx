import React, { useCallback, useEffect, useRef, useState } from "react";
import { AlertBanner, AlertDrawer } from "./components/AlertBanner";
import { GpusView } from "./components/GpusView";
import { SessionsView } from "./components/SessionsView";
import { StrataView } from "./components/StrataView";
import { TopBar } from "./components/TopBar";
import { UsageView } from "./components/UsageView";
import { useAlertSound } from "./hooks/useAlertSound";
import { useTelemetry } from "./hooks/useTelemetry";
import { useWakeLock } from "./hooks/useWakeLock";
import type { AlertItem, ViewTab } from "./types";

const TAB_ORDER: ViewTab[] = ["gpus", "strata", "sessions", "usage"];

const SHIFT_OFFSETS: Array<[number, number]> = [
  [0, 0],
  [2, 0],
  [2, 2],
  [0, 2],
  [-2, 2],
  [-2, 0],
  [-2, -2],
  [0, -2],
];

function initialTab(): ViewTab {
  const saved = localStorage.getItem("pd_tab");
  if (saved === "gpus" || saved === "strata" || saved === "sessions" || saved === "usage") {
    return saved;
  }
  return "gpus";
}

export const App: React.FC = () => {
  const [tab, setTab] = useState<ViewTab>(initialTab);
  const [selectedSessionId, setSelectedSessionId] = useState<string | null>(null);
  const [drawerOpen, setDrawerOpen] = useState(false);

  const [soundEnabled, setSoundEnabled] = useState(() => localStorage.getItem("pd_sfx") !== "0");
  const [amoledMode, setAmoledMode] = useState(() => localStorage.getItem("pd_oled") === "1");
  const [dimMode, setDimMode] = useState(false);
  const [shiftIdx, setShiftIdx] = useState(0);

  const touchStartRef = useRef<{ x: number; y: number } | null>(null);

  useWakeLock();
  const [notifSoundName, setNotifSoundName] = useState<string | null>(null);
  const { playAlert, unlockAudio } = useAlertSound(soundEnabled, notifSoundName);

  const handleNewAlerts = useCallback(
    (alerts: AlertItem[]) => {
      playAlert(alerts);
    },
    [playAlert],
  );

  const handleRemoteView = useCallback((remoteView: ViewTab) => {
    if (TAB_ORDER.includes(remoteView)) {
      setTab(remoteView);
      setSelectedSessionId(null);
      localStorage.setItem("pd_tab", remoteView);
    }
  }, []);

  const {
    snapshot,
    gpuHistory,
    strataHistory,
    connected,
    dismissAlert,
    dismissAllAlerts,
    triggerTestAlert,
    sendSetView,
    refreshUsage,
  } = useTelemetry(handleNewAlerts, handleRemoteView);

  useEffect(() => {
    const name = snapshot?.device?.notification_sound ?? null;
    if (name && name !== notifSoundName) {
      setNotifSoundName(name);
    }
  }, [snapshot?.device?.notification_sound, notifSoundName]);

  const selectTab = useCallback(
    (next: ViewTab) => {
      setTab(next);
      setSelectedSessionId(null);
      localStorage.setItem("pd_tab", next);
      sendSetView(next);
    },
    [sendSetView],
  );

  // Subtle periodic pixel-shift every 4 minutes to protect Poco F3 AMOLED from burn-in
  useEffect(() => {
    const id = window.setInterval(() => {
      setShiftIdx((i) => (i + 1) % SHIFT_OFFSETS.length);
    }, 240_000);
    return () => clearInterval(id);
  }, []);

  const toggleSound = () => {
    unlockAudio();
    setSoundEnabled((v) => {
      const next = !v;
      localStorage.setItem("pd_sfx", next ? "1" : "0");
      return next;
    });
  };

  const toggleAmoled = () => {
    setAmoledMode((v) => {
      const next = !v;
      localStorage.setItem("pd_oled", next ? "1" : "0");
      return next;
    });
  };

  const onTouchStart = (e: React.TouchEvent) => {
    if (drawerOpen || e.touches.length !== 1) return;
    const t = e.touches[0];
    touchStartRef.current = { x: t.clientX, y: t.clientY };
  };

  const onTouchEnd = (e: React.TouchEvent) => {
    const start = touchStartRef.current;
    touchStartRef.current = null;
    if (!start || drawerOpen || e.changedTouches.length !== 1) return;
    const t = e.changedTouches[0];
    const dx = t.clientX - start.x;
    const dy = t.clientY - start.y;
    if (Math.abs(dx) < 65 || Math.abs(dx) < Math.abs(dy) * 1.5) return;

    const idx = TAB_ORDER.indexOf(tab);
    if (dx < 0 && idx < TAB_ORDER.length - 1) {
      selectTab(TAB_ORDER[idx + 1]);
    } else if (dx > 0 && idx > 0) {
      selectTab(TAB_ORDER[idx - 1]);
    }
  };

  const allSessions = snapshot
    ? [...snapshot.antigravity.sessions, ...snapshot.hermes.sessions]
    : [];
  const runningCount = allSessions.filter((s) => s.status === "running").length;
  const attentionCount = allSessions.filter((s) => s.status === "attention").length;
  const strataBusy = Boolean(snapshot && snapshot.strata.work.active > 0);
  const hasUrgentAlert = Boolean(
    snapshot?.alerts.active.some((a) => a.kind === "attention" || a.kind === "warning"),
  );

  const [dx, dy] = SHIFT_OFFSETS[shiftIdx];

  return (
    <div
      className={`deck-root ${amoledMode ? "amoled" : ""} ${hasUrgentAlert ? "alert-pulse" : ""}`}
      onPointerDown={unlockAudio}
      onTouchStart={onTouchStart}
      onTouchEnd={onTouchEnd}
      style={{ transform: `translate(${dx}px, ${dy}px)` }}
    >
      <TopBar
        tab={tab}
        onSelectTab={selectTab}
        connected={connected}
        alerts={snapshot?.alerts ?? null}
        runningCount={runningCount}
        attentionCount={attentionCount}
        strataBusy={strataBusy}
        soundEnabled={soundEnabled}
        onToggleSound={toggleSound}
        amoledMode={amoledMode}
        onToggleAmoled={toggleAmoled}
        dimMode={dimMode}
        onToggleDim={() => setDimMode((d) => !d)}
        onOpenAlerts={() => setDrawerOpen(true)}
      />

      <AlertBanner
        alerts={snapshot?.alerts ?? null}
        serverTime={snapshot?.server_time}
        onDismiss={dismissAlert}
        onOpenDrawer={() => setDrawerOpen(true)}
      />

      <main className="deck-main">
        {!snapshot ? (
          <div className="boot-screen">
            <div className="boot-title">POCO·DECK // ENLAZANDO USB</div>
            <div className="boot-sub">Esperando telemetría desde el PC…</div>
          </div>
        ) : tab === "gpus" ? (
          <GpusView snapshot={snapshot} gpuHistory={gpuHistory} />
        ) : tab === "strata" ? (
          <StrataView snapshot={snapshot} strataHistory={strataHistory} />
        ) : tab === "sessions" ? (
          <SessionsView
            snapshot={snapshot}
            selectedId={selectedSessionId}
            onSelectId={setSelectedSessionId}
          />
        ) : (
          <UsageView snapshot={snapshot} onRefreshUsage={refreshUsage} />
        )}
      </main>

      <AlertDrawer
        open={drawerOpen}
        alerts={snapshot?.alerts ?? null}
        serverTime={snapshot?.server_time}
        onClose={() => setDrawerOpen(false)}
        onDismiss={dismissAlert}
        onDismissAll={dismissAllAlerts}
        onTestAlert={triggerTestAlert}
      />

      {dimMode && (
        <div
          className="dim-scrim"
          onClick={() => setDimMode(false)}
          title="Toca para restaurar brillo"
        />
      )}
    </div>
  );
};

export default App;
