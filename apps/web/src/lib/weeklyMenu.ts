/** Weekly Menu (3 Dec 2026): a Monday-to-Sunday grid of the dated menus,
 * one row per meal session. Dates are campus calendar days (YYYY-MM-DD)
 * and are handled as plain dates, so time zones never shift a day. */

import type { DailyMenu, MealType } from "./simple";

export const WEEK_DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"] as const;
export const SESSION_ROWS: { value: MealType; label: string }[] = [
  { value: "BREAKFAST", label: "Breakfast" },
  { value: "LUNCH", label: "Lunch" },
  { value: "SNACK", label: "Snacks" },
  { value: "DINNER", label: "Dinner" },
];

function toUTC(iso: string): Date {
  const [y, m, d] = iso.split("-").map(Number);
  return new Date(Date.UTC(y, m - 1, d));
}

function fromUTC(date: Date): string {
  return date.toISOString().slice(0, 10);
}

export function addDays(iso: string, days: number): string {
  const date = toUTC(iso);
  date.setUTCDate(date.getUTCDate() + days);
  return fromUTC(date);
}

/** The Monday of the week holding this date. */
export function weekStart(iso: string): string {
  const offset = (toUTC(iso).getUTCDay() + 6) % 7; // Monday 0 … Sunday 6
  return addDays(iso, -offset);
}

/** The seven dates of the week starting on this Monday. */
export function weekDates(monday: string): string[] {
  return Array.from({ length: 7 }, (_, i) => addDays(monday, i));
}

/** "1 – 7 Dec 2026", or across months "29 Dec – 4 Jan 2027". */
export function weekLabel(monday: string): string {
  const start = toUTC(monday);
  const end = toUTC(addDays(monday, 6));
  const month = (d: Date) => d.toLocaleString("en-GB", { month: "short", timeZone: "UTC" });
  const sameMonth = start.getUTCMonth() === end.getUTCMonth() && start.getUTCFullYear() === end.getUTCFullYear();
  const left = sameMonth ? `${start.getUTCDate()}` : `${start.getUTCDate()} ${month(start)}`;
  return `${left} – ${end.getUTCDate()} ${month(end)} ${end.getUTCFullYear()}`;
}

/** Short day heading: "3 Dec". */
export function dayLabel(iso: string): string {
  const d = toUTC(iso);
  return `${d.getUTCDate()} ${d.toLocaleString("en-GB", { month: "short", timeZone: "UTC" })}`;
}

export const cellKey = (date: string, meal: MealType) => `${date}|${meal}`;

/** The menu in each cell of the week. One per date and session (the API
 * enforces it); should older data hold two, the first listed is kept. */
export function menuGrid(menus: DailyMenu[], dates: string[]): Map<string, DailyMenu> {
  const inWeek = new Set(dates);
  const grid = new Map<string, DailyMenu>();
  for (const m of menus) {
    const key = cellKey(m.menu_date, m.meal_type);
    if (inWeek.has(m.menu_date) && !grid.has(key)) grid.set(key, m);
  }
  return grid;
}

/** Which of the four sessions a campus meal session's name stands for
 * ("Evening Snack" is Snacks), as the API maps them; null for any other. */
export function sessionKeyOf(name: string | null | undefined): MealType | null {
  const n = String(name ?? "").trim().toLowerCase().replace(/\s+/g, " ");
  if (n === "breakfast") return "BREAKFAST";
  if (n === "lunch") return "LUNCH";
  if (["snack", "snacks", "evening snack", "evening snacks"].includes(n)) return "SNACK";
  if (n === "dinner") return "DINNER";
  return null;
}
