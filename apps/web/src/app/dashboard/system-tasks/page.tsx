"use client";

import TasksBoard from "@/components/tasks/TasksBoard";

/** Task section: operational tasks the system raises for the Kitchen Manager. */
export default function SystemTasksPage() {
  return <TasksBoard source="SYSTEM" />;
}
