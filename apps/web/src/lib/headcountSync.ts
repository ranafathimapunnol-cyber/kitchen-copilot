/**
 * Automatic headcount from the campus headcount API (5 Dec 2026).
 *
 * The Headcount page asks the API to sync today's four sessions when it
 * opens and then every HEADCOUNT_REFRESH_MS while the tab is visible
 * (POST /api/headcount-sync). The API fetches at most once a minute per
 * campus, saves each session's count as the expected students of that
 * session's meal record, and never overwrites a count a person entered or
 * changed. The campus is always the signed-in person's own.
 */

export const HEADCOUNT_REFRESH_MS = 5 * 60 * 1000;

export type HeadcountSource = "API" | "EDITED" | "MANUAL";
export type HeadcountIntegrationState = "NOT_CONFIGURED" | "DISABLED" | "READY";

export type HeadcountSession = {
  session: "BREAKFAST" | "LUNCH" | "SNACKS" | "DINNER";
  label: string;
  meal_date: string;
  record_id: number | null;
  status: "OPEN" | "CLOSED" | null;
  expected_students: number | null;
  expected_total: number | null;
  actual_total: number | null;
  source: HeadcountSource | null;
};

export type HeadcountRun = {
  status: string;
  started_at: string;
  finished_at: string | null;
  received: number;
  applied: number;
  skipped: number;
  note: string | null;
  error: string | null;
};

export type HeadcountOverview = {
  campus: { id: number; name: string; code: string };
  meal_date: string;
  integration: {
    state: HeadcountIntegrationState;
    label: string;
    enabled: boolean;
    last_sync_at: string | null;
    last_sync_status: string | null;
  };
  last_run: HeadcountRun | null;
  sessions: HeadcountSession[];
  synced?: boolean;
  skipped_reason?: "not_configured" | "recent" | null;
};

export const SOURCE_LABELS: Record<HeadcountSource, string> = {
  API: "From headcount API",
  EDITED: "Changed by a person",
  MANUAL: "Entered by hand",
};

export const SOURCE_TONES: Record<HeadcountSource, "brand" | "warning" | "neutral"> = {
  API: "brand",
  EDITED: "warning",
  MANUAL: "neutral",
};

/** The campus name the headcount API reported, from the last run's note. */
export function erpCampusOf(run: HeadcountRun | null): string | null {
  const match = run?.note?.match(/ERP campus: (.+)\.$/);
  return match ? match[1].trim() : null;
}

/** The note without the ERP campus part (shown separately). */
export function runNoteOf(run: HeadcountRun | null): string | null {
  const rest = run?.note?.replace(/\s*ERP campus: .+\.$/, "").trim();
  return rest ? rest : null;
}

/** "just now", "4 min ago", "2 h ago" or null for no sync yet. */
export function syncAge(at: string | null, now: number = Date.now()): string | null {
  if (!at) return null;
  const then = new Date(at).getTime();
  if (Number.isNaN(then)) return null;
  const minutes = Math.floor(Math.max(0, now - then) / 60000);
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 48) return `${hours} h ago`;
  return `${Math.floor(hours / 24)} days ago`;
}

/** What the sync banner says, from the state of the integration and run. */
export function syncProblem(data: HeadcountOverview | null): string | null {
  if (!data || data.integration.state !== "READY") return null;
  const run = data.last_run;
  if (run && run.status !== "SUCCEEDED") {
    return run.error ?? "The last headcount sync did not complete.";
  }
  return null;
}
