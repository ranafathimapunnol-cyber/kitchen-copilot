"use client";

import { Suspense, useEffect, useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { ListChecks, Mail, MonitorSmartphone, RotateCcw, Zap } from "lucide-react";

import { api } from "@/lib/api/client";
import { AUTOMATION_API } from "@/lib/automation";
import { ALERTS_API, SEVERITY_TONE, titleCase, type Severity } from "@/lib/ops";
import { errorMessage, formatDateTime } from "@/lib/payments";
import Alert from "@/components/ui/Alert";
import Badge from "@/components/ui/Badge";
import Button from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import PageHeader from "@/components/ui/PageHeader";
import Pagination from "@/components/ui/Pagination";
import SegmentedControl from "@/components/ui/SegmentedControl";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/ui/States";
import { TBody, TD, TH, THead, TR, Table } from "@/components/ui/Table";
import { useToast } from "@/components/ui/Toast";

/** One action taken for an alert (GET /api/automation/activity). */
type ActionRow = {
  key: string; id: number; kind: "EMAIL" | "CLASSIC" | "EXECUTION"; channel: "EMAIL" | "IN_APP" | "OTHER";
  action: string; alert_id: number | null; alert_title: string | null; severity: Severity | null;
  recipient: string | null; recipient_email: string | null; external: boolean; subject: string | null;
  status: string; attempts: number; error: string | null; at: string | null; can_retry: boolean;
};
type Response = { total: number; items: ActionRow[]; email_configured: boolean;
  counts: { sent: number; pending: number; failed: number; other: number } };
type StatusFilter = "" | "PENDING" | "COMPLETED" | "FAILED";
type ChannelFilter = "" | "EMAIL" | "OTHER";

const PAGE = 25;
const STATUS_TEXT: Record<string, string> = {
  SENT: "Sent", DELIVERED: "Delivered", SUCCEEDED: "Done", SKIPPED: "Skipped", PENDING: "Pending", SENDING: "Sending",
  RUNNING: "Running", FAILED: "Failed",
};
const STATUS_TONE: Record<string, "success" | "warning" | "danger" | "neutral" | "brand"> = {
  SENT: "success", DELIVERED: "success", SUCCEEDED: "success", SKIPPED: "neutral", PENDING: "warning", SENDING: "brand",
  RUNNING: "brand", FAILED: "danger",
};

export default function AlertActionsPage() {
  return <Suspense fallback={<TableSkeleton rows={5} columns={6} />}><AlertActions /></Suspense>;
}

/** Every action taken for an alert, in one list (owner request 6 Dec 2026):
 * emails with their subject, in-app notifications, tasks, escalations,
 * acknowledgement requests and reports. A failed email can be retried here. */
function AlertActions() {
  const toast = useToast();
  const params = useSearchParams();
  const [status, setStatus] = useState<StatusFilter>(params.get("status") === "FAILED" ? "FAILED" : "");
  const [channel, setChannel] = useState<ChannelFilter>(params.get("channel") === "EMAIL" ? "EMAIL" : "");
  const [page, setPage] = useState(1);
  const [data, setData] = useState<Response | null>(null);
  const [error, setError] = useState("");
  const [reloadKey, setReloadKey] = useState(0);
  const [retrying, setRetrying] = useState<string | null>(null);

  const q = new URLSearchParams({ page: String(page), page_size: String(PAGE) });
  if (status) q.set("status", status);
  if (channel) q.set("channel", channel);
  const url = `${AUTOMATION_API}/activity?${q.toString()}`;

  useEffect(() => {
    let active = true;
    api.get<Response>(url)
      .then((r) => { if (active) { setData(r); setError(""); } })
      .catch((err: unknown) => active && setError(errorMessage(err, "Unable to load the alert actions.")));
    return () => { active = false; };
  }, [url, reloadKey]);

  async function retry(row: ActionRow) {
    setRetrying(row.key);
    const path = row.kind === "EMAIL" ? `${AUTOMATION_API}/emails/${row.id}/retry`
      : row.kind === "CLASSIC" ? `${ALERTS_API}/actions/${row.id}/retry` : `${AUTOMATION_API}/executions/${row.id}/retry`;
    try {
      const r = await api.post<{ status: string; error?: string | null; last_error?: string | null }>(path);
      if (r.status === "SENT" || r.status === "SUCCEEDED") toast.success(row.channel === "EMAIL"
        ? "The mail server accepted the email. That does not guarantee it reached the inbox." : "The action ran.");
      else if (r.status === "PENDING") toast.success("Queued again.");
      else toast.error(`Still failing: ${r.error ?? r.last_error ?? "see the error shown"}`);
      setReloadKey((k) => k + 1);
    } catch (err: unknown) {
      toast.error(errorMessage(err, "Unable to retry."));
    } finally {
      setRetrying(null);
    }
  }

  const tiles = [
    { label: "Emails sent", value: data?.counts.sent, note: "Accepted by the mail server" },
    { label: "Pending", value: data?.counts.pending, note: "Waiting or being retried" },
    { label: "Failed", value: data?.counts.failed, note: "Need a look", tone: "text-red-700", filter: "FAILED" as const },
    { label: "Other actions", value: data?.counts.other, note: "In-app, tasks, escalations" },
  ];

  return (
    <div className="space-y-5 pb-6">
      <PageHeader title="Alert Actions"
        description="Every email, notification and task created for an alert, with its status. Sent means the mail server accepted the email; it does not guarantee inbox delivery." />
      {data && !data.email_configured && (
        <Alert tone="warning" title="Email is not configured">Emails are recorded as failed until the server&apos;s email settings are complete.</Alert>
      )}

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        {tiles.map((t) => (
          <button key={t.label} type="button" disabled={!t.filter} onClick={() => { if (t.filter) { setStatus(status === t.filter ? "" : t.filter); setPage(1); } }}
            className="rounded-2xl border border-slate-200/80 bg-white p-4 text-left shadow-card enabled:hover:border-slate-300 disabled:cursor-default">
            <p className="text-[13px] font-medium text-slate-500">{t.label}</p>
            <p className={`mt-1 text-2xl font-semibold tabular-nums ${t.tone && (t.value ?? 0) > 0 ? t.tone : "text-slate-900"}`}>{t.value ?? "—"}</p>
            <p className="text-[11px] text-slate-400">{t.note}</p>
          </button>
        ))}
      </div>

      <Card className="overflow-hidden">
        <div className="flex flex-col gap-3 border-b border-slate-100 p-4 sm:flex-row sm:items-center sm:justify-between">
          <SegmentedControl<StatusFilter> label="Status" value={status} onChange={(v) => { setStatus(v); setPage(1); }} options={[
            { value: "", label: "All" }, { value: "PENDING", label: "Pending" }, { value: "COMPLETED", label: "Completed" },
            { value: "FAILED", label: "Failed" }]} />
          <SegmentedControl<ChannelFilter> label="Type" value={channel} onChange={(v) => { setChannel(v); setPage(1); }} options={[
            { value: "", label: "All types" }, { value: "EMAIL", label: "Emails" }, { value: "OTHER", label: "Other actions" }]} />
        </div>
        {error ? <ErrorState className="m-4" message={error} onRetry={() => setReloadKey((k) => k + 1)} />
          : !data ? <div className="p-4"><TableSkeleton rows={6} columns={6} /></div>
          : data.items.length === 0 ? (
            <EmptyState compact className="m-4" icon={Zap} title="No actions here"
              description={status || channel ? "Change the filters." : "Actions appear when an alert is raised."} />
          ) : (
            <>
              <Table minWidth="920px">
                <THead><TR>
                  <TH>Alert</TH><TH>Action</TH><TH>Recipient</TH><TH>Status</TH>
                  <TH align="right"><span className="sr-only">Retry</span></TH>
                </TR></THead>
                <TBody>
                  {data.items.map((r) => {
                    const Icon = r.channel === "EMAIL" ? Mail : r.channel === "IN_APP" ? MonitorSmartphone : ListChecks;
                    return (
                      <TR key={r.key}>
                        <TD>
                          {r.alert_id ? (
                            <Link href={`/dashboard/alerts/${r.alert_id}`} className="group flex max-w-[19rem] items-center gap-2">
                              {r.severity && <Badge tone={SEVERITY_TONE[r.severity] ?? "neutral"}>{titleCase(r.severity)}</Badge>}
                              <span className="truncate font-medium text-slate-800 group-hover:text-brand-700 group-hover:underline">{r.alert_title}</span>
                            </Link>
                          ) : <span className="text-slate-500">Email check</span>}
                          <p className="mt-0.5 text-xs text-slate-500">{r.at ? formatDateTime(r.at) : "—"}</p>
                        </TD>
                        <TD>
                          <span className="inline-flex items-center gap-1.5 whitespace-nowrap text-slate-800"><Icon size={13} aria-hidden className="text-slate-400" />{r.action}</span>
                          {r.subject && <p className="mt-0.5 max-w-[19rem] truncate text-xs text-slate-500" title={r.subject}>{r.subject}</p>}
                        </TD>
                        <TD>
                          <p className="max-w-[13rem] truncate text-slate-800" title={r.recipient ?? undefined}>{r.recipient ?? (r.recipient_email ? "External address" : "—")}</p>
                          {r.recipient_email && <p className="max-w-[13rem] truncate text-xs text-slate-500" title={r.recipient_email}>{r.recipient_email}</p>}
                        </TD>
                        <TD>
                          <Badge tone={STATUS_TONE[r.status] ?? "neutral"} dot>{STATUS_TEXT[r.status] ?? titleCase(r.status)}</Badge>
                          {r.attempts > 1 && <p className="mt-0.5 text-[11px] text-slate-400">{r.attempts} attempts</p>}
                          {r.error && <p className="mt-1 max-w-[14rem] text-xs text-red-700">{r.error}</p>}
                        </TD>
                        <TD align="right">
                          {r.can_retry && (
                            <Button size="sm" variant="secondary" icon={<RotateCcw size={13} aria-hidden />} loading={retrying === r.key}
                              onClick={() => void retry(r)}>Retry</Button>
                          )}
                        </TD>
                      </TR>
                    );
                  })}
                </TBody>
              </Table>
              <div className="border-t border-slate-100 p-3">
                <Pagination page={page} pageCount={Math.max(1, Math.ceil(data.total / PAGE))} total={data.total} pageSize={PAGE}
                  onPageChange={setPage} noun="actions" />
              </div>
            </>
          )}
      </Card>
    </div>
  );
}
