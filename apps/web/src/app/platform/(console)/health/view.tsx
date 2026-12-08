"use client";

import { AlertTriangle, RefreshCw } from "lucide-react";

import { formatDateTime } from "@/lib/payments";
import { PLATFORM_API, auditSentence, query, type AuditRow, type HealthCheck } from "@/lib/platform";
import Badge from "@/components/ui/Badge";
import Button from "@/components/ui/Button";
import { ErrorState, TableSkeleton } from "@/components/ui/States";
import { HealthBadge, PlatformHeader, Section, usePlatformGet } from "@/components/platform/parts";

type Audit = { items: AuditRow[] };

/** System health: live checks of the API, database, background jobs and the
 * services Kitchen Copilot depends on, and the platform's recent failed or
 * refused actions. No secret, key or connection string is shown. */
export default function HealthPage() {
  const { data, error, loading, reload } = usePlatformGet<{ checked_at: string; checks: HealthCheck[] }>(`${PLATFORM_API}/health`);
  const failed = usePlatformGet<Audit>(`${PLATFORM_API}/audit${query({ outcome: "FAILURE", page_size: 10 })}`);
  const denied = usePlatformGet<Audit>(`${PLATFORM_API}/audit${query({ outcome: "DENIED", page_size: 10 })}`);
  const problems = [...(failed.data?.items ?? []), ...(denied.data?.items ?? [])]
    .sort((a, b) => b.id - a.id).slice(0, 10);
  const down = data?.checks.filter((c) => c.state === "error").length ?? 0;
  const warn = data?.checks.filter((c) => c.state === "warning").length ?? 0;

  function again() {
    reload();
    failed.reload();
    denied.reload();
  }

  return (
    <div className="space-y-6">
      <PlatformHeader eyebrow="Platform" title="System health"
        description="Live checks of the services Kitchen Copilot depends on, run when this page loads. Secrets are never shown."
        actions={<Button variant="secondary" icon={<RefreshCw size={15} />} loading={loading} onClick={again}>Check again</Button>} />
      {error ? <ErrorState message={error} onRetry={reload} /> : !data ? <TableSkeleton rows={6} /> : (
        <>
          <div className="flex flex-wrap items-center gap-2 text-sm text-slate-600" data-health-summary>
            {down ? <Badge tone="danger" dot>{down} down</Badge> : warn ? <Badge tone="warning" dot>{warn} to check</Badge>
              : <Badge tone="success" dot>All checks passing</Badge>}
            <span>Checked {formatDateTime(data.checked_at)}.</span>
          </div>
          <ul className="grid gap-3 md:grid-cols-2" data-health>
            {data.checks.map((c) => (
              <li key={c.key} className="flex items-start justify-between gap-4 rounded-2xl border border-slate-200/80 bg-white p-4 shadow-xs" data-check={c.key}>
                <div className="min-w-0"><p className="font-semibold text-slate-900">{c.label}</p><p className="mt-1 text-sm text-slate-600">{c.detail}</p></div>
                <HealthBadge state={c.state} />
              </li>
            ))}
          </ul>
        </>
      )}
      <Section title="Recent problems" description="The latest failed or refused platform actions, such as failed sign-ins, from the platform audit log.">
        {failed.error || denied.error ? <p className="px-5 py-5 text-sm text-red-700">{failed.error || denied.error}</p>
          : !failed.data || !denied.data ? <TableSkeleton rows={3} />
          : problems.length === 0 ? <p className="px-5 py-5 text-sm text-slate-500">No failed or refused actions recorded.</p> : (
            <ul className="divide-y divide-slate-100" data-health-problems>
              {problems.map((p) => (
                <li key={p.id} className="flex items-start gap-3 px-5 py-3">
                  <AlertTriangle size={15} aria-hidden className={p.outcome === "DENIED" ? "mt-0.5 text-amber-600" : "mt-0.5 text-red-600"} />
                  <span className="min-w-0 flex-1">
                    <span className="block text-sm font-medium text-slate-900">{auditSentence(p)}</span>
                    <span className="block truncate text-xs text-slate-500">
                      {formatDateTime(p.occurred_at)}{p.actor_email ? ` · ${p.actor_email}` : ""}
                      {typeof p.details?.reason === "string" ? ` · ${p.details.reason.replaceAll("_", " ")}` : ""}
                    </span>
                  </span>
                </li>
              ))}
            </ul>
          )}
      </Section>
    </div>
  );
}
