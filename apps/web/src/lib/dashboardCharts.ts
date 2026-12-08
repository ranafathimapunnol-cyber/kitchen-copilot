/** Pure helpers for the home dashboard's charts (7 Dec 2026). No path
 * aliases, so the unit tests can import them. */

/** Completed share of tasks touched in the period, or null with nothing to rate. */
export function completionRate(completed: number, open: number): number | null {
  const total = completed + open;
  return total > 0 ? Math.round((completed / total) * 100) : null;
}

/** Whole-percent share, or 0 for an empty whole. */
export function share(part: number, whole: number): number {
  return whole > 0 ? Math.round((part / whole) * 100) : 0;
}

/** True when any value in the rows is above zero (a chart worth drawing). */
export function anyValue(rows: { values: (number | null)[] }[]): boolean {
  return rows.some((r) => r.values.some((v) => (v ?? 0) > 0));
}

/** "Last 30 days" style name of the comparison period, from its length. */
export function previousLabel(dateFrom: string, dateTo: string): string {
  const days = Math.round((Date.parse(dateTo) - Date.parse(dateFrom)) / 86_400_000) + 1;
  return days === 1 ? "previous day" : `previous ${days} days`;
}

/** Fixed meal colours (categorical slots, never cycled), so a meal keeps its
 * colour in every chart. */
export const MEAL_COLOR: Record<string, string> = {
  BREAKFAST: "var(--color-cat-1)", LUNCH: "var(--color-cat-2)", SNACK: "var(--color-cat-3)",
  DINNER: "var(--color-cat-4)", OTHER: "var(--color-cat-5)",
};
