"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Plus, Users } from "lucide-react";

import { api } from "@/lib/api/client";
import { MEAL_OPTIONS_ENDPOINT, MEAL_RECORDS_ENDPOINT } from "@/lib/api/endpoints";
import {
  MEAL_STATUS_LABELS, MEAL_STATUS_TONES, canCreateMeals, sumCounts, type MealListResponse, type MealOptions,
} from "@/lib/meals";
import { errorMessage, formatDay } from "@/lib/payments";
import { useAuthorization } from "@/components/layout/AuthorizationContext";
import HeadcountSyncPanel from "@/components/meals/HeadcountSyncPanel";
import Badge from "@/components/ui/Badge";
import Button from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { SelectInput, TextInput } from "@/components/ui/Field";
import PageHeader from "@/components/ui/PageHeader";
import Pagination from "@/components/ui/Pagination";
import StatCard from "@/components/ui/StatCard";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/ui/States";
import { TBody, TD, TH, THead, TR, Table } from "@/components/ui/Table";

const fmt = (v: number | null) => (v === null ? "—" : v.toLocaleString("en-IN"));

/**
 * Headcount: expected and actual people per meal, from the meal records
 * (campus and role checks are the API's: meal.read to list, ADMIN and
 * KITCHEN_MANAGER for this page). Counts are entered on the meal record;
 * today's four sessions also arrive automatically from the campus
 * headcount API (HeadcountSyncPanel), which never overwrites them.
 */
export default function HeadcountPage() {
  const { role, permissions } = useAuthorization();
  const router = useRouter();
  const [sessions, setSessions] = useState<{ id: number; name: string }[]>([]);
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [sessionId, setSessionId] = useState("");
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);
  const [data, setData] = useState<MealListResponse | null>(null);
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0);

  useEffect(() => {
    let active = true;
    api.get<MealOptions>(MEAL_OPTIONS_ENDPOINT)
      .then((o) => active && setSessions(o.meal_sessions))
      .catch(() => undefined);                       // the filter just lists no sessions
    return () => { active = false; };
  }, []);

  const q = new URLSearchParams({ page: String(page), page_size: String(pageSize) });
  if (from) q.set("date_from", from);
  if (to) q.set("date_to", to);
  if (sessionId) q.set("meal_session_id", sessionId);
  const url = `${MEAL_RECORDS_ENDPOINT}?${q.toString()}`;
  const badRange = !!from && !!to && from > to;

  useEffect(() => {
    if (badRange) return;
    let active = true;
    api.get<MealListResponse>(url)
      .then((r) => { if (active) { setData(r); setError(""); } })
      .catch((err: unknown) => active && setError(errorMessage(err, "Unable to load headcounts.")));
    return () => { active = false; };
  }, [url, badRange, retry]);

  const rows = data?.items.filter((r) => r.status !== "CANCELLED") ?? [];
  const expected = sumCounts(rows.map((r) => r.expected_total));
  const served = rows.filter((r) => r.actual_total !== null);
  const actual = served.length ? sumCounts(served.map((r) => r.actual_total)) : null;
  const filtered = !!(from || to || sessionId);

  return (
    <div className="space-y-6 pb-6">
      <PageHeader eyebrow="Menu" icon={Users} title="Headcount"
        description="Expected and actual people per meal, from the meal records. Counts are entered and corrected on each meal record."
        actions={canCreateMeals(role, permissions) ? (
          <Button icon={<Plus size={16} aria-hidden />} onClick={() => router.push("/dashboard/meals/new")}>Record headcount</Button>
        ) : undefined} />

      <HeadcountSyncPanel onSynced={() => setRetry((r) => r + 1)} />

      <Card className="p-4">
        <div className="flex flex-wrap items-center gap-2 text-sm text-slate-500">
          <label htmlFor="hc-from">From</label>
          <div className="w-40 shrink-0"><TextInput id="hc-from" type="date" value={from} onChange={(e) => { setFrom(e.target.value); setPage(1); }} /></div>
          <label htmlFor="hc-to">to</label>
          <div className="w-40 shrink-0"><TextInput id="hc-to" type="date" value={to} onChange={(e) => { setTo(e.target.value); setPage(1); }} /></div>
          <label className="sr-only" htmlFor="hc-session">Meal session</label>
          <div className="w-44 shrink-0">
            <SelectInput id="hc-session" value={sessionId} onChange={(e) => { setSessionId(e.target.value); setPage(1); }}>
              <option value="">All sessions</option>
              {sessions.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
            </SelectInput>
          </div>
          {filtered && <Button size="sm" variant="ghost" onClick={() => { setFrom(""); setTo(""); setSessionId(""); setPage(1); }}>Clear filters</Button>}
        </div>
        {badRange && <p className="mt-2 text-sm text-red-700">The start date must be on or before the end date.</p>}
      </Card>

      {data && !badRange && (
        <div className="grid gap-4 sm:grid-cols-3">
          <StatCard label="Meals on this page" value={String(rows.length)} icon={Users}
            description={`${data.total} record${data.total === 1 ? "" : "s"} in all${data.status_counts.CANCELLED ? ` · ${data.status_counts.CANCELLED} cancelled not counted` : ""}`} />
          <StatCard label="Expected (this page)" value={fmt(expected)} icon={Users} description="Students, staff and guests" />
          <StatCard label="Served (this page)" value={fmt(actual)} icon={Users}
            description={served.length ? `${served.length} of ${rows.length} meals counted` : "No actual counts yet"} />
        </div>
      )}

      {badRange ? null : error ? <ErrorState message={error} onRetry={() => setRetry((r) => r + 1)} />
        : !data ? <TableSkeleton rows={6} columns={8} />
        : data.items.length === 0 ? (
          <EmptyState icon={Users} title={filtered ? "No meal records match" : "No headcounts yet"}
            description={filtered ? "Change the dates or session." : "Headcounts appear when a meal record is created."} />
        ) : (
          <Card className="overflow-hidden">
            <Table minWidth="980px">
              <THead>
                <TR>
                  <TH>Date</TH><TH>Meal session</TH>
                  <TH align="right">Students</TH><TH align="right">Staff</TH><TH align="right">Guests</TH><TH align="right">Expected</TH>
                  <TH align="right">Actual served</TH><TH>Status</TH>
                </TR>
              </THead>
              <TBody>
                {data.items.map((r) => (
                  <TR key={r.id} muted={r.status === "CANCELLED"}>
                    <TD className="whitespace-nowrap">
                      <Link href={`/dashboard/meals/${r.id}`} className="font-medium text-slate-900 hover:text-brand-700 hover:underline">{formatDay(r.meal_date)}</Link>
                    </TD>
                    <TD>{r.meal_session_name ?? "—"}</TD>
                    <TD align="right" className="tabular-nums">{fmt(r.expected_students)}</TD>
                    <TD align="right" className="tabular-nums">{fmt(r.expected_staff)}</TD>
                    <TD align="right" className="tabular-nums">{fmt(r.expected_guests)}</TD>
                    <TD align="right" className="font-medium tabular-nums">{fmt(r.expected_total)}</TD>
                    <TD align="right" className="tabular-nums">
                      {r.actual_total === null ? <span className="text-slate-400">Not counted</span> : (
                        <span title={`${r.actual_students} students · ${r.actual_staff} staff · ${r.actual_guests} guests`}>
                          <span className="font-medium">{fmt(r.actual_total)}</span>
                          <span className="block text-xs text-slate-500">{r.actual_students} · {r.actual_staff} · {r.actual_guests}</span>
                        </span>
                      )}
                    </TD>
                    <TD><Badge tone={MEAL_STATUS_TONES[r.status]} dot>{MEAL_STATUS_LABELS[r.status]}</Badge></TD>
                  </TR>
                ))}
              </TBody>
            </Table>
            <div className="border-t border-slate-100 p-3">
              <Pagination page={page} pageCount={Math.max(1, Math.ceil(data.total / pageSize))} total={data.total} pageSize={pageSize}
                onPageChange={setPage} noun="meal records" pageSizeOptions={[20, 50, 100]} onPageSizeChange={(v) => { setPageSize(v); setPage(1); }} />
            </div>
          </Card>
        )}
    </div>
  );
}
