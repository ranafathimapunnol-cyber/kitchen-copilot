import { redirect } from "next/navigation";

/** Email history now lives in Alert Actions (owner request 6 Dec 2026). */
export default function OldEmailHistoryPage() {
  redirect("/dashboard/alert-actions?channel=EMAIL");
}
