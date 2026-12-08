import { redirect } from "next/navigation";

/** Operational Alerts is now the "Detected issues" view of Alerts (owner
 * request 6 Dec 2026). Old links keep their type filter. */
export default async function OldOperationalAlertsPage({ searchParams }: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const params = await searchParams;
  const type = typeof params.type === "string" ? params.type : "";
  redirect(`/dashboard/alerts?view=detected${type ? `&type=${encodeURIComponent(type)}` : ""}`);
}
