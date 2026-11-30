// Unit tests for the simplified screens (navigation redesign, 30 Nov 2026):
// page access, the sidebar folders and the form helpers. Run with: npm test

import { test } from "node:test";
import assert from "node:assert/strict";

import { canAccessPath } from "../src/lib/auth/permissions.ts";
import { NAV_GROUPS } from "../src/lib/navigation.ts";
import { can, lineTotal, menuLines, periodQuery, plainQty } from "../src/lib/simple.ts";

test("the sidebar shows only the requested folders and pages", () => {
  const folders = Object.fromEntries(NAV_GROUPS.map((g) => [g.label, g.items.map((i) => i.label)]));
  assert.deepEqual(folders.Inventory, ["Items", "Categories", "Suppliers", "Stock Balances"]);
  assert.deepEqual(folders.Purchases, ["Purchases"]);
  assert.deepEqual(folders.Menu, ["Menus"]);
  assert.deepEqual(folders.Consumption, ["Single Item Consumption", "Bulk Consumption"]);
  assert.deepEqual(folders.Analysis, ["Cost Tracking", "Price Analysis"]);
  const hrefs = NAV_GROUPS.flatMap((g) => g.items.map((i) => i.href));
  for (const gone of ["/dashboard/units", "/dashboard/unit-conversions", "/dashboard/opening-stock", "/dashboard/stock-counts",
    "/dashboard/stock-adjustments", "/dashboard/stock-movements", "/dashboard/purchase-orders", "/dashboard/supplier-bills",
    "/dashboard/receipts", "/dashboard/supplier-payments", "/dashboard/supplier-balances", "/dashboard/purchase-payment-report",
    "/dashboard/meal-sessions", "/dashboard/meal-plans"]) {
    assert.equal(hrefs.includes(gone), false, gone);
  }
});

test("the new pages follow the same codes as the detailed ones", () => {
  const cases = [
    ["/dashboard/supplier-directory", "inventory.read"],
    ["/dashboard/purchases", "purchase_bill.read"],
    ["/dashboard/menu", "menu.read"],
    ["/dashboard/consumption/single", "consumption.create"],
    ["/dashboard/consumption/bulk", "consumption.create"],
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
