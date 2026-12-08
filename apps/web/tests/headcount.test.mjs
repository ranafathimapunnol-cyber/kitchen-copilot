// Unit tests for the Headcount page and the mock ERP headcount in the meal
// form (1 Dec 2026). Run with: npm test

import { test } from "node:test";
import assert from "node:assert/strict";

import {
  MEAL_SESSION_CHOICES, MOCK_LABEL, MOCK_REMARK, isMealSessionKey, mockFieldsUnchanged, remarksWithMockNote, sumCounts,
} from "../src/lib/meals.ts";

const mock = { source: "MOCK", label: MOCK_LABEL, meal_date: "2026-12-01", meal_session_id: 3, meal_session_name: "Lunch",
  expected_students: 412, expected_staff: 31, expected_guests: 7, expected_total: 450 };

test("the mock label is the agreed wording", () => {
  assert.equal(MOCK_LABEL, "Mock ERP data — demonstration only");
});

test("counts still equal to the mock values are flagged until edited", () => {
  assert.deepEqual(mockFieldsUnchanged(null, ["412", "31", "7"]), [false, false, false]);
  assert.deepEqual(mockFieldsUnchanged(mock, ["412", "31", "7"]), [true, true, true]);
  assert.deepEqual(mockFieldsUnchanged(mock, ["400", "31", "9"]), [false, true, false]);
  assert.deepEqual(mockFieldsUnchanged(mock, ["", " ", "0"]), [false, false, false]);
});

test("saved remarks say when counts came from mock data, once", () => {
  assert.equal(remarksWithMockNote("", false), null);
  assert.equal(remarksWithMockNote("  Exam week ", false), "Exam week");
  assert.equal(remarksWithMockNote("", true), MOCK_REMARK);
  assert.equal(remarksWithMockNote("Exam week", true), `Exam week · ${MOCK_REMARK}`);
  assert.equal(remarksWithMockNote(`Exam week · ${MOCK_REMARK}`, true), `Exam week · ${MOCK_REMARK}`);
  assert.ok(remarksWithMockNote("x".repeat(600), true).length <= 500);
});

test("page totals add counts and stay empty when any meal is not counted", () => {
  assert.equal(sumCounts([300, 24, 0]), 324);
  assert.equal(sumCounts([]), 0);
  assert.equal(sumCounts([300, null]), null);
});

test("the meal session dropdown offers exactly the four fixed sessions, in order", () => {
  assert.deepEqual(MEAL_SESSION_CHOICES.map((c) => c.label), ["Breakfast", "Lunch", "Snacks", "Dinner"]);
  assert.deepEqual(MEAL_SESSION_CHOICES.map((c) => c.value), ["BREAKFAST", "LUNCH", "SNACKS", "DINNER"]);
});

test("only the four backend values are accepted as a selection", () => {
  for (const c of MEAL_SESSION_CHOICES) assert.ok(isMealSessionKey(c.value));
  for (const bad of ["", "lunch", "Lunch", "SNACK", "SUPPER", "3"]) assert.equal(isMealSessionKey(bad), false);
});
