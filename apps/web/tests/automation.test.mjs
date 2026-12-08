// Automation engine (M10): rule builder checks and payloads, and who may
// open the new Alerts tabs. Run with: npm test

import { test } from "node:test";
import assert from "node:assert/strict";

import { canAccessPath } from "../src/lib/auth/permissions.ts";
import { NAV_GROUPS, visibleNavGroups } from "../src/lib/navigation.ts";
import {
  BUILDER_STEPS, MAX_EXTRA_EMAILS, actionsProblem, addEmails, conditionProblem, draftFromRule, draftProblem, emptyDraft,
  everyText, isEmailAddress, newAction, recipientText, resultText, rulePayload, stepProblem,
} from "../src/lib/automation.ts";

const WASTE = {
  key: "WASTE", label: "Food waste", description: "", subject: "campus, category or item", windowed: true,
  scopes: ["item", "category"],
  metrics: [
    { key: "waste_percent", label: "Waste percentage", kind: "percent", choices: [], description: "" },
    { key: "waste_cost", label: "Waste cost", kind: "money", choices: [], description: "" },
  ],
};
const TASKS = {
  key: "TASKS", label: "Tasks", description: "", subject: "task", windowed: false, scopes: [],
  metrics: [
    { key: "days_overdue", label: "Days overdue", kind: "days", choices: [], description: "" },
    { key: "task_status", label: "Status", kind: "status", choices: ["OPEN", "IN_PROGRESS"], description: "" },
  ],
};

function wasteDraft() {
  const d = emptyDraft();
  d.name = " Food waste above 15% ";
  d.data_source = "WASTE";
  d.groups = [{ logic: "AND", conditions: [{ metric: "waste_percent", operator: "gt", value: " 15 " }] }];
  const email = newAction("EMAIL");
  email.recipients = { users: [], roles: ["KITCHEN_MANAGER"] };
  const task = newAction("CREATE_TASK");
  task.assignee_id = "7";
  d.actions = [email, task];
  return d;
}

test("the builder has the seven agreed steps", () => {
  assert.deepEqual(BUILDER_STEPS.map((s) => s.id), ["source", "scope", "conditions", "timing", "actions", "preview", "confirm"]);
});

test("each step blocks what the API would refuse", () => {
  const d = emptyDraft();
  assert.equal(stepProblem("source", d, undefined), "Give the rule a name.");
  d.name = "R";
  assert.equal(stepProblem("source", d, undefined), "Choose a data source.");
  d.data_source = "WASTE";
  assert.equal(stepProblem("source", d, WASTE), null);
  d.window_days = "91";
  assert.match(stepProblem("scope", d, WASTE), /1 to 90 days/);
  d.window_days = "7";
  d.scope = { item: "1", category: "2" };
  assert.match(stepProblem("scope", d, WASTE), /not both/);
  d.scope = {};
  assert.equal(stepProblem("conditions", d, WASTE), "Choose what each condition measures.");
  d.schedule_minutes = "1";
  assert.match(stepProblem("timing", d, WASTE), /5 minutes/);
});

test("conditions are checked by the kind of measure; nothing is invented", () => {
  const status = { metric: "task_status", operator: "gt", value: "OPEN" };
  assert.match(conditionProblem(status, TASKS.metrics), /equals/);
  assert.match(conditionProblem({ ...status, operator: "eq", value: "MAYBE" }, TASKS.metrics), /one of/);
  assert.equal(conditionProblem({ ...status, operator: "eq", value: "open" }, TASKS.metrics), null);
  assert.match(conditionProblem({ metric: "days_overdue", operator: "gt", value: "1.5" }, TASKS.metrics), /whole number/);
  assert.match(conditionProblem({ metric: "menu_shortage", operator: "gt", value: "1" }, TASKS.metrics), /Choose what/);
  assert.match(conditionProblem({ metric: "waste_cost", operator: "gt", value: "abc" }, WASTE.metrics), /number/);
});

test("actions need recipients, an assignee, growing escalation delays and a recovery channel", () => {
  const d = wasteDraft();
  assert.equal(actionsProblem(d), null);
  d.actions[0].recipients = { users: [], roles: [] };
  assert.match(actionsProblem(d), /Choose who receives the email/);
  d.actions[0].recipients = { users: [3], roles: [] };
  d.actions.push(newAction("CREATE_TASK"));
  assert.match(actionsProblem(d), /once per rule/);
  d.actions.pop();
  const esc = newAction("ESCALATE");
  esc.levels = [{ delay_minutes: "30", recipients: { users: [], roles: ["ADMIN"] }, channels: ["EMAIL"] },
    { delay_minutes: "30", recipients: { users: [], roles: ["ADMIN"] }, channels: ["EMAIL"] }];
  d.actions.push(esc);
  assert.match(actionsProblem(d), /longer than the one before/);
  esc.levels[1].delay_minutes = "120";
  assert.equal(actionsProblem(d), null);
  const onlyTask = wasteDraft();
  onlyTask.actions = [onlyTask.actions[1]];
  onlyTask.notify_recovery = true;
  assert.match(actionsProblem(onlyTask), /recovery notice/);
  assert.equal(draftProblem(wasteDraft(), WASTE), null);
});

test("the payload is what the API expects and survives a round trip", () => {
  const d = wasteDraft();
  d.scope = { item: "4", staff: "9" };            // staff is not a waste scope: dropped
  const body = rulePayload(d, WASTE, true);
  assert.equal(body.name, "Food waste above 15%");
  assert.equal(body.window_days, 1);
  assert.equal(body.item_id, 4);
  assert.equal(body.staff_id, null);
  assert.deepEqual(body.conditions, { logic: "AND", groups: [{ logic: "AND", conditions: [
    { metric: "waste_percent", operator: "gt", value: "15" }] }] });
  assert.deepEqual(body.actions[0], { type: "EMAIL", recipients: { users: [], roles: ["KITCHEN_MANAGER"] },
    template: null, subject: null, intro: null });
  assert.equal(body.actions[1].assignee_id, 7);
  assert.equal(body.confirm, true);
  assert.equal(rulePayload({ ...d, data_source: "TASKS" }, TASKS).window_days, null);

  const saved = { ...body, id: 1, source_label: "Food waste", condition_text: "", version: 2, is_enabled: true,
    scope: { item_id: 4, category_id: null, staff_id: null }, created_by: null, updated_by: null, created_at: "",
    updated_at: "", last_evaluated_at: null, next_evaluation_at: null, last_status: null, last_error: null,
    open_alerts: 0, can_edit: true };
  const again = rulePayload(draftFromRule(saved), WASTE, true);
  assert.deepEqual(again.conditions, body.conditions);
  assert.deepEqual(again.actions, body.actions);
  assert.equal(again.item_id, 4);
});

// ============================================================ additional email recipients

const SAVED_BASE = { id: 1, source_label: "Food waste", condition_text: "", version: 1, is_enabled: false,
  scope: { item_id: null, category_id: null, staff_id: null }, created_by: null, updated_by: null, created_at: "",
  updated_at: "", last_evaluated_at: null, next_evaluation_at: null, last_status: null, last_error: null,
  open_alerts: 0, can_edit: true };

test("addresses are typed one at a time or comma-separated, checked and never repeated", () => {
  assert.deepEqual(addEmails([], "manager@example.com"), { emails: ["manager@example.com"], errors: [], rejected: [] });
  const many = addEmails(["manager@example.com"], " Supervisor@Example.com, auditor@example.com ,");
  assert.deepEqual(many.emails, ["manager@example.com", "supervisor@example.com", "auditor@example.com"]);
  assert.deepEqual(many.errors, []);
  const bad = addEmails(["manager@example.com"], "nope, MANAGER@example.com, ok@example.com, a@b");
  assert.deepEqual(bad.emails, ["manager@example.com", "ok@example.com"]);
  assert.deepEqual(bad.rejected, ["nope", "MANAGER@example.com", "a@b"]);
  assert.match(bad.errors[0], /“nope” is not a valid email address/);
  assert.match(bad.errors[1], /already listed/);
  for (const v of ["x", "a b@c.com", "a@@c.com", "a..b@c.com", ".a@c.com", "<a@c.com>"]) assert.equal(isEmailAddress(v), false, v);
  assert.equal(isEmailAddress("first.last+tag@kitchen.example.in"), true);
  const full = addEmails([], Array.from({ length: MAX_EXTRA_EMAILS + 1 }, (_, i) => `p${i}@x.com`).join(","));
  assert.equal(full.emails.length, MAX_EXTRA_EMAILS);
  assert.match(full.errors[0], /at most/);
});

test("an email action may go to addresses alone, alongside users and Kitchen Managers", () => {
  const d = wasteDraft();
  d.actions[0].recipients = { users: [], roles: [] };
  assert.match(actionsProblem(d), /people, roles or email addresses/);
  d.actions[0].emails = ["owner@example.com"];                                     // one address alone
  assert.equal(actionsProblem(d), null);
  assert.deepEqual(rulePayload(d, WASTE).actions[0], { type: "EMAIL", recipients: { users: [], roles: [] },
    emails: ["owner@example.com"], template: null, subject: null, intro: null });
  d.actions[0].recipients = { users: [3], roles: ["KITCHEN_MANAGER"] };              // all three sources
  d.actions[0].emails = ["owner@example.com", "chef@example.com"];
  const body = rulePayload(d, WASTE);
  assert.deepEqual(body.actions[0].recipients, { users: [3], roles: ["KITCHEN_MANAGER"] });
  assert.deepEqual(body.actions[0].emails, ["owner@example.com", "chef@example.com"]);
  d.actions[0].emails = ["owner@example.com", "OWNER@example.com"];
  assert.match(actionsProblem(d), /more than once/);
  d.actions[0].emails = ["not-an-email"];
  assert.match(actionsProblem(d), /not a valid email/);
});

test("saved addresses come back for editing, can be removed, and old rules have none", () => {
  const d = wasteDraft();
  d.actions[0].emails = ["owner@example.com", "chef@example.com"];
  const body = rulePayload(d, WASTE);
  const editing = draftFromRule({ ...SAVED_BASE, ...body });
  assert.deepEqual(editing.actions[0].emails, ["owner@example.com", "chef@example.com"]);
  assert.deepEqual(editing.actions[0].recipients, { users: [], roles: ["KITCHEN_MANAGER"] });   // users kept
  editing.actions[0].emails = editing.actions[0].emails.filter((e) => e !== "owner@example.com");
  assert.deepEqual(rulePayload(editing, WASTE).actions[0].emails, ["chef@example.com"]);
  editing.actions[0].emails = [];
  assert.equal("emails" in rulePayload(editing, WASTE).actions[0], false);         // removed entirely

  const old = wasteDraft();                                                        // a rule saved before this change
  const oldBody = rulePayload(old, WASTE);
  assert.equal("emails" in oldBody.actions[0], false);
  const reopened = draftFromRule({ ...SAVED_BASE, ...oldBody });
  assert.deepEqual(reopened.actions[0].emails, []);
  assert.deepEqual(rulePayload(reopened, WASTE).actions, oldBody.actions);
});

test("schedules and recipients read as words", () => {
  assert.equal(everyText(60), "Every hour");
  assert.equal(everyText(15), "Every 15 minutes");
  assert.equal(everyText(1440), "Once a day");
  assert.equal(everyText(2880), "Every 2 days");
  assert.equal(recipientText({ users: [2], roles: ["KITCHEN_MANAGER"] }, [{ id: 2, name: "Asha", role: "STAFF", has_email: true, assignable: true }],
    [{ key: "KITCHEN_MANAGER", label: "Kitchen Managers" }]), "Kitchen Managers, Asha");
  assert.equal(recipientText({ users: [], roles: [] }, [], []), "Nobody yet");
});

test("the new Alerts tabs follow the API's permissions", () => {
  for (const role of ["ADMIN", "KITCHEN_MANAGER"]) {
    for (const path of ["/dashboard/alert-emails", "/dashboard/alert-history", "/dashboard/alert-templates",
      "/dashboard/alerts/12", "/dashboard/alert-rules/builder"]) {
      assert.ok(canAccessPath(role, path, role === "ADMIN" ? [] : ["alert.read", "alert_rule.read"]), `${role} ${path}`);
    }
  }
  assert.equal(canAccessPath("STAFF", "/dashboard/alert-emails", ["alert.read", "alert_rule.read"]), false);
  assert.equal(canAccessPath("STAFF", "/dashboard/alert-history", ["alert.read", "alert_rule.read"]), false);
  assert.equal(canAccessPath("STAFF", "/dashboard/alert-templates", ["alert_rule.read"]), true);
  assert.equal(canAccessPath("STAFF", "/dashboard/alerts/3", ["alert.read"]), true);
  assert.equal(canAccessPath("STAFF", "/dashboard/alerts/3", []), false);
});

// ============================================================ one Alerts section (6 Dec 2026)

test("the Alert section has exactly Alerts, Alert Rules and Alert Actions", () => {
  const group = NAV_GROUPS.find((g) => g.label === "Alert");
  assert.deepEqual(group.items.map((i) => [i.label, i.href]), [
    ["Alerts", "/dashboard/alerts"], ["Alert Rules", "/dashboard/alert-rules"], ["Alert Actions", "/dashboard/alert-actions"]]);
  for (const role of ["ADMIN", "KITCHEN_MANAGER"]) {
    const labels = visibleNavGroups(role, ["alert.read", "alert_rule.read"], canAccessPath).flatMap((g) => g.items.map((i) => i.label));
    for (const gone of ["Operational Alerts", "Rule Alerts", "Email Templates", "Email History", "Execution History"]) {
      assert.equal(labels.includes(gone), false, `${role} ${gone}`);
    }
  }
  // Detected issues keep the same permission as before (alert.read).
  assert.equal(canAccessPath("STAFF", "/dashboard/alerts", ["alert.read"]), true);
  assert.equal(canAccessPath("STAFF", "/dashboard/alert-actions", ["alert.read", "alert_rule.read"]), false);
});

test("an action's result reads as words", () => {
  const ex = (result) => ({ result });
  assert.equal(resultText(ex({ emails_queued: 3 })), "3 emails queued");
  assert.equal(resultText(ex({ task_id: 9 })), "Task #9");
  assert.equal(resultText(ex({ notified: [1, 2] })), "2 notified");
  assert.equal(resultText(ex({ reason: "The alert is resolved." })), "The alert is resolved.");
  assert.equal(resultText(ex(null)), "—");
});

test("web server errors are worded apart from API and email errors", async () => {
  const { gatewayMessage } = await import("../src/lib/api/gateway.ts");
  for (const status of [502, 503, 504]) assert.match(gatewayMessage(status), new RegExp(`${status} from the web server`));
  assert.equal(gatewayMessage(500), null);
  assert.equal(gatewayMessage(422), null);
});
