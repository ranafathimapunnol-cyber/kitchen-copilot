// Unit tests for the floating Copilot's page context and suggestions. Run with: npm test

import { test } from "node:test";
import assert from "node:assert/strict";

import { pageContext, pageTopic, suggestionsFor } from "../src/lib/agent.ts";

const ALL = { attention: true, plan_procure: true, explain_spending: true, stock_difference: true };

test("page context is sent only for dashboard paths the API accepts", () => {
  assert.equal(pageContext("/dashboard"), "/dashboard");
  assert.equal(pageContext("/dashboard/stock-counts/12"), "/dashboard/stock-counts/12");
  assert.equal(pageContext("/login"), null);
  assert.equal(pageContext("/dashboard/Stock"), null);
  assert.equal(pageContext("/dashboard/a/b/c/d/e"), null);
});

test("screens map to their topic", () => {
  assert.equal(pageTopic("/dashboard/stock"), "stock");
  assert.equal(pageTopic("/dashboard/stock-counts/3"), "stock");
  assert.equal(pageTopic("/dashboard/supplier-bills"), "purchasing");
  assert.equal(pageTopic("/dashboard/suppliers"), "purchasing");
  assert.equal(pageTopic("/dashboard/meals/4"), "meals and planning");
  assert.equal(pageTopic("/dashboard/analytics"), "spending and reports");
  assert.equal(pageTopic("/dashboard"), null);
  assert.equal(pageTopic("/dashboard/users"), null);
});

test("suggestions follow the screen and hide jobs the user may not run", () => {
  assert.equal(suggestionsFor("/dashboard/stock", ALL)[0].workflow, "attention");
  assert.ok(suggestionsFor("/dashboard/stock", ALL).some((s) => s.workflow === "stock_difference"));
  assert.equal(suggestionsFor("/dashboard", ALL).length, 4);
  const staff = { attention: true, plan_procure: false, explain_spending: false, stock_difference: false };
  assert.deepEqual(suggestionsFor("/dashboard/supplier-bills", staff).map((s) => s.workflow), ["attention"]);
  assert.deepEqual(suggestionsFor("/dashboard", {}), []);
});

// ---- AI operations agent (4 Dec 2026): streaming, approval requests ----
import { parseSse } from "../src/lib/sse.ts";
import { proposalLines, requestActions, rupees, PROPOSAL_STATUS_LABELS } from "../src/lib/agent.ts";
import { canAccessPath } from "../src/lib/auth/permissions.ts";
import { NAV_GROUPS } from "../src/lib/navigation.ts";

test("SSE frames are split into events, keeping an unfinished frame", () => {
  const { events, rest } = parseSse('event: plan\ndata: {"tool":"compare_suppliers"}\n\nevent: delta\ndata: Grain Mart\n\nevent: do');
  assert.deepEqual(events, [{ event: "plan", data: { tool: "compare_suppliers" } }, { event: "delta", data: "Grain Mart" }]);
  assert.equal(rest, "event: do");
  assert.deepEqual(parseSse("event: done\r\ndata: {}\r\n\r\n").events, [{ event: "done", data: {} }]);
  assert.deepEqual(parseSse(": keep-alive\n\n").events, []);
});

test("request buttons follow the status and the server's rights", () => {
  const base = { can_decide: false, can_submit: true, can_cancel: true };
  assert.deepEqual(requestActions({ ...base, status: "DRAFT" }), { submit: true, cancel: true, decide: false });
  assert.deepEqual(requestActions({ ...base, status: "PENDING", can_submit: false }), { submit: false, cancel: true, decide: false });
  assert.deepEqual(requestActions({ status: "PENDING", can_decide: true, can_submit: false, can_cancel: false }), { submit: false, cancel: false, decide: true });
  for (const s of ["APPROVED", "EXECUTED", "FAILED", "REJECTED", "CANCELLED", "EXPIRED"]) {
    assert.deepEqual(requestActions({ status: s, can_decide: true, can_submit: true, can_cancel: true }), { submit: false, cancel: false, decide: false }, s);
    assert.ok(PROPOSAL_STATUS_LABELS[s], s);
  }
});

test("the requester may decide their own pending request when the server allows it", () => {
  // 4 Dec 2026: no separate approver; the server's can_decide is the rule.
  assert.deepEqual(requestActions({ status: "PENDING", can_decide: true, can_submit: false, can_cancel: true }), { submit: false, cancel: true, decide: true });
  assert.deepEqual(requestActions({ status: "PENDING", can_decide: false, can_submit: false, can_cancel: true }), { submit: false, cancel: true, decide: false });
});

test("a stock receipt request shows the converted quantity and the stock change", () => {
  const lines = proposalLines({ action_type: "RECORD_STOCK_RECEIPT", payload: {
    item_name: "Rice", requested_quantity: "5", requested_unit: "bag", quantity: "125", unit: "kg", supplier_name: "Grain Mart",
    unit_rate: "48.00", total: "6000.00", reference: null, current_stock: "100", expected_stock: "225" } });
  assert.equal(lines[1], "Quantity: 5 bag (125 kg)");
  assert.equal(lines[5], "Stock: 100 → 225 kg when approved");
  assert.match(lines[4], /internal reference/);
  assert.equal(lines[3], "Unit price: ₹48.00 per kg · total ₹6,000.00");
  assert.equal(rupees("144000.5"), "₹1,44,000.50");
  assert.equal(rupees(null), "—");
});

test("Approvals sits in the Task section and needs copilot.read", () => {
  const task = NAV_GROUPS.find((g) => g.label === "Task");
  assert.ok(task.items.some((i) => i.href === "/dashboard/approvals"));
  assert.equal(canAccessPath("KITCHEN_MANAGER", "/dashboard/approvals", ["copilot.read"]), true);
  assert.equal(canAccessPath("STAFF", "/dashboard/approvals", []), false);
});

// Conversation quality (5 Dec 2026): no internal names, no empty step lists.
import { workflowBadge, visibleSteps, TOOL_LABELS as LABELS } from "../src/lib/agent.ts";

test("everyday answers and conversation show no workflow badge", () => {
  assert.equal(workflowBadge("ops"), null);
  assert.equal(workflowBadge(null), null);
  assert.equal(workflowBadge(undefined), null);
  assert.equal(workflowBadge("some_internal_name"), null);
  assert.equal(workflowBadge("attention"), "What needs attention");
});

test("blank plan steps are dropped, and no steps means no section", () => {
  assert.deepEqual(visibleSteps(["", "  ", "Identified the item: Rice"]), ["Identified the item: Rice"]);
  assert.deepEqual(visibleSteps([]), []);
  assert.deepEqual(visibleSteps(undefined), []);
});

test("the expiry tool has a readable label", () => {
  assert.equal(LABELS.get_expiry_alerts, "Expiring stock");
});

test("conversation and questions back never show steps, even with a saved plan", () => {
  const plan = ["Checked low-stock items"];
  assert.deepEqual(visibleSteps(plan, { intent: { category: "GREETING" } }), []);
  assert.deepEqual(visibleSteps(plan, { intent: { category: "GENERAL_KNOWLEDGE" } }), []);
  assert.deepEqual(visibleSteps(plan, { intent: { category: "WELLBEING" } }), []);
  assert.deepEqual(visibleSteps(plan, { status: "needs_info", intent: { category: "STOCK_RECEIPT" } }), []);
  assert.deepEqual(visibleSteps(plan, { status: "answered", intent: { category: "LOW_STOCK" } }), plan);
  assert.deepEqual(visibleSteps(["", " "], { status: "answered", intent: { category: "LOW_STOCK" } }), []);
});
