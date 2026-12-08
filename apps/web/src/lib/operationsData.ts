/** Operations (4 Dec 2026): live operational alerts, the operational
 * dashboard and the analysis pages — API shapes and pure helpers. Every
 * figure comes from the API; these only format and pick dates. */

import type { PeriodValue } from "./simple";

export const OPERATIONS_API = "/api/operations";

export type Severity = "CRITICAL" | "HIGH" | "MEDIUM" | "LOW";
export type IssueType = "LOW_STOCK" | "EXPIRING" | "EXPIRED" | "NOT_RECEIVED" | "OVERDUE_DELIVERY" | "DELAYED_DELIVERY"
  | "OVERDUE_TASK" | "PENDING_APPROVAL" | "PAYMENT_OVERDUE";
export type OperationalIssue = {
  type: IssueType; type_label: string; key: string; severity: Severity; title: string; message: string; link: string;
  details: Record<string, unknown>;
};
export type AlertsResponse = {
  items: OperationalIssue[]; counts: Partial<Record<IssueType, number>>; severities: Partial<Record<Severity, number>>;
  labels: Record<IssueType, string>; checked_at: string;
};

export const ISSUE_ORDER: IssueType[] = ["EXPIRED", "LOW_STOCK", "EXPIRING", "DELAYED_DELIVERY", "OVERDUE_DELIVERY",
  "NOT_RECEIVED", "PAYMENT_OVERDUE", "OVERDUE_TASK", "PENDING_APPROVAL"];
export const SEVERITY_LABEL: Record<Severity, string> = { CRITICAL: "Critical", HIGH: "High", MEDIUM: "Medium", LOW: "Low" };
export const SEVERITY_TONE: Record<Severity, "danger" | "warning" | "brand" | "neutral"> = {
  CRITICAL: "danger", HIGH: "warning", MEDIUM: "brand", LOW: "neutral",
};

export type Granularity = "day" | "month";
export type Period = { date_from: string; date_to: string; granularity: Granularity };
export type MoneyPoint = { period: string; amount: string };
export type DashboardData = {
  period: Period;
  kpis: {
    pending_tasks: number; total_items?: number; stock_value?: string; unvalued_items?: number; low_stock_items?: number;
    expiring_items?: number; expired_items?: number; pending_purchases?: number; overdue_deliveries?: number;
    today_headcount?: number;
  };
  charts: {
    purchases?: { points: (MoneyPoint & { bills: number })[]; total: string; bills: number; by_supplier: { supplier: string; amount: string }[];
      by_category?: { category: string; amount: string }[]; payment?: { paid: string; outstanding: string } };
    stock?: { points: { period: string; closing_value: string; received_value: string; issued_value: string }[]; current_value: string };
    headcount?: { points: ({ period: string } & Record<"BREAKFAST" | "LUNCH" | "SNACK" | "DINNER", number>)[];
      by_session: { session: string; label: string; headcount: number }[]; total: number };
    outsourced?: { points: MoneyPoint[]; total: string; by_session: { session: string; amount: string }[];
      by_supplier: { supplier: string; amount: string }[] };
    consumption?: { points: { period: string; value: string }[]; total: string; top_items: { item: string; value: string }[] };
    tasks?: { open: number; in_progress: number; overdue: number };
  };
  lists: {
    pending_tasks: { id: number; title: string; priority: string; status: string; source: "ADMIN" | "SYSTEM";
      assigned_to: string | null; due_date: string | null; overdue: boolean }[];
    critical_alerts?: Pick<OperationalIssue, "type" | "type_label" | "severity" | "title" | "message" | "link">[];
    recent_purchases?: { id: number; reference: string | null; supplier: string | null; date: string; amount: string }[];
    inventory_status?: { in_stock: number; low: number; out: number; expiring: number; expired: number; total: number };
  };
  /** Redesigned dashboard panels (7 Dec 2026); each only when the viewer may read the module. */
  overview?: DashboardOverview;
  /** Dashboard analytics (7 Dec 2026, second pass); each block only with its module's permission. */
  analytics?: DashboardAnalytics;
};

/** A comparison with the same number of days before; absent when that period had no data. */
export type Change = { previous: string; percent: string | null } | null;
export type DashboardAnalytics = {
  previous_period: { date_from: string; date_to: string };
  waste?: { points: { period: string; entries: number; cost: string }[]; by_category: { category: string; entries: number; cost: string }[];
    entries: number; cost: string; cost_change: Change; entries_change: Change };
  consumption?: { points: { period: string; records: number }[]; by_meal: { meal: MealKey; label: string; records: number }[];
    records: number; records_change: Change };
  headcount?: { total: number; total_change: Change; people: { meal_records: number; with_actual: number;
    planned: PeopleSplit; actual: PeopleSplit | null } };
  menu?: { days: number; coverage: { meal: MealKey; label: string; days: number }[]; top_dishes: { dish: string; times: number }[] };
  bill_status?: { paid: number; partly_paid: number; unpaid: number };
  purchase_change?: Change;
  stock_by_category?: { category_id: number; category: string; in_stock: number; low: number; out: number; items: number }[];
  tasks?: { open: number; overdue: number; completed: number; by_priority: Record<string, number>;
    completion_trend: { bucket: string; points: { date: string; completed: number }[] } };
};
export type PeopleSplit = { students: number; staff: number; guests: number };

type IssueRow = Pick<OperationalIssue, "type" | "type_label" | "severity" | "title" | "message" | "link">;
export type MealKey = "BREAKFAST" | "LUNCH" | "SNACK" | "DINNER" | "OTHER";
export type DashboardOverview = {
  low_stock?: IssueRow[];
  expiring?: IssueRow[];
  purchase_orders?: { counts: Record<string, number>; open: { id: number; number: string; supplier: string | null; status: string;
    expected_date: string | null; late: boolean }[] };
  bills?: { billed_period: string; paid_period: string; outstanding: string; bills_period: number };
  consumption?: { records_period: number; recent: { id: number; number: string; date: string; meal: MealKey | null;
    food: string | null; items: number }[] };
  waste?: { entries: number; cost: string; by_reason: { reason: string; entries: number; cost: string }[] };
  menu_today?: { meal: MealKey; items: string[] }[];
  headcount_today?: { meal: MealKey; label: string; headcount: number }[];
  alerts?: { open: number; by_severity: Record<string, number>; detected_issues: number };
  hygiene?: { passed: number; failed: number; total: number; last_inspection: string | null };
};

export const MEAL_NAMES: Record<MealKey, string> = {
  BREAKFAST: "Breakfast", LUNCH: "Lunch", SNACK: "Evening snack", DINNER: "Dinner", OTHER: "Other",
};

function iso(d: Date): string {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

/** The dates a period filter stands for, as the operations API expects. */
export function periodDates(p: PeriodValue, today: Date = new Date()): { date_from: string; date_to: string } | null {
  const y = today.getFullYear(), m = today.getMonth();
  switch (p.period) {
    case "this_month": return { date_from: iso(new Date(y, m, 1)), date_to: iso(today) };
    case "last_month": return { date_from: iso(new Date(y, m - 1, 1)), date_to: iso(new Date(y, m, 0)) };
    case "last_7_days": return { date_from: iso(new Date(y, m, today.getDate() - 6)), date_to: iso(today) };
    case "today": return { date_from: iso(today), date_to: iso(today) };
    case "last_30_days": return { date_from: iso(new Date(y, m, today.getDate() - 29)), date_to: iso(today) };
    case "last_3_months": return { date_from: iso(new Date(y, m - 2, 1)), date_to: iso(today) };
    case "last_6_months": return { date_from: iso(new Date(y, m - 5, 1)), date_to: iso(today) };
    case "this_year": return { date_from: iso(new Date(y, 0, 1)), date_to: iso(today) };
    case "custom":
      return p.date_from && p.date_to && p.date_from <= p.date_to ? { date_from: p.date_from, date_to: p.date_to } : null;
  }
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** Axis label of a bucket: "3 Dec" for a day, "Dec 26" for a month. */
export function periodLabel(key: string, granularity: Granularity): string {
  const [y, mo, d] = key.split("-").map(Number);
  return granularity === "day" ? `${d} ${MONTHS[mo - 1]}` : `${MONTHS[mo - 1]} ${String(y).slice(2)}`;
}

/** Tooltip title of a bucket: "3 Dec 2026" or "December 2026". */
export function periodTitle(key: string, granularity: Granularity): string {
  const [y, mo, d] = key.split("-").map(Number);
  const long = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
  return granularity === "day" ? `${d} ${MONTHS[mo - 1]} ${y}` : `${long[mo - 1]} ${y}`;
}

/** ₹ with Indian grouping; compact (₹1.2L, ₹3.4Cr) for axis ticks. */
export function inr(value: number | string, compact = false): string {
  const n = Number(value) || 0;
  if (compact) {
    const abs = Math.abs(n);
    if (abs >= 1e7) return `₹${(n / 1e7).toFixed(abs >= 1e8 ? 0 : 1)}Cr`;
    if (abs >= 1e5) return `₹${(n / 1e5).toFixed(abs >= 1e6 ? 0 : 1)}L`;
    if (abs >= 1e3) return `₹${(n / 1e3).toFixed(abs >= 1e4 ? 0 : 1)}k`;
    return `₹${Math.round(n)}`;
  }
  return new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 0 }).format(n);
}

export function count(value: number): string {
  return new Intl.NumberFormat("en-IN").format(value);
}

/** Whether a chart has anything to draw. */
export function hasValues(values: (number | string)[]): boolean {
  return values.some((v) => Number(v) > 0);
}
