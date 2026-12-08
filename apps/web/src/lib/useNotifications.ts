"use client";

import { useCallback, useEffect, useState } from "react";

import { api } from "@/lib/api/client";

export type AppNotification = {
  id: number; title: string; body: string; link: string | null; created_at: string; read: boolean;
  // Automation alerts that ask the recipient to confirm (M10).
  requires_ack?: boolean; acknowledged_at?: string | null;
};
type Response = { unread: number; items: AppNotification[] };

/** The signed-in user's in-app notifications, refreshed every minute, from
 * `base` (/api/notifications, or /api/tasks/notifications for own task
 * notifications only). Quietly empty when unavailable. */
export function useNotifications(enabled: boolean, base = "/api/notifications") {
  const [data, setData] = useState<Response | null>(null);
  const [tick, setTick] = useState(0);

  useEffect(() => {
    if (!enabled) return;
    let active = true;
    api.get<Response>(`${base}?limit=10`)
      .then((r) => active && setData(r))
      .catch(() => active && setData(null));
    const timer = window.setTimeout(() => setTick((t) => t + 1), 60000);
    return () => { active = false; window.clearTimeout(timer); };
  }, [enabled, tick, base]);

  const refresh = useCallback(() => setTick((t) => t + 1), []);
  const markRead = useCallback(async (id: number) => {
    await api.post(`${base}/${id}/read`).catch(() => null);
    setTick((t) => t + 1);
  }, [base]);
  const markAll = useCallback(async () => {
    await api.post(`${base}/read-all`).catch(() => null);
    setTick((t) => t + 1);
  }, [base]);
  const acknowledge = useCallback(async (id: number) => {
    await api.post(`${base}/${id}/acknowledge`).catch(() => null);
    setTick((t) => t + 1);
  }, [base]);
  return { data: enabled ? data : null, refresh, markRead, markAll, acknowledge };
}
