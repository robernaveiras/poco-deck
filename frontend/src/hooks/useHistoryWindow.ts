import { useEffect, useState } from "react";
import type {
  GpuHistoryPoint,
  HistoryWindow,
  StrataHistoryPoint,
  SystemHistoryPoint,
} from "../types";

export interface PersistentHistory {
  gpu: Record<string, GpuHistoryPoint[]>;
  strata: StrataHistoryPoint[];
  system: SystemHistoryPoint[];
}

export function useHistoryWindow(windowKey: HistoryWindow): PersistentHistory | null {
  const [data, setData] = useState<PersistentHistory | null>(null);

  useEffect(() => {
    if (windowKey === "10m") {
      setData(null);
      return;
    }

    let cancelled = false;
    const load = () => {
      fetch(`/api/history?window=${windowKey}`, { cache: "no-store" })
        .then((r) => (r.ok ? r.json() : null))
        .then((json) => {
          if (!cancelled && json) {
            setData({
              gpu: json.gpu ?? {},
              strata: json.strata ?? [],
              system: json.system ?? [],
            });
          }
        })
        .catch(() => {});
    };

    load();
    const timer = window.setInterval(load, 25_000);
    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, [windowKey]);

  return data;
}
