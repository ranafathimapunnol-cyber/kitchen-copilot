/** Kitchen Copilot (Stage 12) API types. */

export type WorkflowId = "plan_procure" | "explain_spending" | "stock_difference" | "attention";

export type AgentStatus = {
  enabled: boolean;
  reader: "rules" | "gemini";
  external_model: string | null;
  procedures_loaded: number;
  workflows: Record<WorkflowId, boolean>;
  proposal_ttl_hours: number;
  /** Whether the AI model answers (checked by the server; never the key). */
  llm?: { state: "off" | "no_key" | "ready" | "unavailable"; model?: string; message?: string };
  data_policy?: string;
};

export type AgentBlock =
  | { type: "table"; title: string; columns: string[]; rows: string[][]; note?: string }
  | { type: "list"; title: string; items: string[] };

export type AgentPayload = {
  status?: "answered" | "needs_info" | "not_allowed" | "error";
  workflow?: string | null;
  plan?: string[];
  blocks?: AgentBlock[];
  choices?: { label: string; text: string }[];
  links?: { label: string; href: string }[];
  sources?: { source: string; title: string; excerpt: string }[];
  proposal_ids?: number[];
  reader?: string;
  notes?: string[];
  /** The screen the question was asked from. */
  page?: string | null;
  /** Tool calls of this turn (permission-checked reads). */
  tools?: { name: string; ok: boolean; ms: number }[];
  /** The planner's reading of the message (internal; never shown). */
  intent?: { category?: string | null } | null;
};

export type AgentMessage = {
  id: number;
  role: "user" | "assistant";
  content: string;
  payload: AgentPayload;
  created_at: string;
};

export type AgentProposal = {
  id: number;
  conversation_id: number;
  workflow: string;
  action_type: string;
  title: string;
  rationale: string;
  payload: Record<string, unknown>;
  status: ProposalStatus;
  required_permission: string;
  created_at: string;
  created_by_name: string | null;
  decided_by_name: string | null;
  decided_at: string | null;
  decision_note: string | null;
  result: { entity?: string; id?: number; number?: string; href?: string; item?: string; new_stock?: string; quantity?: string; unit?: string; total?: string };
  error: string | null;
  can_decide: boolean;
  /** 4 Dec 2026: the requester submits or cancels; anyone the server allows decides (the requester too). */
  can_submit?: boolean;
  can_cancel?: boolean;
  mine?: boolean;
};

/** DRAFT -> PENDING -> APPROVED -> EXECUTED | FAILED, or REJECTED, CANCELLED, EXPIRED. */
export type ProposalStatus = "DRAFT" | "PENDING" | "APPROVED" | "EXECUTING" | "EXECUTED" | "FAILED" | "REJECTED" | "CANCELLED" | "EXPIRED";
export const PROPOSAL_STATUS_LABELS: Record<ProposalStatus, string> = {
  DRAFT: "Draft", PENDING: "Waiting for approval", APPROVED: "Approved, being carried out", EXECUTING: "Being carried out",
  EXECUTED: "Done", FAILED: "Failed", REJECTED: "Rejected", CANCELLED: "Cancelled", EXPIRED: "Expired",
};
export const PROPOSAL_STATUS_TONES: Record<ProposalStatus, "neutral" | "warning" | "success" | "danger" | "brand"> = {
  DRAFT: "neutral", PENDING: "warning", APPROVED: "brand", EXECUTING: "brand", EXECUTED: "success", FAILED: "danger",
  REJECTED: "neutral", CANCELLED: "neutral", EXPIRED: "neutral",
};

/** What the person can do with a request now (the server checks again). */
export function requestActions(p: Pick<AgentProposal, "status" | "can_decide" | "can_submit" | "can_cancel">) {
  return {
    submit: p.status === "DRAFT" && Boolean(p.can_submit),
    cancel: (p.status === "DRAFT" || p.status === "PENDING") && Boolean(p.can_cancel),
    decide: p.status === "PENDING" && p.can_decide,
  };
}

export type AgentStep = {
  id: number; message_id: number | null; seq: number; kind: string; name: string;
  input: unknown; output: unknown; ok: boolean; duration_ms: number; created_at: string;
};

export const WORKFLOW_LABELS: Record<string, string> = {
  ops: "Operations",
  plan_procure: "Plan and procure",
  explain_spending: "Explain spending",
  stock_difference: "Stock difference",
  attention: "What needs attention",
};

/** Readable names of the agent's tools (app/agent/tools.py). */
export const TOOL_LABELS: Record<string, string> = {
  meal_options: "Meal sessions and menus",
  plan_requirements: "Meal requirements",
  last_suppliers: "Recent suppliers",
  procedures: "Approved procedures",
  spending_comparison: "Spending comparison",
  operations_overview: "Operations overview",
  headcount_summary: "Headcount",
  find_item: "Item record",
  latest_count_line: "Latest stock count",
  item_movements: "Stock ledger",
  unposted_documents: "Unposted documents",
  // Operations tools (4 Dec 2026).
  gemini_plan: "AI planning (names only)",
  get_inventory_status: "Stock",
  get_low_stock_items: "Low stock",
  get_expiry_alerts: "Expiring stock",
  get_stock_movements: "Stock movements",
  search_suppliers: "Suppliers",
  get_supplier_item_prices: "Supplier prices",
  compare_suppliers: "Supplier comparison",
  get_purchase_summary: "Purchase spending",
  get_purchase_history: "Purchase history",
  suggest_purchases: "Purchase suggestions",
  get_pending_approvals: "Pending approvals",
  get_task_summary: "Tasks",
  get_operational_alerts: "Operational alerts",
  get_dashboard_summary: "Dashboard figures",
  get_meal_headcount: "Headcount",
  get_daily_menu: "Menu",
  get_meal_records: "Meal records",
  get_outsourced_food: "Outsourced food",
  get_consumption_summary: "Consumption",
  generate_report: "Report",
  create_stock_receipt_request: "Stock receipt request",
  create_purchase_request: "Purchase request",
};

/** A workflow badge for the reply, or null. Everyday questions ("ops") and
 * conversation (no workflow) get none, so internal names never show. */
export function workflowBadge(workflow: string | null | undefined): string | null {
  if (!workflow || workflow === "ops") return null;
  return WORKFLOW_LABELS[workflow] ?? null;
}

/** Conversation, general questions and clarifying questions read no records,
 * so they never show "How I worked on this". */
const CONVERSATIONAL = new Set(["GREETING", "GENERAL_CONVERSATION", "WELLBEING", "CAPABILITIES", "GENERAL_KNOWLEDGE",
  "HELP", "CLARIFICATION"]);

/** The steps worth showing under "How I worked on this": none for
 * conversation or a question back, blank entries dropped. */
export function visibleSteps(plan: string[] | null | undefined, payload?: AgentPayload): string[] {
  if (payload && (payload.status === "needs_info" || CONVERSATIONAL.has(payload.intent?.category ?? ""))) return [];
  return (plan ?? []).map((s) => (typeof s === "string" ? s.trim() : "")).filter(Boolean);
}

export type Suggestion = { text: string; workflow: WorkflowId };

/** The topic of a screen, for the panel's "Viewing …" line and suggestions. */
const PAGE_TOPICS: { prefixes: string[]; topic: string; suggestions: Suggestion[] }[] = [
  {
    prefixes: ["/dashboard/stock", "/dashboard/items", "/dashboard/opening-stock", "/dashboard/kitchen-issues", "/dashboard/waste-tracking", "/dashboard/consumption", "/dashboard/categories", "/dashboard/waste", "/dashboard/ledger", "/dashboard/inventory-reports"],
    topic: "stock",
    suggestions: [
      { text: "What needs attention on this screen?", workflow: "attention" },
      { text: "Investigate the latest stock count difference", workflow: "stock_difference" },
    ],
  },
  {
    prefixes: ["/dashboard/purchase-orders", "/dashboard/receipts", "/dashboard/supplier", "/dashboard/purchase-payment-report", "/dashboard/purchases"],
    topic: "purchasing",
    suggestions: [
      { text: "What needs attention on this screen?", workflow: "attention" },
      { text: "Why did spending change this month?", workflow: "explain_spending" },
      { text: "Plan tomorrow's lunch and tell me what to buy", workflow: "plan_procure" },
    ],
  },
  {
    prefixes: ["/dashboard/meals", "/dashboard/meal-sessions", "/dashboard/menus", "/dashboard/menu-main-items", "/dashboard/portion-standards", "/dashboard/outsourced-food", "/dashboard/menu"],
    topic: "meals and planning",
    suggestions: [
      { text: "What needs attention on this screen?", workflow: "attention" },
      { text: "Plan tomorrow's lunch for 450 people and tell me what to buy", workflow: "plan_procure" },
    ],
  },
  {
    prefixes: ["/dashboard/analytics", "/dashboard/reports", "/dashboard/cost-tracking", "/dashboard/price-analysis"],
    topic: "spending and reports",
    suggestions: [
      { text: "Why did food spending go up this month compared with last month?", workflow: "explain_spending" },
      { text: "What needs attention on this screen?", workflow: "attention" },
    ],
  },
];

const GENERAL: Suggestion[] = [
  { text: "What needs my attention today?", workflow: "attention" },
  { text: "Plan tomorrow's lunch for 450 people and tell me what to buy", workflow: "plan_procure" },
  { text: "Why did spending change this month?", workflow: "explain_spending" },
  { text: "Today's rice count is below the system. Find out why.", workflow: "stock_difference" },
];

function topicOf(pathname: string) {
  return PAGE_TOPICS.find((t) => t.prefixes.some((p) => pathname === p || pathname.startsWith(p.endsWith("supplier") ? p : `${p}/`) || pathname.startsWith(`${p}-`)));
}

export function pageTopic(pathname: string): string | null {
  return topicOf(pathname)?.topic ?? null;
}

/** Questions to offer on a screen, limited to jobs this user may run. */
export function suggestionsFor(pathname: string, workflows: Partial<Record<WorkflowId, boolean>>): Suggestion[] {
  const list = topicOf(pathname)?.suggestions ?? GENERAL;
  return list.filter((s) => workflows[s.workflow]);
}

/** The path sent as page context (the API accepts /dashboard paths only). */
export function pageContext(pathname: string): string | null {
  return /^\/dashboard(\/[a-z0-9-]+){0,4}$/.test(pathname) ? pathname : null;
}

export const ACTION_LABELS: Record<string, string> = {
  RECORD_STOCK_RECEIPT: "Stock receipt",
  CREATE_PURCHASE_ORDER_DRAFT: "Create draft purchase order",
  RAISE_STOCK_ADJUSTMENT_REQUEST: "Raise stock adjustment request",
};

export const EXAMPLES = [
  { label: "Best supplier", text: "Which supplier has the lowest rice price?" },
  { label: "Low stock", text: "Which items are below minimum stock?" },
  { label: "Receive stock", text: "Add 400 kg of rice to stock" },
  { label: "Explain spending", text: "Why did food spending go up this month compared with last month?" },
  { label: "Stock difference", text: "Today's rice count is below the system. Find out why and prepare an adjustment." },
];

/** Readable lines for a proposal's payload (what exactly will be created). */
/** "1440.00" -> "₹1,440.00" (Indian grouping), as the API's answers show it. */
export function rupees(v: unknown): string {
  const n = Number(v);
  return v !== null && v !== undefined && v !== "" && Number.isFinite(n)
    ? `₹${n.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}` : "—";
}

export function proposalLines(p: AgentProposal): string[] {
  const d = p.payload as Record<string, unknown>;
  if (p.action_type === "RECORD_STOCK_RECEIPT") {
    const converted = d.requested_unit && d.requested_unit !== d.unit ? ` (${d.quantity} ${d.unit})` : "";
    return [`Item: ${d.item_name}`, `Quantity: ${d.requested_quantity} ${d.requested_unit}${converted}`, `Supplier: ${d.supplier_name}`,
      `Unit price: ${rupees(d.unit_rate)} per ${d.unit} · total ${rupees(d.total)}`, `Reference: ${d.reference ?? "none (an internal reference is used)"}`,
      `Stock: ${d.current_stock} → ${d.expected_stock} ${d.unit} when approved`];
  }
  if (p.action_type === "CREATE_PURCHASE_ORDER_DRAFT") {
    const items = (d.items as { item_name: string; quantity: string; unit_symbol: string }[]) ?? [];
    return [`Supplier: ${d.supplier_name}`, ...items.map((i) => `${i.item_name}: ${i.quantity} ${i.unit_symbol}`),
      d.expected_date ? `Expected by ${d.expected_date}` : "No expected date"];
  }
  if (p.action_type === "RAISE_STOCK_ADJUSTMENT_REQUEST") {
    return [`Count: ${d.count_number}`, `${d.item_name}: ${d.difference} ${d.unit}`, `Reason: ${d.reason}`];
  }
  return [];
}
