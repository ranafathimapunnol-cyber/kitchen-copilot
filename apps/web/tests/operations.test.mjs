// Unit tests for the dashboard, analysis and section helpers of 4 Dec 2026.
// Run with: npm test

import { test } from "node:test";
import assert from "node:assert/strict";

import { canAccessPath } from "../src/lib/auth/permissions.ts";
import { NAV_GROUPS, sectionHref, visibleNavGroups } from "../src/lib/navigation.ts";
import { hasValues, inr, periodDates, periodLabel, periodTitle } from "../src/lib/operationsData.ts";
import { sessionKeyOf } from "../src/lib/weeklyMenu.ts";

const day = new Date(2026, 11, 4); // 4 Dec 2026

test("period filters become the dates the API expects", () => {
  assert.deepEqual(periodDates({ period: "this_month", date_from: "", date_to: "" }, day), { date_from: "2026-12-01", date_to: "2026-12-04" });
  assert.deepEqual(periodDates({ period: "last_month", date_from: "", date_to: "" }, day), { date_from: "2026-11-01", date_to: "2026-11-30" });
  assert.deepEqual(periodDates({ period: "last_7_days", date_from: "", date_to: "" }, day), { date_from: "2026-11-28", date_to: "2026-12-04" });
  assert.deepEqual(periodDates({ period: "last_3_months", date_from: "", date_to: "" }, day), { date_from: "2026-10-01", date_to: "2026-12-04" });
  assert.deepEqual(periodDates({ period: "custom", date_from: "2026-01-05", date_to: "2026-02-01" }, day), { date_from: "2026-01-05", date_to: "2026-02-01" });
  assert.equal(periodDates({ period: "custom", date_from: "2026-02-01", date_to: "2026-01-05" }, day), null);   // reversed
  assert.equal(periodDates({ period: "custom", date_from: "", date_to: "" }, day), null);
});

test("chart axes and tooltips name days and months", () => {
  assert.equal(periodLabel("2026-12-03", "day"), "3 Dec");
  assert.equal(periodLabel("2026-12", "month"), "Dec 26");
  assert.equal(periodTitle("2026-12-03", "day"), "3 Dec 2026");
  assert.equal(periodTitle("2026-12", "month"), "December 2026");
});

test("money uses Indian grouping and compact axis ticks", () => {
  assert.equal(inr(1234567), "₹12,34,567");
  assert.equal(inr("740.5"), "₹741");
  assert.equal(inr(950, true), "₹950");
  assert.equal(inr(12500, true), "₹13k");
  assert.equal(inr(250000, true), "₹2.5L");
  assert.equal(inr(31000000, true), "₹3.1Cr");
  assert.equal(hasValues(["0.00", "0"]), false);
  assert.equal(hasValues(["0.00", "12.50"]), true);
});

test("campus session names map to the four sessions", () => {
  assert.equal(sessionKeyOf("Breakfast"), "BREAKFAST");
  assert.equal(sessionKeyOf(" evening  snack "), "SNACK");
  assert.equal(sessionKeyOf("Snacks"), "SNACK");
  assert.equal(sessionKeyOf("Dinner"), "DINNER");
  assert.equal(sessionKeyOf("early morning"), null);
  assert.equal(sessionKeyOf(null), null);
});

test("a section opens its first page the viewer may use", () => {
  const km = visibleNavGroups("KITCHEN_MANAGER", ["inventory.read", "purchase_bill.read", "meal.read"], canAccessPath);
  const analysis = km.find((g) => g.label === "Analysis");
  assert.equal(sectionHref(analysis), "/dashboard/analysis/headcount");
  const staff = visibleNavGroups("STAFF", ["purchase_bill.read"], canAccessPath);
  assert.equal(sectionHref(staff.find((g) => g.label === "Analysis")), "/dashboard/analysis/purchases");
  assert.equal(sectionHref(staff.find((g) => g.label === "Inventory")), "/dashboard/purchases");
  // Every page in the menu is a real address with its own access rule.
  for (const g of NAV_GROUPS) for (const i of g.items) assert.equal(canAccessPath("ADMIN", i.href, []), true, i.href);
});

test("new pages need the codes of the data they show", () => {
  assert.equal(canAccessPath("STAFF", "/dashboard/operational-alerts", []), false);
  assert.equal(canAccessPath("STAFF", "/dashboard/operational-alerts", ["alert.read"]), true);
  assert.equal(canAccessPath("STAFF", "/dashboard/analysis/purchases", ["inventory.read"]), false);
  assert.equal(canAccessPath("STAFF", "/dashboard/daily-menu", ["menu.read"]), true);
  for (const path of ["/dashboard/admin/campus", "/dashboard/admin/erp", "/dashboard/admin/system"]) {
    assert.equal(canAccessPath("KITCHEN_MANAGER", path, ["audit.read"]), false, path);
    assert.equal(canAccessPath("ADMIN", path, []), true, path);
  }
});
