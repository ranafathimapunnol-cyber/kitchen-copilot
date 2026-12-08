"use client";

import { useEffect, useState, type ElementType, type ReactNode } from "react";
import { useParams } from "next/navigation";
import { ChartLine, CookingPot, Package, ShoppingCart, Truck, Users } from "lucide-react";

import { api } from "@/lib/api/client";
import { OPERATIONS_API, count, hasValues, inr, periodDates, periodLabel, periodTitle, type Granularity, type Period } from "@/lib/operationsData";
import { errorMessage, formatDay } from "@/lib/payments";
import type { PeriodValue } from "@/lib/simple";
import ColumnChart from "@/components/charts/ColumnChart";
import LineChart from "@/components/charts/LineChart";
import { SERIES } from "@/components/charts/tokens";
import PeriodFilter from "@/components/simple/PeriodFilter";
import { Card, CardHeader } from "@/components/ui/Card";
import PageHeader from "@/components/ui/PageHeader";
import { EmptyState, ErrorState, Skeleton } from "@/components/ui/States";
import { TBody, TD, TH, THead, TR, Table } from "@/components/ui/Table";

type Topic = "headcount" | "inventory" | "purchases" | "outsourced" | "consumption";
const TOPICS: Record<Topic, { title: string; icon: ElementType; description: string }> = {
  headcount: { title: "Headcount Trends", icon: Users, description: "People served per meal session, from the meal records." },
  inventory: { title: "Inventory Trends", icon: Package, description: "Stock value over time and what was received and issued, at weighted average purchase cost." },
  purchases: { title: "Purchase Analysis", icon: ShoppingCart, description: "Supplier bills over time and by supplier." },
  outsourced: { title: "Outsourced Food Expenditure", icon: Truck, description: "Ordered outsourced food by meal date, session and supplier." },
  consumption: { title: "Consumption Analysis", icon: CookingPot, description: "Stock issued to the kitchen, valued at average purchase cost, and the items used most." },
};
// eslint-disable-next-line @typescript-eslint/no-explicit-any
type Data = { topic: Topic; period: Period } & Record<string, any>;

export default function AnalysisPage() {
  const { topic: raw } = useParams<{ topic: string }>();
  const topic = (raw in TOPICS ? raw : "headcount") as Topic;
  const meta = TOPICS[topic];
  const [period, setPeriod] = useState<PeriodValue>({ period: "this_month", date_from: "", date_to: "" });
  const [data, setData] = useState<Data | null>(null);
  const [error, setError] = useState("");
  const dates = periodDates(period);
  const query = dates ? `?date_from=${dates.date_from}&date_to=${dates.date_to}` : null;

  useEffect(() => {
    if (!query) return;
    let active = true;
    api.get<Data>(`${OPERATIONS_API}/analysis/${topic}${query}`)
      .then((r) => { if (active) { setData(r); setError(""); } })
      .catch((err: unknown) => active && setError(errorMessage(err, "Unable to load the analysis.")));
    return () => { active = false; };
  }, [topic, query]);

  const g: Granularity = data?.period.granularity ?? "day";
  const axis = (p: { period: string }) => ({ key: p.period, label: periodLabel(p.period, g), title: periodTitle(p.period, g) });

  return (
    <div className="space-y-6 pb-6" data-analysis={topic}>
      <PageHeader eyebrow="Analysis" icon={meta.icon} title={meta.title} description={meta.description} />
      <div className="flex flex-wrap items-center justify-between gap-3">
        <PeriodFilter value={period} onChange={setPeriod} />
        {data && <p className="text-xs text-slate-500">{formatDay(data.period.date_from)} – {formatDay(data.period.date_to)} · by {g}</p>}
      </div>
      {error && !data ? <ErrorState message={error} /> : !data || data.topic !== topic ? (
        <div className="space-y-4"><Skeleton className="h-24 rounded-2xl" /><Skeleton className="h-72 rounded-2xl" /></div>
      ) : (
        <>
          {error && <p className="text-sm text-red-700">{error}</p>}
          {topic === "headcount" && (() => {
            const totals = data.points.map((p: Record<string, number | string>) => ({ ...axis(p as { period: string }),
              values: [Number(p.BREAKFAST) + Number(p.LUNCH) + Number(p.SNACK) + Number(p.DINNER)] }));
            return (
              <>
                <Figures items={[["People served", count(data.total)], ["Average per day", count(data.average_per_day)],
                  ...data.by_session.map((s: { label: string; headcount: number }) => [s.label, count(s.headcount)] as [string, string])]} />
                <Chart title="People served over time" ok={data.total > 0} empty="No meal records in this period.">
                  <LineChart ariaLabel="People served over time" formatValue={count} series={[{ key: "total", label: "People served", color: SERIES.coffee }]} data={totals} />
                </Chart>
                <Chart title="By meal session" ok={data.total > 0} empty="No meal records in this period.">
                  <ColumnChart ariaLabel="People served per meal session" formatValue={count} series={[{ key: "h", label: "People served", color: SERIES.dusk }]}
                    data={data.by_session.map((s: { session: string; label: string; headcount: number }) => ({ key: s.session, label: s.label, values: [s.headcount] }))} />
                </Chart>
                <DataTable head={["Period", "Breakfast", "Lunch", "Snacks", "Dinner"]}
                  rows={data.points.map((p: Record<string, number | string>) => [periodTitle(String(p.period), g), count(Number(p.BREAKFAST)), count(Number(p.LUNCH)), count(Number(p.SNACK)), count(Number(p.DINNER))])} />
              </>
            );
          })()}
          {topic === "inventory" && (
            <>
              <Figures items={[["Stock value now", inr(data.current_value)],
                ["Received in period", inr(sum(data.points, "received_value"))], ["Issued in period", inr(sum(data.points, "issued_value"))]]} />
              <Chart title="Stock value" ok={hasValues(data.points.map((p: { closing_value: string }) => p.closing_value))} empty="No valued stock yet.">
                <LineChart ariaLabel="Stock value over time" formatValue={(v) => inr(v)} formatTick={(v) => inr(v, true)}
                  series={[{ key: "v", label: "Stock value", color: SERIES.coffee }]}
                  data={data.points.map((p: { period: string; closing_value: string }) => ({ ...axis(p), values: [Number(p.closing_value)] }))} />
              </Chart>
              <Chart title="Received and issued" ok={hasValues(data.points.flatMap((p: { received_value: string; issued_value: string }) => [p.received_value, p.issued_value]))} empty="No stock moved in this period.">
                <ColumnChart ariaLabel="Stock received and issued" formatValue={(v) => inr(v)} formatTick={(v) => inr(v, true)}
                  series={[{ key: "in", label: "Received", color: SERIES.coffee }, { key: "out", label: "Issued", color: SERIES.dusk }]}
                  data={data.points.map((p: { period: string; received_value: string; issued_value: string }) => ({ ...axis(p), values: [Number(p.received_value), Number(p.issued_value)] }))} />
              </Chart>
              {data.issues.length > 0 && (
                <Card><CardHeader title="Needs attention now" icon={Package} />
                  <ul className="divide-y divide-slate-100 border-t border-slate-100">
                    {data.issues.map((i: { title: string; message: string; type_label: string }) => (
                      <li key={i.title} className="px-4 py-2.5"><p className="text-sm font-medium text-slate-900">{i.title}</p><p className="text-xs text-slate-500">{i.message}</p></li>
                    ))}
                  </ul>
                </Card>
              )}
            </>
          )}
          {(topic === "purchases" || topic === "outsourced") && (
            <>
              <Figures items={[["Total", inr(data.total)], ...(topic === "purchases" ? [["Supplier bills", count(data.bills)] as [string, string]] : []),
                ["Suppliers", count(data.by_supplier.length)]]} />
              <Chart title={topic === "purchases" ? "Spending over time" : "Ordered over time"} ok={hasValues(data.points.map((p: { amount: string }) => p.amount))} empty="Nothing in this period.">
                <LineChart ariaLabel="Expenditure over time" formatValue={(v) => inr(v)} formatTick={(v) => inr(v, true)}
                  series={[{ key: "a", label: "Amount", color: SERIES.coffee }]}
                  data={data.points.map((p: { period: string; amount: string }) => ({ ...axis(p), values: [Number(p.amount)] }))} />
              </Chart>
              <Chart title="By supplier" ok={data.by_supplier.length > 0} empty="Nothing in this period.">
                <ColumnChart ariaLabel="Expenditure by supplier" formatValue={(v) => inr(v)} formatTick={(v) => inr(v, true)}
                  series={[{ key: "a", label: "Amount", color: SERIES.dusk }]}
                  data={data.by_supplier.map((s: { supplier: string; amount: string }) => ({ key: s.supplier, label: s.supplier.slice(0, 12), title: s.supplier, values: [Number(s.amount)] }))} />
              </Chart>
              {topic === "outsourced" && data.by_session.length > 0 && (
                <DataTable head={["Meal session", "Amount"]} rows={data.by_session.map((s: { session: string; amount: string }) => [s.session, inr(s.amount)])} />
              )}
            </>
          )}
          {topic === "consumption" && (
            <>
              <Figures items={[["Issued value", inr(data.total)], ["Items used", count(data.top_items.length)]]} />
              <Chart title="Issued to the kitchen over time" ok={hasValues(data.points.map((p: { value: string }) => p.value))} empty="No consumption in this period.">
                <LineChart ariaLabel="Consumption value over time" formatValue={(v) => inr(v)} formatTick={(v) => inr(v, true)}
                  series={[{ key: "v", label: "Issued value", color: SERIES.dusk }]}
                  data={data.points.map((p: { period: string; value: string }) => ({ ...axis(p), values: [Number(p.value)] }))} />
              </Chart>
              <Chart title="Items used most" ok={data.top_items.length > 0} empty="No consumption in this period.">
                <ColumnChart ariaLabel="Top items by value" formatValue={(v) => inr(v)} formatTick={(v) => inr(v, true)}
                  series={[{ key: "v", label: "Value", color: SERIES.coffee }]}
                  data={data.top_items.map((i: { item: string; value: string }) => ({ key: i.item, label: i.item.slice(0, 12), title: i.item, values: [Number(i.value)] }))} />
              </Chart>
            </>
          )}
        </>
      )}
    </div>
  );
}

function sum(points: Record<string, string>[], key: string): number {
  return points.reduce((total, p) => total + Number(p[key] ?? 0), 0);
}

function Figures({ items }: { items: [string, string][] }) {
  return (
    <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6" data-figures>
      {items.map(([label, value]) => (
        <div key={label} className="rounded-2xl border border-slate-200/80 bg-white p-4 shadow-card">
          <p className="text-[13px] font-medium text-slate-500">{label}</p>
          <p className="mt-1 font-display text-2xl font-medium text-slate-900 tabular-nums">{value}</p>
        </div>
      ))}
    </div>
  );
}

function Chart({ title, ok, empty, children }: { title: string; ok: boolean; empty: string; children: ReactNode }) {
  return (
    <Card>
      <CardHeader title={title} icon={ChartLine} />
      <div className="border-t border-slate-100 p-4">
        {ok ? children : <EmptyState compact icon={ChartLine} title={empty} description="Choose another period." />}
      </div>
    </Card>
  );
}

function DataTable({ head, rows }: { head: string[]; rows: string[][] }) {
  return (
    <Card>
      <CardHeader title="Table view" icon={ChartLine} />
      <Table minWidth="480px">
        <THead><TR>{head.map((h, i) => <TH key={h} align={i ? "right" : undefined}>{h}</TH>)}</TR></THead>
        <TBody>{rows.map((r) => <TR key={r[0]}>{r.map((c, i) => <TD key={i} align={i ? "right" : undefined} className={i ? "tabular-nums" : undefined}>{c}</TD>)}</TR>)}</TBody>
      </Table>
    </Card>
  );
}
