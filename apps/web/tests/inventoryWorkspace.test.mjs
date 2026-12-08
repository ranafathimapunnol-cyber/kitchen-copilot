// Inventory workspace, purchase-order prices, bill tax / due date /
// verification and the dashboard analysis helpers (5 Dec 2026).
// Run with: npm test   (Node's built-in runner; no extra dependency)

import { test } from "node:test";
import assert from "node:assert/strict";

import { INVENTORY_TABS, chooseTab, listHome, visibleTabs } from "../src/lib/inventory.ts";
import { orderPayload, orderTotals, validRate, validateOrderDraft } from "../src/lib/orderForm.ts";
import { orderSummary } from "../src/lib/purchaseOrders.ts";
import { billTax, billTotals, validateBillDraft } from "../src/lib/billMath.ts";
import { VERIFICATION_LABELS, verificationActions } from "../src/lib/billVerification.ts";
import {
  NO_DASHBOARD_FILTERS, activeFilterCount, analyticsUrl, bucketLabel, bucketTitle, changeText, priorityRows,
  sessionAverages, todayHeadcount,
} from "../src/lib/dashboardKpis.ts";

// ---------------------------------------------------------------- tabs

test("the five Inventory tabs are in the agreed order", () => {
  assert.deepEqual(INVENTORY_TABS.map((t) => t.label),
    ["Stock Overview", "Inventory Items", "Stock Movements", "Purchase Orders", "Supplier Bills"]);
});

test("only tabs the person may open are shown", () => {
  const visible = visibleTabs((path) => path !== "/dashboard/purchase-orders");
  assert.deepEqual(visible.map((t) => t.id), ["overview", "items", "movements", "bills"]);
  assert.equal(visibleTabs(() => false).length, 0);
});

test("a requested tab is used only when visible", () => {
  const visible = visibleTabs((path) => path !== "/dashboard/purchase-orders");
  assert.equal(chooseTab("bills", visible), "bills");
  assert.equal(chooseTab("orders", visible), "overview");     // hidden: falls back to the first
  assert.equal(chooseTab(null, visible), "overview");
  assert.equal(chooseTab("bills", []), null);
});

test("back links go to the Inventory tab, or the old list without Inventory", () => {
  assert.equal(listHome("orders", true), "/dashboard/items?tab=orders");
  assert.equal(listHome("bills", true), "/dashboard/items?tab=bills");
  assert.equal(listHome("orders", false), "/dashboard/purchase-orders");
  assert.equal(listHome("bills", false), "/dashboard/supplier-bills");
});

// ---------------------------------------------------------------- purchase orders

const line = (over = {}) => ({ itemId: "1", quantity: "2", unitId: "5", remarks: "", rate: "", ...over });
const draft = (lines) => ({ supplierId: "3", orderDate: "2026-12-05", expectedDate: "", remarks: "", lines });

test("an order line price is optional, 0 or more, up to 4 decimals", () => {
  assert.ok(validRate("0") && validRate("12.5") && validRate("12.3456"));
  assert.ok(!validRate("-1") && !validRate("1.23456") && !validRate("abc"));
  const errors = validateOrderDraft(draft([line({ rate: "1.23456" })]), () => ["5"], "2026-12-05");
  assert.match(errors.lineErrors[0].rate, /4 decimal places/);
  assert.equal(validateOrderDraft(draft([line()]), () => ["5"], "2026-12-05").lineErrors[0].rate, undefined);
});

test("the order payload sends the price only when one is entered", () => {
  const payload = orderPayload(draft([line({ rate: " 45.5 " }), line({ itemId: "2" })]));
  assert.equal(payload.items[0].unit_rate, "45.5");
  assert.ok(!("unit_rate" in payload.items[1]));
});

test("estimated totals are exact to the paisa and skip unpriced lines", () => {
  const totals = orderTotals([{ quantity: "2.5", rate: "45.50" }, { quantity: "3", rate: "" }, { quantity: "0.333", rate: "10" }]);
  assert.deepEqual(totals.lines, ["113.75", null, "3.33"]);
  assert.equal(totals.total, "117.08");
  assert.equal(totals.priced, 2);
  assert.equal(orderTotals([{ quantity: "1", rate: "" }]).total, null);   // no estimate without a price
  assert.equal(orderTotals([{ quantity: "0.1", rate: "0.1" }]).total, "0.01");
});

test("the order summary counts statuses and receiving states", () => {
  const summary = orderSummary({
    status_counts: { DRAFT: 2, PLACED: 3, CLOSED: 1, CANCELLED: 1 },
    receiving_counts: { NOT_RECEIVED: 1, PARTLY_RECEIVED: 1, RECEIVED: 1 },
  });
  assert.deepEqual(summary, { total: 7, draft: 2, placed: 3, awaiting: 1, partly: 1, completed: 2, cancelled: 1 });
  assert.equal(orderSummary(null), null);
  assert.equal(orderSummary({ status_counts: { DRAFT: 0, PLACED: 1, CLOSED: 0, CANCELLED: 0 } }).awaiting, 0);
});

// ---------------------------------------------------------------- bills

const bill = (over = {}) => ({
  supplierId: "1", invoiceNumber: "INV-1", purchaseDate: "2026-12-01", discount: "10", extraCharges: "5", remarks: "",
  lines: [{ itemId: "1", quantity: "4", unitId: "2", unitRate: "25", remarks: "" }], ...over,
});

test("tax is added to the bill total; older drafts without tax are unchanged", () => {
  assert.equal(billTotals(bill()).grandTotal, "95.00");
  assert.equal(billTotals(bill({ tax: "18.50" })).grandTotal, "113.50");
  assert.equal(billTax(bill({ tax: "18.5" })), "18.50");
  assert.equal(billTax(bill()), "0.00");
  assert.equal(billTotals(bill({ tax: "1.234" })).complete, false);
  assert.equal(validateBillDraft(bill({ tax: "1.234" }), () => ["2"]).tax, "Up to two decimal places.");
});

test("the due date is optional and never before the bill date", () => {
  assert.equal(validateBillDraft(bill({ dueDate: "" }), () => ["2"]).dueDate, undefined);
  assert.equal(validateBillDraft(bill({ dueDate: "2026-12-15" }), () => ["2"]).dueDate, undefined);
  assert.equal(validateBillDraft(bill({ dueDate: "2026-12-01" }), () => ["2"]).dueDate, undefined);
  assert.match(validateBillDraft(bill({ dueDate: "2026-11-30" }), () => ["2"]).dueDate, /before the bill date/);
});

test("verification actions follow the server's transitions and permissions", () => {
  const manager = ["purchase_bill.create", "purchase_bill.update"];
  const clerk = ["purchase_bill.create"];
  assert.deepEqual(verificationActions("DRAFT", "KITCHEN_MANAGER", manager), ["submit"]);
  assert.deepEqual(verificationActions("REJECTED", "STAFF", clerk), ["submit"]);
  assert.deepEqual(verificationActions("PENDING", "KITCHEN_MANAGER", manager), ["verify", "reject"]);
  assert.deepEqual(verificationActions("PENDING", "STAFF", clerk), []);           // creating is not verifying
  assert.deepEqual(verificationActions("NOT_REVIEWED", "ADMIN", []), ["verify", "reject"]);
  assert.deepEqual(verificationActions("VERIFIED", "ADMIN", []), []);              // never twice
  assert.deepEqual(verificationActions(undefined, "STAFF", ["purchase_bill.read"]), []);
  assert.equal(VERIFICATION_LABELS.PENDING, "Pending verification");
});

// ---------------------------------------------------------------- dashboard

test("the analytics URL carries the range and only chosen filters", () => {
  assert.equal(analyticsUrl("2026-12-01", "2026-12-05", NO_DASHBOARD_FILTERS),
    "/api/dashboard/analytics?date_from=2026-12-01&date_to=2026-12-05");
  const url = analyticsUrl("2026-12-01", "2026-12-05", { ...NO_DASHBOARD_FILTERS, supplierId: "4", sessionId: "2" });
  assert.ok(url.endsWith("&supplier_id=4&meal_session_id=2"));
  assert.equal(activeFilterCount({ ...NO_DASHBOARD_FILTERS, itemId: "9" }), 1);
});

test("a change is described only when there is something to compare", () => {
  assert.equal(changeText(null), null);
  assert.equal(changeText(undefined), null);
  assert.equal(changeText({ previous: "1000.00", percent: "-90.0" }), "−90.0% vs previous period");
  assert.equal(changeText({ previous: "100.00", percent: "12.5" }), "+12.5% vs previous period");
  assert.equal(changeText({ previous: "100.00", percent: "0" }), "No change vs previous period");
});

test("bucket labels read as days, weeks or months", () => {
  assert.equal(bucketLabel("2026-12-03", "day"), "3 Dec");
  assert.equal(bucketTitle("2026-12-01", "week"), "Week of 1 Dec 2026");
  assert.equal(bucketLabel("2026-12-01", "month"), "Dec 26");
  assert.equal(bucketTitle("2026-12-01", "month"), "Dec 2026");
});

test("session averages use only days with a record", () => {
  const rows = sessionAverages({
    bucket: "day", average: false, today: [], planned_vs_actual: null,
    sessions: [{ id: 1, name: "Breakfast" }, { id: 2, name: "Lunch" }],
    points: [{ date: "2026-12-01", 1: 100, 2: null }, { date: "2026-12-02", 1: 121, 2: 300 }],
  });
  assert.deepEqual(rows, [{ id: 1, name: "Breakfast", average: 111 }, { id: 2, name: "Lunch", average: 300 }]);
});

test("today's headcount prefers actual, falls back to expected, and knows when nothing is recorded", () => {
  assert.deepEqual(todayHeadcount([
    { session_id: 1, session: "Breakfast", actual: 90, expected: 100 },
    { session_id: 2, session: "Lunch", actual: null, expected: 200 },
  ]), { people: 290, recorded: true });
  assert.deepEqual(todayHeadcount([{ session_id: 1, session: "Breakfast", actual: null, expected: null }]),
    { people: 0, recorded: false });
});

test("open tasks by priority are listed most urgent first, without empty rows", () => {
  assert.deepEqual(priorityRows({ LOW: 2, HIGH: 1, MEDIUM: 0 }).map((r) => r.label), ["High", "Low"]);
});
