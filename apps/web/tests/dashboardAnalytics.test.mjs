// Unit tests for the 7 Dec 2026 dashboard analytics and organisation
// analytics helpers: global periods, rates and shares, comparison labels,
// and the per-campus monthly series. Run with: npm test

import { test } from "node:test";
import assert from "node:assert/strict";

import { periodDates } from "../src/lib/operationsData.ts";
import { DASHBOARD_PERIODS } from "../src/lib/simple.ts";
import { MEAL_COLOR, anyValue, completionRate, previousLabel, share } from "../src/lib/dashboardCharts.ts";
import { monthLabel, monthsBetween, seriesByCampus } from "../src/lib/platformAnalytics.ts";

const TODAY = new Date(2026, 11, 7); // 7 Dec 2026

test("the dashboard offers the seven global periods, in order", () => {
  assert.deepEqual(DASHBOARD_PERIODS.map((p) => p.value),
    ["today", "last_7_days", "last_30_days", "last_3_months", "last_6_months", "this_year", "custom"]);
});

test("periodDates: last 6 months and this year start on the first of the month", () => {
  assert.deepEqual(periodDates({ period: "last_6_months" }, TODAY), { date_from: "2026-07-01", date_to: "2026-12-07" });
  assert.deepEqual(periodDates({ period: "this_year" }, TODAY), { date_from: "2026-01-01", date_to: "2026-12-07" });
  assert.deepEqual(periodDates({ period: "last_6_months" }, new Date(2026, 2, 15)), { date_from: "2025-10-01", date_to: "2026-03-15" });
  assert.equal(periodDates({ period: "custom", date_from: "2026-12-07", date_to: "2026-12-01" }, TODAY), null);
});

test("completion rate is null with nothing to rate; shares round to whole percent", () => {
  assert.equal(completionRate(0, 0), null);
  assert.equal(completionRate(3, 1), 75);
  assert.equal(completionRate(1, 2), 33);
  assert.equal(share(1, 3), 33);
  assert.equal(share(5, 0), 0);
});

test("anyValue only draws a chart with something above zero", () => {
  assert.equal(anyValue([{ values: [0, null] }, { values: [0] }]), false);
  assert.equal(anyValue([{ values: [0, 2] }]), true);
  assert.equal(anyValue([]), false);
});

test("previousLabel names the comparison period by its length", () => {
  assert.equal(previousLabel("2026-12-07", "2026-12-07"), "previous day");
  assert.equal(previousLabel("2026-11-01", "2026-11-30"), "previous 30 days");
});

test("each meal keeps a fixed, distinct colour", () => {
  assert.equal(new Set(Object.values(MEAL_COLOR)).size, 5);
});

test("monthsBetween spans years, inclusive; monthLabel reads naturally", () => {
  assert.deepEqual(monthsBetween("2026-11-15", "2027-02-01"), ["2026-11", "2026-12", "2027-01", "2027-02"]);
  assert.deepEqual(monthsBetween("2026-12-01", "2026-12-31"), ["2026-12"]);
  assert.equal(monthLabel("2026-07"), "Jul 2026");
});

test("seriesByCampus: every month present, campuses keep colour by name, extras fold into Other", () => {
  const campuses = [{ id: 2, name: "North" }, { id: 1, name: "Hill" }];
  const out = seriesByCampus(campuses, [{ campus_id: 2, month: "2026-11", headcount: 40 }, { campus_id: 1, month: "2026-11", headcount: 10 }],
    ["2026-10", "2026-11"], 8);
  assert.deepEqual(out.series.map((s) => s.label), ["Hill", "North"]);
  assert.deepEqual(out.data.map((d) => d.values), [[0, 0], [10, 40]]);
  assert.equal(out.any, true);

  const many = Array.from({ length: 4 }, (_, i) => ({ id: i + 1, name: `C${i + 1}` }));
  const folded = seriesByCampus(many, [{ campus_id: 4, month: "2026-11", headcount: 5 }, { campus_id: 3, month: "2026-11", headcount: 2 }],
    ["2026-11"], 3);
  assert.deepEqual(folded.series.map((s) => s.label), ["C1", "C2", "Other campuses"]);
  assert.deepEqual(folded.data[0].values, [0, 0, 7]);
  assert.equal(seriesByCampus(campuses, [], ["2026-11"], 8).any, false);
});
