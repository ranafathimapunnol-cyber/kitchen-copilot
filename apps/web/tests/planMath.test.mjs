// Unit tests for the portion-standard figures (Stage 6). Meal plans and their
// requirement calculations were removed on 4 Dec 2026. Run with: npm test

import { test } from "node:test";
import assert from "node:assert/strict";

import * as planMath from "../src/lib/planMath.ts";

const { milliText, perPersonError, toMilli } = planMath;

test("quantities are exact thousandths", () => {
  assert.equal(toMilli("67.5"), 67500n);
  assert.equal(toMilli("0.001"), 1n);
  assert.equal(toMilli("1.2345"), null);
  assert.equal(toMilli("abc"), null);
  assert.equal(milliText(67500n), "67.5");
  assert.equal(milliText(-1500n), "−1.5");
});

test("per-person quantities are validated", () => {
  assert.equal(perPersonError("0.150"), undefined);
  assert.ok(perPersonError("0"));
  assert.ok(perPersonError("1.2345"));
  assert.ok(perPersonError(""));
});

test("meal-plan calculations are gone", () => {
  for (const name of ["required", "convert", "gap", "lineFigures", "headcountError", "overrideErrors"]) {
    assert.equal(name in planMath, false, name);
  }
});
