/** Own-task summary helpers (3 Dec 2026): the sidebar count and the
 * new-task banner. Kept free of React so the unit tests can import them. */

/** GET /api/tasks/summary: the signed-in user's own active tasks (3 Dec 2026). */
export type TaskSummary = {
  active: number;
  unacknowledged: number;
  /** Open system-generated tasks assigned to the person (M8). */
  system_open?: number;
  overdue: number;
  latest: { id: number; title: string; created_by_name: string | null; due_date: string | null }[];
};

export const TASKS_CHANGED = "kc:tasks-changed";

/** The sidebar badge: tasks still waiting to be acknowledged, else none. */
export function taskBadge(summary: TaskSummary | null): number {
  return summary ? summary.unacknowledged : 0;
}

/** One line for the task banner, or null when nothing awaits acknowledgement.
 * Tasks assigned before acknowledgements existed (M7) are awaiting too, so
 * the wording never calls them new. */
export function newTaskMessage(summary: TaskSummary | null): string | null {
  if (!summary || summary.unacknowledged === 0) return null;
  if (summary.unacknowledged === 1 && summary.latest[0]) {
    const t = summary.latest[0];
    return `A task assigned to you${t.created_by_name ? ` by ${t.created_by_name}` : ""} is waiting for your acknowledgement: ${t.title}`;
  }
  return `${summary.unacknowledged} tasks assigned to you are waiting for your acknowledgement.`;
}

/** Where the bell reads the user's own notifications: everything with
 * notification.read; otherwise only their task notifications, which need
 * no grant. Marking read follows notification.update, or is always allowed
 * for the user's own task notifications. */
export function notificationSource(viewNotifications: boolean, markRead: boolean) {
  return viewNotifications
    ? { base: "/api/notifications", canMarkRead: markRead }
    : { base: "/api/tasks/notifications", canMarkRead: true };
}
