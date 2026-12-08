"use client";

import { useEffect, useMemo, useState, type ElementType, type ReactNode } from "react";
import Link from "next/link";
import {
  ArrowRight,
  BellRing,
  CookingPot,
  ListTodo,
  PackageX,
  ShoppingCart,
  TrendingUp,
  Users,
  Wallet,
  Warehouse,
} from "lucide-react";

import { api } from "@/lib/api/client";
import { canAccessPath } from "@/lib/auth/permissions";
import {
  ANALYTICS_ENDPOINT, RANGE_PRESETS, dayLabel, monthLabel, rangeQuery, shortMoney, weeklyHeadcount,
  type Analytics, type RangePreset,
} from "@/lib/dashboardAnalytics";
import { errorMessage, formatDay, formatRupees } from "@/lib/payments";
import { plainQuantity } from "@/lib/stockMath";
import BarList from "@/components/charts/BarList";
import ColumnChart from "@/components/charts/ColumnChart";
import HealthDonut from "@/components/charts/HealthDonut";
import { SERIES } from "@/components/charts/tokens";
import Badge from "@/components/ui/Badge";
import { Card } from "@/components/ui/Card";
import { TextInput } from "@/components/ui/Field";
import SegmentedControl from "@/components/ui/SegmentedControl";
import StatCard from "@/components/ui/StatCard";
import { ErrorState, Skeleton } from "@/components/ui/States";
import { cn } from "@/components/ui/cn";

const count = (v: number) => v.toLocaleString("en-IN");
const SEVERITY_TONE = { CRITICAL: "danger", HIGH: "warning", MEDIUM: "brand", LOW: "neutral" } as const;

function ChartCard({ title, subtitle, icon: Icon, href, linkLabel, actions, children, className }: {
  title: string; subtitle?: string; icon: ElementType; href?: string; linkLabel?: string; actions?: ReactNode;
  children: ReactNode; className?: string;
}) {
  return (
    <Card className={cn("flex min-w-0 flex-col", className)}>
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-100 px-5 py-4 sm:px-6">
        <div className="flex min-w-0 items-center gap-3">
          <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-brand-50 text-brand-600"><Icon size={16} aria-hidden /></span>
          <div className="min-w-0">
            <h2 className="truncate text-[15px] font-semibold text-slate-900">{title}</h2>
            {subtitle && <p className="mt-0.5 text-xs text-slate-500">{subtitle}</p>}
          </div>
        </div>
        <div className="flex items-center gap-2">
          {actions}
          {href && (
            <Link href={href} className="group inline-flex items-center gap-1 rounded-lg px-2 py-1 text-[13px] font-medium text-brand-700 hover:bg-brand-50"
              aria-label={`${linkLabel ?? "Open"}: ${title}`}>
              <span className="hidden sm:inline">{linkLabel ?? "Open"}</span><ArrowRight size={14} aria-hidden className="transition-transform group-hover:translate-x-0.5" />
            </Link>
          )}
        </div>
      </div>
      <div className="flex-1 px-5 py-4 sm:px-6">{children}</div>
    </Card>
  );
}

const Quiet = ({ children }: { children: ReactNode }) => (
  <div className="flex min-h-32 items-center justify-center rounded-xl border border-dashed border-slate-200 px-4 py-6 text-center text-sm text-slate-500">{children}</div>
);

/**
 * Kitchen operations analytics: date range, KPIs, charts and operational
 * lists, from one campus-scoped request. Every section is shown only when
 * the API returned it (the user's permissions decide), and every link only
 * when the user may open it.
 */
export default function AnalyticsSection({ role, permissions, todayHeadcount }: {
  role: string; permissions: string[];
  todayHeadcount?: { value: number | null; basis: string | null; trend: number[] };
}) {
  const [preset, setPreset] = useState<RangePreset>("30d");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [granularity, setGranularity] = useState<"daily" | "weekly">("daily");
  const [data, setData] = useState<Analytics | null>(null);
  const [loadedKey, setLoadedKey] = useState("");
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0);

  const query = rangeQuery(preset, new Date(), from, to);
  const requestKey = `${query}#${retry}`;
  const loading = query !== null && loadedKey !== requestKey;

  useEffect(() => {
    if (query === null) return;
    let active = true;
    api.get<Analytics>(`${ANALYTICS_ENDPOINT}${query}`)
      .then((r) => { if (active) { setData(r); setError(""); } })
      .catch((err: unknown) => active && setError(errorMessage(err, "Unable to load the analytics.")))
      .finally(() => active && setLoadedKey(requestKey));
    return () => { active = false; };
  }, [query, requestKey]);

  const link = (href: string) => (canAccessPath(role, href, permissions) ? href : undefined);

  const headcountData = useMemo(() => {
    if (!data?.headcount) return [];
    if (granularity === "weekly") {
      return weeklyHeadcount(data.headcount.days).map((w) => ({
        key: w.week, label: dayLabel(w.week), title: `Week of ${formatDay(w.week)} · ${w.days} day${w.days === 1 ? "" : "s"} recorded`,
        values: [w.average],
      }));
    }
    return data.headcount.days.map((d) => ({ key: d.date, label: dayLabel(d.date), title: formatDay(d.date),
      values: [d.expected, d.actual] as (number | null)[] }));
  }, [data, granularity]);

  const filter = (
    <Card className="p-4">
      <div className="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
        <div>
          <h2 className="text-[15px] font-semibold text-slate-900">Kitchen operations analytics</h2>
          <p className="text-xs text-slate-500">
            {data ? `${formatDay(data.range.date_from)} – ${formatDay(data.range.date_to)} · ${data.range.days} days · campus records only` : "Choose a period"}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <SegmentedControl<RangePreset> label="Period" value={preset} onChange={setPreset} options={RANGE_PRESETS} />
          {preset === "custom" && (
            <div className="flex flex-wrap items-center gap-2 text-sm text-slate-500">
              <label className="sr-only" htmlFor="dash-from">From</label>
              <div className="w-40 shrink-0"><TextInput id="dash-from" type="date" value={from} max={to || undefined} onChange={(e) => setFrom(e.target.value)} /></div>
              <span>to</span>
              <label className="sr-only" htmlFor="dash-to">To</label>
              <div className="w-40 shrink-0"><TextInput id="dash-to" type="date" value={to} min={from || undefined} onChange={(e) => setTo(e.target.value)} /></div>
            </div>
          )}
        </div>
      </div>
      {preset === "custom" && query === null && <p className="mt-2 text-xs text-amber-800">Choose a start and end date (start on or before end).</p>}
    </Card>
  );

  if (error && !data) return <div className="space-y-6">{filter}<Card><ErrorState title="Couldn't load the analytics" message={error} onRetry={() => setRetry((r) => r + 1)} /></Card></div>;
  if (!data) {
    return (
      <div className="space-y-6">
        {filter}
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">{[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-32 rounded-2xl" />)}</div>
        <div className="grid grid-cols-1 gap-6 xl:grid-cols-3"><Skeleton className="h-72 rounded-2xl xl:col-span-2" /><Skeleton className="h-72 rounded-2xl" /></div>
      </div>
    );
  }

  const h = data.inventory_health;
  const spend = data.monthly_spend;
  const cons = data.consumption;
  const lowCount = h ? h.low_stock + h.out_of_stock : null;
  const hasOps = data.alerts || data.purchase_orders || data.overdue_tasks;

  return (
    <div className={cn("space-y-6 transition-opacity", loading && "opacity-60")} aria-busy={loading} data-analytics>
      {filter}
      {error && <p className="text-sm text-red-700">{error} Showing the last loaded period.</p>}

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4" data-kpis>
        {todayHeadcount && (
          <StatCard label="Today's headcount" icon={Users} accent={SERIES.coffee}
            value={todayHeadcount.value === null ? "—" : count(todayHeadcount.value)}
            description={todayHeadcount.value === null ? "No meal recorded today"
              : todayHeadcount.basis === "actual" ? "People served at the largest meal" : "Expected at the largest meal"}
            trend={todayHeadcount.trend} />
        )}
        {h && lowCount !== null && (
          <StatCard label="Low-stock items" icon={PackageX} accent={SERIES.dusk} value={count(lowCount)}
            description={`${h.low_stock} below minimum · ${h.out_of_stock} out of stock`} />
        )}
        {data.spend_in_range && (
          <StatCard label="Purchase expenditure" icon={Wallet} accent={SERIES.coffee} value={formatRupees(data.spend_in_range.total)}
            description={`${data.spend_in_range.bills} supplier bill${data.spend_in_range.bills === 1 ? "" : "s"} in the period`} />
        )}
      </div>

      <div className="grid grid-cols-1 gap-6 xl:grid-cols-3">
        {data.headcount && (
          <ChartCard className="xl:col-span-2" title="Headcount trend" icon={Users} href={link("/dashboard/headcount")} linkLabel="Headcount"
            subtitle={granularity === "daily" ? "Largest meal per day: expected and actual people served" : "Average daily headcount per week"}
            actions={<SegmentedControl<"daily" | "weekly"> label="Granularity" value={granularity} onChange={setGranularity}
              options={[{ value: "daily", label: "Daily" }, { value: "weekly", label: "Weekly" }]} />}>
            {headcountData.length === 0 ? <Quiet>No meal records in this period.</Quiet> : (
              <ColumnChart data={headcountData} ariaLabel="Headcount trend" formatValue={count}
                series={granularity === "daily"
                  ? [{ key: "expected", label: "Expected", color: SERIES.dusk }, { key: "actual", label: "Actual served", color: SERIES.coffee }]
                  : [{ key: "average", label: "Average daily headcount", color: SERIES.coffee }]} />
            )}
          </ChartCard>
        )}
        {h && (
          <ChartCard title="Inventory health" icon={Warehouse} subtitle="Active items right now">
            {h.items === 0 ? <Quiet>No active items yet.</Quiet> : <HealthDonut health={h} href={link("/dashboard/inventory-reports")} />}
          </ChartCard>
        )}

        {spend && (
          <ChartCard className={cons ? "xl:col-span-2" : "xl:col-span-3"} title="Monthly purchase expenditure" icon={Wallet}
            subtitle="Supplier bill totals per month" href={link("/dashboard/cost-tracking")} linkLabel="Cost tracking">
            {spend.every((m) => Number(m.expenditure) === 0) ? <Quiet>No supplier bills in these months.</Quiet> : (
              <ColumnChart ariaLabel="Monthly purchase expenditure" formatValue={(v) => formatRupees(v)} formatTick={shortMoney}
                series={[{ key: "spend", label: "Expenditure", color: SERIES.coffee }]}
                data={spend.map((m) => ({ key: m.month, label: monthLabel(m.month), values: [Number(m.expenditure)],
                  href: link("/dashboard/cost-tracking") }))} />
            )}
          </ChartCard>
        )}
        {cons && (
          <ChartCard title="Top consumed ingredients" icon={CookingPot} href={link("/dashboard/consumption")} linkLabel="Consumption"
            subtitle={`${cons.entries} consumption entr${cons.entries === 1 ? "y" : "ies"}${cons.total_cost ? ` · ${formatRupees(cons.total_cost)} used` : ""}`}>
            {cons.top_items.length === 0 ? <Quiet>Nothing consumed in this period.</Quiet> : (
              <BarList color={SERIES.coffee} measureLabel={cons.total_cost ? "Cost of ingredients used" : "Quantity used"}
                rows={cons.top_items.map((t) => ({ id: t.item_id, label: t.item_name, meta: `${plainQuantity(t.quantity)} ${t.unit ?? ""}`,
                  value: t.cost !== null ? Number(t.cost) : Number(t.quantity),
                  display: t.cost !== null ? formatRupees(t.cost) : `${plainQuantity(t.quantity)} ${t.unit ?? ""}` }))} />
            )}
          </ChartCard>
        )}

        {cons && cons.days.length > 0 && cons.total_cost !== null && (
          <ChartCard className="xl:col-span-3" title="Daily consumption cost" icon={TrendingUp}
            subtitle="Ingredients used per day, at average purchase price">
            <ColumnChart ariaLabel="Daily consumption cost" formatValue={(v) => formatRupees(v)} formatTick={shortMoney}
              series={[{ key: "cost", label: "Cost", color: SERIES.coffee }]}
              data={cons.days.map((d) => ({ key: d.date, label: dayLabel(d.date), title: `${formatDay(d.date)} · ${d.entries} entr${d.entries === 1 ? "y" : "ies"}`,
                values: [Number(d.cost ?? 0)] }))} />
          </ChartCard>
        )}
      </div>

      {hasOps && (
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-3" data-operations>
          {data.alerts && (
            <ChartCard title="Operational alerts" icon={BellRing} href={link("/dashboard/alerts")} linkLabel="Alerts"
              subtitle={`${data.alerts.open} unresolved`}>
              <div className="mb-3 flex flex-wrap gap-1.5">
                {(["CRITICAL", "HIGH", "MEDIUM", "LOW"] as const).map((s) => (
                  <Badge key={s} tone={SEVERITY_TONE[s]}>{s.charAt(0) + s.slice(1).toLowerCase()} {data.alerts!.by_severity[s]}</Badge>
                ))}
              </div>
              {data.alerts.items.length === 0 ? <Quiet>No unresolved alerts.</Quiet> : (
                <ul className="divide-y divide-slate-100 text-sm">
                  {data.alerts.items.map((a) => (
                    <li key={a.id} className="flex items-start justify-between gap-2 py-2">
                      <span className="min-w-0 text-slate-800">{a.title}</span>
                      <Badge tone={SEVERITY_TONE[a.severity as keyof typeof SEVERITY_TONE] ?? "neutral"}>{a.severity.toLowerCase()}</Badge>
                    </li>
                  ))}
                </ul>
              )}
            </ChartCard>
          )}
          {data.purchase_orders && (
            <ChartCard title="Pending purchase orders" icon={ShoppingCart} href={link("/dashboard/purchase-orders")} linkLabel="Orders"
              subtitle={`${data.purchase_orders.draft} draft · ${data.purchase_orders.placed} placed`}>
              {data.purchase_orders.items.length === 0 ? <Quiet>No draft or placed orders.</Quiet> : (
                <ul className="divide-y divide-slate-100 text-sm">
                  {data.purchase_orders.items.map((o) => {
                    const href = link(`/dashboard/purchase-orders/${o.id}`);
                    const body = (
                      <span className="flex items-center justify-between gap-2 py-2">
                        <span className="min-w-0"><span className="font-medium text-slate-900">{o.order_number}</span>
                          <span className="block truncate text-xs text-slate-500">{o.supplier_name ?? "—"}{o.expected_date ? ` · expected ${formatDay(o.expected_date)}` : ""}</span></span>
                        <Badge tone={o.status === "PLACED" ? "brand" : "warning"}>{o.status.toLowerCase()}</Badge>
                      </span>
                    );
                    return <li key={o.id}>{href ? <Link href={href} className="-mx-2 block rounded-lg px-2 hover:bg-brand-50/50">{body}</Link> : body}</li>;
                  })}
                </ul>
              )}
            </ChartCard>
          )}
          {data.overdue_tasks && (
            <ChartCard title="Overdue tasks" icon={ListTodo} href={link("/dashboard/tasks")} linkLabel="Tasks"
              subtitle={`${data.overdue_tasks.count} past their due date`}>
              {data.overdue_tasks.items.length === 0 ? <Quiet>Nothing overdue.</Quiet> : (
                <ul className="divide-y divide-slate-100 text-sm">
                  {data.overdue_tasks.items.map((t) => (
                    <li key={t.id} className="flex items-start justify-between gap-2 py-2">
                      <span className="min-w-0"><span className="text-slate-900">{t.title}</span>
                        <span className="block text-xs text-slate-500">{t.assigned_to ?? "—"} · due {formatDay(t.due_date)}</span></span>
                      <Badge tone={t.days_overdue > 3 ? "danger" : "warning"}>{t.days_overdue}d late</Badge>
                    </li>
                  ))}
                </ul>
              )}
            </ChartCard>
          )}
        </div>
      )}
    </div>
  );
}
