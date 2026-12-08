/**
 * Supplier bill verification (M9, 5 Dec 2026): whether a bill has been
 * checked against the supplier's invoice and delivery. Kept apart from the
 * payment status, and never changes stock or payments.
 *
 * This module has no imports, so `node --test` can run its tests directly.
 */

/** Whether a bill has been checked against the delivery and invoice. Kept
 * apart from the payment status; NOT_REVIEWED = recorded before M9. */
export type VerificationStatus = "DRAFT" | "PENDING" | "VERIFIED" | "REJECTED" | "NOT_REVIEWED";

export const VERIFICATION_LABELS: Record<VerificationStatus, string> = {
  DRAFT: "Draft",
  PENDING: "Pending verification",
  VERIFIED: "Verified",
  REJECTED: "Rejected",
  NOT_REVIEWED: "Not reviewed",
};

export type VerificationAction = "submit" | "verify" | "reject";

/** Which verification actions a person may take on a bill in this state.
 * Mirrors POST /api/purchases/{id}/verification: submitting needs
 * purchase_bill.create or .update; verifying and rejecting need .update. */
export function verificationActions(
  status: VerificationStatus | undefined,
  role: string,
  permissions: string[],
): VerificationAction[] {
  const admin = role.toUpperCase() === "ADMIN";
  const canUpdate = admin || permissions.includes("purchase_bill.update");
  const canSubmit = canUpdate || permissions.includes("purchase_bill.create");
  const state = status ?? "NOT_REVIEWED";
  const out: VerificationAction[] = [];
  if (canSubmit && (state === "DRAFT" || state === "REJECTED")) out.push("submit");
  if (canUpdate && (state === "PENDING" || state === "NOT_REVIEWED")) out.push("verify", "reject");
  return out;
}
