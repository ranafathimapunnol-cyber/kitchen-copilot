"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { ClipboardCheck, History, Inbox } from "lucide-react";

import { api } from "@/lib/api/client";
import { AGENT_ENDPOINT } from "@/lib/api/endpoints";
import {
  ACTION_LABELS, PROPOSAL_STATUS_LABELS, PROPOSAL_STATUS_TONES, proposalLines, requestActions, rupees,
  type AgentProposal, type ProposalStatus,
} from "@/lib/agent";
import { errorMessage, formatDateTime } from "@/lib/payments";
import { useAuthorization } from "@/components/layout/AuthorizationContext";
import { useCopilot } from "@/components/copilot/CopilotProvider";
import Badge from "@/components/ui/Badge";
import Button from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import Modal from "@/components/ui/Modal";
import PageHeader from "@/components/ui/PageHeader";
import SegmentedControl from "@/components/ui/SegmentedControl";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/ui/States";
import { TBody, TD, TH, THead, TR, Table } from "@/components/ui/Table";

type Filter = "WAITING" | "DRAFT" | "DONE" | "CLOSED" | "ALL";
const FILTERS: Record<Filter, ProposalStatus[] | null> = {
  WAITING: ["PENDING", "APPROVED"], DRAFT: ["DRAFT"], DONE: ["EXECUTED", "FAILED"], CLOSED: ["REJECTED", "CANCELLED", "EXPIRED"], ALL: null,
};
type Detail = AgentProposal & { history: { id: number; action: string; user_name: string; at: string; details: Record<string, unknown> }[] };
type Other = { title: string; link: string };
const HISTORY_LABELS: Record<string, string> = {
  REQUESTED: "Requested", SUBMIT: "Submitted for approval", APPROVE: "Approved", REJECT: "Rejected", CANCEL: "Cancelled",
  EXECUTED: "Carried out", EXECUTION_FAILED: "Could not be carried out",
};

/** Task section: every approval request Kitchen Copilot prepared, for the
 * people who asked for them and the people who may decide them. */
export default function ApprovalsPage() {
  const { role } = useAuthorization();
  const copilot = useCopilot();
  const [filter, setFilter] = useState<Filter>("WAITING");
  const [items, setItems] = useState<AgentProposal[] | null>(null);
  const [error, setError] = useState("");
  const [open, setOpen] = useState<Detail | null>(null);
  const [other, setOther] = useState<Other[]>([]);

  const load = useCallback(() => {
    api.get<{ items: AgentProposal[] }>(`${AGENT_ENDPOINT}/proposals`)
      .then((r) => { setItems(r.items); setError(""); })
      .catch((err: unknown) => setError(errorMessage(err, "Unable to load the approval requests.")));
  }, []);
  useEffect(() => { load(); }, [load]);
  useEffect(() => copilot.onProposalChange((p) => {
    load();
    setOpen((d) => (d && d.id === p.id ? { ...d, ...p } : d));
  }), [copilot, load]);
  useEffect(() => {
    if (role !== "ADMIN" && role !== "KITCHEN_MANAGER") return;
    api.get<{ items: Other[] }>("/api/operations/alerts?type=PENDING_APPROVAL").then((r) => setOther(r.items)).catch(() => undefined);
  }, [role]);

  async function openDetail(p: AgentProposal) {
    try {
      setOpen(await api.get<Detail>(`${AGENT_ENDPOINT}/proposals/${p.id}`));
    } catch (err) {
      setError(errorMessage(err, "Unable to open the request."));
    }
  }

  const statuses = FILTERS[filter];
  const shown = (items ?? []).filter((p) => !statuses || statuses.includes(p.status as ProposalStatus));
  const waiting = (items ?? []).filter((p) => p.status === "PENDING" && p.can_decide).length;

  return (
    <div className="space-y-6 pb-6">
      <PageHeader eyebrow="Task" icon={ClipboardCheck} title="Approvals"
        description="Requests prepared by Kitchen Copilot, such as stock receipts and purchase orders. Nothing changes in stock, bills or orders until a person allowed to record it approves the request (the requester too, if they hold that right)." />
      {waiting > 0 && (
        <p role="status" className="rounded-2xl border border-amber-200 bg-amber-50/70 px-4 py-3 text-sm text-amber-900">
          {waiting === 1 ? "One request is" : `${waiting} requests are`} waiting for your decision.
        </p>
      )}
      {other.length > 0 && (
        <div className="flex flex-wrap gap-2" data-other-approvals>
          {other.map((o) => (
            <Link key={o.title} href={o.link} className="inline-flex items-center rounded-full border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:border-slate-400">
              {o.title}
            </Link>
          ))}
        </div>
      )}
      <SegmentedControl label="Show" value={filter} onChange={setFilter} options={[
        { value: "WAITING", label: "Waiting" }, { value: "DRAFT", label: "Drafts" }, { value: "DONE", label: "Executed or failed" },
        { value: "CLOSED", label: "Rejected or cancelled" }, { value: "ALL", label: "All" }]} />
      <Card>
        {error ? <ErrorState className="m-4" message={error} onRetry={load} /> : !items ? <div className="p-4"><TableSkeleton rows={4} columns={6} /></div>
          : shown.length === 0 ? <EmptyState compact className="m-4" icon={Inbox} title="No requests here"
              description="Ask Kitchen Copilot, for example “Add 400 kg of rice to stock”, to prepare one." />
          : (
            <Table minWidth="900px">
              <THead><TR><TH>#</TH><TH>Type</TH><TH>Requested by</TH><TH>Item or operation</TH><TH>Quantity</TH><TH>Supplier</TH>
                <TH align="right">Cost</TH><TH>Submitted</TH><TH>Status</TH></TR></THead>
              <TBody>
                {shown.map((p) => {
                  const d = p.payload as Record<string, string | undefined>;
                  const s = p.status as ProposalStatus;
                  return (
                    <TR key={p.id}>
                      <TD className="tabular-nums">{p.id}</TD>
                      <TD>{ACTION_LABELS[p.action_type] ?? p.action_type}</TD>
                      <TD>{p.created_by_name}{p.mine ? " (you)" : ""}</TD>
                      <TD className="max-w-[18rem] truncate">
                        <button type="button" data-row={p.id} onClick={() => void openDetail(p)}
                          className="font-medium text-brand-700 underline-offset-2 hover:underline">{d.item_name ?? p.title}</button>
                      </TD>
                      <TD>{d.requested_quantity ? `${d.requested_quantity} ${d.requested_unit ?? ""}` : "—"}</TD>
                      <TD>{d.supplier_name ?? "—"}</TD>
                      <TD align="right" className="tabular-nums">{d.total ? rupees(d.total) : "—"}</TD>
                      <TD>{formatDateTime(p.created_at)}</TD>
                      <TD><Badge tone={PROPOSAL_STATUS_TONES[s] ?? "neutral"} dot>{PROPOSAL_STATUS_LABELS[s] ?? p.status}</Badge></TD>
                    </TR>
                  );
                })}
              </TBody>
            </Table>
          )}
      </Card>

      {open && (
        <Modal open onClose={() => setOpen(null)} size="lg" title={`Request #${open.id}`} description={open.title}
          footer={<RequestButtons p={open} onClose={() => setOpen(null)} />}>
          <div className="space-y-4 text-sm" data-request-detail>
            <Badge tone={PROPOSAL_STATUS_TONES[open.status as ProposalStatus] ?? "neutral"} dot>{PROPOSAL_STATUS_LABELS[open.status as ProposalStatus] ?? open.status}</Badge>
            <ul className="list-disc space-y-0.5 pl-5 text-slate-700">{proposalLines(open).map((l, i) => <li key={i}>{l}</li>)}</ul>
            <p className="text-slate-600">{open.rationale}</p>
            {open.status === "EXECUTED" && open.result.href && (
              <p className="text-emerald-700">Carried out: {open.result.number}{open.result.new_stock ? `; stock is now ${open.result.new_stock} ${open.result.unit ?? ""}` : ""}.{" "}
                <Link className="font-medium underline" href={open.result.href}>Open the record</Link></p>
            )}
            {open.status === "FAILED" && <p className="text-red-700">Not carried out (nothing changed): {open.error}</p>}
            <div>
              <p className="mb-2 flex items-center gap-1.5 font-semibold text-slate-900"><History size={14} aria-hidden /> History</p>
              <ol className="space-y-1.5 border-l border-slate-200 pl-4" data-history>
                {open.history.map((h) => (
                  <li key={`${h.action}-${h.id}`}>
                    <span className="font-medium text-slate-800">{HISTORY_LABELS[h.action] ?? h.action}</span>
                    <span className="text-slate-500"> · {h.user_name} · {formatDateTime(h.at)}</span>
                    {typeof h.details?.reason === "string" && <span className="text-slate-600">: {h.details.reason}</span>}
                    {typeof h.details?.note === "string" && h.details.note && <span className="text-slate-600">: {h.details.note}</span>}
                  </li>
                ))}
              </ol>
            </div>
          </div>
        </Modal>
      )}
    </div>
  );
}

function RequestButtons({ p, onClose }: { p: AgentProposal; onClose: () => void }) {
  const copilot = useCopilot();
  const can = requestActions(p);
  return (
    <>
      <Button variant="secondary" onClick={onClose}>Close</Button>
      {can.cancel && <Button variant="ghost" onClick={() => copilot.requestAction(p, "cancel")}>Cancel request</Button>}
      {can.submit && <Button onClick={() => copilot.requestAction(p, "submit")} data-submit>Submit for approval</Button>}
      {can.decide && <Button variant="secondary" onClick={() => copilot.requestDecision(p, false)}>Reject</Button>}
      {can.decide && <Button onClick={() => copilot.requestDecision(p, true)} data-approve>
        {p.action_type === "RECORD_STOCK_RECEIPT" ? "Approve and record" : "Approve"}</Button>}
    </>
  );
}
