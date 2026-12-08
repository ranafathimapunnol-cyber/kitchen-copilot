import { redirect } from "next/navigation";

/** Email templates are no longer managed: every alert email uses one
 * designed template (owner request 6 Dec 2026). Old links land on the rules. */
export default function OldAlertTemplatesPage() {
  redirect("/dashboard/alert-rules");
}
