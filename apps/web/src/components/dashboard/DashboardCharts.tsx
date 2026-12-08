"use client";

import { useState } from "react";

import {
  MEAL_NAMES, count, inr, periodLabel, periodTitle, type DashboardAnalytics, type DashboardData, type DashboardOverview,
} from "@/lib/operationsData";
import { formatDay } from "@/lib/payments";
import { MEAL_COLOR, anyValue, completionRate, share } from "@/lib/dashboardCharts";
import BarList from "@/components/charts/BarList";
import ColumnChart, { type ColumnDatum } from "@/components/charts/ColumnChart";
import DonutChart, { CATEGORICAL, STATUS } from "@/components/charts/DonutChart";
import LineChart from "@/components/charts/LineChart";
import { ChartCard, Chips, Fact, type May } from "./Blocks";

/* The home dashboard's charts (owner request 7 Dec 2026, second pass). Every
 * series comes from GET /api/operations/dashboard for the chosen period; a
 * section the viewer may not read is absent from the response and is not
 * drawn. Quantities of different items are never added together: charts
 * across items use money or counts of records. */

type Props = { data: DashboardData; may: May };
const money = (v: number) => inr(v);
const moneyTick = (v: number) => inr(v, true);
const whole = (v: number) => count(Math.round(v));
const MEALS = ["BREAKFAST", "LUNCH", "SNACK", "DINNER"] as const;
const titleCase = (s: string) => s.replace(/_/g, " ").toLowerCase().replace(/^./, (x) => x.toUpperCase());

function useBuckets(data: DashboardData) {
  const g = data.period.granularity;
  return { g, label: (k: string) => periodLabel(k, g), title: (k: string) => periodTitle(k, g),
    per: g === "day" ? "per day" : "per month" };
}

// ------------------------------------------------------------ headcount & spend

export function HeadcountTrend({ data, may }: Props) {
  const h = data.charts.headcount;
  const b = useBuckets(data);
  const [view, setView] = useState<"meals" | "total">("meals");
  if (!h) return null;
  const rows: ColumnDatum[] = h.points.map((p) => ({
    key: p.period, label: b.label(p.period), title: b.title(p.period),
    values: view === "meals" ? MEALS.map((m) => p[m] ?? 0) : [MEALS.reduce((t, m) => t + (p[m] ?? 0), 0)],
  }));
  const series = view === "meals"
    ? MEALS.map((m) => ({ key: m, label: MEAL_NAMES[m], color: MEAL_COLOR[m] }))
    : [{ key: "all", label: "People served", color: CATEGORICAL[0] }];
  return (
    <ChartCard title="Headcount trend" subtitle={`People served ${b.per}, from headcount records`} href="/dashboard/analysis/headcount"
      may={may} empty={h.total === 0} emptyText="No headcount recorded in this period."
      actions={<Chips label="Headcount view" value={view} onChange={setView} options={[{ value: "meals", label: "By meal" }, { value: "total", label: "Total" }]} />}
      footer={<dl className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        {h.by_session.map((s) => <Fact key={s.session} label={MEAL_NAMES[s.session as keyof typeof MEAL_NAMES] ?? s.label} value={count(s.headcount)} />)}
      </dl>}>
      <LineChart data={rows} series={series} formatValue={whole} ariaLabel="Headcount over the period" />
    </ChartCard>
  );
}

export function SpendTrend({ data, may }: Props) {
  const p = data.charts.purchases;
  const b = useBuckets(data);
  if (!p) return null;
  const rows: ColumnDatum[] = p.points.map((x) => ({ key: x.period, label: b.label(x.period), title: b.title(x.period),
    values: [Number(x.amount)], href: "/dashboard/analysis/purchases" }));
  return (
    <ChartCard title="Purchase expenditure" subtitle={`Supplier bills ${b.per} (grand totals)`} href="/dashboard/analysis/purchases"
      may={may} empty={!anyValue(rows)} emptyText="No supplier bills in this period."
      footer={<dl className="grid grid-cols-3 gap-3">
        <Fact label="Total" value={inr(p.total)} />
        <Fact label="Bills" value={count(p.bills)} />
        <Fact label="Average bill" value={p.bills ? inr(Number(p.total) / p.bills) : "—"} />
      </dl>}>
      <ColumnChart data={rows} series={[{ key: "spend", label: "Spend", color: CATEGORICAL[0] }]} formatValue={money}
        formatTick={moneyTick} ariaLabel="Purchase expenditure over the period" />
    </ChartCard>
  );
}

// ------------------------------------------------------------ inventory & purchases

/** The dashboard's one donut: how the stocked items stand today. */
export function InventoryStatus({ data, may }: Props) {
  const inv = data.lists.inventory_status;
  if (!inv) return null;
  return (
    <ChartCard title="Inventory status" subtitle={`${count(inv.total)} active items, as of now`} href="/dashboard/items" may={may}
      empty={inv.total === 0} emptyText="No stocked items yet."
      footer={<dl className="grid grid-cols-2 gap-3">
        <Fact label="Expiring soon" value={count(inv.expiring)} tone={inv.expiring ? "warning" : undefined} />
        <Fact label="Expired" value={count(inv.expired)} tone={inv.expired ? "danger" : undefined} />
      </dl>}>
      <DonutChart size={168} centerLabel="Items" ariaLabel="Inventory status" slices={[
        { key: "in", label: "In stock", value: inv.in_stock, color: STATUS.good },
        { key: "low", label: "Low stock", value: inv.low, color: STATUS.warning },
        { key: "out", label: "Out of stock", value: inv.out, color: STATUS.critical },
      ]} />
    </ChartCard>
  );
}

export function StockByCategory({ analytics, may }: { analytics: DashboardAnalytics; may: May }) {
  const rows = analytics.stock_by_category;
  if (!rows) return null;
  const data: ColumnDatum[] = rows.map((r) => ({ key: String(r.category_id), label: r.category.length > 10 ? `${r.category.slice(0, 9)}…` : r.category,
    title: `${r.category} (${count(r.items)} items)`, values: [r.in_stock, r.low, r.out], href: "/dashboard/items" }));
  return (
    <ChartCard title="Stock by category" subtitle="Items in stock, low and out, per category" href="/dashboard/items" may={may}
      empty={!rows.length} emptyText="No stocked items yet.">
      <ColumnChart stacked data={data} formatValue={whole} ariaLabel="Stock status by category" series={[
        { key: "in", label: "In stock", color: STATUS.good }, { key: "low", label: "Low", color: STATUS.warning },
        { key: "out", label: "Out", color: STATUS.critical }]} />
    </ChartCard>
  );
}

export function InventoryValue({ data, may }: Props) {
  const s = data.charts.stock;
  const b = useBuckets(data);
  const [view, setView] = useState<"value" | "flow">("value");
  if (!s) return null;
  const rows: ColumnDatum[] = s.points.map((p) => ({ key: p.period, label: b.label(p.period), title: b.title(p.period),
    values: view === "value" ? [Number(p.closing_value)] : [Number(p.received_value), Number(p.issued_value)] }));
  return (
    <ChartCard title="Inventory valuation" subtitle={view === "value" ? "Stock value at the end of each period, at purchase cost" : `Stock received and issued ${b.per}, at purchase cost`}
      href="/dashboard/analysis/inventory" may={may} empty={!anyValue(rows)} emptyText="No stock movement to value in this period."
      actions={<Chips label="Valuation view" value={view} onChange={setView} options={[{ value: "value", label: "Value" }, { value: "flow", label: "Movement" }]} />}
      footer={<dl className="grid grid-cols-2 gap-3"><Fact label="Current stock value" value={inr(s.current_value)} /></dl>}>
      {view === "value"
        ? <LineChart data={rows} series={[{ key: "v", label: "Stock value", color: CATEGORICAL[0] }]} formatValue={money} formatTick={moneyTick} ariaLabel="Stock value over the period" />
        : <ColumnChart data={rows} series={[{ key: "in", label: "Received", color: CATEGORICAL[2] }, { key: "out", label: "Issued", color: CATEGORICAL[1] }]}
            formatValue={money} formatTick={moneyTick} ariaLabel="Stock received and issued over the period" />}
    </ChartCard>
  );
}

export function SpendBreakdown({ data, may }: Props) {
  const p = data.charts.purchases;
  const [by, setBy] = useState<"category" | "supplier">("category");
  if (!p) return null;
  const list = by === "category" ? (p.by_category ?? []).map((x) => ({ name: x.category, amount: x.amount }))
    : p.by_supplier.map((x) => ({ name: x.supplier, amount: x.amount }));
  const total = list.reduce((t, x) => t + Number(x.amount), 0);
  return (
    <ChartCard title="Where the money went" subtitle={by === "category" ? "Spend by item category (bill lines)" : "Spend by supplier (bill totals)"}
      href={by === "category" ? "/dashboard/price-analysis" : "/dashboard/supplier-directory"} may={may}
      empty={!list.length} emptyText="No supplier bills in this period."
      actions={<Chips label="Spend breakdown" value={by} onChange={setBy} options={[{ value: "category", label: "Category" }, { value: "supplier", label: "Supplier" }]} />}>
      <BarList color={by === "category" ? CATEGORICAL[0] : CATEGORICAL[6]} measureLabel="Spend"
        rows={list.slice(0, 8).map((x) => ({ id: x.name, label: x.name, value: Number(x.amount), display: inr(x.amount),
          meta: `${share(Number(x.amount), total)}% of spend` }))} />
    </ChartCard>
  );
}

export function OrderStatus({ overview, may }: { overview: DashboardOverview; may: May }) {
  const po = overview.purchase_orders;
  if (!po) return null;
  const states = [["draft", "Draft", CATEGORICAL[4]], ["placed", "Placed", CATEGORICAL[0]], ["closed", "Closed", STATUS.good],
    ["cancelled", "Cancelled", STATUS.neutral]] as const;
  const late = po.open.filter((o) => o.late).length;
  const total = states.reduce((t, [k]) => t + (po.counts[k] ?? 0), 0);
  return (
    <ChartCard title="Purchase order progress" subtitle="All orders by state, as of now" href="/dashboard/purchase-orders" may={may}
      empty={total === 0} emptyText="No purchase orders yet."
      footer={<dl className="grid grid-cols-2 gap-3">
        <Fact label="Open" value={count((po.counts.draft ?? 0) + (po.counts.placed ?? 0))} />
        <Fact label="Late deliveries" value={count(late)} tone={late ? "danger" : undefined} />
      </dl>}>
      <ul className="space-y-3">
        {states.map(([k, label, color]) => {
          const n = po.counts[k] ?? 0;
          return (
            <li key={k}>
              <div className="flex items-baseline justify-between text-[13px]"><span className="text-slate-700">{label}</span>
                <span className="font-semibold text-slate-900 tabular-nums">{count(n)} <span className="text-xs font-normal text-slate-500">({share(n, total)}%)</span></span></div>
              <div className="mt-1 h-2 rounded-full bg-slate-100"><div className="h-2 rounded-full" style={{ width: `${share(n, total)}%`, background: color }} /></div>
            </li>
          );
        })}
      </ul>
    </ChartCard>
  );
}

// ------------------------------------------------------------ consumption & waste

export function ConsumptionTrend({ data, may }: Props) {
  const a = data.analytics?.consumption;
  const c = data.charts.consumption;
  const b = useBuckets(data);
  const [view, setView] = useState<"records" | "value">("records");
  if (!a) return null;
  const value = Object.fromEntries((c?.points ?? []).map((p) => [p.period, Number(p.value)]));
  const rows: ColumnDatum[] = a.points.map((p) => ({ key: p.period, label: b.label(p.period), title: b.title(p.period),
    values: [view === "records" ? p.records : value[p.period] ?? 0], href: "/dashboard/consumption" }));
  return (
    <ChartCard title="Food consumption" subtitle={view === "records" ? `Consumption records ${b.per}` : `Value of stock used ${b.per}, at purchase cost`}
      href="/dashboard/consumption" may={may} empty={!anyValue(rows)} emptyText="No consumption recorded in this period."
      actions={c ? <Chips label="Consumption measure" value={view} onChange={setView} options={[{ value: "records", label: "Records" }, { value: "value", label: "Value" }]} /> : undefined}
      footer={<dl className="grid grid-cols-2 gap-3 sm:grid-cols-3">
        <Fact label="Records" value={count(a.records)} />
        {c && <Fact label="Stock used" value={inr(c.total)} />}
      </dl>}>
      <ColumnChart data={rows} series={[{ key: "c", label: view === "records" ? "Records" : "Value", color: CATEGORICAL[2] }]}
        formatValue={view === "records" ? whole : money} formatTick={view === "records" ? whole : moneyTick} ariaLabel="Consumption over the period" />
    </ChartCard>
  );
}

export function ConsumptionByMeal({ analytics, may }: { analytics: DashboardAnalytics; may: May }) {
  const a = analytics.consumption;
  if (!a) return null;
  return (
    <ChartCard title="Consumption by meal" subtitle="Records per meal or time in the period" href="/dashboard/consumption" may={may}
      empty={a.records === 0} emptyText="No consumption recorded in this period.">
      <BarList color={CATEGORICAL[2]} measureLabel="Records"
        rows={a.by_meal.filter((m) => m.records > 0 || m.meal !== "OTHER").map((m) => ({ id: m.meal, label: m.label, value: m.records,
          display: count(m.records), meta: `${share(m.records, a.records)}% of records` }))} />
    </ChartCard>
  );
}

export function TopIngredients({ data, may }: Props) {
  const c = data.charts.consumption;
  if (!c) return null;
  return (
    <ChartCard title="Ingredient usage" subtitle="Most used ingredients by value, at purchase cost" href="/dashboard/analysis/consumption" may={may}
      empty={!c.top_items.length || Number(c.total) === 0} emptyText="No ingredients used in this period.">
      <BarList color={CATEGORICAL[5]} measureLabel="Value used"
        rows={c.top_items.slice(0, 6).map((x) => ({ id: x.item, label: x.item, value: Number(x.value), display: inr(x.value),
          meta: `${share(Number(x.value), Number(c.total))}% of stock used` }))} />
    </ChartCard>
  );
}

export function WasteTrend({ data, may }: Props) {
  const w = data.analytics?.waste;
  const b = useBuckets(data);
  const [view, setView] = useState<"cost" | "entries">("cost");
  if (!w) return null;
  const rows: ColumnDatum[] = w.points.map((p) => ({ key: p.period, label: b.label(p.period), title: b.title(p.period),
    values: [view === "cost" ? Number(p.cost) : p.entries], href: "/dashboard/waste" }));
  return (
    <ChartCard title="Food waste" subtitle={view === "cost" ? `Estimated cost of waste ${b.per}` : `Waste entries ${b.per}`}
      href="/dashboard/waste" may={may} empty={w.entries === 0} emptyText="No food waste recorded in this period."
      actions={<Chips label="Waste measure" value={view} onChange={setView} options={[{ value: "cost", label: "Cost" }, { value: "entries", label: "Entries" }]} />}
      footer={<dl className="grid grid-cols-2 gap-3"><Fact label="Estimated cost" value={inr(w.cost)} /><Fact label="Entries" value={count(w.entries)} /></dl>}>
      <ColumnChart data={rows} series={[{ key: "w", label: view === "cost" ? "Cost" : "Entries", color: CATEGORICAL[7] }]}
        formatValue={view === "cost" ? money : whole} formatTick={view === "cost" ? moneyTick : whole} ariaLabel="Food waste over the period" />
    </ChartCard>
  );
}

export function WasteBreakdown({ data, may }: Props) {
  const w = data.analytics?.waste;
  const reasons = data.overview?.waste?.by_reason ?? [];
  const [by, setBy] = useState<"reason" | "category">("reason");
  if (!w) return null;
  const list = by === "reason" ? reasons.map((r) => ({ name: titleCase(r.reason), cost: r.cost, entries: r.entries }))
    : w.by_category.map((r) => ({ name: r.category, cost: r.cost, entries: r.entries }));
  return (
    <ChartCard title="Why food is wasted" subtitle={by === "reason" ? "Estimated cost by reason" : "Estimated cost by item category"}
      href="/dashboard/waste" may={may} empty={w.entries === 0} emptyText="No food waste recorded in this period."
      actions={<Chips label="Waste breakdown" value={by} onChange={setBy} options={[{ value: "reason", label: "Reason" }, { value: "category", label: "Category" }]} />}>
      <BarList color={CATEGORICAL[7]} measureLabel="Estimated cost"
        rows={list.map((x) => ({ id: x.name, label: x.name, value: Number(x.cost), display: inr(x.cost),
          meta: `${count(x.entries)} entr${x.entries === 1 ? "y" : "ies"}` }))} />
    </ChartCard>
  );
}

/** Stock used against stock wasted, both at purchase cost, on one axis. */
export function ConsumptionVsWaste({ data, may }: Props) {
  const w = data.analytics?.waste;
  const c = data.charts.consumption;
  const b = useBuckets(data);
  if (!w || !c) return null;
  const used = Object.fromEntries(c.points.map((p) => [p.period, Number(p.value)]));
  const rows: ColumnDatum[] = w.points.map((p) => ({ key: p.period, label: b.label(p.period), title: b.title(p.period),
    values: [used[p.period] ?? 0, Number(p.cost)] }));
  const usedTotal = Number(c.total), wasteTotal = Number(w.cost);
  return (
    <ChartCard title="Consumption vs waste" subtitle={`Value used and value wasted ${b.per}`} href="/dashboard/waste" may={may}
      empty={!anyValue(rows)} emptyText="Nothing used or wasted in this period."
      footer={<dl className="grid grid-cols-3 gap-3">
        <Fact label="Used" value={inr(usedTotal)} /><Fact label="Wasted" value={inr(wasteTotal)} />
        <Fact label="Waste share" value={usedTotal + wasteTotal > 0 ? `${share(wasteTotal, usedTotal + wasteTotal)}%` : "—"} />
      </dl>}>
      <LineChart data={rows} series={[{ key: "used", label: "Used", color: CATEGORICAL[2] }, { key: "waste", label: "Wasted", color: CATEGORICAL[7] }]}
        formatValue={money} formatTick={moneyTick} ariaLabel="Value of stock used against value wasted" />
    </ChartCard>
  );
}

// ------------------------------------------------------------ menu & meals

export function MenuCoverage({ analytics, may }: { analytics: DashboardAnalytics; may: May }) {
  const m = analytics.menu;
  if (!m) return null;
  const planned = m.coverage.reduce((t, x) => t + x.days, 0);
  return (
    <ChartCard title="Menu coverage" subtitle={`Days with a menu, per meal, out of ${count(m.days)} days`} href="/dashboard/daily-menu" may={may}
      empty={planned === 0} emptyText="No daily menus in this period.">
      <ul className="space-y-3">
        {m.coverage.map((x) => (
          <li key={x.meal}>
            <div className="flex items-baseline justify-between text-[13px]"><span className="text-slate-700">{x.label}</span>
              <span className="font-semibold text-slate-900 tabular-nums">{count(x.days)} <span className="text-xs font-normal text-slate-500">days · {share(x.days, m.days)}%</span></span></div>
            <div className="mt-1 h-2 rounded-full bg-slate-100"><div className="h-2 rounded-full" style={{ width: `${share(x.days, m.days)}%`, background: MEAL_COLOR[x.meal] }} /></div>
          </li>
        ))}
      </ul>
    </ChartCard>
  );
}

export function TopDishes({ analytics, may }: { analytics: DashboardAnalytics; may: May }) {
  const m = analytics.menu;
  if (!m) return null;
  return (
    <ChartCard title="Menu frequency" subtitle="Dishes that appear most often on the daily menu" href="/dashboard/daily-menu" may={may}
      empty={!m.top_dishes.length} emptyText="No daily menus in this period.">
      <BarList color={CATEGORICAL[3]} measureLabel="Times on the menu"
        rows={m.top_dishes.map((d) => ({ id: d.dish, label: d.dish, value: d.times, display: `${count(d.times)}×` }))} />
    </ChartCard>
  );
}

export function PlannedVsActual({ analytics, may }: { analytics: DashboardAnalytics; may: May }) {
  const h = analytics.headcount;
  if (!h) return null;
  const { planned, actual, meal_records, with_actual } = h.people;
  const kinds = [["students", "Students"], ["staff", "Staff"], ["guests", "Guests"]] as const;
  const rows: ColumnDatum[] = kinds.map(([k, label]) => ({ key: k, label, values: actual ? [planned[k], actual[k]] : [planned[k]] }));
  return (
    <ChartCard title="Planned vs actual" subtitle="Students, staff and guests on meal records in the period" href="/dashboard/meal-sessions" may={may}
      empty={meal_records === 0} emptyText="No meal records with planned numbers in this period."
      footer={<p className="text-xs text-slate-500">{count(meal_records)} meal record{meal_records === 1 ? "" : "s"}; {with_actual ? `${count(with_actual)} with actual numbers` : "none with actual numbers yet"}.</p>}>
      <ColumnChart data={rows} formatValue={whole} ariaLabel="Planned and actual people by type"
        series={actual ? [{ key: "p", label: "Planned", color: CATEGORICAL[0] }, { key: "a", label: "Actual", color: CATEGORICAL[1] }]
          : [{ key: "p", label: "Planned", color: CATEGORICAL[0] }]} compact />
    </ChartCard>
  );
}

// ------------------------------------------------------------ tasks & money owed

export function TaskProgress({ data, may }: Props) {
  const t = data.charts.tasks;
  const a = data.analytics?.tasks;
  if (!t) return null;
  const completed = a?.completed ?? 0;
  const open = t.open + t.in_progress + t.overdue;
  const rate = completionRate(completed, open);
  const rows = [
    { id: "open", label: "Not started", value: t.open, color: CATEGORICAL[0] },
    { id: "progress", label: "In progress", value: t.in_progress, color: CATEGORICAL[2] },
    { id: "overdue", label: "Overdue", value: t.overdue, color: STATUS.critical },
    ...(a ? [{ id: "done", label: "Completed in the period", value: completed, color: STATUS.good }] : []),
  ];
  const max = Math.max(1, ...rows.map((r) => r.value));
  return (
    <ChartCard title="Task progress" subtitle="Open tasks by state, and tasks completed in the period" href="/dashboard/tasks" may={may}
      empty={open + completed === 0} emptyText="No tasks to show."
      footer={<dl className="grid grid-cols-2 gap-3">
        <Fact label="Completion rate" value={rate === null ? "—" : `${rate}%`} />
        <Fact label="Overdue" value={count(t.overdue)} tone={t.overdue ? "danger" : undefined} />
      </dl>}>
      <ul className="space-y-3">
        {rows.map((r) => (
          <li key={r.id}>
            <div className="flex items-baseline justify-between text-[13px]"><span className="text-slate-700">{r.label}</span>
              <span className="font-semibold text-slate-900 tabular-nums">{count(r.value)}</span></div>
            <div className="mt-1 h-2 rounded-full bg-slate-100"><div className="h-2 rounded-full" style={{ width: `${(r.value / max) * 100}%`, background: r.color }} /></div>
          </li>
        ))}
      </ul>
    </ChartCard>
  );
}

export function TaskCompletions({ analytics, may }: { analytics: DashboardAnalytics; may: May }) {
  const a = analytics.tasks;
  if (!a) return null;
  const per = a.completion_trend.bucket;
  const rows: ColumnDatum[] = a.completion_trend.points.map((p) => ({ key: p.date, label: formatDay(p.date).replace(/ \d{4}$/, ""),
    title: per === "day" ? formatDay(p.date) : `${per === "week" ? "Week of" : "Month of"} ${formatDay(p.date)}`, values: [p.completed] }));
  return (
    <ChartCard title="Tasks completed" subtitle={`Completed ${per === "day" ? "per day" : per === "week" ? "per week" : "per month"}`} href="/dashboard/tasks" may={may}
      empty={!anyValue(rows)} emptyText="No tasks were completed in this period.">
      <ColumnChart data={rows} series={[{ key: "d", label: "Completed", color: STATUS.good }]} formatValue={whole} ariaLabel="Tasks completed over the period" />
    </ChartCard>
  );
}

export function BillsStatus({ data, may }: Props) {
  const s = data.analytics?.bill_status;
  const bills = data.overview?.bills;
  if (!s || !bills) return null;
  const total = s.paid + s.partly_paid + s.unpaid;
  const rows = [
    { id: "paid", label: "Paid", value: s.paid, color: STATUS.good },
    { id: "part", label: "Partly paid", value: s.partly_paid, color: STATUS.warning },
    { id: "unpaid", label: "Unpaid", value: s.unpaid, color: STATUS.critical },
  ];
  return (
    <ChartCard title="Bills and payments" subtitle="Bills dated in the period, by payment state" href="/dashboard/supplier-balances" may={may}
      empty={total === 0} emptyText="No supplier bills in this period."
      footer={<dl className="grid grid-cols-3 gap-3">
        <Fact label="Billed" value={inr(bills.billed_period)} /><Fact label="Paid" value={inr(bills.paid_period)} />
        <Fact label="Owed (all time)" value={inr(bills.outstanding)} tone={Number(bills.outstanding) > 0 ? "warning" : undefined} />
      </dl>}>
      <div className="flex h-3 overflow-hidden rounded-full bg-slate-100" role="img"
        aria-label={rows.map((r) => `${r.label} ${r.value}`).join(", ")}>
        {rows.map((r) => r.value > 0 && <div key={r.id} style={{ width: `${share(r.value, total)}%`, background: r.color }} className="border-r-2 border-white last:border-r-0" />)}
      </div>
      <ul className="mt-3 space-y-1.5">
        {rows.map((r) => (
          <li key={r.id} className="flex items-center justify-between text-[13px]">
            <span className="inline-flex items-center gap-2 text-slate-700"><span className="h-2.5 w-2.5 rounded-sm" style={{ background: r.color }} />{r.label}</span>
            <span className="font-semibold text-slate-900 tabular-nums">{count(r.value)} <span className="text-xs font-normal text-slate-500">({share(r.value, total)}%)</span></span>
          </li>
        ))}
      </ul>
    </ChartCard>
  );
}
