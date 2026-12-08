/** Reports workspace helpers (owner request 7 Dec 2026). Pure functions,
 * so the unit tests can import them without the app's path aliases. */

/** The report categories, in the order the workspace shows them; the API
 * gives each report its group. */
export const REPORT_GROUPS = [
  "Inventory", "Purchases", "Consumption", "Food waste", "Headcount", "Bills & payments", "Tasks", "Alerts & hygiene",
] as const;

export type SortState = { key: string; dir: "asc" | "desc" } | null;
type Cell = string | number | null | undefined;
type Column = { key: string; kind: string };

const NUMERIC = new Set(["money", "qty", "number", "percent"]);

/** Rows sorted by one column: numbers numerically, dates and text as text
 * (dates are ISO, so text order is date order). Empty cells always last.
 * The input is not changed; without a sort the order is the API's. */
export function sortRows<T extends Record<string, Cell>>(rows: T[], sort: SortState, columns: Column[]): T[] {
  if (!sort) return rows;
  const numeric = NUMERIC.has(columns.find((c) => c.key === sort.key)?.kind ?? "");
  const factor = sort.dir === "asc" ? 1 : -1;
  return [...rows].sort((a, b) => {
    const x = a[sort.key], y = b[sort.key];
    const xEmpty = x === null || x === undefined || x === "", yEmpty = y === null || y === undefined || y === "";
    if (xEmpty || yEmpty) return xEmpty === yEmpty ? 0 : xEmpty ? 1 : -1;
    if (numeric) return (Number(x) - Number(y)) * factor;
    return String(x).localeCompare(String(y), "en", { numeric: true, sensitivity: "base" }) * factor;
  });
}
