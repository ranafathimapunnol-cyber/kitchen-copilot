import Link from "next/link";

import { BLOCK_REASON, type Preview } from "@/lib/automation";
import Badge from "@/components/ui/Badge";

/** A rule preview: records looked at, matches, the alerts it would raise
 * and who each action reaches. Read-only; nothing has happened yet. */
export default function PreviewSummary({ preview }: { preview: Preview }) {
  const stats = [
    { label: "Records evaluated", value: preview.records_evaluated },
    { label: `Matching (${preview.subject})`, value: preview.matches },
    { label: "Alerts it would raise now", value: preview.expected_alerts },
  ];
  return (
    <div className="space-y-4">
      <div className="grid gap-2 sm:grid-cols-3">
        {stats.map((s) => (
          <div key={s.label} className="rounded-xl border border-slate-200 bg-slate-50/60 px-3 py-2">
            <p className="text-xs text-slate-500">{s.label}</p>
            <p className="font-display text-2xl font-medium text-slate-900 tabular-nums">{s.value}</p>
          </div>
        ))}
      </div>
      <p className="text-sm text-slate-600"><span className="font-medium text-slate-800">{preview.source}:</span> {preview.conditions} <span className="text-slate-400">· as of {preview.evaluated_for}</span></p>
      {preview.matched.length > 0 ? (
        <ul className="divide-y divide-slate-100 rounded-xl border border-slate-200">
          {preview.matched.map((m) => (
            <li key={m.key} className="px-3 py-2">
              <div className="flex flex-wrap items-center gap-2">
                <Link href={m.link} className="text-sm font-medium text-slate-900 hover:underline">{m.label}</Link>
                {m.would_alert ? <Badge tone="warning">Would alert</Badge> : <Badge tone="neutral">{BLOCK_REASON[m.reason ?? ""] ?? m.reason}</Badge>}
              </div>
              <p className="mt-0.5 text-xs text-slate-600">
                {m.outcomes.map((o) => `${o.label}: ${o.actual ?? "no value"} (${o.met ? "meets" : "does not meet"} ${o.expected})`).join(" · ")}
              </p>
            </li>
          ))}
        </ul>
      ) : <p className="rounded-xl border border-dashed border-slate-200 px-3 py-3 text-sm text-slate-500">Nothing matches right now. The rule will keep checking.</p>}
      <div>
        <p className="mb-1 text-sm font-medium text-slate-800">Actions and recipients</p>
        <ul className="space-y-1">
          {preview.actions.map((a, i) => (
            <li key={i} className="text-sm text-slate-600">
              <span className="font-medium text-slate-800">{a.label}</span>
              {(a.recipients.length > 0 || (a.emails?.length ?? 0) > 0) && <>: {[
                ...a.recipients.map((p) => `${p.name}${a.type === "EMAIL" && !p.has_email ? " (no email address)" : ""}`),
                ...(a.emails ?? [])].join(", ")}</>}
              {a.recipients.length === 0 && !a.emails?.length && ["EMAIL", "IN_APP", "REQUIRE_ACK", "ESCALATE"].includes(a.type) && <span className="text-amber-700">: no active recipient</span>}
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}
