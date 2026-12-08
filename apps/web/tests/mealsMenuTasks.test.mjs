// Unit tests for the Weekly Menu grid, the Daily Meals form, the Tasks folder
// and the navigation changes of 3 Dec 2026. Run with: npm test

import { test } from "node:test";
import assert from "node:assert/strict";

import { canAccessPath } from "../src/lib/auth/permissions.ts";
import { checkDailyMeal, dailyMealBody } from "../src/lib/dailyMeals.ts";
import { NAV_GROUPS, visibleNavGroups } from "../src/lib/navigation.ts";
import { MEAL_TYPES, mealLabel } from "../src/lib/simple.ts";
import { newTaskMessage, notificationSource, taskBadge } from "../src/lib/tasks.ts";
import {
  SESSION_ROWS, WEEK_DAYS, addDays, cellKey, dayLabel, menuGrid, weekDates, weekLabel, weekStart,
} from "../src/lib/weeklyMenu.ts";

const labels = (role, perms) => visibleNavGroups(role, perms, canAccessPath).flatMap((g) => g.items.map((i) => `${g.label}/${i.label}`));

test("the week runs Monday to Sunday, whatever day is chosen", () => {
  assert.deepEqual(WEEK_DAYS, ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]);
  assert.equal(weekStart("2026-12-03"), "2026-11-30");   // Thursday
  assert.equal(weekStart("2026-11-30"), "2026-11-30");   // Monday
  assert.equal(weekStart("2026-12-06"), "2026-11-30");   // Sunday
  assert.deepEqual(weekDates("2026-12-28"), ["2026-12-28", "2026-12-29", "2026-12-30", "2026-12-31", "2027-01-01", "2027-01-02", "2027-01-03"]);
  assert.equal(addDays("2026-03-01", -1), "2026-02-28");
  assert.equal(weekLabel("2026-11-30"), "30 Nov – 6 Dec 2026");
  assert.equal(weekLabel("2026-12-07"), "7 – 13 Dec 2026");
  assert.equal(dayLabel("2026-12-03"), "3 Dec");
});

test("the rows are Breakfast, Lunch, Snacks and Dinner", () => {
  assert.deepEqual(SESSION_ROWS.map((r) => r.label), ["Breakfast", "Lunch", "Snacks", "Dinner"]);
  assert.equal(mealLabel("SNACK"), "Snacks");
  assert.deepEqual(MEAL_TYPES.map((m) => m.label), ["Breakfast", "Lunch", "Snacks", "Dinner"]);
});

test("menus land in their day and session cell; other weeks are left out", () => {
  const m = (id, menu_date, meal_type) => ({ id, menu_date, meal_type, items: [`item ${id}`], description: null,
    created_by_name: null, created_at: "", updated_at: "" });
  const dates = weekDates("2026-11-30");
  const grid = menuGrid([m(1, "2026-12-03", "LUNCH"), m(2, "2026-12-06", "SNACK"), m(3, "2026-12-07", "LUNCH"),
    m(4, "2026-12-03", "LUNCH")], dates);
  assert.equal(grid.size, 2);
  assert.equal(grid.get(cellKey("2026-12-03", "LUNCH")).id, 1);       // the first one is kept
  assert.equal(grid.get(cellKey("2026-12-06", "SNACK")).id, 2);
  assert.equal(grid.get(cellKey("2026-12-07", "LUNCH")), undefined);
});

test("a daily meal needs a date up to today, a session, an item and a whole-number headcount", () => {
  const ok = { meal_date: "2026-12-03", meal_type: "LUNCH", menu_item: "Veg Biryani", headcount: "310" };
  assert.deepEqual(checkDailyMeal(ok, "2026-12-03"), {});
  assert.deepEqual(Object.keys(checkDailyMeal({ meal_date: "", meal_type: "", menu_item: " ", headcount: "" }, "2026-12-03")).sort(),
    ["headcount", "meal_date", "meal_type", "menu_item"]);
  assert.ok(checkDailyMeal({ ...ok, meal_date: "2026-12-04" }, "2026-12-03").meal_date);
  for (const bad of ["-1", "2.5", "abc", "100001"]) assert.ok(checkDailyMeal({ ...ok, headcount: bad }, "2026-12-03").headcount, bad);
  assert.deepEqual(checkDailyMeal({ ...ok, headcount: "0" }, "2026-12-03"), {});
  assert.deepEqual(dailyMealBody({ ...ok, menu_item: "  Veg   Biryani " }),
    { meal_date: "2026-12-03", meal_type: "LUNCH", menu_item: "Veg Biryani", headcount: 310 });
});

test("the task banner and sidebar count follow the tasks awaiting acknowledgement", () => {
  assert.equal(taskBadge(null), 0);
  assert.equal(newTaskMessage(null), null);
  const none = { active: 2, unacknowledged: 0, overdue: 0, latest: [] };
  assert.equal(taskBadge(none), 0);
  assert.equal(newTaskMessage(none), null);
  const one = { active: 1, unacknowledged: 1, overdue: 0, latest: [{ id: 7, title: "Count rice", created_by_name: "Asha", due_date: null }] };
  assert.equal(taskBadge(one), 1);
  assert.equal(newTaskMessage(one), "A task assigned to you by Asha is waiting for your acknowledgement: Count rice");
  assert.equal(newTaskMessage({ ...one, unacknowledged: 3 }), "3 tasks assigned to you are waiting for your acknowledgement.");
  // Older tasks awaiting acknowledgement are never called new.
  assert.equal(/\bnew\b/i.test(newTaskMessage({ ...one, unacknowledged: 2 })), false);
});

test("Task is a section for every campus role; Meal Records and Weekly Menu are under Menu", () => {
  for (const role of ["ADMIN", "KITCHEN_MANAGER", "STAFF"]) {
    assert.equal(canAccessPath(role, "/dashboard/tasks", []), true, role);
    assert.ok(labels(role, []).includes("Task/Assigned Tasks"), role);
  }
  // System tasks are Admin and Kitchen Manager work.
  assert.equal(canAccessPath("STAFF", "/dashboard/system-tasks", ["task.read", "task.update"]), false);
  assert.equal(canAccessPath("KITCHEN_MANAGER", "/dashboard/system-tasks", []), true);
  assert.equal(canAccessPath("SUPER_ADMIN", "/dashboard/tasks", []), false);
  assert.ok(NAV_GROUPS.findIndex((g) => g.label === "Task") === 2, "Task follows Dashboard and Kitchen Copilot");
  assert.ok(labels("ADMIN", []).includes("Menu/Weekly Menu"));
  assert.ok(labels("ADMIN", []).includes("Menu/Meal Records"));
  assert.ok(labels("KITCHEN_MANAGER", ["meal.read", "meal.create", "menu.read"]).includes("Menu/Meal Records"));
  // STAFF reach Daily Meals with a meal code only.
  assert.equal(canAccessPath("STAFF", "/dashboard/daily-meals", []), false);
  assert.equal(canAccessPath("STAFF", "/dashboard/daily-meals", ["meal.create"]), true);
  assert.equal(canAccessPath("STAFF", "/dashboard/daily-meals", ["meal.read"]), true);
  const staff = labels("STAFF", ["meal.create"]);
  assert.ok(staff.includes("Task/Assigned Tasks") && staff.includes("Menu/Meal Records"));
  assert.equal(canAccessPath("STAFF", "/dashboard/headcount", ["meal.create"]), false);   // ADMIN and KITCHEN_MANAGER
});

test("Headcounts is under Menu for Admin and Kitchen Manager only, on the existing Headcount page", () => {
  const menu = NAV_GROUPS.find((g) => g.label === "Menu");
  assert.deepEqual(menu.items.filter((i) => i.label === "Headcounts").map((i) => i.href), ["/dashboard/headcount"]);
  assert.equal(NAV_GROUPS.flatMap((g) => g.items).filter((i) => i.href === "/dashboard/headcount").length, 1);
  assert.ok(labels("ADMIN", []).includes("Menu/Headcounts"));
  assert.ok(labels("KITCHEN_MANAGER", ["meal.read"]).includes("Menu/Headcounts"));
  assert.equal(labels("STAFF", ["meal.read", "meal.create", "menu.read"]).includes("Menu/Headcounts"), false);
  assert.ok(labels("STAFF", ["meal.read", "meal.create", "menu.read"]).includes("Menu/Meal Records"));    // other Menu tabs stay
});

test("no feedback screen or label remains in the menu", () => {
  const all = NAV_GROUPS.flatMap((g) => g.items.map((i) => `${i.label} ${i.href}`)).join(" ").toLowerCase();
  assert.equal(all.includes("feedback"), false);
});

test("the bell reads own task notifications when notification.read is missing", () => {
  assert.deepEqual(notificationSource(true, true), { base: "/api/notifications", canMarkRead: true });
  assert.deepEqual(notificationSource(true, false), { base: "/api/notifications", canMarkRead: false });
  assert.deepEqual(notificationSource(false, false), { base: "/api/tasks/notifications", canMarkRead: true });
});
