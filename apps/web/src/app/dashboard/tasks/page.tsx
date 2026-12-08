"use client";

import TasksBoard from "@/components/tasks/TasksBoard";

/** Task section: tasks people assign (Admin to Kitchen Manager, managers to Staff). */
export default function AssignedTasksPage() {
  return <TasksBoard source="ADMIN" />;
}
