"use client";

import { Suspense, useEffect, useState } from "react";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { CheckCheck, CircleCheck, EyeOff, Mail, MonitorSmartphone, RefreshCw } from "lucide-react";

import { api } from "@/lib/api/client";
import { errorMessage, formatDateTime } from "@/lib/payments";
import { ALERTS_API, SEVERITY_TONE, alertAccess, titleCase, type AlertRow, type Severity } from "@/lib/ops";
import { useAuthorization } from "@/components/layout/AuthorizationContext";
import Badge from "@/components/ui/Badge";
import Button from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { SelectInput } from "@/components/ui/Field";
import ResolveModal from "@/components/alerts/ResolveModal";
import DetectedIssues from "@/components/alerts/DetectedIssues";
import PageHeader from "@/components/ui/PageHeader";
import Pagination from "@/components/ui/Pagination";
import SearchInput from "@/components/ui/SearchInput";
import SegmentedControl from "@/components/ui/SegmentedControl";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/ui/States";
import { cn } from "@/components/ui/cn";
import { useToast } from "@/components/ui/Toast";

type StatusFilter = "UNRESOLVED" | "OPEN" | "ACKNOWLEDGED" | "RESOLVED" | "DISMISSED" | "ALL";
type ListResponse = { items: AlertRow[]; total: number; counts: Record<"OPEN" | "ACKNOWLEDGED" | "RESOLVED" | "DISMISSED", number> };
const BAR: Record<Severity, string> = { INFO: "bg-slate-200", LOW: "bg-slate-300", MEDIUM: "bg-brand-500", HIGH: "bg-amber-500", CRITICAL: "bg-red-600" };

type View = "rules" | "detected";

export default function AlertsPage() {
  return <Suspense fallback={<TableSkeleton rows={4} columns={3} />}><AlertsScreen /></Suspense>;
}

/** Alerts (owner request 6 Dec 2026): the alerts raised by rules, and the
 * issues detected live from the records, in one section. */
function AlertsScreen() {
  const params = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  const view: View = params.get("view") === "detected" ? "detected" : "rules";
  const setView = (v: View) => router.replace(v === "detected" ? `${pathname}?view=detected` : pathname, { scroll: false });
  return (
    <div className="space-y-6 pb-6">
      <PageHeader title="Alerts"
        description={view === "rules"
          ? "Raised by your alert rules. Acknowledge what you are handling and resolve it when done."
          : "Stock, deliveries, tasks and approvals that need attention, checked live from your records."} />
      <SegmentedControl<View> label="Alert view" value={view} onChange={setView}
        options={[{ value: "rules", label: "Rule alerts" }, { value: "detected", label: "Detected issues" }]} />
      {view === "rules" ? <RuleAlerts /> : <DetectedIssues initialType={params.get("type")} />}
    </div>
  );
}

function RuleAlerts() {
  const toast = useToast();
  const { role, permissions } = useAuthorization();
  const can = alertAccess(role, permissions);
  const [status, setStatus] = useState<StatusFilter>("UNRESOLVED");
  const [severity, setSeverity] = useState("");
  const [page, setPage] = useState(1);
  const [data, setData] = useState<ListResponse | null>(null);
  const [error, setError] = useState("");
  const [reloadKey, setReloadKey] = useState(0);
  const [busyId, setBusyId] = useState<number | null>(null);
  const [checking, setChecking] = useState(false);
  const [resolving, setResolving] = useState<AlertRow | null>(null);
  const [dismissing, setDismissing] = useState<AlertRow | null>(null);
  const [search, setSearch] = useState("");

  const q = new URLSearchParams({ status, page: String(page), page_size: "20" });
  if (severity) q.set("severity", severity);
  if (search.trim()) q.set("q", search.trim());
  const url = `${ALERTS_API}?${q.toString()}`;

  useEffect(() => {
    let active = true;
    api.get<ListResponse>(url)
      .then((r) => { if (active) { setData(r); setError(""); } })
      .catch((err: unknown) => active && setError(errorMessage(err, "Unable to load alerts.")));
    return () => { active = false; };
  }, [url, reloadKey]);

  async function acknowledge(alert: AlertRow) {
    setBusyId(alert.id);
    try {
      await api.post(`${ALERTS_API}/${alert.id}/acknowledge`);
      toast.success("Alert acknowledged.");
      setReloadKey((k) => k + 1);
    } catch (err: unknown) {
      toast.error(errorMessage(err, "Unable to acknowledge the alert."));
    } finally {
      setBusyId(null);
    }
  }

  async function runChecks() {
    setChecking(true);
    try {
      const r = await api.post<{ created: number }>(`${ALERTS_API}/evaluate`);
      toast.success(r.created ? `${r.created} new alert${r.created === 1 ? "" : "s"} triggered.` : "Checked every enabled rule: no new alerts.");
      setReloadKey((k) => k + 1);
    } catch (err: unknown) {
      toast.error(errorMessage(err, "The rules could not be checked."));
    } finally {
      setChecking(false);
    }
  }

  return (
    <div className="space-y-6">

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        {(["OPEN", "ACKNOWLEDGED", "RESOLVED", "DISMISSED"] as const).map((s) => (
          <button key={s} type="button" onClick={() => { setStatus(s); setPage(1); }}
            className={cn("rounded-2xl border bg-white p-4 text-left shadow-card transition-colors",
              status === s ? "border-brand-300 ring-2 ring-brand-500/15" : "border-slate-200/80 hover:border-slate-300")}>
            <p className="text-[13px] font-medium text-slate-500">{s === "OPEN" ? "New" : titleCase(s)}</p>
            <p className="mt-1 font-display text-3xl font-medium text-slate-900 tabular-nums">{data?.counts[s] ?? "—"}</p>
          </button>
        ))}
      </div>

      <Card>
        <div className="flex flex-wrap items-center justify-between gap-3 p-4">
          <SegmentedControl<StatusFilter> label="Status" value={status} onChange={(v) => { setStatus(v); setPage(1); }} options={[
            { value: "UNRESOLVED", label: "Needs action" }, { value: "OPEN", label: "New" },
            { value: "ACKNOWLEDGED", label: "Acknowledged" }, { value: "RESOLVED", label: "Resolved" },
            { value: "DISMISSED", label: "Dismissed" }, { value: "ALL", label: "All" },
          ]} />
          <div className="flex shrink-0 flex-wrap gap-2">
          {can.checkRules && <Button variant="secondary" icon={<RefreshCw size={14} aria-hidden />} loading={checking} onClick={() => void runChecks()}>Check rules now</Button>}
          <div className="w-52">
            <SearchInput value={search} onChange={(v) => { setSearch(v); setPage(1); }} placeholder="Search alerts" label="Search alerts" />
          </div>
          <div className="w-44">
            <label className="sr-only" htmlFor="alert-severity">Severity</label>
            <SelectInput id="alert-severity" value={severity} onChange={(e) => { setSeverity(e.target.value); setPage(1); }}>
              <option value="">All severities</option>
              {(["CRITICAL", "HIGH", "MEDIUM", "LOW", "INFO"] as const).map((s) => <option key={s} value={s}>{titleCase(s)}</option>)}
            </SelectInput>
          </div>
          </div>
        </div>
        {error ? <ErrorState className="m-4" message={error} onRetry={() => setReloadKey((k) => k + 1)} />
          : !data ? <div className="p-4"><TableSkeleton rows={4} columns={3} /></div>
          : data.items.length === 0 ? (
            <EmptyState compact className="m-4" icon={CircleCheck} title={status === "UNRESOLVED" ? "Nothing needs action" : "No alerts here"}
              description="Alerts appear when a rule's condition is met. Add rules under Alert Rules." />
          ) : (
            <>
              <ul className="divide-y divide-slate-100 border-t border-slate-100">
                {data.items.map((a) => (
                  <li key={a.id} className="relative flex flex-col gap-3 py-4 pr-4 pl-6 lg:flex-row lg:items-start lg:justify-between">
                    <span className={cn("absolute top-4 bottom-4 left-0 w-1 rounded-r", BAR[a.severity])} aria-hidden />
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <Badge tone={SEVERITY_TONE[a.severity]}>{titleCase(a.severity)}</Badge>
                        <Badge tone={a.status === "RESOLVED" ? "success" : a.status === "ACKNOWLEDGED" ? "brand" : a.status === "DISMISSED" ? "neutral" : "warning"} dot>{a.status === "OPEN" ? "New" : titleCase(a.status)}</Badge>
                        {!!a.escalation_level && <Badge tone="danger">Escalated L{a.escalation_level}</Badge>}
                        {a.requires_ack && a.status === "OPEN" && <Badge tone="warning">Needs acknowledgement</Badge>}
                        <span className="text-xs text-slate-500">{formatDateTime(a.triggered_at)} · {a.rule_name}</span>
                      </div>
                      <Link href={`/dashboard/alerts/${a.id}`} className="mt-1.5 block font-medium text-slate-900 hover:text-brand-700 hover:underline">{a.title}</Link>
                      <p className="mt-0.5 text-sm text-slate-600">{a.message}</p>
                      {a.actions.length > 0 && (
                        <div className="mt-2 flex flex-wrap gap-1.5">
                          {a.actions.map((r, i) => (
                            <span key={i} className="inline-flex items-center gap-1 rounded-full bg-slate-50 px-2 py-0.5 text-[11px] text-slate-600 ring-1 ring-slate-200 ring-inset">
                              {r.channel === "EMAIL" ? <Mail size={11} aria-hidden /> : <MonitorSmartphone size={11} aria-hidden />}
                              {r.recipient ?? "—"} · <span className={r.status === "FAILED" ? "font-semibold text-red-700" : r.status === "PENDING" ? "text-amber-700" : "text-emerald-700"}>{titleCase(r.status)}</span>
                            </span>
                          ))}
                        </div>
                      )}
                      {a.status !== "OPEN" && (
                        <p className="mt-2 text-xs text-slate-500">
                          {a.acknowledged_by && <>Acknowledged by {a.acknowledged_by}{a.acknowledged_at ? ` on ${formatDateTime(a.acknowledged_at)}` : ""}. </>}
                          {a.resolved_by && <>Resolved by {a.resolved_by}{a.resolved_at ? ` on ${formatDateTime(a.resolved_at)}` : ""}{a.resolution_note ? `: “${a.resolution_note}”` : "."}</>}
                          {!a.resolved_by && a.recovered_at && a.status === "RESOLVED" && <>Resolved automatically on {formatDateTime(a.recovered_at)}: the condition is no longer met.</>}
                          {a.dismissed_by && <>Dismissed by {a.dismissed_by}{a.dismissed_at ? ` on ${formatDateTime(a.dismissed_at)}` : ""}{a.resolution_note ? `: “${a.resolution_note}”` : "."}</>}
                        </p>
                      )}
                    </div>
                    {a.status !== "RESOLVED" && a.status !== "DISMISSED" && (can.acknowledge || can.resolve) && (
                      <div className="flex shrink-0 gap-2">
                        {a.status === "OPEN" && can.acknowledge && (
                          <Button size="sm" variant="secondary" icon={<CheckCheck size={14} aria-hidden />} loading={busyId === a.id}
                            onClick={() => void acknowledge(a)}>Acknowledge</Button>
                        )}
                        {can.resolve && <Button size="sm" variant="secondary" icon={<EyeOff size={14} aria-hidden />} onClick={() => setDismissing(a)}>Dismiss</Button>}
                        {can.resolve && <Button size="sm" icon={<CircleCheck size={14} aria-hidden />} onClick={() => setResolving(a)}>Resolve</Button>}
                      </div>
                    )}
                  </li>
                ))}
              </ul>
              <div className="border-t border-slate-100 p-3">
                <Pagination page={page} pageCount={Math.max(1, Math.ceil(data.total / 20))} total={data.total} pageSize={20} onPageChange={setPage} noun="alerts" />
              </div>
            </>
          )}
      </Card>

      {resolving && <ResolveModal alert={resolving} onClose={() => setResolving(null)} onDone={() => setReloadKey((k) => k + 1)} />}
      {dismissing && <ResolveModal alert={dismissing} dismiss onClose={() => setDismissing(null)} onDone={() => setReloadKey((k) => k + 1)} />}
    </div>
  );
}
