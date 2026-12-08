/** Daily meals (3 Dec 2026, migration a1f5c7e3b9d2): the simple daily meal
 * log — date, meal session, menu item and headcount. The API applies the
 * same rules; these give immediate feedback. */

import type { MealType } from "./simple";

export const DAILY_MEALS_API = "/api/daily-meals";

export type DailyMealRow = {
  id: number; meal_date: string; meal_type: MealType; menu_item: string; headcount: number;
  created_at: string; updated_at: string;
};
export type DailyMealList = {
  items: DailyMealRow[]; total: number; page: number; page_size: number; headcount_total: number; today: string;
};
export type DailyMealDraft = { meal_date: string; meal_type: MealType | ""; menu_item: string; headcount: string };

export type DailyMealErrors = Partial<Record<keyof DailyMealDraft, string>>;

/** Field errors for the form; empty when it can be saved. */
export function checkDailyMeal(draft: DailyMealDraft, today: string): DailyMealErrors {
  const errors: DailyMealErrors = {};
  if (!draft.meal_date) errors.meal_date = "Choose the date.";
  else if (draft.meal_date > today) errors.meal_date = "Meals can be recorded for today or earlier only.";
  if (!draft.meal_type) errors.meal_type = "Select the meal session.";
  if (!draft.menu_item.trim()) errors.menu_item = "Choose the menu item.";
  else if (draft.menu_item.trim().length > 150) errors.menu_item = "Keep the menu item under 150 characters.";
  const h = draft.headcount.trim();
  if (!h) errors.headcount = "Enter the headcount.";
  else if (!/^\d+$/.test(h) || Number(h) > 100000) errors.headcount = "Enter a whole number from 0 to 100,000.";
  return errors;
}

/** The request body for a valid draft. */
export function dailyMealBody(draft: DailyMealDraft) {
  return { meal_date: draft.meal_date, meal_type: draft.meal_type, menu_item: draft.menu_item.replace(/\s+/g, " ").trim(),
    headcount: Number(draft.headcount.trim()) };
}
