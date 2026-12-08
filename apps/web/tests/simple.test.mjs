// Unit tests for the simplified screens (navigation redesign, 30 Nov 2026):
// page access, the sidebar folders and the form helpers. Run with: npm test

import { test } from "node:test";
import assert from "node:assert/strict";

import { canAccessPath } from "../src/lib/auth/permissions.ts";
import { NAV_GROUPS, visibleNavGroups as menuFor } from "../src/lib/navigation.ts";
const visibleNavGroups = (role, permissions) => menuFor(role, permissions, canAccessPath);
import { can, lineTotal, menuLines, periodQuery, plainQty } from "../src/lib/simple.ts";

test("the sidebar has exactly the ten requested sections with their pages", () => {
  // 4 Dec 2026: ten top-level sections; every other page is a sub-page.
  assert.deepEqual(NAV_GROUPS.map((g) => g.label), ["Dashboard", "Kitchen Copilot", "Task", "Alert", "Inventory", "Menu", "Staff",
    "Analysis", "Report", "Administration"]);
  const folders = Object.fromEntries(NAV_GROUPS.map((g) => [g.label, g.items.map((i) => i.label)]));
  assert.deepEqual(folders.Inventory.slice(0, 4), ["Items", "Purchases", "Suppliers", "Stock Movements"]);
  assert.deepEqual(folders.Menu, ["Menu Items", "Daily Menu", "Weekly Menu", "Outsourced Food", "Meal Records", "Headcounts"]);
  assert.deepEqual(folders.Task, ["Assigned Tasks", "System Tasks", "Approvals"]);
  // Three alert sections (owner request 6 Dec 2026).
  assert.deepEqual(folders.Alert, ["Alerts", "Alert Rules", "Alert Actions"]);
  assert.deepEqual(folders.Staff, ["User Management", "Kitchen Staff"]);
  assert.deepEqual(folders.Administration, ["Campus Settings", "ERP Integration", "Audit Log", "System Settings", "User Accounts", "Account Security"]);
  for (const label of ["Headcount Trends", "Inventory Trends", "Purchase Analysis", "Food Cost", "Outsourced Food", "Consumption"]) {
    assert.ok(folders.Analysis.includes(label), label);
  }
  // Outsourced food and meal records belong to Menu, not Task.
  assert.ok(!folders.Task.some((l) => /Outsourced|Meal/.test(l)));
  const hrefs = NAV_GROUPS.flatMap((g) => g.items.map((i) => i.href));
  for (const gone of ["/dashboard/meal-plans", "/dashboard/units", "/dashboard/stock-counts", "/dashboard/purchase-orders",
    "/dashboard/supplier-bills", "/dashboard/receipts", "/dashboard/meal-sessions"]) {
    assert.equal(hrefs.includes(gone), false, gone);
  }
});

test("role navigation: Kitchen Manager has no Audit Log or Account Security in the menu", () => {
  const km = visibleNavGroups("KITCHEN_MANAGER", ["audit.read", "inventory.read", "menu.read", "purchase_bill.read",
    "consumption.create", "consumption.read", "waste_tracking.read", "copilot.read", "task.read", "meal.read", "outsourced_food.read",
    "alert.read", "alert_rule.read", "report.read"]);
  const labels = km.flatMap((g) => g.items.map((i) => i.label));
  for (const label of ["Dashboard", "Assigned Tasks", "System Tasks", "Kitchen Staff", "Alerts", "Alert Rules", "Alert Actions",
    "Weekly Menu", "Items", "Purchases", "Waste", "Stock Movements", "Kitchen Reports", "Food Cost", "Price Analysis", "Meal Records",
    "Headcounts"]) {
    assert.ok(labels.includes(label), label);
  }
  for (const label of ["Audit Log", "Account Security", "User Accounts", "User Management", "Campus Settings", "System Settings", "ERP Integration"]) {
    assert.equal(labels.includes(label), false, label);
  }
  assert.equal(km.some((g) => g.label === "Administration"), false);          // nothing left in it for a KM
  assert.equal(canAccessPath("KITCHEN_MANAGER", "/dashboard/account", []), true);
  const admin = visibleNavGroups("ADMIN", []);
  assert.equal(admin.length, 10);
  const adminLabels = admin.flatMap((g) => g.items.map((i) => i.label));
  for (const label of ["Audit Log", "Account Security", "User Management", "Campus Settings", "ERP Integration", "System Settings"]) {
    assert.ok(adminLabels.includes(label), label);
  }
  // STAFF never gain manager-only pages from the new navigation, whatever codes they hold.
  const staff = visibleNavGroups("STAFF", ["inventory.read", "audit.read", "report.read"]);
  const staffLabels = staff.flatMap((g) => g.items.map((i) => i.label));
  for (const label of ["Kitchen Staff", "User Management", "System Tasks", "Alerts", "Alert Actions", "Kitchen Reports", "Campus Settings"]) {
    assert.equal(staffLabels.includes(label), false, label);
  }
  assert.deepEqual(staff.map((g) => g.label), ["Dashboard", "Task", "Inventory", "Analysis", "Report"]);
});

test("the new pages follow the same codes as the detailed ones", () => {
  const cases = [
    ["/dashboard/supplier-directory", "inventory.read"],
    ["/dashboard/purchases", "purchase_bill.read"],
    ["/dashboard/menu", "menu.read"],
    ["/dashboard/consumption", "consumption.create"],
    ["/dashboard/waste", "waste_tracking.read"],
    ["/dashboard/ledger", "inventory.read"],
    ["/dashboard/inventory-reports", "inventory.read"],
    ["/dashboard/cost-tracking", "purchase_bill.read"],
    ["/dashboard/price-analysis", "purchase_bill.read"],
  ];
  for (const [path, code] of cases) {
    assert.equal(canAccessPath("STAFF", path, [code]), true, path);
    assert.equal(canAccessPath("STAFF", path, []), false, path);
    assert.equal(canAccessPath("ADMIN", path, []), true, path);
  }
  // "/dashboard/menu" must not open "/dashboard/menus" (or the reverse).
  assert.equal(canAccessPath("STAFF", "/dashboard/menus", ["menu.read"]), true);
  assert.equal(canAccessPath("STAFF", "/dashboard/menu", ["meal.read"]), false);
});

test("ADMIN holds every code; others need each one", () => {
  assert.equal(can("ADMIN", [], "consumption.create", "consumption.update"), true);
  assert.equal(can("STAFF", ["consumption.create"], "consumption.create", "consumption.update"), false);
  assert.equal(can("STAFF", ["consumption.create", "consumption.update"], "consumption.create", "consumption.update"), true);
});

test("line totals are rounded to paise and ignore incomplete input", () => {
  assert.equal(lineTotal("2.5", "40"), 100);
  assert.equal(lineTotal("0.333", "3"), 1);
  assert.equal(lineTotal("1.1", "1.1"), 1.21);
  assert.equal(lineTotal("", "10"), 0);
  assert.equal(lineTotal("-1", "10"), 0);
});

test("menu lines are trimmed, collapsed and de-duplicated", () => {
  assert.deepEqual(menuLines("  Chicken   biryani \n\nRaita\nraita\n Salad"), ["Chicken biryani", "Raita", "Salad"]);
  assert.deepEqual(menuLines("\n \n"), []);
});

test("period query sends dates only for a custom range", () => {
  assert.equal(periodQuery({ period: "this_month", date_from: "2026-11-01", date_to: "2026-11-30" }), "?period=this_month");
  assert.equal(periodQuery({ period: "custom", date_from: "2026-11-01", date_to: "2026-11-30" }),
    "?period=custom&date_from=2026-11-01&date_to=2026-11-30");
  assert.equal(plainQty("12.500"), "12.5");
});

test("snack is a meal type and hygiene compliance is passed over total", async () => {
  const { MEAL_TYPES } = await import("../src/lib/simple.ts");
  assert.deepEqual(MEAL_TYPES.map((m) => m.value), ["BREAKFAST", "LUNCH", "SNACK", "DINNER"]);
  const { compliance, conditionFields } = await import("../src/lib/ops.ts");
  assert.equal(compliance(2, 3), 66.7);
  assert.equal(compliance(0, 0), null);
  assert.equal(conditionFields("WASTE_LIMIT").measure, true);
  assert.equal(conditionFields("HYGIENE_FAIL").scopeStaff, true);
  assert.equal(conditionFields("OUT_OF_STOCK").threshold, false);
});

test("Kitchen Manager and Admin see Cost Tracking and Price Analysis; STAFF only with bill access", () => {
  const KM_CODES = ["inventory.read", "purchase_bill.read", "menu.read", "consumption.create"];
  for (const [role, codes] of [["ADMIN", []], ["KITCHEN_MANAGER", KM_CODES]]) {
    const labels = visibleNavGroups(role, codes).flatMap((g) => g.items.map((i) => i.label));
    assert.ok(labels.includes("Food Cost") && labels.includes("Price Analysis"), role);
    assert.equal(canAccessPath(role, "/dashboard/cost-tracking", codes), true, role);
    assert.equal(canAccessPath(role, "/dashboard/price-analysis", codes), true, role);
  }
  const staff = visibleNavGroups("STAFF", ["inventory.read"]).flatMap((g) => g.items.map((i) => i.label));
  assert.equal(staff.includes("Food Cost"), false);
});

test("category emoji comes from the name, then the items, then a folder", async () => {
  const { categoryEmoji } = await import("../src/lib/simple.ts");
  assert.equal(categoryEmoji("Dairy Products"), "🥛");
  assert.equal(categoryEmoji("Pulses"), "🫘");
  assert.equal(categoryEmoji("Misc", "🍯"), "🍯");
  assert.equal(categoryEmoji("Misc"), "🗂️");
});

test("alert rule form mirrors the API's validation", async () => {
  const { ruleProblem } = await import("../src/lib/ops.ts");
  const base = { name: "Rule", condition_type: "LOW_STOCK", threshold: "", period_days: "", waste_measure: "COST", scope: "",
    send_email: false, notify_in_app: true, notify_managers: true, recipient_user_ids: [] };
  assert.equal(ruleProblem(base), null);
  assert.match(ruleProblem({ ...base, name: " " }), /rule name/);
  assert.match(ruleProblem({ ...base, condition_type: "NEAR_EXPIRY", threshold: "2.5" }), /whole number/);
  assert.match(ruleProblem({ ...base, condition_type: "TASK_OVERDUE", threshold: "400" }), /whole number/);
  assert.equal(ruleProblem({ ...base, condition_type: "NEAR_EXPIRY", threshold: "365" }), null);
  assert.match(ruleProblem({ ...base, condition_type: "WASTE_LIMIT", threshold: "0" }), /above 0/);
  assert.match(ruleProblem({ ...base, condition_type: "WASTE_LIMIT", threshold: "5", waste_measure: "QUANTITY" }), /one item/);
  assert.equal(ruleProblem({ ...base, condition_type: "WASTE_LIMIT", threshold: "5", waste_measure: "QUANTITY", scope: "item:3" }), null);
  assert.match(ruleProblem({ ...base, condition_type: "HYGIENE_FAIL", period_days: "91" }), /1 to 90/);
  assert.match(ruleProblem({ ...base, send_email: true }), /receives the email/);
  assert.match(ruleProblem({ ...base, notify_managers: false }), /at least one recipient/);
  assert.equal(ruleProblem({ ...base, send_email: true, recipient_user_ids: [4] }), null);
});

test("Headcount page: ADMIN and KITCHEN_MANAGER only; STAFF never, whatever their meal codes", () => {
  assert.equal(canAccessPath("ADMIN", "/dashboard/headcount", []), true);
  assert.equal(canAccessPath("KITCHEN_MANAGER", "/dashboard/headcount", ["meal.read"]), true);
  assert.equal(canAccessPath("STAFF", "/dashboard/headcount", ["meal.read", "meal.create"]), false);
  const staff = visibleNavGroups("STAFF", ["meal.read"]).flatMap((g) => g.items.map((i) => i.label));
  assert.equal(staff.includes("Headcount"), false);
});
