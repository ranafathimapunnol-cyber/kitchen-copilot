/** Automation engine (migration d4a7e1c9b2f5, M10): rule builder state,
 * payloads and the checks the API makes, so mistakes show before saving.
 * Pure: unit-tested in tests/automation.test.mjs. */

export const AUTOMATION_API = "/api/automation";

export type AutoSeverity = "INFO" | "LOW" | "MEDIUM" | "HIGH" | "CRITICAL";
export type Logic = "AND" | "OR";
export type Operator = "eq" | "ne" | "gt" | "lt" | "gte" | "lte";
export type MetricKind = "number" | "money" | "percent" | "days" | "date" | "status";
export type ScopeKey = "item" | "category" | "staff" | "supplier" | "meal_session";
export type ActionType = "EMAIL" | "IN_APP" | "CREATE_TASK" | "ESCALATE" | "REQUIRE_ACK" | "GENERATE_REPORT";

export type Metric = { key: string; label: string; kind: MetricKind; choices: string[]; description: string };
export type Source = {
  key: string; label: string; description: string; subject: string; windowed: boolean; scopes: ScopeKey[]; metrics: Metric[];
};
export type Person = { id: number; name: string; role: string; has_email: boolean; assignable: boolean };
export type Catalogue = {
  sources: Source[]; operators: { key: Operator; label: string; symbol: string }[]; severities: AutoSeverity[];
  action_types: { key: ActionType; label: string }[];
  templates: { key: string; label: string; heading: string; intro: string }[]; placeholders: string[];
  reports: { key: string; title: string }[]; recipient_roles: { key: string; label: string }[]; users: Person[];
  scopes: Record<ScopeKey, { id: number; name: string }[]>; task_priorities: string[]; email_configured: boolean;
  limits: { groups: number; conditions: number; actions: number; escalation_levels: number }; can_manage: boolean;
  /** "Other": a named source the engine does not check (owner request 7 Dec 2026). `ready` is false until migration e5f7a9c1b3d6. */
  other_source?: { key: string; label: string; ready: boolean; description: string };
};

/** The data_source value of an "Other" rule. */
export const OTHER_SOURCE = "OTHER";
export const isOther = (d: { data_source: string }) => d.data_source === OTHER_SOURCE;

export type Recipients = { users: number[]; roles: string[] };
export type ConditionRow = { metric: string; operator: Operator; value: string };
export type Group = { logic: Logic; conditions: ConditionRow[] };
export type Level = { delay_minutes: string; recipients: Recipients; channels: ("EMAIL" | "IN_APP")[] };
export type ActionDraft =
  | { type: "EMAIL"; recipients: Recipients; emails: string[]; template: string; subject: string; intro: string;
      attach: boolean; report: string; format: "PDF" | "CSV"; period_days: string }
  | { type: "IN_APP"; recipients: Recipients }
  | { type: "CREATE_TASK"; assignee_id: string; priority: string; category: string; due_in_days: string; title: string }
  | { type: "ESCALATE"; stop_when: "ACKNOWLEDGED" | "RESOLVED"; levels: Level[] }
  | { type: "REQUIRE_ACK"; recipients: Recipients; remind_after_minutes: string }
  | { type: "GENERATE_REPORT"; report: string; format: "PDF" | "CSV"; period_days: string };

export type RuleDraft = {
  name: string; description: string; data_source: string; other_source: string; window_days: string; severity: AutoSeverity;
  scope: Partial<Record<ScopeKey, string>>; logic: Logic; groups: Group[];
  schedule_minutes: string; cooldown_minutes: string; notify_recovery: boolean; actions: ActionDraft[];
};

/** The seven steps of the rule builder. */
export const BUILDER_STEPS = [
  { id: "source", label: "Data source" },
  { id: "scope", label: "Scope and period" },
  { id: "conditions", label: "Conditions" },
  { id: "timing", label: "Severity and timing" },
  { id: "actions", label: "Actions" },
  { id: "preview", label: "Preview" },
  { id: "confirm", label: "Save and activate" },
] as const;
export type StepId = (typeof BUILDER_STEPS)[number]["id"];

export const SCOPE_LABEL: Record<ScopeKey, string> = {
  item: "Item", category: "Category", staff: "Staff member", supplier: "Supplier", meal_session: "Meal session",
};
export const ACTION_LABEL: Record<string, string> = {
  EMAIL: "Send email", IN_APP: "In-app notification", CREATE_TASK: "Create and assign a task",
  ESCALATE: "Escalate if not handled", REQUIRE_ACK: "Require acknowledgement", GENERATE_REPORT: "Generate a report",
  ACK_REMINDER: "Acknowledgement reminder", RECOVERY: "Recovery notice",
};
export const SCHEDULES = [
  { value: "5", label: "Every 5 minutes" }, { value: "15", label: "Every 15 minutes" }, { value: "60", label: "Every hour" },
  { value: "360", label: "Every 6 hours" }, { value: "1440", label: "Once a day" },
];
export const COOLDOWNS = [
  { value: "0", label: "No cooldown" }, { value: "60", label: "1 hour" }, { value: "360", label: "6 hours" },
  { value: "1440", label: "1 day" }, { value: "10080", label: "1 week" },
];
export const SEVERITY_BADGE: Record<AutoSeverity, "neutral" | "brand" | "warning" | "danger"> = {
  INFO: "neutral", LOW: "neutral", MEDIUM: "brand", HIGH: "warning", CRITICAL: "danger",
};

const NUMBER = /^-?\d+(\.\d+)?$/;
const DATE = /^(\d{4}-\d{2}-\d{2}|today([+-]\d{1,4})?)$/i;
const MAX_GROUPS = 5;
const MAX_CONDITIONS = 10;
const MAX_ACTIONS = 8;

export const noRecipients = (): Recipients => ({ users: [], roles: [] });

export function emptyDraft(): RuleDraft {
  return {
    name: "", description: "", data_source: "", other_source: "", window_days: "1", severity: "MEDIUM", scope: {}, logic: "AND",
    groups: [{ logic: "AND", conditions: [{ metric: "", operator: "gt", value: "" }] }],
    schedule_minutes: "60", cooldown_minutes: "0", notify_recovery: false, actions: [],
  };
}

export function newAction(type: ActionType): ActionDraft {
  switch (type) {
    case "EMAIL": return { type, recipients: noRecipients(), emails: [], template: "", subject: "", intro: "", attach: false,
      report: "", format: "PDF", period_days: "7" };
    case "IN_APP": return { type, recipients: noRecipients() };
    case "CREATE_TASK": return { type, assignee_id: "", priority: "NORMAL", category: "GENERAL", due_in_days: "1", title: "" };
    case "ESCALATE": return { type, stop_when: "ACKNOWLEDGED",
      levels: [{ delay_minutes: "30", recipients: noRecipients(), channels: ["EMAIL", "IN_APP"] }] };
    case "REQUIRE_ACK": return { type, recipients: noRecipients(), remind_after_minutes: "" };
    case "GENERATE_REPORT": return { type, report: "", format: "PDF", period_days: "7" };
  }
}

const hasRecipients = (r: Recipients) => r.users.length > 0 || r.roles.length > 0;

/** Same shape the API accepts: one @, no spaces, a dotted domain. */
const EMAIL_RE = /^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+$/;
export const MAX_EXTRA_EMAILS = 20;

export function isEmailAddress(value: string): boolean {
  const v = value.trim();
  const local = v.split("@")[0] ?? "";
  return v.length <= 254 && EMAIL_RE.test(v) && !v.includes("..") && !local.startsWith(".") && !local.endsWith(".");
}

/**
 * Typed text ("a@x.com, b@y.com") added to the addresses already listed.
 * Valid new addresses are lower-cased and appended; invalid ones and repeats
 * (case-insensitive) come back as errors and are not added.
 */
export function addEmails(existing: string[], input: string): { emails: string[]; errors: string[]; rejected: string[] } {
  const emails = [...existing];
  const errors: string[] = [];
  const rejected: string[] = [];
  for (const raw of input.split(/[,;\n]/)) {
    const value = raw.trim();
    if (!value) continue;
    const address = value.toLowerCase();
    let error: string | null = null;
    if (!isEmailAddress(value)) error = `“${value}” is not a valid email address.`;
    else if (emails.includes(address)) error = `${address} is already listed.`;
    else if (emails.length >= MAX_EXTRA_EMAILS) error = `Add at most ${MAX_EXTRA_EMAILS} additional email addresses.`;
    if (error) {
      errors.push(error);
      rejected.push(value);
    } else emails.push(address);
  }
  return { emails, errors, rejected };
}
const wholeIn = (v: string, low: number, high: number) => /^\d+$/.test(v.trim()) && +v >= low && +v <= high;

/** The first problem with one condition, or null. */
export function conditionProblem(row: ConditionRow, metrics: Metric[]): string | null {
  const metric = metrics.find((m) => m.key === row.metric);
  if (!metric) return "Choose what each condition measures.";
  const value = row.value.trim();
  if (!value) return `Enter a value for “${metric.label}”.`;
  if (metric.kind === "status") {
    if (!["eq", "ne"].includes(row.operator)) return `“${metric.label}” can only be compared with equals or does not equal.`;
    if (metric.choices.length && !metric.choices.includes(value.toUpperCase())) return `“${metric.label}” must be one of: ${metric.choices.join(", ")}.`;
    return null;
  }
  if (metric.kind === "date") return DATE.test(value) ? null : `“${metric.label}” needs a date (YYYY-MM-DD) or today, today-7, today+3.`;
  if (!NUMBER.test(value)) return `“${metric.label}” needs a number.`;
  if (metric.kind === "days" && !/^-?\d+$/.test(value)) return `“${metric.label}” needs a whole number of days.`;
  return null;
}

/** What blocks a step, or null. Mirrors the API's validation. */
export function stepProblem(step: StepId, d: RuleDraft, source: Source | undefined): string | null {
  if (step === "source") {
    if (!d.name.trim()) return "Give the rule a name.";
    if (d.name.trim().length > 150) return "The name can be at most 150 characters.";
    if (isOther(d)) {
      const other = d.other_source.trim();
      if (other.length < 2) return "Name the other data source (at least 2 characters).";
      if (other.length > 100) return "The data source name can be at most 100 characters.";
      return null;
    }
    if (!source) return "Choose a data source.";
    return null;
  }
  // An "Other" source is not checked automatically, so it has no scope or conditions.
  if (isOther(d) && (step === "scope" || step === "conditions")) return null;
  if (!source && !isOther(d)) return "Choose a data source.";
  if (step === "scope" && source) {
    if (source.windowed && !wholeIn(d.window_days, 1, 90)) return "The period is 1 to 90 days.";
    if (d.scope.item && d.scope.category) return "Limit the rule to one item or one category, not both.";
    return null;
  }
  if (step === "conditions" && source) {
    if (!d.groups.length) return "Add at least one condition.";
    if (d.groups.length > MAX_GROUPS) return `Use at most ${MAX_GROUPS} condition groups.`;
    for (const g of d.groups) {
      if (!g.conditions.length) return "Every group needs at least one condition.";
      if (g.conditions.length > MAX_CONDITIONS) return `Use at most ${MAX_CONDITIONS} conditions in a group.`;
      for (const c of g.conditions) {
        const p = conditionProblem(c, source.metrics);
        if (p) return p;
      }
    }
    return null;
  }
  if (step === "timing") {
    if (!wholeIn(d.schedule_minutes, 5, 10080)) return "Check every 5 minutes to once a week.";
    if (!wholeIn(d.cooldown_minutes, 0, 43200)) return "The cooldown is 0 to 43,200 minutes (30 days).";
    return null;
  }
  if (step === "actions") return actionsProblem(d);
  return null;
}

export function actionsProblem(d: RuleDraft): string | null {
  if (!d.actions.length) return "Add at least one action.";
  if (d.actions.length > MAX_ACTIONS) return `Use at most ${MAX_ACTIONS} actions.`;
  for (const once of ["CREATE_TASK", "ESCALATE", "REQUIRE_ACK"] as const) {
    if (d.actions.filter((a) => a.type === once).length > 1) return `“${ACTION_LABEL[once]}” can be added once per rule.`;
  }
  for (const a of d.actions) {
    if (a.type === "EMAIL") {
      if (!hasRecipients(a.recipients) && !a.emails.length) return "Choose who receives the email: people, roles or email addresses.";
      const bad = a.emails.find((e) => !isEmailAddress(e));
      if (bad) return `“${bad}” is not a valid email address.`;
      if (new Set(a.emails.map((e) => e.toLowerCase())).size !== a.emails.length) return "An email address is listed more than once.";
      if (a.emails.length > MAX_EXTRA_EMAILS) return `Add at most ${MAX_EXTRA_EMAILS} additional email addresses.`;
    }
    if ((a.type === "IN_APP" || a.type === "REQUIRE_ACK") && !hasRecipients(a.recipients)) {
      return `Choose who receives the ${a.type === "IN_APP" ? "notification" : "acknowledgement request"}.`;
    }
    if (a.type === "EMAIL" && a.attach && (!a.report || !wholeIn(a.period_days, 1, 90))) return "Choose the report to attach and its period (1 to 90 days).";
    if (a.type === "CREATE_TASK" && !a.assignee_id) return "Choose who the task is assigned to.";
    if (a.type === "CREATE_TASK" && !wholeIn(a.due_in_days, 0, 30)) return "The task is due 0 to 30 days after the alert.";
    if (a.type === "REQUIRE_ACK" && a.remind_after_minutes.trim() && !wholeIn(a.remind_after_minutes, 5, 10080)) return "Remind after 5 to 10,080 minutes.";
    if (a.type === "GENERATE_REPORT" && (!a.report || !wholeIn(a.period_days, 1, 90))) return "Choose a report and its period (1 to 90 days).";
    if (a.type === "ESCALATE") {
      if (!a.levels.length || a.levels.length > 3) return "An escalation has 1 to 3 levels.";
      let previous = 0;
      for (const [i, l] of a.levels.entries()) {
        if (!wholeIn(l.delay_minutes, 5, 10080)) return `Level ${i + 1}: wait 5 to 10,080 minutes.`;
        if (+l.delay_minutes <= previous) return "Each escalation level must wait longer than the one before.";
        if (!hasRecipients(l.recipients)) return `Level ${i + 1}: choose who is told.`;
        if (!l.channels.length) return `Level ${i + 1}: choose email and/or in-app.`;
        previous = +l.delay_minutes;
      }
    }
  }
  if (d.notify_recovery && !d.actions.some((a) => a.type === "EMAIL" || a.type === "IN_APP")) {
    return "A recovery notice goes to the email or in-app recipients: add one.";
  }
  return null;
}

/** The first problem across all editable steps, with the step it is on. */
export function draftProblem(d: RuleDraft, source: Source | undefined): { step: StepId; message: string } | null {
  for (const s of ["source", "scope", "conditions", "timing", "actions"] as const) {
    const message = stepProblem(s, d, source);
    if (message) return { step: s, message };
  }
  return null;
}

const intOrNull = (v: string | undefined) => (v && v.trim() ? Number(v) : null);

/** The API body for POST/PUT /api/automation/rules and the preview. */
export function rulePayload(d: RuleDraft, source: Source | undefined, confirm = false) {
  const other = isOther(d);
  const scoped = (k: ScopeKey) => (!other && source?.scopes.includes(k) ? intOrNull(d.scope[k]) : null);
  return {
    name: d.name.trim(), description: d.description.trim() || null, data_source: d.data_source,
    other_source: other ? d.other_source.trim().replace(/\s+/g, " ") : null,
    window_days: !other && source?.windowed ? Number(d.window_days) : null, severity: d.severity,
    item_id: scoped("item"), category_id: scoped("category"), staff_id: scoped("staff"),
    supplier_id: scoped("supplier"), meal_session_id: scoped("meal_session"),
    conditions: other ? { logic: "AND", groups: [] } : { logic: d.logic, groups: d.groups.map((g) => ({ logic: g.logic,
      conditions: g.conditions.map((c) => ({ metric: c.metric, operator: c.operator, value: c.value.trim() })) })) },
    schedule_minutes: Number(d.schedule_minutes), cooldown_minutes: Number(d.cooldown_minutes),
    notify_recovery: d.notify_recovery, actions: d.actions.map(actionPayload), confirm,
  };
}

function actionPayload(a: ActionDraft) {
  switch (a.type) {
    case "EMAIL": return { type: a.type, recipients: a.recipients, ...(a.emails.length ? { emails: a.emails } : {}),
      template: a.template || null,
      subject: a.subject.trim() || null, intro: a.intro.trim() || null,
      ...(a.attach ? { attachment: { report: a.report, format: a.format, period_days: Number(a.period_days) } } : {}) };
    case "IN_APP": return { type: a.type, recipients: a.recipients };
    case "CREATE_TASK": return { type: a.type, assignee_id: Number(a.assignee_id), priority: a.priority, category: a.category,
      due_in_days: Number(a.due_in_days), title: a.title.trim() || null };
    case "ESCALATE": return { type: a.type, stop_when: a.stop_when, levels: a.levels.map((l) => ({
      delay_minutes: Number(l.delay_minutes), recipients: l.recipients, channels: l.channels })) };
    case "REQUIRE_ACK": return { type: a.type, recipients: a.recipients,
      remind_after_minutes: a.remind_after_minutes.trim() ? Number(a.remind_after_minutes) : null };
    case "GENERATE_REPORT": return { type: a.type, report: a.report, format: a.format, period_days: Number(a.period_days) };
  }
}

type SavedAction = Record<string, unknown> & { type: ActionType };
export type SavedRule = {
  id: number; name: string; description: string | null; data_source: string; source_label: string; other_source?: string | null;
  conditions: { logic: Logic; groups: Group[] }; condition_text: string;
  scope: Partial<Record<"item_id" | "category_id" | "staff_id" | "supplier_id" | "meal_session_id", number | null>>;
  window_days: number | null; schedule_minutes: number | null; cooldown_minutes: number | null; severity: AutoSeverity;
  notify_recovery: boolean; actions: SavedAction[]; is_enabled: boolean; version: number; created_by: string | null;
  updated_by: string | null; created_at: string; updated_at: string; last_evaluated_at: string | null;
  next_evaluation_at: string | null; last_status: string | null; last_error: string | null; open_alerts: number;
  can_edit: boolean;
};

const str = (v: unknown) => (v === null || v === undefined ? "" : String(v));
const rec = (v: unknown): Recipients => {
  const r = (v ?? {}) as Partial<Recipients>;
  return { users: [...(r.users ?? [])], roles: [...(r.roles ?? [])] };
};

/** A saved rule back into the builder's draft. */
export function draftFromRule(r: SavedRule): RuleDraft {
  return {
    name: r.name, description: r.description ?? "", data_source: r.data_source, other_source: r.other_source ?? "", window_days: str(r.window_days ?? 1),
    severity: r.severity, logic: r.conditions.logic,
    scope: { item: str(r.scope.item_id), category: str(r.scope.category_id), staff: str(r.scope.staff_id),
      supplier: str(r.scope.supplier_id), meal_session: str(r.scope.meal_session_id) },
    groups: r.conditions.groups.length
      ? r.conditions.groups.map((g) => ({ logic: g.logic, conditions: g.conditions.map((c) => ({ ...c })) }))
      : emptyDraft().groups,
    schedule_minutes: str(r.schedule_minutes ?? 60), cooldown_minutes: str(r.cooldown_minutes ?? 0),
    notify_recovery: r.notify_recovery,
    actions: r.actions.map((a): ActionDraft => {
      switch (a.type) {
        case "EMAIL": {
          const att = a.attachment as { report: string; format: "PDF" | "CSV"; period_days: number } | undefined;
          return { type: "EMAIL", recipients: rec(a.recipients),
            emails: Array.isArray(a.emails) ? (a.emails as unknown[]).map(String) : [], template: str(a.template), subject: str(a.subject),
            intro: str(a.intro), attach: !!att, report: att?.report ?? "", format: att?.format ?? "PDF",
            period_days: str(att?.period_days ?? 7) };
        }
        case "IN_APP": return { type: "IN_APP", recipients: rec(a.recipients) };
        case "CREATE_TASK": return { type: "CREATE_TASK", assignee_id: str(a.assignee_id), priority: str(a.priority),
          category: str(a.category), due_in_days: str(a.due_in_days), title: str(a.title) };
        case "ESCALATE": return { type: "ESCALATE", stop_when: a.stop_when as "ACKNOWLEDGED" | "RESOLVED",
          levels: (a.levels as { delay_minutes: number; recipients: Recipients; channels: ("EMAIL" | "IN_APP")[] }[])
            .map((l) => ({ delay_minutes: str(l.delay_minutes), recipients: rec(l.recipients), channels: [...l.channels] })) };
        case "REQUIRE_ACK": return { type: "REQUIRE_ACK", recipients: rec(a.recipients),
          remind_after_minutes: str(a.remind_after_minutes) };
        case "GENERATE_REPORT": return { type: "GENERATE_REPORT", report: str(a.report),
          format: (a.format as "PDF" | "CSV") ?? "PDF", period_days: str(a.period_days) };
      }
    }),
  };
}

/** "Every hour", "Every 15 minutes", "Every 2 days". */
export function everyText(minutes: number | null | undefined): string {
  if (!minutes) return "—";
  if (minutes % 1440 === 0) return minutes === 1440 ? "Once a day" : `Every ${minutes / 1440} days`;
  if (minutes % 60 === 0) return minutes === 60 ? "Every hour" : `Every ${minutes / 60} hours`;
  return `Every ${minutes} minutes`;
}

/** Who an action reaches, in words. */
export function recipientText(r: Recipients, people: Person[], roles: { key: string; label: string }[]): string {
  const parts = [...r.roles.map((k) => roles.find((x) => x.key === k)?.label ?? k),
    ...r.users.map((id) => people.find((p) => p.id === id)?.name ?? `User #${id}`)];
  return parts.length ? parts.join(", ") : "Nobody yet";
}

export type Execution = {
  id: number; alert_id: number; rule_id: number; rule_version: number; action_type: string; label: string;
  status: "PENDING" | "RUNNING" | "SUCCEEDED" | "FAILED" | "SKIPPED"; attempts: number; max_attempts: number;
  scheduled_for: string | null; started_at: string | null; finished_at: string | null;
  result: Record<string, unknown> | null; error: string | null; level: number | null;
  alert_title?: string; rule_name?: string;
};
export type Delivery = {
  id: number; alert_id: number | null; rule_id: number | null; execution_id: number | null; recipient: string | null;
  recipient_email: string; subject: string; template: string; status: "PENDING" | "SENDING" | "SENT" | "FAILED";
  attempts: number; max_attempts: number; last_error: string | null; next_attempt_at: string | null;
  created_at: string; sent_at: string | null; has_attachment: boolean;
};
export type Evaluation = {
  id: number; rule_id: number; rule_name: string; trigger: string; status: "SUCCESS" | "FAILED" | "SKIPPED";
  records_evaluated: number; matches: number; alerts_created: number; alerts_recovered: number; error: string | null;
  started_at: string; finished_at: string | null;
};
export type Preview = {
  source: string; subject: string; records_evaluated: number; subjects_evaluated: number; matches: number;
  expected_alerts: number; conditions: string; evaluated_for: string;
  matched: { key: string; label: string; link: string; would_alert: boolean; reason: string | null;
    outcomes: { metric: string; label: string; operator: Operator; expected: string; actual: string | null; met: boolean }[] }[];
  actions: { type: string; label: string; recipients: { id: number; name: string; role: string; has_email: boolean }[];
    /** Additional addresses not already reached through a recipient. */
    emails?: string[] }[];
};

/** What an automation action did, in a few words. */
export function resultText(ex: Execution): string {
  const r = ex.result ?? {};
  if (typeof r.reason === "string") return r.reason;
  if (typeof r.emails_queued === "number") return `${r.emails_queued} email${r.emails_queued === 1 ? "" : "s"} queued`;
  if (typeof r.task_id === "number") return `Task #${r.task_id}`;
  if (typeof r.rows === "number") return `${String(r.title ?? "Report")}: ${r.rows} rows (${String(r.format)})`;
  if (Array.isArray(r.notified)) return `${r.notified.length} notified`;
  if (Array.isArray(r.requested_from)) return `Asked ${r.requested_from.length} to acknowledge`;
  if (Array.isArray(r.reminded)) return `${r.reminded.length} reminded`;
  return "—";
}

export const EXECUTION_TONE: Record<Execution["status"], "neutral" | "brand" | "success" | "warning" | "danger"> = {
  PENDING: "warning", RUNNING: "brand", SUCCEEDED: "success", FAILED: "danger", SKIPPED: "neutral",
};
export const DELIVERY_TONE: Record<Delivery["status"], "neutral" | "brand" | "success" | "warning" | "danger"> = {
  PENDING: "warning", SENDING: "brand", SENT: "success", FAILED: "danger",
};
export const BLOCK_REASON: Record<string, string> = {
  ALREADY_OPEN: "Already has an open alert", DISMISSED: "Dismissed; waits until it clears", COOLDOWN: "In cooldown",
};
