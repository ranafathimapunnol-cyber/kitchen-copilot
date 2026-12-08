// Platform Super Admin detail pages (8 Dec 2026): Campus Details keeps only
// the campus images, information/status and Campus Admin management; the
// organisation page lists its campuses without activity analytics.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const read = (path) => readFileSync(new URL(`../src/app/platform/(console)/${path}`, import.meta.url), "utf8");
const campus = read("campuses/[id]/view.tsx");
const organisation = read("organizations/[id]/view.tsx");

const ANALYTICS = ["PeriodFilter", "<Kpi", "OrganizationActivity", "BarList", "monthToDate", "c.activity", "c.operations",
  "People served", "Campus activity", "Open tasks", "consumption", "waste", "Last activity", "c.alerts"];

test("Campus Details shows no activity analytics", () => {
  for (const marker of ANALYTICS) assert.ok(!campus.includes(marker), `campus page still contains ${marker}`);
});

test("Campus Details keeps images, information, status and Campus Admin management", () => {
  for (const kept of ["CampusMediaSection", 'title="Details"', "ActiveBadge", "Edit details", "Deactivate",
    'title="Campus Admin"', "Invite campus Admin", "Replace Admin", "/admins/replace", "/admins`"]) {
    assert.ok(campus.includes(kept), `campus page lost ${kept}`);
  }
  // Only Admin accounts are listed, not every campus user.
  assert.match(campus, /role === "ADMIN"/);
});

test("the organisation page lists its campuses without analytics", () => {
  for (const marker of ["PeriodFilter", "OrganizationActivity", "<Kpi", "BarList", "monthToDate"]) {
    assert.ok(!organisation.includes(marker), `organisation page still contains ${marker}`);
  }
  assert.ok(organisation.includes("BrandCard") && organisation.includes("/platform/campuses/${c.id}"));
});
