// Alert, alert-rule and notification permissions in the frontend
// (1 Dec 2026, migration f6b2d8e4a1c9). Run with: npm test

import { test } from "node:test";
import assert from "node:assert/strict";

import { canAccessPath } from "../src/lib/auth/permissions.ts";
import { NAV_GROUPS, visibleNavGroups as menuFor } from "../src/lib/navigation.ts";
import { alertAccess } from "../src/lib/ops.ts";

const menu = (role, codes) => menuFor(role, codes, canAccessPath).flatMap((g) => g.items.map((i) => i.label));

test("ADMIN and KITCHEN_MANAGER keep every alert action", () => {
  for (const role of ["ADMIN", "KITCHEN_MANAGER"]) {
    const can = alertAccess(role, []);
    for (const [key, value] of Object.entries(can)) assert.equal(value, true, `${role} ${key}`);
    assert.equal(canAccessPath(role, "/dashboard/alert-actions", []), true);
  }
  assert.equal(canAccessPath("ADMIN", "/dashboard/alerts", []), true);
  assert.equal(canAccessPath("KITCHEN_MANAGER", "/dashboard/alerts", ["alert.read"]), true);
});

test("STAFF have nothing by default", () => {
  const can = alertAccess("STAFF", []);
  assert.ok(Object.values(can).every((v) => v === false));
  const labels = menu("STAFF", []);
  for (const l of ["Alerts", "Alert Rules", "Alert Actions"]) assert.equal(labels.includes(l), false, l);
});

test("each STAFF code unlocks only its own action", () => {
  const cases = {
    "alert.read": "viewAlerts", "alert.acknowledge": "acknowledge", "alert.resolve": "resolve",
    "alert_rule.read": "viewRules", "notification.read": "viewNotifications", "notification.update": "markRead",
  };
  for (const [code, key] of Object.entries(cases)) {
    const can = alertAccess("STAFF", [code]);
    for (const [k, v] of Object.entries(can)) assert.equal(v, k === key, `${code} -> ${k}`);
  }
});

test("STAFF never administer rules or see the action history, whatever codes exist", () => {
  const can = alertAccess("STAFF", ["alert_rule.create", "alert_rule.update", "alert_rule.delete", "alert_rule.read"]);
  assert.equal(can.createRule || can.editRule || can.deleteRule, false);
  assert.equal(can.checkRules || can.actionHistory, false);
  assert.equal(can.viewRules, true);
  assert.equal(canAccessPath("STAFF", "/dashboard/alert-actions", ["alert.read", "alert_rule.read"]), false);
});

test("STAFF menu shows exactly the alert pages they were given", () => {
  const alertPages = (codes) => menu("STAFF", codes).filter((l) => l.includes("Alert") || l === "Actions");
  assert.deepEqual(alertPages(["alert.read"]), ["Alerts"]);
  assert.deepEqual(alertPages(["alert_rule.read"]), ["Alert Rules"]);
  assert.deepEqual(alertPages(["alert.read", "alert_rule.read"]), ["Alerts", "Alert Rules"]);
  // Acknowledge or resolve alone do not open the Alerts page (it needs alert.read).
  assert.equal(canAccessPath("STAFF", "/dashboard/alerts", ["alert.acknowledge", "alert.resolve"]), false);
  // Nothing about alerts opens user or authorization management.
  const all = ["alert.read", "alert.acknowledge", "alert.resolve", "alert_rule.read", "notification.read", "notification.update"];
  for (const path of ["/dashboard/staff", "/dashboard/users", "/dashboard/audit"]) assert.equal(canAccessPath("STAFF", path, all), false, path);
  assert.ok(NAV_GROUPS.some((g) => g.label === "Alert"));
});
