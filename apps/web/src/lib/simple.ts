/** Simplified screens (navigation redesign): API types and helpers. */

export const SIMPLE_API = "/api/simple";
export const INSIGHTS_API = "/api/insights";

export type SimpleItem = {
  id: number; name: string; category_id: number; category_name: string | null; unit_id: number;
  unit_symbol: string | null; unit_name: string | null; emoji: string | null; photo: string | null;
  minimum_stock: string; description: string | null; is_active: boolean; stock: string;
  item_kind: "RAW" | "PREPARED" | "OUTSOURCED" | null;
};
export type UnitChoice = { key: string; name: string; symbol: string; unit_id: number | null };
export type SimpleSupplier = {
  id: number; name: string; contact_person: string | null; phone: string | null; address: string | null;
  city: string | null; state: string | null; is_active: boolean; purchase_count: number;
  purchase_total?: string; last_purchase_date: string | null;
};
export type PurchaseLine = {
  item_id: number; item_name: string; quantity: string; unit: string; unit_rate: string; line_total: string;
  expiry_date: string | null;
};
export type RecordedPurchase = {
  id: number; invoice_number: string | null; reference: string; purchase_date: string; supplier_id: number; supplier_name: string | null;
  notes: string | null; total: string; created_at: string; lines: PurchaseLine[];
};
export type DailyMenu = {
  id: number; meal_type: MealType; menu_date: string; items: string[]; description: string | null;
  created_by_name: string | null; created_at: string; updated_at: string;
};
export type MealType = "BREAKFAST" | "LUNCH" | "SNACK" | "DINNER";
export const MEAL_TYPES: { value: MealType; label: string }[] = [
  { value: "BREAKFAST", label: "Breakfast" }, { value: "LUNCH", label: "Lunch" }, { value: "SNACK", label: "Snacks" },
  { value: "DINNER", label: "Dinner" },
];
export const mealLabel = (value: string | null) =>
  MEAL_TYPES.find((m) => m.value === value)?.label ?? (value ? value.charAt(0) + value.slice(1).toLowerCase() : "—");

/** Consumption's meal or time (7 Dec 2026): the four meals plus Other. */
export type ConsumptionMeal = MealType | "OTHER";
export const CONSUMPTION_MEALS: { value: ConsumptionMeal; label: string }[] = [
  { value: "BREAKFAST", label: "Breakfast" }, { value: "LUNCH", label: "Lunch" }, { value: "SNACK", label: "Evening snack" },
  { value: "DINNER", label: "Dinner" }, { value: "OTHER", label: "Other" },
];
export const consumptionMealLabel = (value: string | null) =>
  CONSUMPTION_MEALS.find((m) => m.value === value)?.label ?? (value ? value.charAt(0) + value.slice(1).toLowerCase() : "—");

/** Stock available to an edited record: what is in stock now plus what the
 * record itself took out (it comes back when the edit is saved). Thousandths,
 * so decimal strings add without float drift. */
export function availableForEdit(stock: string | number, alreadyUsed: string | number | undefined): string {
  const total = Math.round(Number(stock || 0) * 1000) + Math.round(Number(alreadyUsed || 0) * 1000);
  return String(total / 1000);
}

export type PeriodKey = "this_month" | "last_month" | "last_7_days" | "last_3_months" | "custom"
  /** Dashboard only (worked out in the browser, never sent as `period`). */
  | "today" | "last_30_days" | "last_6_months" | "this_year";
export const PERIODS: { value: PeriodKey; label: string }[] = [
  { value: "this_month", label: "This month" }, { value: "last_month", label: "Last month" },
  { value: "last_7_days", label: "Last 7 days" }, { value: "last_3_months", label: "Last 3 months" },
  { value: "custom", label: "Custom range" },
];
/** The dashboard's presets (owner request 7 Dec 2026): Today, 7 and 30
 * days, 3 and 6 months, this year, or a custom range (at most a year). */
export const DASHBOARD_PERIODS: { value: PeriodKey; label: string }[] = [
  { value: "today", label: "Today" }, { value: "last_7_days", label: "Last 7 days" },
  { value: "last_30_days", label: "Last 30 days" }, { value: "last_3_months", label: "Last 3 months" },
  { value: "last_6_months", label: "Last 6 months" }, { value: "this_year", label: "This year" },
  { value: "custom", label: "Custom range" },
];
export type PeriodValue = { period: PeriodKey; date_from: string; date_to: string };

export function periodQuery(p: PeriodValue): string {
  const q = new URLSearchParams({ period: p.period });
  if (p.period === "custom") {
    if (p.date_from) q.set("date_from", p.date_from);
    if (p.date_to) q.set("date_to", p.date_to);
  }
  return `?${q.toString()}`;
}

export function rupees(value: string | number | null | undefined): string {
  if (value === null || value === undefined || value === "") return "—";
  return new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", minimumFractionDigits: 2, maximumFractionDigits: 2 })
    .format(Number(value));
}

export function todayISO(): string {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

/** Round to 3 decimals and drop trailing zeros ("2.500" → "2.5"). */
export function plainQty(value: string | number): string {
  const n = Number(value);
  return Number.isFinite(n) ? String(Math.round(n * 1000) / 1000) : String(value);
}

/** Line total for quantity × rate, in rupees with 2 decimals (no float drift). */
export function lineTotal(quantity: string, rate: string): number {
  const q = Number(quantity), r = Number(rate);
  if (!Number.isFinite(q) || !Number.isFinite(r) || q <= 0 || r < 0) return 0;
  return Math.round(q * r * 100) / 100;
}

/** Splits the menu textarea into clean, de-duplicated lines. */
export function menuLines(text: string): string[] {
  const out: string[] = [];
  for (const raw of text.split("\n")) {
    const line = raw.replace(/\s+/g, " ").trim();
    if (line && !out.some((e) => e.toLowerCase() === line.toLowerCase())) out.push(line);
  }
  return out;
}

export const NOT_MIGRATED_HINT = "c3e8a5f1b7d9";

/** ADMIN holds every campus code; others need the assigned code. */
export function can(role: string, permissions: string[], ...codes: string[]): boolean {
  return role.toUpperCase() === "ADMIN" || codes.every((c) => permissions.includes(c));
}

export const FOOD_EMOJIS = ["🍚", "🌾", "🥔", "🧅", "🧄", "🍅", "🥕", "🥬", "🌶️", "🥒", "🍆", "🫘", "🥚", "🥛", "🧈", "🧀",
  "🍗", "🐟", "🥩", "🍞", "🫓", "🧂", "🛢️", "🍯", "🍋", "🍌", "🍎", "🥥", "☕", "🍵", "🧃", "📦"];

export type SimpleCategory = {
  id: number; name: string; description: string | null; is_active: boolean; item_count: number; item_emoji: string | null;
};

const CATEGORY_EMOJI: [RegExp, string][] = [
  [/rice/i, "🍚"], [/grain|cereal|flour|atta|wheat/i, "🌾"], [/pulse|dal|lentil|bean|gram/i, "🫘"],
  [/veg|green/i, "🥬"], [/fruit/i, "🍎"], [/dairy|milk|cheese|paneer/i, "🥛"], [/spice|masala|chilli/i, "🌶️"],
  [/oil|ghee|fat/i, "🫙"], [/meat|chicken|mutton|poultry/i, "🍗"], [/fish|sea/i, "🐟"], [/egg/i, "🥚"],
  [/bak|bread|bun/i, "🍞"], [/bever|drink|tea|coffee|juice/i, "☕"], [/clean|hygien|deterg|soap/i, "🧽"],
  [/snack|biscuit|sweet/i, "🍪"], [/frozen|ice/i, "🧊"], [/sauce|condiment|salt|sugar/i, "🧂"], [/pack|dispos/i, "📦"],
];

/** A card emoji for a category: from its name, else the most common emoji
 * of its items, else a folder. Display only; nothing is stored. */
export function categoryEmoji(name: string, itemEmoji?: string | null): string {
  return CATEGORY_EMOJI.find(([pattern]) => pattern.test(name))?.[1] ?? itemEmoji ?? "🗂️";
}
