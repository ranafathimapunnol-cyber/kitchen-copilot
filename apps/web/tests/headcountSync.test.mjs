// Unit tests for automatic headcount from the campus headcount API
// (5 Dec 2026). Run with: npm test

import { test } from "node:test";
import assert from "node:assert/strict";

import {
  HEADCOUNT_REFRESH_MS, SOURCE_LABELS, SOURCE_TONES, erpCampusOf, runNoteOf, syncAge, syncProblem,
} from "../src/lib/headcountSync.ts";

const run = (over = {}) => ({ status: "SUCCEEDED", started_at: "2026-12-05T03:00:00Z", finished_at: "2026-12-05T03:00:01Z",
  received: 4, applied: 3, skipped: 1, note: "1 kept as entered by a person; 0 invalid record(s) skipped. ERP campus: ZAITOON-PAYYANUR.",
  error: null, ...over });
const overview = (state, last_run = null) => ({ campus: { id: 1, name: "North", code: "N" }, meal_date: "2026-12-05",
  integration: { state, label: "", enabled: state === "READY", last_sync_at: null, last_sync_status: null }, last_run, sessions: [] });

test("the page refreshes every five minutes, no more than the API allows", () => {
  assert.equal(HEADCOUNT_REFRESH_MS, 300000);
  assert.ok(HEADCOUNT_REFRESH_MS >= 60000);            // the API syncs at most once a minute
});

test("every source has a label and a tone", () => {
  for (const s of ["API", "EDITED", "MANUAL"]) {
    assert.ok(SOURCE_LABELS[s]);
    assert.ok(SOURCE_TONES[s]);
  }
});

test("the ERP campus and the rest of the note are shown separately", () => {
  assert.equal(erpCampusOf(run()), "ZAITOON-PAYYANUR");
  assert.equal(runNoteOf(run()), "1 kept as entered by a person; 0 invalid record(s) skipped.");
  assert.equal(erpCampusOf(run({ note: "ERP campus: Z. Payyanur." })), "Z. Payyanur");
  assert.equal(runNoteOf(run({ note: "ERP campus: Z. Payyanur." })), null);
  assert.equal(erpCampusOf(null), null);
  assert.equal(erpCampusOf(run({ note: null })), null);
});

test("last sync age reads naturally", () => {
  const now = Date.parse("2026-12-05T10:00:00Z");
  assert.equal(syncAge(null, now), null);
  assert.equal(syncAge("nonsense", now), null);
  assert.equal(syncAge("2026-12-05T09:59:40Z", now), "just now");
  assert.equal(syncAge("2026-12-05T09:56:00Z", now), "4 min ago");
  assert.equal(syncAge("2026-12-05T07:00:00Z", now), "3 h ago");
  assert.equal(syncAge("2026-12-01T10:00:00Z", now), "4 days ago");
  assert.equal(syncAge("2026-12-05T10:05:00Z", now), "just now");   // clock skew never shows negative
});

test("a failed last run is reported only when the API is connected", () => {
  assert.equal(syncProblem(null), null);
  assert.equal(syncProblem(overview("NOT_CONFIGURED", run({ status: "FAILED", error: "x" }))), null);
  assert.equal(syncProblem(overview("READY", run())), null);
  assert.equal(syncProblem(overview("READY", run({ status: "FAILED", note: null, error: "HTTP 500" }))), "HTTP 500");
  assert.match(syncProblem(overview("READY", run({ status: "FAILED", error: null }))), /did not complete/);
});
