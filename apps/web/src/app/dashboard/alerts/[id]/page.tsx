"use client";

import { use, useEffect, useState } from "react";
import Link from "next/link";
import { ArrowLeft, BellRing, CheckCheck, CircleCheck, Download, EyeOff } from "lucide-react";

import { api, apiDownload } from "@/lib/api/client";
import { errorMessage, formatDateTime } from "@/lib/payments";
import { ALERTS_API, SEVERITY_TONE, alertAccess, titleCase, type AlertRow } from "@/lib/ops";
import { AUTOMATION_API, DELIVERY_TONE, EXECUTION_TONE, resultText, type Delivery, type Execution } from "@/lib/automation";
import { useAuthorization } from "@/components/layout/AuthorizationContext";
import ResolveModal from "@/components/alerts/ResolveModal";
import Badge from "@/components/ui/Badge";
import Button from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import PageHeader from "@/components/ui/PageHeader";
import { ErrorState, TableSkeleton } from "@/components/ui/States";
import { TBody, TD, TH, THead, TR, Table } from "@/components/ui/Table";
import { useToast } from "@/components/ui/Toast";

type Outcome = { label: string; operator: string; expected: string; actual: string | null; met: boolean };
type Detail = AlertRow & {
  context: { subject?: string; link?: string; outcomes?: Outcome[]; conditions?: string; window_days?: number | null;
    values?: Record<string, string | null>; details?: Record<string, unknown>; evaluated_for?: string; trigger?: string };
  rule: { id: number; name: string; condition_type: string; data_source: string | null; version: number; is_enabled: boolean };
  executions: Execution[]; emails: Delivery[];
  task: { id: number; title: string; status: string; assigned_to: string | null; due_date: string | null } | null;
  acknowledgements: { user: string | null; acknowledged_at: string | null }[];
  history: { action: string; user: string | null; details: Record<string, unknown>; at: string }[];
};
const SYMBOL: Record<string, string> = { eq: "=", ne: "≠", gt: ">", lt: "<", gte: "≥", lte: "≤" };

export default function AlertDetailPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const toast = useToast();
  const { role, permissions } = useAuthorization();
  const can = alertAccess(role, permissions);
  const [alert, setAlert] = useState<Detail | null>(null);
  const [error, setError] = useState("");
  const [reloadKey, setReloadKey] = useState(0);
  const [closing, setClosing] = useState<"resolve" | "dismiss" | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let active = true;
    api.get<Detail>(`${AUTOMATION_API}/alerts/${id}`)
      .then((a) => { if (active) { setAlert(a); setError(""); } })
      .catch((err: unknown) => active && setError(errorMessage(err, "Unable to load the alert.")));
    return () => { active = false; };
  }, [id, reloadKey]);

  async function acknowledge() {
    setBusy(true);
    try {
      await api.post(`${ALERTS_API}/${id}/acknowledge`);
      toast.success("Alert acknowledged.");
      setReloadKey((k) => k + 1);
    } catch (err: unknown) {
      toast.error(errorMessage(err, "Unable to acknowledge the alert."));
    } finally {
      setBusy(false);
    }
  }

  async function download(ex: Execution) {
    try {
      const { blob, filename } = await apiDownload(`${AUTOMATION_API}/executions/${ex.id}/report`);
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = filename ?? `report-${ex.id}`;
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(url);
    } catch (err: unknown) {
      toast.error(errorMessage(err, "The report could not be downloaded."));
    }
  }

  const open = alert && (alert.status === "OPEN" || alert.status === "ACKNOWLEDGED");
  return (
    <div className="space-y-6 pb-6">
      <PageHeader eyebrow="Alerts" icon={BellRing} title={alert?.title ?? "Alert"}
        description={alert ? `${alert.rule.name} · raised ${formatDateTime(alert.triggered_at)}` : undefined}
        actions={open ? (
          <div className="flex gap-2">
            {alert.status === "OPEN" && can.acknowledge && <Button variant="secondary" icon={<CheckCheck size={15} aria-hidden />} loading={busy} onClick={() => void acknowledge()}>Acknowledge</Button>}
            {can.resolve && <Button variant="secondary" icon={<EyeOff size={15} aria-hidden />} onClick={() => setClosing("dismiss")}>Dismiss</Button>}
            {can.resolve && <Button icon={<CircleCheck size={15} aria-hidden />} onClick={() => setClosing("resolve")}>Resolve</Button>}
          </div>
        ) : undefined} />
      <Link href="/dashboard/alerts" className="inline-flex items-center gap-1 text-sm font-medium text-slate-600 hover:underline"><ArrowLeft size={14} aria-hidden /> All alerts</Link>

      {error ? <ErrorState message={error} onRetry={() => setReloadKey((k) => k + 1)} /> : !alert ? <TableSkeleton rows={5} columns={3} /> : (
        <>
          <div className="grid gap-4 lg:grid-cols-3">
            <Card className="space-y-3 p-5 lg:col-span-2">
              <div className="flex flex-wrap items-center gap-2">
                <Badge tone={SEVERITY_TONE[alert.severity]}>{titleCase(alert.severity)}</Badge>
                <Badge tone={alert.status === "RESOLVED" ? "success" : alert.status === "ACKNOWLEDGED" ? "brand" : alert.status === "DISMISSED" ? "neutral" : "warning"} dot>
                  {alert.status === "OPEN" ? "New" : titleCase(alert.status)}</Badge>
                {!!alert.escalation_level && <Badge tone="danger">Escalated to level {alert.escalation_level}</Badge>}
              </div>
              <p className="text-slate-800">{alert.message}</p>
              <h2 className="pt-2 text-sm font-semibold text-slate-900">Why it was raised</h2>
              {alert.context.outcomes?.length ? (
                <ul className="space-y-1 text-sm">
                  {alert.context.outcomes.map((o, i) => (
                    <li key={i} className={o.met ? "text-slate-800" : "text-slate-500"}>
                      {o.met ? "✓" : "–"} {o.label}: <span className="font-medium tabular-nums">{o.actual ?? "no value"}</span> {SYMBOL[o.operator] ?? o.operator} {o.expected}
                    </li>
                  ))}
                </ul>
              ) : <p className="text-sm text-slate-600">{titleCase(alert.rule.condition_type)} rule.</p>}
              {alert.context.conditions && <p className="text-xs text-slate-500">Rule: {alert.context.conditions}{alert.context.window_days ? ` · over ${alert.context.window_days === 1 ? "today" : `${alert.context.window_days} days`}` : ""}{alert.context.evaluated_for ? ` · checked for ${alert.context.evaluated_for}` : ""}</p>}
              {alert.context.link && <Link href={alert.context.link} className="inline-block text-sm font-medium text-brand-700 hover:underline">Open {alert.context.subject ?? "the record"}</Link>}
            </Card>
            <Card className="space-y-2 p-5 text-sm">
              <h2 className="font-semibold text-slate-900">Handling</h2>
              <p className="text-slate-600">Acknowledged: {alert.acknowledged_by ? `${alert.acknowledged_by}, ${formatDateTime(alert.acknowledged_at)}` : "—"}</p>
              <p className="text-slate-600">Resolved: {alert.resolved_by ? `${alert.resolved_by}, ${formatDateTime(alert.resolved_at)}` : alert.recovered_at && alert.status === "RESOLVED" ? `automatically, ${formatDateTime(alert.recovered_at)}` : "—"}</p>
              {alert.dismissed_by && <p className="text-slate-600">Dismissed: {alert.dismissed_by}, {formatDateTime(alert.dismissed_at)}</p>}
              {alert.resolution_note && <p className="text-slate-600">Note: “{alert.resolution_note}”</p>}
              {alert.task && (
                <p className="text-slate-600">Task: <Link href="/dashboard/tasks" className="font-medium text-brand-700 hover:underline">#{alert.task.id} {alert.task.title}</Link> · {titleCase(alert.task.status)} · {alert.task.assigned_to ?? "—"}{alert.task.due_date ? ` · due ${alert.task.due_date}` : ""}</p>
              )}
              {alert.acknowledgements.length > 0 && (
                <div>
                  <p className="font-medium text-slate-800">Acknowledgement requested</p>
                  <ul className="text-slate-600">{alert.acknowledgements.map((a, i) => <li key={i}>{a.user ?? "—"}: {a.acknowledged_at ? formatDateTime(a.acknowledged_at) : "waiting"}</li>)}</ul>
                </div>
              )}
            </Card>
          </div>

          {alert.executions.length > 0 && (
            <Card className="overflow-hidden">
              <h2 className="px-4 pt-4 text-sm font-semibold text-slate-900">Actions</h2>
              <Table minWidth="760px">
                <THead><TR><TH>Action</TH><TH>Status</TH><TH>Attempts</TH><TH>When</TH><TH>Result</TH><TH /></TR></THead>
                <TBody>
                  {alert.executions.map((ex) => (
                    <TR key={ex.id}>
                      <TD>{ex.label}{ex.level ? ` · level ${ex.level}` : ""}</TD>
                      <TD><Badge tone={EXECUTION_TONE[ex.status]} dot>{titleCase(ex.status)}</Badge></TD>
                      <TD className="tabular-nums">{ex.attempts} / {ex.max_attempts}</TD>
                      <TD className="text-xs">{ex.status === "PENDING" ? `Due ${formatDateTime(ex.scheduled_for)}` : formatDateTime(ex.finished_at ?? ex.started_at)}</TD>
                      <TD className={ex.error ? "text-xs text-red-700" : "text-xs"}>{ex.error ?? resultText(ex)}</TD>
                      <TD>{ex.action_type === "GENERATE_REPORT" && ex.status === "SUCCEEDED" && <Button size="sm" variant="ghost" icon={<Download size={14} aria-hidden />} onClick={() => void download(ex)}>Download</Button>}</TD>
                    </TR>
                  ))}
                </TBody>
              </Table>
            </Card>
          )}

          {alert.emails.length > 0 && (
            <Card className="overflow-hidden">
              <h2 className="px-4 pt-4 text-sm font-semibold text-slate-900">Emails</h2>
              <Table minWidth="760px">
                <THead><TR><TH>To</TH><TH>Subject</TH><TH>Status</TH><TH>Attempts</TH><TH>Sent</TH></TR></THead>
                <TBody>
                  {alert.emails.map((d) => (
                    <TR key={d.id}>
                      <TD>{d.recipient ?? "—"}<span className="block text-xs text-slate-500">{d.recipient_email}</span></TD>
                      <TD className="max-w-xs truncate">{d.subject}</TD>
                      <TD><Badge tone={DELIVERY_TONE[d.status]} dot>{titleCase(d.status)}</Badge>{d.last_error && <span className="block text-xs text-red-700">{d.last_error}</span>}</TD>
                      <TD className="tabular-nums">{d.attempts}</TD>
                      <TD className="text-xs">{formatDateTime(d.sent_at)}</TD>
                    </TR>
                  ))}
                </TBody>
              </Table>
              <p className="px-4 pb-3 text-xs text-slate-500">Sent means the mail server accepted the message. Retry failed emails under Alert Actions.</p>
            </Card>
          )}

          {alert.history.length > 0 && (
            <Card className="p-5">
              <h2 className="mb-2 text-sm font-semibold text-slate-900">History</h2>
              <ol className="space-y-1 text-sm text-slate-600">
                {alert.history.map((h, i) => <li key={i}>{formatDateTime(h.at)} · {h.user ?? "System"} · {titleCase(String(h.details.status ?? h.action))}{h.details.note ? `: “${String(h.details.note)}”` : ""}</li>)}
              </ol>
            </Card>
          )}
        </>
      )}
      {closing && alert && <ResolveModal alert={alert} dismiss={closing === "dismiss"} onClose={() => setClosing(null)} onDone={() => setReloadKey((k) => k + 1)} />}
    </div>
  );
}
