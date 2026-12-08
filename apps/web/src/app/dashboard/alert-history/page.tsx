import { redirect } from "next/navigation";

/** Execution history now lives in Alert Actions (owner request 6 Dec 2026). */
export default function OldExecutionHistoryPage() {
  redirect("/dashboard/alert-actions");
}
