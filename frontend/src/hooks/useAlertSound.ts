import { useCallback, useEffect, useRef } from "react";
import type { AlertItem } from "../types";

export function useAlertSound(soundEnabled: boolean, notificationSoundName: string | null) {
  const ctxRef = useRef<AudioContext | null>(null);
  const rawAudioRef = useRef<ArrayBuffer | null>(null);
  const decodedBufferRef = useRef<AudioBuffer | null>(null);
  const loadedNameRef = useRef<string | null>(null);

  const ensureContext = useCallback((): AudioContext | null => {
    try {
      const AudioCtx =
        window.AudioContext ||
        (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
      if (!AudioCtx) return null;
      if (!ctxRef.current) {
        ctxRef.current = new AudioCtx();
      }
      return ctxRef.current;
    } catch {
      return null;
    }
  }, []);

  const decodeIfReady = useCallback(async () => {
    const ctx = ensureContext();
    const raw = rawAudioRef.current;
    if (!ctx || !raw || decodedBufferRef.current) return;
    try {
      // Slice creates a copy so decodeAudioData never detaches rawAudioRef
      decodedBufferRef.current = await ctx.decodeAudioData(raw.slice(0));
    } catch {
      decodedBufferRef.current = null;
    }
  }, [ensureContext]);

  // Fetch the Poco F3's exact native notification sound bytes from /api/notification-sound
  useEffect(() => {
    const targetKey = notificationSoundName ?? "__default__";
    if (loadedNameRef.current === targetKey && rawAudioRef.current) return;

    let cancelled = false;
    const url = notificationSoundName
      ? `/api/notification-sound?v=${encodeURIComponent(notificationSoundName)}`
      : "/api/notification-sound";

    fetch(url, { cache: "no-store" })
      .then((res) => (res.ok ? res.arrayBuffer() : null))
      .then((buf) => {
        if (cancelled || !buf) return;
        rawAudioRef.current = buf;
        decodedBufferRef.current = null;
        loadedNameRef.current = targetKey;
        void decodeIfReady();
      })
      .catch(() => {});

    return () => {
      cancelled = true;
    };
  }, [notificationSoundName, decodeIfReady]);

  const unlockAudio = useCallback(() => {
    const ctx = ensureContext();
    if (!ctx) return;
    if (ctx.state === "suspended") {
      void ctx.resume().then(() => decodeIfReady()).catch(() => {});
    } else if (!decodedBufferRef.current && rawAudioRef.current) {
      void decodeIfReady();
    }
  }, [ensureContext, decodeIfReady]);

  const playBuffer = useCallback((ctx: AudioContext, buf: AudioBuffer) => {
    const src = ctx.createBufferSource();
    src.buffer = buf;
    const gain = ctx.createGain();
    gain.gain.setValueAtTime(1.0, ctx.currentTime);
    src.connect(gain);
    gain.connect(ctx.destination);
    src.start(0);
  }, []);

  const playFallbackChime = useCallback((ctx: AudioContext, urgent: boolean) => {
    const now = ctx.currentTime;
    const notes = urgent ? [587.33, 880.0] : [523.25, 659.25];
    notes.forEach((freq, i) => {
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.type = "triangle";
      osc.frequency.setValueAtTime(freq, now + i * 0.12);

      gain.gain.setValueAtTime(0.0001, now + i * 0.12);
      gain.gain.exponentialRampToValueAtTime(0.22, now + i * 0.12 + 0.02);
      gain.gain.exponentialRampToValueAtTime(0.0001, now + i * 0.12 + 0.24);

      osc.connect(gain);
      gain.connect(ctx.destination);
      osc.start(now + i * 0.12);
      osc.stop(now + i * 0.12 + 0.26);
    });
  }, []);

  const playAlert = useCallback(
    (alerts: AlertItem[]) => {
      if (alerts.length === 0 || !soundEnabled) return;
      const urgent = alerts.some((a) => a.kind === "attention" || a.kind === "warning");

      // Never vibrate: play the phone's own decoded notification tone via Web Audio API
      const ctx = ensureContext();
      if (!ctx) return;

      const run = async () => {
        if (ctx.state === "suspended") {
          try {
            await ctx.resume();
          } catch {
            return;
          }
        }
        if (!decodedBufferRef.current && rawAudioRef.current) {
          await decodeIfReady();
        }
        if (decodedBufferRef.current) {
          playBuffer(ctx, decodedBufferRef.current);
        } else {
          playFallbackChime(ctx, urgent);
        }
      };

      void run();
    },
    [soundEnabled, ensureContext, decodeIfReady, playBuffer, playFallbackChime],
  );

  return { playAlert, unlockAudio };
}
