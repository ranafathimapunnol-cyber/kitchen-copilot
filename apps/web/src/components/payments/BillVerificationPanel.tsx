"use client";

import { useEffect, useState } from "react";
import { CircleCheckBig, Send, ShieldCheck, XCircle } from "lucide-react";

import { api } from "@/lib/api/client";
import { billVerificationEndpoint } from "@/lib/api/endpoints";
import {
  VERIFICATION_LABELS,
  errorMessage,
  formatDateTime,
  verificationActions,
  type SupplierBill,
  type VerificationAction,
  type VerificationStatus,
} from "@/lib/payments";
import { useAuthorization } from "@/components/layout/AuthorizationContext";
import VerificationBadge from "@/components/payments/VerificationBadge";
import Alert from "@/components/ui/Alert";
import Button from "@/components/ui/Button";
import { Field, TextArea } from "@/components/ui/Field";

type HistoryEvent = {
  action: string;
  from: string | null;
  to: string | null;
  note: string | null;
  by: string | null;
  at: string;
};

const EVENT_LABELS: Record<string, string> = {
  RECORD: "Recorded",
  SUBMIT: "Submitted for verification",
  VERIFY: "Verified",
  REJECT: "Rejected",
};

/**
 * Verification of one bill: its status, who decided and the actions this
 * person may take. Verifying only records that the bill was checked against
 * the supplier's invoice and delivery; it never changes stock or payments.
 */
export default function BillVerificationPanel({
  bill,
  onChanged,
}: {
  bill: SupplierBill;
  onChanged: (next: SupplierBill) => void;
}) {
  const { role, permissions } = useAuthorization();
  const status = (bill.verification_status ?? "NOT_REVIEWED") as VerificationStatus;
  const actions = verificationActions(status, role, permissions);
  const [history, setHistory] = useState<HistoryEvent[] | null>(null);
  const [note, setNote] = useState("");
  const [rejecting, setRejecting] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    api
      .get<{ events: HistoryEvent[] }>(billVerificationEndpoint(bill.id))
      .then((response) => {
        if (active) setHistory(response.events);
      })
      .catch(() => {
        if (active) setHistory([]);
      });
    return () => {
      active = false;
    };
  }, [bill.id, bill.verification_status]);

  async function run(action: VerificationAction) {
    if (action === "reject" && !note.trim()) {
      setError("Give a reason for rejecting the bill.");
      return;
    }
    setBusy(true);
    setError("");
    try {
      const next = await api.post<SupplierBill>(billVerificationEndpoint(bill.id), {
        action,
        note: note.trim() || null,
      });
      setNote("");
      setRejecting(false);
      onChanged(next);
    } catch (err: unknown) {
      setError(errorMessage(err, "The verification could not be saved."));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section aria-labelledby="bill-verification-heading" className="space-y-3 rounded-lg border border-slate-200 p-4" data-bill-verification>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 id="bill-verification-heading" className="flex items-center gap-2 text-sm font-semibold text-slate-900">
          <ShieldCheck size={15} aria-hidden className="text-slate-500" />
          Verification
        </h3>
        <VerificationBadge status={status} />
      </div>
      {bill.verified_at && (status === "VERIFIED" || status === "REJECTED") && (
        <p className="text-sm text-slate-600">
          {status === "VERIFIED" ? "Verified" : "Rejected"} by {bill.verified_by_name ?? "a user"} on {formatDateTime(bill.verified_at)}
          {bill.verification_note ? `: “${bill.verification_note}”` : "."}
        </p>
      )}
      {status === "NOT_REVIEWED" && (
        <p className="text-sm text-slate-500">Recorded before bill verification was available.</p>
      )}
      {error && (
        <Alert tone="error" title="Not done">
          {error}
        </Alert>
      )}
      {actions.length > 0 && (
        <div className="space-y-3">
          {(rejecting || actions.includes("submit")) && (
            <Field label={rejecting ? "Reason for rejecting" : "Note (optional)"} required={rejecting}>
              {({ id, describedBy }) => (
                <TextArea id={id} aria-describedby={describedBy} rows={2} maxLength={500} value={note} onChange={(e) => setNote(e.target.value)} />
              )}
            </Field>
          )}
          <div className="flex flex-wrap gap-2">
            {actions.includes("submit") && (
              <Button variant="secondary" icon={<Send size={15} aria-hidden />} onClick={() => run("submit")} disabled={busy}>
                Submit for verification
              </Button>
            )}
            {actions.includes("verify") && !rejecting && (
              <Button icon={<CircleCheckBig size={15} aria-hidden />} onClick={() => run("verify")} disabled={busy}>
                Mark verified
              </Button>
            )}
            {actions.includes("reject") &&
              (rejecting ? (
                <>
                  <Button variant="danger" icon={<XCircle size={15} aria-hidden />} onClick={() => run("reject")} disabled={busy}>
                    Reject bill
                  </Button>
                  <Button variant="ghost" onClick={() => { setRejecting(false); setError(""); }} disabled={busy}>
                    Back
                  </Button>
                </>
              ) : (
                <Button variant="ghost" icon={<XCircle size={15} aria-hidden />} onClick={() => setRejecting(true)} disabled={busy}>
                  Reject…
                </Button>
              ))}
          </div>
          <p className="text-xs text-slate-500">Verification never changes stock, payments or the payment status.</p>
        </div>
      )}
      {history && history.length > 0 && (
        <ol className="space-y-1.5 border-t border-slate-100 pt-3 text-xs text-slate-600" data-verification-history>
          {history.map((event, index) => (
            <li key={index}>
              <span className="font-medium text-slate-800">
                {event.action === "RECORD"
                  ? `Recorded as ${VERIFICATION_LABELS[(event.to ?? "DRAFT") as VerificationStatus]?.toLowerCase() ?? event.to}`
                  : EVENT_LABELS[event.action] ?? event.action}
              </span>
              {" · "}
              {event.by ?? "a user"} · {formatDateTime(event.at)}
              {event.note ? ` · “${event.note}”` : ""}
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}
