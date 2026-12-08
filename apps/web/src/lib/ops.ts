/** Kitchen operations (migration d9f1b3a7c5e2): staff, hygiene,
 * reports, alerts, notifications, waste and the ledger. */

export const KITCHEN_API = "/api/kitchen";
export const ALERTS_API = "/api/alerts";
export const INVENTORY_API = "/api/inventory";

// INFO and DISMISSED: automation engine (migration d4a7e1c9b2f5, M10).
export type Severity = "INFO" | "LOW" | "MEDIUM" | "HIGH" | "CRITICAL";
export type AlertStatus = "OPEN" | "ACKNOWLEDGED" | "RESOLVED" | "DISMISSED";
export type Condition = "HYGIENE_FAIL" | "LOW_STOCK" | "OUT_OF_STOCK" | "NEAR_EXPIRY" | "TASK_OVERDUE" | "WASTE_LIMIT";

export type StaffMember = {
  id: number; full_name: string; position: string; phone: string | null; email: string | null;
  status: "ACTIVE" | "INACTIVE"; created_at: string; updated_at: string;
  last_inspection: { date: string; result: "PASS" | "FAIL"; score: number | null } | null;
};
export type Inspection = {
  id: number; staff_id: number; staff_name: string | null; inspection_date: string; result: "PASS" | "FAIL";
  score: number | null; notes: string | null; inspected_by: string | null; created_at: string;
};
export type AlertRule = {
  id: number; name: string; description: string | null; condition_type: Condition; condition_label: string;
  threshold: string | null; period_days: number | null; waste_measure: "COST" | "QUANTITY" | null;
  item_id: number | null; item_name: string | null; category_id: number | null; category_name: string | null;
  staff_id: number | null; staff_name: string | null; severity: Severity; is_enabled: boolean; send_email: boolean;
  notify_managers: boolean; notify_in_app: boolean; recipient_user_ids: number[]; recipients: string[];
  created_by: string | null; updated_by: string | null; created_at: string; updated_at: string;
  last_evaluated_at: string | null; open_alerts: number;
};
export type AlertRow = {
  id: number; rule_id: number; rule_name: string | null; title: string; message: string; severity: Severity;
  status: AlertStatus; triggered_at: string; acknowledged_by: string | null; acknowledged_at: string | null;
  resolved_by: string | null; resolved_at: string | null; resolution_note: string | null;
  dismissed_by?: string | null; dismissed_at?: string | null; recovered_at?: string | null;
  escalation_level?: number; requires_ack?: boolean; task_id?: number | null; context?: Record<string, unknown>;
  actions: { channel: "EMAIL" | "IN_APP"; status: RunStatus; recipient: string | null }[];
};
export type RunStatus = "PENDING" | "SENT" | "FAILED" | "DELIVERED";
export type ActionRun = {
  id: number; alert_id: number; alert_title: string; severity: Severity; action_type: "EMAIL" | "NOTIFY_MANAGER" | "IN_APP";
  channel: "EMAIL" | "IN_APP"; recipient: string | null; recipient_email: string | null; status: RunStatus;
  error: string | null; attempts: number; created_at: string; completed_at: string | null;
};
export type AlertOptions = {
  conditions: { value: Condition; label: string }[]; severities: Severity[];
  items: { id: number; name: string }[]; categories: { id: number; name: string }[];
  staff: { id: number; name: string }[]; users: { id: number; name: string; role: string; has_email: boolean }[];
  email_configured: boolean;
};

export const SEVERITY_TONE: Record<Severity, "neutral" | "brand" | "warning" | "danger"> = {
  INFO: "neutral", LOW: "neutral", MEDIUM: "brand", HIGH: "warning", CRITICAL: "danger",
};
export const RUN_TONE: Record<RunStatus, "neutral" | "success" | "warning" | "danger"> = {
  PENDING: "warning", SENT: "success", FAILED: "danger", DELIVERED: "success",
};
export const titleCase = (v: string) => v.charAt(0) + v.slice(1).toLowerCase().replace(/_/g, " ");

/** What a condition needs on the rule form. */
export function conditionFields(c: Condition) {
  return {
    scopeItem: ["LOW_STOCK", "OUT_OF_STOCK", "NEAR_EXPIRY", "WASTE_LIMIT"].includes(c),
    scopeStaff: c === "HYGIENE_FAIL",
    threshold: ["LOW_STOCK", "NEAR_EXPIRY", "TASK_OVERDUE", "WASTE_LIMIT"].includes(c),
    period: ["WASTE_LIMIT", "HYGIENE_FAIL"].includes(c),
    measure: c === "WASTE_LIMIT",
    thresholdLabel: c === "NEAR_EXPIRY" ? "Days before expiry" : c === "TASK_OVERDUE" ? "Days overdue"
      : c === "WASTE_LIMIT" ? "Waste limit" : "Stock at or below",
    thresholdHint: c === "LOW_STOCK" ? "Leave empty to use each item's minimum stock." : c === "NEAR_EXPIRY"
      ? "Default 7 days." : c === "TASK_OVERDUE" ? "0 alerts on the first day after the due date." : undefined,
    periodLabel: c === "HYGIENE_FAIL" ? "Look back (days)" : "Period (days)",
  };
}

export type WasteRow = {
  id: number; record_id: number; date: string; item_id: number; item_name: string; quantity: string; unit: string;
  reason: string; notes: string | null; estimated_cost: string; recorded_by: string | null; created_at: string;
  stock_posted: boolean;
};
export const WASTE_REASONS = ["SPOILED", "EXPIRED", "DAMAGED", "OVERPRODUCTION", "LEFTOVER", "PLATE_WASTE", "OTHER"];

export type LedgerRow = {
  id: number; date: string; effective_at: string; item_id: number; item_name: string; emoji: string | null;
  type: string; direction: 1 | -1; quantity: string; unit: string; reference: string; user: string | null;
};
export const LEDGER_TYPES = [
  { value: "PURCHASE", label: "Purchase" }, { value: "CONSUMPTION", label: "Consumption" },
  { value: "WASTE", label: "Waste" }, { value: "ADJUSTMENT", label: "Adjustment" },
  { value: "OPENING", label: "Opening stock" }, { value: "RETURN", label: "Return" },
  { value: "REVERSAL", label: "Reversal" },
];

/** Hygiene compliance: passed / inspections, or null when none. */
export function compliance(passed: number, total: number): number | null {
  return total > 0 ? Math.round((passed * 1000) / total) / 10 : null;
}

export const isManager = (role: string) => ["ADMIN", "KITCHEN_MANAGER"].includes(role.toUpperCase());

export type RuleFormValues = {
  name: string; condition_type: Condition; threshold: string; period_days: string; waste_measure: string; scope: string;
  send_email: boolean; notify_in_app: boolean; notify_managers: boolean; recipient_user_ids: number[];
};

/** The checks the API makes on an alert rule, so mistakes show before saving. */
export function ruleProblem(form: RuleFormValues): string | null {
  const f = conditionFields(form.condition_type);
  if (form.name.trim().length < 2) return "Enter a rule name.";
  const t = form.threshold.trim();
  const days = form.condition_type === "NEAR_EXPIRY" || form.condition_type === "TASK_OVERDUE";
  if (f.threshold && t !== "") {
    const n = Number(t);
    if (!Number.isFinite(n) || n < 0) return `${f.thresholdLabel} must be 0 or more.`;
    if (days && (!Number.isInteger(n) || n > 365)) return `${f.thresholdLabel} must be a whole number from 0 to 365.`;
  }
  if (form.condition_type === "WASTE_LIMIT" && !(Number(t) > 0)) return "Set a waste limit above 0.";
  if (form.condition_type === "WASTE_LIMIT" && form.waste_measure === "QUANTITY" && !form.scope.startsWith("item:")) {
    return "A quantity limit needs one item.";
  }
  if (f.period && form.period_days !== "") {
    const n = Number(form.period_days);
    if (!Number.isInteger(n) || n < 1 || n > 90) return `${f.periodLabel} must be a whole number from 1 to 90.`;
  }
  if (form.send_email && form.recipient_user_ids.length === 0) return "Choose who receives the email, or switch email off.";
  if (form.notify_in_app && form.recipient_user_ids.length === 0 && !form.notify_managers) {
    return "Choose at least one recipient, or notify the Kitchen Managers.";
  }
  return null;
}

/** Codes STAFF can never hold, whatever rows exist (backend STAFF_EXCLUDED_PERMISSIONS). */
export const STAFF_NEVER = ["alert_rule.create", "alert_rule.update", "alert_rule.delete"];

/**
 * What a user may see and do on Alerts, Alert Rules and notifications
 * (migration f6b2d8e4a1c9). Mirrors the API: ADMIN holds everything,
 * KITCHEN_MANAGER its fixed set (all of these), STAFF only assigned codes
 * and never rule administration. The API enforces the same rules.
 */
export function alertAccess(role: string, permissions: string[]) {
  const r = role.toUpperCase();
  const manager = r === "ADMIN" || r === "KITCHEN_MANAGER";
  const has = (code: string) => manager || (r === "STAFF" && permissions.includes(code) && !STAFF_NEVER.includes(code));
  return {
    viewAlerts: has("alert.read"),
    acknowledge: has("alert.acknowledge"),
    resolve: has("alert.resolve"),
    viewRules: has("alert_rule.read"),
    createRule: has("alert_rule.create"),
    editRule: has("alert_rule.update"),
    deleteRule: has("alert_rule.delete"),
    viewNotifications: has("notification.read"),
    markRead: has("notification.update"),
    // Role-only (not assignable): "check rules now" and the action history.
    checkRules: manager,
    actionHistory: manager,
  };
}
