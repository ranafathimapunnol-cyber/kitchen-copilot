"use client";

import { useEffect, useState, type ElementType, type ReactNode } from "react";
import Link from "next/link";
import {
  ArrowRight, ClipboardCheck, FileWarning, Filter, IndianRupee, Lightbulb, ListTodo, PackageCheck, Sparkles, Truck, Users, X,
} from "lucide-react";

import { api } from "@/lib/api/client";
import {
  NO_DASHBOARD_FILTERS, activeFilterCount, analyticsUrl, bucketLabel, bucketTitle, changeText, priorityRows,
  sessionAverages, todayHeadcount, type DashboardAnalytics, type DashboardFilters, type SpendRow,
} from "@/lib/dashboardKpis";
import { listHome } from "@/lib/inventory";
import { SEVERITY_LABEL, SEVERITY_TONE, count, hasValues, inr } from "@/lib/operationsData";
import { errorMessage } from "@/lib/payments";
import BarList from "@/components/charts/BarList";
import ColumnChart from "@/components/charts/ColumnChart";
import LineChart from "@/components/charts/LineChart";
import { SERIES } from "@/components/charts/tokens";
import Badge from "@/components/ui/Badge";
import Button from "@/components/ui/Button";
import { Card, CardHeader } from "@/components/ui/Card";
import { Field } from "@/components/ui/Field";
import SearchSelect from "@/components/ui/SearchSelect";
import { Skeleton } from "@/components/ui/States";
import { cn } from "@/components/ui/cn";

/**
 * The dashboard's filtered analysis (5 Dec 2026): category / supplier /
 * item / meal-session filters, a plain summary, insights that link to where
 * each is handled, purchasing, receiving, headcount and task figures, and
 * charts. Everything comes from GET /api/dashboard/analytics, which works it
 * out from the campus's records and leaves out what the person may not read.
 * The summary is deterministic: no figure is sent to an AI model.
 */
export default function DashboardInsights({ dateFrom, dateTo, reloadKey, may }: {
  dateFrom: string; dateTo: string; reloadKey: number; may: (path: string) => boolean;
}) {
  const [filters, setFilters] = useState<DashboardFilters>(NO_DASHBOARD_FILTERS);
  const [data, setData] = useState<DashboardAnalytics | null>(null);
  const [error, setError] = useState("");
  const [loadedKey, setLoadedKey] = useState("");
  const url = analyticsUrl(dateFrom, dateTo, filters);
  const requestKey = `${url}#${reloadKey}`;
  const loading = loadedKey !== requestKey;

  useEffect(() => {
    let active = true;
    api.get<DashboardAnalytics>(url)
      .then((response) => { if (active) { setData(response); setError(""); } })
      .catch((err: unknown) => { if (active) setError(errorMessage(err, "Unable to load the analysis.")); })
      .finally(() => { if (active) setLoadedKey(requestKey); });
    return () => { active = false; };
  }, [url, requestKey]);

  const inventoryOpen = may("/dashboard/items");
  const billsHref = listHome("bills", inventoryOpen);
  const ordersHref = listHome("orders", inventoryOpen);
  // Bill and order insights point at the Inventory tabs; people who cannot
  // open Inventory get the stand-alone pages instead.
  const linkFor = (href: string) =>
    href.startsWith("/dashboard/items?tab=bills") ? billsHref : href.startsWith("/dashboard/items?tab=orders") ? ordersHref : href;

  if (!data) {
    return error ? (
      <p className="text-sm text-red-700" data-dashboard-insights>{error}</p>
    ) : (
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-3" data-dashboard-insights>
        {Array.from({ length: 3 }, (_, i) => <Skeleton key={i} className="h-32 rounded-2xl" />)}
      </div>
    );
  }

  const { kpis, charts, filter_choices: choices } = data;
  const p = kpis.purchases;
  const t = kpis.tasks;
  const h = kpis.headcount;
  const today = h ? todayHeadcount(h.today) : null;
  const spendChange = changeText(p?.spend_change);
  const set = (key: keyof DashboardFilters) => (value: string) => setFilters((current) => ({ ...current, [key]: value }));
  const filterFields: { key: keyof DashboardFilters; label: string; noun: string; empty: string; rows?: { id: number; name: string }[] }[] = [
    { key: "categoryId", label: "Category", noun: "categories", empty: "All categories", rows: choices.categories },
    { key: "supplierId", label: "Supplier", noun: "suppliers", empty: "All suppliers", rows: choices.suppliers },
    { key: "itemId", label: "Item", noun: "items", empty: "All items", rows: choices.items },
    { key: "sessionId", label: "Meal session", noun: "meal sessions", empty: "All sessions", rows: choices.meal_sessions },
  ];
  const shownFilters = filterFields.filter((field) => field.rows);
  const spendRows = (rows: SpendRow[] | undefined) => (rows ?? []).map((row) => ({
    id: row.id ?? row.name, label: row.name, meta: `${count(row.bills)} bill${row.bills === 1 ? "" : "s"}`,
    value: Number(row.amount), display: inr(row.amount),
  }));
  const movement = charts.movement_trend;
  const averages = charts.session_headcount ? sessionAverages(charts.session_headcount) : [];
  const priorities = t ? priorityRows(t.by_priority) : [];

  return (
    <section className={cn("space-y-6 transition-opacity", loading && "opacity-60")} aria-busy={loading} aria-label="Analysis" data-dashboard-insights>
      {shownFilters.length > 0 && (
        <Card>
          <div className="flex flex-wrap items-end gap-3 p-4" data-dashboard-filters>
            <span className="flex items-center gap-1.5 self-center text-sm font-medium text-slate-700">
              <Filter size={15} aria-hidden className="text-slate-500" /> Filters
            </span>
            {shownFilters.map((field) => (
              <Field key={field.key} label={field.label} className="w-full sm:w-52">
                {({ id }) => (
                  <SearchSelect id={id} value={filters[field.key]} noun={field.noun} emptyLabel={field.empty}
                    options={(field.rows ?? []).map((row) => ({ value: String(row.id), label: row.name }))}
                    onChange={set(field.key)} />
                )}
              </Field>
            ))}
            <Button variant="ghost" icon={<X size={15} aria-hidden />} disabled={!activeFilterCount(filters)}
              onClick={() => setFilters(NO_DASHBOARD_FILTERS)}>Clear</Button>
          </div>
          <p className="border-t border-slate-100 px-4 py-2 text-xs text-slate-500">
            Filters apply to the figures and charts in this section. Category and item narrow stock and spend; supplier narrows
            purchasing; meal session narrows headcount.
          </p>
        </Card>
      )}
      {error && <p className="text-sm text-red-700">{error} Showing the last loaded figures.</p>}

      <div className="grid gap-6 xl:grid-cols-3">
        <Card className="xl:col-span-1">
          <CardHeader icon={Sparkles} title="Summary" subtitle="Worked out from your campus's records" />
          <p className="border-t border-slate-100 p-4 text-sm leading-relaxed text-slate-700" data-dashboard-summary>{data.summary}</p>
        </Card>
        <Card className="xl:col-span-2">
          <CardHeader icon={Lightbulb} title="Needs attention" subtitle={data.insights.length ? `${data.insights.length} item${data.insights.length === 1 ? "" : "s"} from current records` : "Nothing urgent right now"} />
          {data.insights.length === 0 ? (
            <p className="border-t border-slate-100 p-4 text-sm text-slate-500">No overdue bills, low stock, late deliveries or overdue tasks need action.</p>
          ) : (
            <ul className="divide-y divide-slate-100 border-t border-slate-100" data-dashboard-insight-list>
              {data.insights.map((insight) => {
                const href = linkFor(insight.link);
                const body = (
                  <>
                    <Badge tone={SEVERITY_TONE[insight.severity]}>{SEVERITY_LABEL[insight.severity]}</Badge>
                    <span className="min-w-0 flex-1 truncate text-sm font-medium text-slate-900">{insight.title}</span>
                    {may(href.split("?")[0]) && <ArrowRight size={14} aria-hidden className="shrink-0 text-slate-400" />}
                  </>
                );
                return (
                  <li key={`${insight.kind}-${insight.title}`}>
                    {may(href.split("?")[0])
                      ? <Link href={href} className="flex items-center gap-3 px-4 py-2.5 hover:bg-brand-50/50">{body}</Link>
                      : <div className="flex items-center gap-3 px-4 py-2.5">{body}</div>}
                  </li>
                );
              })}
            </ul>
          )}
        </Card>
      </div>

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4" data-dashboard-kpis>
        {p?.spend !== undefined && (
          <Tile label="Purchases in period" value={inr(p.spend)} icon={IndianRupee} href="/dashboard/analysis/purchases" may={may}
            note={spendChange ?? `${count(p.bills ?? 0)} bill${p.bills === 1 ? "" : "s"} · no earlier period to compare`} />
        )}
        {p?.outstanding && (
          <Tile label="Outstanding to suppliers" value={inr(p.outstanding.amount)} icon={FileWarning} href={billsHref} may={may}
            tone={p.outstanding.overdue_bills ? "danger" : undefined}
            note={p.outstanding.overdue_bills ? `${p.outstanding.overdue_bills} bill${p.outstanding.overdue_bills === 1 ? "" : "s"} overdue` : `${count(p.outstanding.bills)} unpaid bill${p.outstanding.bills === 1 ? "" : "s"}, none overdue`} />
        )}
        {p?.outstanding && (
          <Tile label="Bills to verify" value={count(p.outstanding.awaiting_verification)} icon={ClipboardCheck} href={billsHref} may={may}
            tone={p.outstanding.awaiting_verification ? "warning" : undefined} note="Waiting for verification" />
        )}
        {p?.pending_receipts !== undefined && (
          <Tile label="Pending receipts" value={count(p.pending_receipts)} icon={PackageCheck} href="/dashboard/receipts" may={may}
            tone={p.pending_receipts ? "warning" : undefined} note="Draft receipts and stock receipt proposals" />
        )}
        {p?.orders && (
          <Tile label="Open purchase orders" value={count(p.orders.PLACED)} icon={Truck} href={ordersHref} may={may}
            tone={p.overdue_deliveries ? "danger" : undefined}
            note={p.overdue_deliveries ? `${p.overdue_deliveries} overdue deliver${p.overdue_deliveries === 1 ? "y" : "ies"}` : `${count(p.orders.DRAFT)} draft${p.orders.DRAFT === 1 ? "" : "s"} · no approval step`} />
        )}
        {h && today && (
          <Tile label="Today's headcount" value={today.recorded ? count(today.people) : "—"} icon={Users} href="/dashboard/headcount" may={may}
            note={h.planned_vs_actual ? `Period: ${count(h.planned_vs_actual.actual)} actual of ${count(h.planned_vs_actual.planned)} planned`
              : changeText(h.change) ?? (today.recorded ? "Actual where recorded, else expected" : "No meal record for today")} />
        )}
        {t && (
          <Tile label="Open tasks" value={count(t.open)} icon={ListTodo} href="/dashboard/tasks" may={may}
            tone={t.overdue ? "danger" : undefined}
            note={`${t.overdue ? `${t.overdue} overdue · ` : ""}${count(t.completed)} completed in period`} />
        )}
        {t && t.system_open > 0 && (
          <Tile label="System tasks open" value={count(t.system_open)} icon={Sparkles} href="/dashboard/system-tasks" may={may}
            note="Raised automatically from records" />
        )}
      </div>

      <div className="grid gap-6 xl:grid-cols-2">
        {charts.spend_by_supplier && (
          <Panel title="Spend by supplier" subtitle="Supplier bills in the period, top 8" icon={IndianRupee}>
            {charts.spend_by_supplier.length ? <BarList rows={spendRows(charts.spend_by_supplier)} color={SERIES.coffee} measureLabel="Amount billed" />
              : <Quiet>No supplier bills in this period.</Quiet>}
          </Panel>
        )}
        {charts.spend_by_category && (
          <Panel title="Spend by category" subtitle="Bill lines in the period, top 8" icon={IndianRupee}>
            {charts.spend_by_category.length ? <BarList rows={spendRows(charts.spend_by_category)} color={SERIES.dusk} measureLabel="Amount billed" />
              : <Quiet>No supplier bills in this period.</Quiet>}
          </Panel>
        )}
        {movement && (
          <Panel title="Stock movement" icon={PackageCheck}
            subtitle={movement.measure === "quantity" ? `Received and consumed, in ${movement.unit ?? "the item's unit"}` : "Number of receipt and consumption entries"}>
            {hasValues(movement.points.flatMap((point) => [point.received, point.consumed])) ? (
              <LineChart ariaLabel="Stock received and consumed over time" formatValue={(v) => count(v)} formatTick={(v) => count(v)}
                series={[{ key: "received", label: "Received", color: SERIES.coffee }, { key: "consumed", label: "Consumed", color: SERIES.dusk }]}
                data={movement.points.map((point) => ({ key: point.date, label: bucketLabel(point.date, movement.bucket),
                  title: bucketTitle(point.date, movement.bucket), values: [Number(point.received), Number(point.consumed)] }))} />
            ) : <Quiet>No stock received or consumed in this period.</Quiet>}
          </Panel>
        )}
        {charts.session_headcount && (
          <Panel title="Average headcount by meal session" icon={Users}
            subtitle="People per day with a meal record: actual where recorded, else expected">
            {averages.some((row) => row.average > 0) ? (
              <ColumnChart compact ariaLabel="Average people per meal session" formatValue={count}
                series={[{ key: "average", label: "Average people", color: SERIES.dusk }]}
                data={averages.map((row) => ({ key: String(row.id), label: row.name, values: [row.average] }))} />
            ) : <Quiet>No meal records in this period.</Quiet>}
          </Panel>
        )}
        {t && (
          <Panel title="Open tasks by priority" icon={ListTodo} subtitle={`${count(t.open)} open${t.mine ? ` · ${count(t.mine)} assigned to you` : ""}`}>
            {priorities.length ? (
              <BarList color={SERIES.coffee} measureLabel="Open tasks"
                rows={priorities.map((row) => ({ id: row.key, label: row.label, value: row.value, display: count(row.value) }))} />
            ) : <Quiet>No open tasks.</Quiet>}
          </Panel>
        )}
      </div>
    </section>
  );
}

function Tile({ label, value, note, icon: Icon, href, may, tone }: {
  label: string; value: string; note: string; icon: ElementType; href: string; may: (path: string) => boolean; tone?: "warning" | "danger";
}) {
  const body = (
    <>
      <div className="flex items-start justify-between gap-2">
        <p className="text-[13px] font-medium text-slate-500">{label}</p>
        <span className={cn("flex h-8 w-8 shrink-0 items-center justify-center rounded-lg",
          tone === "danger" ? "bg-red-50 text-red-700" : tone === "warning" ? "bg-amber-50 text-amber-700" : "bg-brand-50 text-brand-700")}>
          <Icon size={16} aria-hidden />
        </span>
      </div>
      <p className="mt-1 font-display text-2xl font-medium text-slate-900 tabular-nums">{value}</p>
      <p className="mt-1 truncate text-xs text-slate-500" title={note}>{note}</p>
    </>
  );
  const className = "block rounded-2xl border border-slate-200/80 bg-white p-4 shadow-card transition-colors";
  return may(href.split("?")[0])
    ? <Link href={href} className={cn(className, "hover:border-brand-300")} data-kpi={label}>{body}</Link>
    : <div className={className} data-kpi={label}>{body}</div>;
}

function Panel({ title, subtitle, icon, children }: { title: string; subtitle: string; icon: ElementType; children: ReactNode }) {
  return (
    <Card>
      <CardHeader icon={icon} title={title} subtitle={subtitle} />
      <div className="border-t border-slate-100 p-4" data-chart={title}>{children}</div>
    </Card>
  );
}

function Quiet({ children }: { children: ReactNode }) {
  return <div className="flex h-32 items-center justify-center text-center text-sm text-slate-500">{children}</div>;
}
