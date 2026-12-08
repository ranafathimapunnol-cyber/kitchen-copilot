/** Pure helpers for the organisation analytics page (7 Dec 2026). No path
 * aliases, so the unit tests can import them. */

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** Every "YYYY-MM" from the month of `from` to the month of `to`, inclusive. */
export function monthsBetween(from: string, to: string): string[] {
  let y = Number(from.slice(0, 4)), m = Number(from.slice(5, 7));
  const endY = Number(to.slice(0, 4)), endM = Number(to.slice(5, 7));
  const out: string[] = [];
  while ((y < endY || (y === endY && m <= endM)) && out.length < 120) {
    out.push(`${y}-${String(m).padStart(2, "0")}`);
    if (++m > 12) { m = 1; y += 1; }
  }
  return out;
}

/** "2026-07" → "Jul 2026". */
export function monthLabel(month: string): string {
  return `${MONTHS[Number(month.slice(5, 7)) - 1] ?? month} ${month.slice(0, 4)}`;
}

type Campus = { id: number; name: string };
type Monthly = { campus_id: number; month: string; headcount: number };

/**
 * Stacked-column data: one series per campus in a fixed order (by name, so a
 * campus keeps its colour), every month present (zero when nothing was
 * recorded). Beyond `slots` campuses, the rest fold into "Other campuses"
 * rather than cycling colours.
 */
export function seriesByCampus(campuses: Campus[], monthly: Monthly[], months: string[], slots: number) {
  const ordered = [...campuses].sort((a, b) => a.name.localeCompare(b.name));
  const own = ordered.length > slots ? ordered.slice(0, slots - 1) : ordered;
  const folded = ordered.length > slots;
  const index = new Map(own.map((c, i) => [c.id, i]));
  const width = own.length + (folded ? 1 : 0);
  const byMonth = new Map(months.map((m) => [m, Array<number>(width).fill(0)]));
  for (const r of monthly) {
    const row = byMonth.get(r.month);
    if (!row) continue;
    row[index.get(r.campus_id) ?? width - 1] += r.headcount;
  }
  const series = [
    ...own.map((c, i) => ({ key: String(c.id), label: c.name, color: `var(--color-cat-${i + 1})` })),
    ...(folded ? [{ key: "other", label: "Other campuses", color: `var(--color-cat-${slots})` }] : []),
  ];
  const data = months.map((m) => ({ key: m, label: monthLabel(m).slice(0, 3), title: monthLabel(m), values: byMonth.get(m) ?? [] }));
  return { series, data, any: data.some((d) => d.values.some((v) => v > 0)) };
}
