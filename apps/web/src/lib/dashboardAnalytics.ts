/** Dashboard analytics: GET /api/dashboard/analytics (one request per date
 * range). Sections are present only when the user may read that data. */

export const ANALYTICS_ENDPOINT = "/api/dashboard/analytics";

export type HeadcountDay = { date: string; actual: number | null; expected: number | null; count: number | null; meals: number };
export type Analytics = {
  range: { date_from: string; date_to: string; days: number };
  today: string;
  headcount?: { days: HeadcountDay[]; meal_records: number };
  inventory_health?: { in_stock: number; low_stock: number; out_of_stock: number; items: number };
  monthly_spend?: { month: string; expenditure: string }[];
  spend_in_range?: { total: string; bills: number };
  consumption?: { entries: number; days: { date: string; entries: number; cost: string | null }[];
    top_items: { item_id: number; item_name: string; unit: string | null; quantity: string; cost: string | null }[];
    total_cost: string | null };
  purchase_orders?: { draft: number; placed: number;
    items: { id: number; order_number: string; status: string; supplier_name: string | null; order_date: string;
      expected_date: string | null }[] };
  overdue_tasks?: { count: number; items: { id: number; title: string; due_date: string; days_overdue: number;
    priority: string; assigned_to: string | null }[] };
  alerts?: { open: number; by_severity: Record<"CRITICAL" | "HIGH" | "MEDIUM" | "LOW", number>;
    items: { id: number; title: string; severity: string; status: string; triggered_at: string }[] };
};

export type RangePreset = "7d" | "30d" | "90d" | "month" | "custom";
export const RANGE_PRESETS: { value: RangePreset; label: string }[] = [
  { value: "7d", label: "Last 7 days" }, { value: "30d", label: "Last 30 days" }, { value: "90d", label: "Last 90 days" },
  { value: "month", label: "This month" }, { value: "custom", label: "Custom" },
];

const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;

/** The API query for a preset (dates are local campus days). Null while a
 * custom range is incomplete or reversed. */
export function rangeQuery(preset: RangePreset, today: Date, from = "", to = ""): string | null {
  const end = iso(today);
  const back = (days: number) => iso(new Date(today.getFullYear(), today.getMonth(), today.getDate() - days));
  const pair = preset === "7d" ? [back(6), end] : preset === "30d" ? [back(29), end] : preset === "90d" ? [back(89), end]
    : preset === "month" ? [iso(new Date(today.getFullYear(), today.getMonth(), 1)), end] : [from, to];
  if (!pair[0] || !pair[1] || pair[0] > pair[1]) return null;
  return `?date_from=${pair[0]}&date_to=${pair[1]}`;
}

/** Monday of the week a date falls in (ISO weeks). */
export function weekStart(isoDate: string): string {
  const d = new Date(`${isoDate}T00:00:00`);
  const shift = (d.getDay() + 6) % 7;
  return iso(new Date(d.getFullYear(), d.getMonth(), d.getDate() - shift));
}

/** Weekly headcount: the average daily headcount of the days recorded in
 * each week (people eat every day, so weeks are not summed). */
export function weeklyHeadcount(days: HeadcountDay[]): { week: string; average: number; days: number }[] {
  const weeks = new Map<string, number[]>();
  for (const d of days) {
    if (d.count === null) continue;
    const key = weekStart(d.date);
    weeks.set(key, [...(weeks.get(key) ?? []), d.count]);
  }
  return [...weeks.entries()].sort(([a], [b]) => a.localeCompare(b))
    .map(([week, counts]) => ({ week, average: Math.round(counts.reduce((t, c) => t + c, 0) / counts.length), days: counts.length }));
}

/** Shares of the inventory health split, in whole percent summing to 100. */
export function healthShares(h: { in_stock: number; low_stock: number; out_of_stock: number }): [number, number, number] {
  const total = h.in_stock + h.low_stock + h.out_of_stock;
  if (!total) return [0, 0, 0];
  const raw = [h.in_stock, h.low_stock, h.out_of_stock].map((v) => (v * 100) / total);
  const floor = raw.map(Math.floor);
  let left = 100 - floor.reduce((t, v) => t + v, 0);
  const order = raw.map((v, i) => [v - floor[i], i]).sort((a, b) => b[0] - a[0]);
  for (const [, i] of order) { if (left-- > 0) floor[i] += 1; }
  return floor as [number, number, number];
}

/** A rounded axis maximum (1, 2, 2.5 or 5 × 10^n) at or above the value. */
export function niceMax(value: number): number {
  if (!(value > 0)) return 1;
  const mag = 10 ** Math.floor(Math.log10(value));
  return ([1, 2, 2.5, 5, 10].find((s) => s * mag >= value) ?? 10) * mag;
}

export const monthLabel = (ym: string) => new Date(`${ym}-01T00:00:00`).toLocaleDateString("en-IN", { month: "short", year: "2-digit" });
export const dayLabel = (d: string) => new Date(`${d}T00:00:00`).toLocaleDateString("en-IN", { day: "numeric", month: "short" });
export const shortMoney = (v: number) => (v >= 1e7 ? `₹${(v / 1e7).toFixed(1)}Cr` : v >= 1e5 ? `₹${(v / 1e5).toFixed(1)}L`
  : v >= 1000 ? `₹${(v / 1000).toFixed(v >= 1e4 ? 0 : 1)}k` : `₹${Math.round(v)}`);
