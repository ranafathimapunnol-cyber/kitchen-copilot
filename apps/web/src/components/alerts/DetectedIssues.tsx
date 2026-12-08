"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { ArrowRight, CircleCheck, RefreshCw } from "lucide-react";

import { api } from "@/lib/api/client";
import { canAccessPath } from "@/lib/auth/permissions";
import {
  ISSUE_ORDER, OPERATIONS_API, SEVERITY_LABEL, SEVERITY_TONE, type AlertsResponse, type IssueType, type Severity,
} from "@/lib/operationsData";
import { errorMessage } from "@/lib/payments";
import { useAuthorization } from "@/components/layout/AuthorizationContext";
import Badge from "@/components/ui/Badge";
import Button from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { SelectInput } from "@/components/ui/Field";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/ui/States";
import { cn } from "@/components/ui/cn";

const BAR: Record<Severity, string> = { LOW: "bg-slate-300", MEDIUM: "bg-brand-500", HIGH: "bg-amber-500", CRITICAL: "bg-red-600" };

/** Issues detected live from the records each time (low and expired stock,
 * stock not received, overdue deliveries, overdue tasks, pending approvals):
 * shown inside Alerts (owner request 6 Dec 2026, was Operational Alerts). */
export default function DetectedIssues({ initialType }: { initialType?: string | null }) {
  const { role, permissions } = useAuthorization();
  const initial = (initialType ?? null) as IssueType | null;
  const [type, setType] = useState<IssueType | "">(initial && ISSUE_ORDER.includes(initial) ? initial : "");
  const [severity, setSeverity] = useState<Severity | "">("");
  const [data, setData] = useState<AlertsResponse | null>(null);
  const [error, setError] = useState("");
  const [reloadKey, setReloadKey] = useState(0);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    let active = true;
    // eslint-disable-next-line react-hooks/set-state-in-effect -- show that a refresh is running
    setLoading(true);
    api.get<AlertsResponse>(`${OPERATIONS_API}/alerts`)
      .then((r) => { if (active) { setData(r); setError(""); } })
      .catch((err: unknown) => active && setError(errorMessage(err, "Unable to load the alerts.")))
      .finally(() => active && setLoading(false));
    return () => { active = false; };
  }, [reloadKey]);

  const items = (data?.items ?? []).filter((i) => (!type || i.type === type) && (!severity || i.severity === severity));
  const total = data?.items.length ?? 0;

  return (
    <div className="space-y-5">

      {data && (
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-4" data-alert-counts>
          {ISSUE_ORDER.map((t) => (
            <button key={t} type="button" onClick={() => setType(type === t ? "" : t)}
              className={cn("rounded-2xl border bg-white p-3.5 text-left shadow-card transition-colors",
                type === t ? "border-brand-300 ring-2 ring-brand-500/15" : "border-slate-200/80 hover:border-slate-300")}>
              <p className="text-[12.5px] font-medium text-slate-500">{data.labels[t]}</p>
              <p className="mt-0.5 font-display text-2xl font-medium text-slate-900 tabular-nums">{data.counts[t] ?? 0}</p>
            </button>
          ))}
        </div>
      )}

      <Card>
        <div className="flex flex-col gap-3 p-4 sm:flex-row sm:items-center sm:justify-between">
          <p className="text-sm text-slate-600">{data ? `${items.length} of ${total} issue${total === 1 ? "" : "s"}, checked live from your records` : "Checking…"}</p>
          <div className="flex flex-wrap gap-2">
            <Button variant="secondary" size="sm" icon={<RefreshCw size={14} aria-hidden />} loading={loading && !!data} onClick={() => setReloadKey((k) => k + 1)}>Refresh</Button>
            <label className="sr-only" htmlFor="oa-type">Alert type</label>
            <div className="w-48"><SelectInput id="oa-type" value={type} onChange={(e) => setType(e.target.value as IssueType | "")}>
              <option value="">All types</option>
              {ISSUE_ORDER.map((t) => <option key={t} value={t}>{data?.labels[t] ?? t}</option>)}
            </SelectInput></div>
            <label className="sr-only" htmlFor="oa-severity">Severity</label>
            <div className="w-40"><SelectInput id="oa-severity" value={severity} onChange={(e) => setSeverity(e.target.value as Severity | "")}>
              <option value="">All severities</option>
              {(["CRITICAL", "HIGH", "MEDIUM", "LOW"] as const).map((s) => <option key={s} value={s}>{SEVERITY_LABEL[s]}</option>)}
            </SelectInput></div>
          </div>
        </div>
        {error ? <ErrorState className="m-4" message={error} onRetry={() => setReloadKey((k) => k + 1)} />
          : !data ? <div className="p-4"><TableSkeleton rows={4} columns={3} /></div>
          : items.length === 0 ? (
            <EmptyState compact className="m-4" icon={CircleCheck} title={total ? "No alerts match the filters" : "Nothing needs attention"}
              description={total ? "Change the type or severity." : "Stock, deliveries, tasks and approvals are all in order."} />
          ) : (
            <ul className="divide-y divide-slate-100 border-t border-slate-100" data-alert-list>
              {items.map((a) => {
                const path = a.link.split("?")[0];
                return (
                  <li key={a.key} className="relative flex flex-col gap-2 py-3.5 pr-4 pl-6 sm:flex-row sm:items-start sm:justify-between" data-alert={a.type}>
                    <span className={cn("absolute top-3.5 bottom-3.5 left-0 w-1 rounded-r", BAR[a.severity])} aria-hidden />
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-2">
                        <Badge tone={SEVERITY_TONE[a.severity]}>{SEVERITY_LABEL[a.severity]}</Badge>
                        <span className="text-xs text-slate-500">{a.type_label}</span>
                      </div>
                      <p className="mt-1 font-medium text-slate-900">{a.title}</p>
                      <p className="mt-0.5 text-sm text-slate-600">{a.message}</p>
                    </div>
                    {canAccessPath(role, path, permissions) && (
                      <Link href={a.link} className="inline-flex shrink-0 items-center gap-1 text-sm font-medium text-brand-700 hover:underline">
                        Open <ArrowRight size={14} aria-hidden />
                      </Link>
                    )}
                  </li>
                );
              })}
            </ul>
          )}
      </Card>
    </div>
  );
}
