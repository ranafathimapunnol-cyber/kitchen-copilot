"use client";

import { useEffect, useState } from "react";
import { Activity, BellRing, BookOpen, ClipboardCheck, ClipboardList, ShieldCheck, Users } from "lucide-react";

import { api } from "@/lib/api/client";
import { errorMessage, formatDateTime, formatDay } from "@/lib/payments";
import { KITCHEN_API } from "@/lib/ops";
import { mealLabel, todayISO } from "@/lib/simple";
import Badge from "@/components/ui/Badge";
import { Card, CardHeader } from "@/components/ui/Card";
import { TextInput } from "@/components/ui/Field";
import PageHeader from "@/components/ui/PageHeader";
import StatCard from "@/components/ui/StatCard";
import { ErrorState, Skeleton } from "@/components/ui/States";
import { cn } from "@/components/ui/cn";

type Compliance = { inspections: number; passed: number; failed: number; compliance_percent: number | null };
type Report = {
  month: string;
  overview: { menus_active: number; menus_total: number; active_staff: number };
  hygiene: Compliance & { trend: (Compliance & { month: string })[];
    failed_recent: { id: number; staff_name: string | null; date: string; score: number | null; notes: string | null }[] };
  recent: {
    menus: { id: number; meal_type: string; menu_date: string; items: string[]; item_count: number; updated_at: string }[];
    activity: { kind: "inspection" | "alert" | "task"; at: string; text: string; severity?: string; status?: string }[];
  };
};

const monthLabel = (m: string) => new Date(`${m}-01T00:00:00`).toLocaleDateString("en-IN", { month: "short", year: "numeric" });
const thisMonth = () => todayISO().slice(0, 7);

export default function KitchenReportsPage() {
  const [month, setMonth] = useState(thisMonth());
  const [report, setReport] = useState<Report | null>(null);
  const [error, setError] = useState("");
  const [reloadKey, setReloadKey] = useState(0);

  useEffect(() => {
    let active = true;
    api.get<Report>(`${KITCHEN_API}/reports?month=${month}`)
      .then((r) => { if (active) { setReport(r); setError(""); } })
      .catch((err: unknown) => active && setError(errorMessage(err, "Unable to load kitchen reports.")));
    return () => { active = false; };
  }, [month, reloadKey]);

  const o = report?.overview;
  const h = report?.hygiene;

  return (
    <div className="space-y-6 pb-6">
      <PageHeader eyebrow="Reports" icon={ClipboardList} title="Kitchen Reports"
        description="Menus, staff and hygiene compliance for your campus, from recorded data." />

      {error ? <ErrorState message={error} onRetry={() => setReloadKey((k) => k + 1)} />
        : !report || !o || !h ? (
          <div className="grid gap-4 sm:grid-cols-2">{Array.from({ length: 2 }, (_, i) => <Skeleton key={i} className="h-28 rounded-2xl" />)}</div>
        ) : (
          <>
            <div className="grid gap-4 sm:grid-cols-2">
              <StatCard label="Total Menus" value={String(o.menus_active)} icon={BookOpen} description={`Active (today onwards) · ${o.menus_total} saved in all`} />
              <StatCard label="Active Staff" value={String(o.active_staff)} icon={Users} description="Active kitchen staff" />
            </div>

            <Card>
              <CardHeader icon={ShieldCheck} title="Hygiene compliance" subtitle="Share of inspections passed in the month."
                action={
                  <div className="w-40">
                    <label className="sr-only" htmlFor="report-month">Month</label>
                    <TextInput id="report-month" type="month" value={month} max={thisMonth()} onChange={(e) => e.target.value && setMonth(e.target.value)} />
                  </div>
                } />
              <div className="border-t border-slate-100 p-4 sm:p-5">
                {h.inspections === 0 ? (
                  <div className="flex flex-col items-center gap-2 rounded-xl border border-dashed border-slate-200 px-4 py-8 text-center">
                    <ClipboardCheck size={22} className="text-slate-400" aria-hidden />
                    <p className="text-sm font-medium text-slate-800">No inspections in {monthLabel(report.month)}</p>
                    <p className="text-xs text-slate-500">Record hygiene inspections on the Staff page; compliance appears here.</p>
                  </div>
                ) : (
                  <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.4fr)]">
                    <div className="flex items-center gap-5">
                      <Ring percent={h.compliance_percent ?? 0} />
                      <dl className="grid grid-cols-3 gap-4 text-center sm:text-left">
                        <div><dt className="text-xs text-slate-500">Inspections</dt><dd className="font-display text-2xl text-slate-900 tabular-nums">{h.inspections}</dd></div>
                        <div><dt className="text-xs text-slate-500">Passed</dt><dd className="font-display text-2xl text-emerald-700 tabular-nums">{h.passed}</dd></div>
                        <div><dt className="text-xs text-slate-500">Failed</dt><dd className="font-display text-2xl text-red-700 tabular-nums">{h.failed}</dd></div>
                      </dl>
                    </div>
                    <div>
                      <p className="mb-2 text-xs font-semibold tracking-wide text-slate-500 uppercase">Last six months</p>
                      <ul className="space-y-2">
                        {h.trend.map((t) => (
                          <li key={t.month} className="flex items-center gap-3 text-sm">
                            <span className="w-20 shrink-0 text-slate-600">{monthLabel(t.month)}</span>
                            <span className="relative h-2.5 flex-1 overflow-hidden rounded-full bg-slate-100">
                              {t.compliance_percent != null && (
                                <span className={cn("absolute inset-y-0 left-0 rounded-full", t.compliance_percent >= 90 ? "bg-emerald-600" : t.compliance_percent >= 75 ? "bg-amber-500" : "bg-red-500")}
                                  style={{ width: `${Math.max(2, t.compliance_percent)}%` }} />
                              )}
                            </span>
                            <span className="w-24 shrink-0 text-right text-xs tabular-nums text-slate-600">
                              {t.compliance_percent == null ? "No inspections" : `${t.compliance_percent}% · ${t.inspections}`}
                            </span>
                          </li>
                        ))}
                      </ul>
                    </div>
                  </div>
                )}
                {h.failed_recent.length > 0 && (
                  <div className="mt-5">
                    <p className="mb-2 text-xs font-semibold tracking-wide text-slate-500 uppercase">Failed this month</p>
                    <ul className="divide-y divide-slate-100 rounded-xl border border-slate-200">
                      {h.failed_recent.map((f) => (
                        <li key={f.id} className="flex flex-wrap items-center justify-between gap-2 px-3 py-2 text-sm">
                          <span className="font-medium text-slate-900">{f.staff_name}</span>
                          <span className="text-slate-600">{formatDay(f.date)}{f.score != null ? ` · score ${f.score}` : ""}{f.notes ? ` · ${f.notes}` : ""}</span>
                        </li>
                      ))}
                    </ul>
                  </div>
                )}
              </div>
            </Card>

            <div className="grid gap-6 xl:grid-cols-2">
              <Card>
                <CardHeader icon={BookOpen} title="Recent menu updates" />
                <div className="border-t border-slate-100">
                  {report.recent.menus.length === 0 ? <p className="p-4 text-sm text-slate-500">No menus saved yet.</p> : (
                    <ul className="divide-y divide-slate-100">
                      {report.recent.menus.map((m) => (
                        <li key={m.id} className="px-4 py-3">
                          <div className="flex items-center justify-between gap-2">
                            <span className="text-sm font-medium text-slate-900">{formatDay(m.menu_date)} · {mealLabel(m.meal_type)}</span>
                            <span className="text-xs text-slate-400">{formatDateTime(m.updated_at)}</span>
                          </div>
                          <p className="mt-0.5 truncate text-sm text-slate-600">{m.items.join(", ")}{m.item_count > m.items.length ? ` +${m.item_count - m.items.length} more` : ""}</p>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              </Card>
              <Card>
                <CardHeader icon={Activity} title="Kitchen activity" />
                <div className="border-t border-slate-100">
                  {report.recent.activity.length === 0 ? <p className="p-4 text-sm text-slate-500">No recent activity.</p> : (
                    <ul className="divide-y divide-slate-100">
                      {report.recent.activity.map((a, i) => (
                        <li key={i} className="flex items-start gap-3 px-4 py-3">
                          <span className="mt-0.5 text-slate-400" aria-hidden>
                            {a.kind === "alert" ? <BellRing size={15} /> : a.kind === "inspection" ? <ShieldCheck size={15} /> : <ClipboardCheck size={15} />}
                          </span>
                          <div className="min-w-0 flex-1">
                            <p className="text-sm text-slate-800">{a.text}</p>
                            <p className="text-xs text-slate-400">{formatDateTime(a.at)}</p>
                          </div>
                          {a.kind === "alert" && a.status && <Badge tone={a.status === "RESOLVED" ? "success" : "warning"}>{a.status.toLowerCase()}</Badge>}
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              </Card>
            </div>
          </>
        )}

    </div>
  );
}

function Ring({ percent }: { percent: number }) {
  const r = 34, c = 2 * Math.PI * r;
  const tone = percent >= 90 ? "var(--color-emerald-600)" : percent >= 75 ? "var(--color-amber-500)" : "var(--color-red-600)";
  return (
    <div className="relative h-24 w-24 shrink-0" role="img" aria-label={`${percent}% compliance`}>
      <svg viewBox="0 0 80 80" className="h-24 w-24 -rotate-90">
        <circle cx="40" cy="40" r={r} fill="none" stroke="var(--color-slate-100)" strokeWidth="8" />
        <circle cx="40" cy="40" r={r} fill="none" stroke={tone} strokeWidth="8" strokeLinecap="round"
          strokeDasharray={`${(percent / 100) * c} ${c}`} />
      </svg>
      <span className="absolute inset-0 flex items-center justify-center font-display text-xl text-slate-900 tabular-nums">{percent}%</span>
    </div>
  );
}
