/**
 * The dashboard's KPI, chart and insight data from GET /api/dashboard/analytics
 * (5 Dec 2026), plus pure helpers for showing it. Every figure comes from the
 * campus's own records; a section the person may not read is absent.
 *
 * This module has no imports, so `node --test` can run its tests directly.
 */

export const DASHBOARD_ANALYTICS_API = "/api/dashboard/analytics";

export type Change = { previous: string; percent: string } | null;
export type Bucket = "day" | "week" | "month";

export type InventoryKpis = {
  items: number;
  low_stock: number;
  out_of_stock: number;
  in_stock: number;
  expiring_batches: number;
  expired_batches: number;
  stock_value: string | null;
  items_without_cost: number;
};

export type PurchaseKpis = {
  bills?: number;
  spend?: string;
  spend_change?: Change;
  outstanding?: { bills: number; amount: string; overdue_bills: number; awaiting_verification: number };
  pending_receipts?: number;
  orders?: Record<"DRAFT" | "PLACED" | "CLOSED" | "CANCELLED", number>;
  overdue_deliveries?: number;
};

export type TaskKpis = {
  open: number;
  overdue: number;
  completed: number;
  system_open: number;
  mine: number;
  by_priority: Record<string, number>;
  by_category: Record<string, number>;
  by_source: Record<string, number>;
  by_assignee: { name: string; open: number }[];
  completion_trend: { bucket: Bucket; points: { date: string; completed: number }[] };
};

export type SessionHeadcount = {
  bucket: Bucket;
  average: boolean;
  sessions: { id: number; name: string }[];
  points: ({ date: string } & Record<string, number | null | string>)[];
  today: { session_id: number; session: string; actual: number | null; expected: number | null }[];
  planned_vs_actual: { planned: number; actual: number } | null;
};

export type SpendRow = { id: number | null; name: string; amount: string; bills: number };

export type Insight = {
  kind: string;
  severity: "CRITICAL" | "HIGH" | "MEDIUM" | "LOW";
  count?: number;
  link: string;
  title: string;
};

export type Choice = { id: number; name: string };

export type DashboardAnalytics = {
  range: { date_from: string; date_to: string; days: number };
  kpis: {
    inventory?: InventoryKpis;
    purchases?: PurchaseKpis;
    headcount?: { today: SessionHeadcount["today"]; planned_vs_actual: SessionHeadcount["planned_vs_actual"]; change: Change };
    tasks?: TaskKpis;
  };
  charts: {
    movement_trend?: { bucket: Bucket; measure: "entries" | "quantity"; unit: string | null; points: { date: string; received: string; consumed: string }[] };
    spend_series?: { bucket: Bucket; basis: string; points: { date: string; amount: string }[] };
    spend_by_supplier?: SpendRow[];
    spend_by_category?: SpendRow[];
    session_headcount?: SessionHeadcount;
    stock_by_category?: { category_id: number; category: string; in_stock: number; low: number; out: number; items: number }[];
  };
  insights: Insight[];
  summary: string;
  filters: Record<"category_id" | "supplier_id" | "item_id" | "meal_session_id", number | null>;
  filter_choices: { categories?: Choice[]; items?: Choice[]; suppliers?: Choice[]; meal_sessions?: Choice[] };
};

export type DashboardFilters = { categoryId: string; supplierId: string; itemId: string; sessionId: string };
export const NO_DASHBOARD_FILTERS: DashboardFilters = { categoryId: "", supplierId: "", itemId: "", sessionId: "" };

/** The analytics URL for a date range and the chosen filters. */
export function analyticsUrl(dateFrom: string, dateTo: string, filters: DashboardFilters): string {
  const params = new URLSearchParams({ date_from: dateFrom, date_to: dateTo });
  if (filters.categoryId) params.set("category_id", filters.categoryId);
  if (filters.supplierId) params.set("supplier_id", filters.supplierId);
  if (filters.itemId) params.set("item_id", filters.itemId);
  if (filters.sessionId) params.set("meal_session_id", filters.sessionId);
  return `${DASHBOARD_ANALYTICS_API}?${params}`;
}

/** "+12.5% vs previous period", or null when there is nothing to compare. */
export function changeText(change: Change | undefined): string | null {
  if (!change) return null;
  const value = Number(change.percent);
  if (!Number.isFinite(value)) return null;
  if (value === 0) return "No change vs previous period";
  return `${value > 0 ? "+" : "−"}${Math.abs(value).toFixed(1)}% vs previous period`;
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** Axis label of a bucket: "3 Dec" for a day or week start, "Dec 26" for a month. */
export function bucketLabel(key: string, bucket: Bucket): string {
  const [y, m, d] = key.split("-").map(Number);
  return bucket === "month" ? `${MONTHS[m - 1]} ${String(y).slice(2)}` : `${d} ${MONTHS[m - 1]}`;
}

/** Tooltip title: "3 Dec 2026", "Week of 1 Dec 2026" or "Dec 2026". */
export function bucketTitle(key: string, bucket: Bucket): string {
  const [y, m, d] = key.split("-").map(Number);
  if (bucket === "month") return `${MONTHS[m - 1]} ${y}`;
  return `${bucket === "week" ? "Week of " : ""}${d} ${MONTHS[m - 1]} ${y}`;
}

/** Average people per meal session over the period (days with a record
 * only), for a one-series column chart. */
export function sessionAverages(data: SessionHeadcount): { id: number; name: string; average: number }[] {
  return data.sessions.map((session) => {
    const values = data.points
      .map((point) => point[String(session.id)])
      .filter((value): value is number => typeof value === "number");
    const average = values.length ? Math.round(values.reduce((a, b) => a + b, 0) / values.length) : 0;
    return { id: session.id, name: session.name, average };
  });
}

/** Today's people across sessions: actual where recorded, else expected. */
export function todayHeadcount(rows: SessionHeadcount["today"]): { people: number; recorded: boolean } {
  let people = 0;
  let recorded = false;
  for (const row of rows) {
    const value = row.actual ?? row.expected;
    if (value !== null && value !== undefined) {
      people += value;
      recorded = true;
    }
  }
  return { people, recorded };
}

const PRIORITY_ORDER = ["URGENT", "HIGH", "MEDIUM", "NORMAL", "LOW"];

/** Open tasks per priority, most urgent first. */
export function priorityRows(byPriority: Record<string, number>): { key: string; label: string; value: number }[] {
  return Object.entries(byPriority)
    .filter(([, value]) => value > 0)
    .sort(([a], [b]) => {
      const ia = PRIORITY_ORDER.indexOf(a), ib = PRIORITY_ORDER.indexOf(b);
      return (ia < 0 ? 99 : ia) - (ib < 0 ? 99 : ib);
    })
    .map(([key, value]) => ({ key, label: key.charAt(0) + key.slice(1).toLowerCase(), value }));
}

export function activeFilterCount(filters: DashboardFilters): number {
  return Object.values(filters).filter(Boolean).length;
}
