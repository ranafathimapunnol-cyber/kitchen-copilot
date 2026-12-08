/**
 * Portion standards and item classification (Stage 6; meal plans were
 * removed on 4 Dec 2026): API shapes, labels and who may do
 * what (docs/STAGE-6-PLANNING-PLAN.md). The API re-checks every rule.
 *
 * - Planning is ADMIN and KITCHEN_MANAGER work (6-3, 6-4): the planning
 *   codes (portion_standard.*, meal_plan.*) are not STAFF-assignable and the
 *   API refuses STAFF whatever grants exist.
 * - Approving standards and plans: ADMIN and KITCHEN_MANAGER (6-5; approving
 *   one's own draft is allowed — interim until client question Q3).
 * - Item kind: set or changed by ADMIN and KITCHEN_MANAGER only (6-8).
 *
 * Interim (not client decisions): effective-dated versions plus one-day
 * overrides (client questions §5.3); explicit conversions only (Q7/Q8);
 * same-named meal sessions reported, never linked (C5); cancel-and-replace
 * for approved plans (proposal §4.2).
 */

import type { Page } from "@/lib/payments";

export type ItemKind = "RAW" | "PREPARED" | "OUTSOURCED";
export const ITEM_KINDS: ItemKind[] = ["RAW", "PREPARED", "OUTSOURCED"];
export const KIND_LABELS: Record<ItemKind, string> = { RAW: "Raw", PREPARED: "Prepared", OUTSOURCED: "Outsourced" };

export type StandardStatus = "DRAFT" | "APPROVED" | "CANCELLED";
export type StandardState = "DRAFT" | "CANCELLED" | "IN_EFFECT" | "SCHEDULED" | "SUPERSEDED";
export const STANDARD_STATE_LABELS: Record<StandardState, string> = {
  DRAFT: "Draft — needs approval",
  CANCELLED: "Cancelled",
  IN_EFFECT: "In effect",
  SCHEDULED: "Scheduled",
  SUPERSEDED: "Superseded",
};
export const STANDARD_STATE_TONES: Record<StandardState, "warning" | "success" | "neutral" | "brand"> = {
  DRAFT: "warning",
  CANCELLED: "neutral",
  IN_EFFECT: "success",
  SCHEDULED: "brand",
  SUPERSEDED: "neutral",
};
export const SOURCE_LABELS: Record<string, string> = {
  MANUAL: "Entered",
  COPIED: "Copied from menu main items",
  SUGGESTED: "Suggested from past meals",
};

export type UnitChoice = { id: number; symbol: string; dimension: string; factor_to_base: string };

export type HistoryEntry = { id: number; action: string; user_name: string | null; created_at: string; details: Record<string, unknown> };

export const STANDARD_HISTORY_LABELS: Record<string, string> = {
  CREATE: "Draft created",
  UPDATE: "Draft changed",
  APPROVE: "Approved",
  CANCEL: "Cancelled",
};
export type StandardRow = {
  id: number;
  menu_id: number;
  menu_name: string | null;
  meal_session_name: string | null;
  item_id: number;
  item_name: string | null;
  item_kind: ItemKind | null;
  quantity_per_person: string;
  unit_id: number;
  unit_symbol: string | null;
  base_unit_symbol: string | null;
  effective_from: string;
  version_no: number | null;
  status: StandardStatus;
  state: StandardState;
  source: string;
  copied_from_menu_main_item_id: number | null;
  notes: string | null;
  created_by_name: string | null;
  created_at: string;
  approved_by_name: string | null;
  approved_at: string | null;
  cancelled_by_name: string | null;
  cancelled_at: string | null;
  cancellation_reason: string | null;
};

export type StandardDetail = StandardRow & {
  today: string;
  approval_problems: string[];
  versions: StandardRow[];
  basis: { meal_record_id: number; meal_date: string; meal_session_name: string | null; quantity_used: string; unit_symbol: string | null; people_served: number }[];
  basis_totals: { quantity_used: string; people_served: number; per_person: string; unit_symbol: string | null } | null;
  history: HistoryEntry[];
};

export type StandardListResponse = Page<StandardRow> & { today: string; status_counts: Record<StandardStatus, number> };

export type StandardOptions = {
  today: string;
  menus: { id: number; name: string; meal_session_id: number; meal_session_name: string | null }[];
  items: { id: number; name: string; item_kind: ItemKind | null; base_unit_id: number; base_unit_symbol: string | null; unit_choices: UnitChoice[] }[];
};

export type CopyResult = {
  menu_id: number;
  menu_name: string;
  created: { id: number; item_name: string; quantity_per_person: string; unit_symbol: string | null }[];
  skipped: { menu_main_item_id: number; item_name: string; reason: string }[];
  note: string;
};

export type SuggestionRecord = {
  id: number;
  meal_date: string;
  meal_session_name: string | null;
  actual_total: number | null;
  net_quantity: string;
  unit_symbol: string | null;
};

export type Suggestion = {
  item_name: string;
  base_unit_symbol: string | null;
  records: { meal_record_id: number; meal_date: string; meal_session_name: string | null; status: string; people_served: number | null;
    quantity_used: string | null; included: boolean; excluded_reason: string | null }[];
  included_count: number;
  total_quantity_used: string;
  total_people_served: number;
  per_person_in_base_unit: string | null;
  unit_symbol: string | null;
  per_person_in_unit: string | null;
  suggested_quantity_per_person: string | null;
};

export const canPlan = (role: string) => ["ADMIN", "KITCHEN_MANAGER"].includes(role.toUpperCase());
/** Approving standards and plans, cancelling approved plans, classifying items. */
export const canApprovePlanning = canPlan;
export const canClassifyItems = canPlan;
