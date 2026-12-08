"use client";

import { useEffect, useState } from "react";

import { api } from "@/lib/api/client";
import { TASKS_CHANGED, type TaskSummary } from "@/lib/tasks";

export { TASKS_CHANGED, newTaskMessage, taskBadge, type TaskSummary } from "@/lib/tasks";

/** Tells the sidebar count and the new-task banner to refresh now. */
export function announceTasksChanged() {
  if (typeof window !== "undefined") window.dispatchEvent(new Event(TASKS_CHANGED));
}

/** Polls every minute and on TASKS_CHANGED; quietly empty when unavailable. */
export function useTaskSummary(enabled: boolean): TaskSummary | null {
  const [data, setData] = useState<TaskSummary | null>(null);
  const [tick, setTick] = useState(0);

  useEffect(() => {
    if (!enabled) return;
    const bump = () => setTick((t) => t + 1);
    window.addEventListener(TASKS_CHANGED, bump);
    return () => window.removeEventListener(TASKS_CHANGED, bump);
  }, [enabled]);

  useEffect(() => {
    if (!enabled) return;
    let active = true;
    api.get<TaskSummary>("/api/tasks/summary")
      .then((r) => active && setData(r))
      .catch(() => active && setData(null));
    const timer = window.setTimeout(() => setTick((t) => t + 1), 60000);
    return () => { active = false; window.clearTimeout(timer); };
  }, [enabled, tick]);

  return enabled ? data : null;
}
