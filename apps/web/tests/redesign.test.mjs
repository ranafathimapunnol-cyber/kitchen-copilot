// Unit tests for the 7 Dec 2026 redesign helpers: report sorting, consumption
// meals and edit stock, the "Other" alert-rule data source, and logo checks.
// Run with: npm test

import { test } from "node:test";
import assert from "node:assert/strict";

import { REPORT_GROUPS, sortRows } from "../src/lib/reportsWorkspace.ts";
import { CONSUMPTION_MEALS, availableForEdit, consumptionMealLabel } from "../src/lib/simple.ts";
import { OTHER_SOURCE, draftFromRule, draftProblem, emptyDraft, isOther, rulePayload, stepProblem } from "../src/lib/automation.ts";
import { logoProblem } from "../src/lib/platform.ts";

const COLUMNS = [{ key: "item", kind: "text" }, { key: "qty", kind: "qty" }, { key: "date", kind: "date" }];
const ROWS = [
  { item: "Onion", qty: "10", date: "2026-12-02" },
  { item: "atta", qty: "2.5", date: "2026-12-01" },
  { item: "Milk", qty: null, date: "2026-12-03" },
  { item: "Item 10", qty: "100", date: "" },
  { item: "Item 9", qty: "9", date: "2026-11-30" },
];

test("report categories are the eight the owner asked for, in order", () => {
  assert.deepEqual([...REPORT_GROUPS], ["Inventory", "Purchases", "Consumption", "Food waste", "Headcount", "Bills & payments", "Tasks", "Alerts & hygiene"]);
});

test("sortRows: numbers numerically, text naturally and case-blind, empty cells last, input untouched", () => {
  const before = JSON.stringify(ROWS);
  assert.deepEqual(sortRows(ROWS, { key: "qty", dir: "asc" }, COLUMNS).map((r) => r.qty), ["2.5", "9", "10", "100", null]);
  assert.deepEqual(sortRows(ROWS, { key: "qty", dir: "desc" }, COLUMNS).map((r) => r.qty), ["100", "10", "9", "2.5", null]);
  assert.deepEqual(sortRows(ROWS, { key: "item", dir: "asc" }, COLUMNS).map((r) => r.item), ["atta", "Item 9", "Item 10", "Milk", "Onion"]);
  assert.deepEqual(sortRows(ROWS, { key: "date", dir: "desc" }, COLUMNS).map((r) => r.date), ["2026-12-03", "2026-12-02", "2026-12-01", "2026-11-30", ""]);
  assert.equal(sortRows(ROWS, null, COLUMNS), ROWS);
  assert.equal(JSON.stringify(ROWS), before);
});

test("consumption meals: the five occasions, labels for old values", () => {
  assert.deepEqual(CONSUMPTION_MEALS.map((m) => m.label), ["Breakfast", "Lunch", "Evening snack", "Dinner", "Other"]);
  assert.equal(consumptionMealLabel("SNACK"), "Evening snack");
  assert.equal(consumptionMealLabel("BRUNCH"), "Brunch");
  assert.equal(consumptionMealLabel(null), "—");
});

test("availableForEdit adds back what the record took, without float drift", () => {
  assert.equal(availableForEdit("1.1", "2.2"), "3.3");
  assert.equal(availableForEdit("0", "0.75"), "0.75");
  assert.equal(availableForEdit("5", undefined), "5");
  assert.equal(availableForEdit("", ""), "0");
});

test("an Other alert rule needs a name, skips scope and conditions, and sends no conditions", () => {
  const d = { ...emptyDraft(), name: "Gas deliveries", data_source: OTHER_SOURCE, other_source: " " };
  assert.ok(isOther(d));
  assert.match(stepProblem("source", d, undefined), /Name the other data source/);
  d.other_source = "  Gas   cylinder deliveries ";
  assert.equal(stepProblem("source", d, undefined), null);
  assert.equal(stepProblem("scope", d, undefined), null);
  assert.equal(stepProblem("conditions", d, undefined), null);
  assert.equal(draftProblem(d, undefined)?.step, "actions");
  assert.match(stepProblem("source", { ...d, other_source: "x".repeat(101) }, undefined), /at most 100/);

  const body = rulePayload(d, undefined);
  assert.equal(body.data_source, "OTHER");
  assert.equal(body.other_source, "Gas cylinder deliveries");
  assert.deepEqual(body.conditions, { logic: "AND", groups: [] });
  assert.equal(body.window_days, null);
  assert.equal(body.item_id, null);
});

test("an ordinary rule sends no other_source, and a saved Other rule reloads with its name", () => {
  const ordinary = rulePayload({ ...emptyDraft(), name: "x", data_source: "INVENTORY" }, undefined);
  assert.equal(ordinary.other_source, null);

  const saved = {
    id: 1, name: "Gas", description: null, data_source: "OTHER", source_label: "Other: Gas", other_source: "Gas",
    conditions: { logic: "AND", groups: [] }, condition_text: "Not checked automatically", scope: {}, window_days: null,
    schedule_minutes: 60, cooldown_minutes: 0, severity: "MEDIUM", notify_recovery: false, actions: [], is_enabled: false,
    version: 1, created_by: null, updated_by: null, created_at: "", updated_at: "", last_evaluated_at: null,
    next_evaluation_at: null, last_status: null, last_error: null, open_alerts: 0, can_edit: true,
  };
  const draft = draftFromRule(saved);
  assert.equal(draft.other_source, "Gas");
  assert.equal(draft.data_source, "OTHER");
  // Switching it to a real source later still has a condition row to fill in.
  assert.equal(draft.groups.length, 1);
});

test("logoProblem accepts PNG, JPEG and WebP up to 5 MB only", () => {
  assert.equal(logoProblem({ type: "image/png", size: 1024 }), null);
  assert.equal(logoProblem({ type: "image/webp", size: 5 * 1024 * 1024 }), null);
  assert.match(logoProblem({ type: "image/gif", size: 10 }), /PNG, JPEG or WebP/);
  assert.match(logoProblem({ type: "image/svg+xml", size: 10 }), /PNG, JPEG or WebP/);
  assert.match(logoProblem({ type: "image/jpeg", size: 5 * 1024 * 1024 + 1 }), /larger than 5 MB/);
  assert.match(logoProblem({ type: "image/png", size: 0 }), /empty/);
});
