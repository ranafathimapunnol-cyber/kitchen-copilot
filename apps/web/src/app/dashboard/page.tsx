"use client";

import { useEffect, useState, useSyncExternalStore } from "react";
import Link from "next/link";
import {
  AlertTriangle, BellRing, CalendarClock, ChefHat, ClipboardList, CookingPot, IndianRupee, ListTodo, LockKeyhole,
  PackageX, RefreshCw, ShieldCheck, ShoppingCart, Trash2, Users, Wallet,
} from "lucide-react";

import { api } from "@/lib/api/client";
import { canAccessPath } from "@/lib/auth/permissions";
import {
  MEAL_NAMES, OPERATIONS_API, SEVERITY_LABEL, SEVERITY_TONE, count, inr, periodDates, type DashboardAnalytics,
  type DashboardData, type DashboardOverview,
} from "@/lib/operationsData";
import { previousLabel } from "@/lib/dashboardCharts";
import { errorMessage, formatDay } from "@/lib/payments";
import { DASHBOARD_PERIODS, type PeriodValue } from "@/lib/simple";
import { useAuthorization } from "@/components/layout/AuthorizationContext";
import { useCurrentUser } from "@/components/layout/CurrentUser";
import {
  Dot, Kpi, ListPanel, Panel, Row, SectionTitle, StatusRow, TablePanel, type May,
} from "@/components/dashboard/Blocks";
import {
  BillsStatus, ConsumptionByMeal, ConsumptionTrend, ConsumptionVsWaste, HeadcountTrend, InventoryStatus, InventoryValue,
  MenuCoverage, OrderStatus, PlannedVsActual, SpendBreakdown, SpendTrend, StockByCategory, TaskCompletions, TaskProgress,
  TopDishes, TopIngredients, WasteBreakdown, WasteTrend,
} from "@/components/dashboard/DashboardCharts";
import PeriodFilter from "@/components/simple/PeriodFilter";
import Badge from "@/components/ui/Badge";
import IconButton from "@/components/ui/IconButton";
import { EmptyState, ErrorState, Skeleton } from "@/components/ui/States";
import { cn } from "@/components/ui/cn";

const noSubscribe = () => () => {};
const formatToday = () =>
  new Intl.DateTimeFormat("en-IN", { weekday: "long", day: "numeric", month: "long", year: "numeric" }).format(new Date());
const greeting = () => {
  const hour = new Date().getHours();
  return hour < 12 ? "Good morning" : hour < 17 ? "Good afternoon" : "Good evening";
};

/** Shown under Stock watch, so the Alerts list holds everything else. */
const STOCK_TYPES: string[] = ["LOW_STOCK", "EXPIRING", "EXPIRED"];

/**
 * The kitchen analytics dashboard (owner request 7 Dec 2026, second pass):
 * headline figures with real previous-period comparisons, then headcount and
 * spend, inventory and purchases, consumption and waste, menu and meals,
 * tasks and operations, what needs attention, and the latest records. Every
 * figure comes from GET /api/operations/dashboard for the chosen period; the
 * API leaves out any module the viewer may not read, and so does the page.
 */
export default function DashboardPage() {
  const todayText = useSyncExternalStore(noSubscribe, formatToday, () => "");
  const hello = useSyncExternalStore(noSubscribe, greeting, () => "Welcome");
  const user = useCurrentUser();
  const { role, permissions } = useAuthorization();
  const [period, setPeriod] = useState<PeriodValue>({ period: "last_30_days", date_from: "", date_to: "" });
  const [data, setData] = useState<DashboardData | null>(null);
  const [error, setError] = useState("");
  // A role without dashboard figures gets a permission notice, not an error.
  const [denied, setDenied] = useState(false);
  const [loading, setLoading] = useState(true);
  const [reloadKey, setReloadKey] = useState(0);
  const dates = periodDates(period);
  const query = dates ? `?date_from=${dates.date_from}&date_to=${dates.date_to}` : null;
  const may: May = (href) => canAccessPath(role, href.split("?")[0], permissions);

  useEffect(() => {
    if (!query) return;
    let active = true;
    // eslint-disable-next-line react-hooks/set-state-in-effect -- show the loading state for the new period
    setLoading(true);
    api.get<DashboardData>(`${OPERATIONS_API}/dashboard${query}`)
      .then((r) => { if (active) { setData(r); setError(""); setDenied(false); } })
      .catch((err: unknown) => {
        if (!active) return;
        setDenied((err as { status?: number })?.status === 403);
        setError(errorMessage(err, "Unable to load the dashboard."));
      })
      .finally(() => active && setLoading(false));
    return () => { active = false; };
  }, [query, reloadKey]);

  const first = user?.full_name?.split(" ")[0];
  const reload = () => setReloadKey((n) => n + 1);

  return (
    <div className="space-y-6 pb-8" data-dashboard>
      <header className="flex flex-col gap-4 border-b border-slate-200/70 pb-5">
        <div className="min-w-0">
          <p className="text-xs font-semibold tracking-[0.12em] text-brand-700 uppercase">Kitchen overview</p>
          <h1 className="mt-1 text-[26px] leading-tight font-semibold tracking-tight text-slate-900">
            {hello}{first ? `, ${first}` : ""}
          </h1>
          <p className="mt-1 text-[13px] text-slate-500">
            {todayText}{data ? ` · figures for ${formatDay(data.period.date_from)} – ${formatDay(data.period.date_to)}` : ""}
          </p>
        </div>
        {!denied && <div className="flex min-w-0 max-w-full flex-wrap items-center gap-2">
          <PeriodFilter value={period} onChange={setPeriod} options={DASHBOARD_PERIODS} />
          <IconButton label="Refresh" className="border border-slate-200/80 bg-white shadow-xs"
            icon={<RefreshCw size={15} aria-hidden className={cn(loading && data && "animate-spin")} />} onClick={reload} />
        </div>}
      </header>

      {denied && !data ? (
        <EmptyState icon={LockKeyhole} title="No dashboard figures for your role"
          description="Your account has not been given access to the kitchen's figures. Ask your campus admin if you need them."
          action={may("/dashboard/tasks") ? <Link href="/dashboard/tasks" className="text-sm font-medium text-brand-700 hover:underline">Open my tasks</Link> : undefined} />
      ) : error && !data ? <ErrorState message={error} onRetry={reload} /> : !data ? <Loading /> : (
        <div className={cn("space-y-6 transition-opacity", loading && "opacity-60")} aria-busy={loading}>
          {error && <p className="text-sm text-red-700">{error} Showing the last loaded figures.</p>}
          <Body data={data} may={may} />
        </div>
      )}
    </div>
  );
}

function Loading() {
  return (
    <div className="space-y-6" aria-label="Loading the dashboard">
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 xl:grid-cols-5">{Array.from({ length: 10 }, (_, i) => <Skeleton key={i} className="h-28 rounded-2xl" />)}</div>
      <div className="grid gap-4 xl:grid-cols-2"><Skeleton className="h-80 rounded-2xl" /><Skeleton className="h-80 rounded-2xl" /></div>
      <div className="grid gap-4 lg:grid-cols-3">{Array.from({ length: 3 }, (_, i) => <Skeleton key={i} className="h-64 rounded-2xl" />)}</div>
    </div>
  );
}

function Body({ data, may }: { data: DashboardData; may: May }) {
  const k = data.kpis;
  const c = data.charts;
  const l = data.lists;
  const o: DashboardOverview = data.overview ?? {};
  const a: DashboardAnalytics = data.analytics ?? { previous_period: data.period };
  const inv = l.inventory_status;
  const criticalAlerts = (o.alerts?.by_severity.CRITICAL ?? 0) + (o.alerts?.by_severity.HIGH ?? 0);
  const openOrders = o.purchase_orders ? (o.purchase_orders.counts.placed ?? 0) + (o.purchase_orders.counts.draft ?? 0) : 0;
  const lateOrders = o.purchase_orders?.open.filter((p) => p.late).length ?? 0;
  const unpaid = a.bill_status ? a.bill_status.unpaid + a.bill_status.partly_paid : null;
  const vs = previousLabel(a.previous_period.date_from, a.previous_period.date_to);

  return (
    <>
      {/* 1. Headline figures; a comparison only where the previous period has data */}
      <section aria-label="Key figures" className="grid grid-cols-2 gap-3 sm:grid-cols-3 xl:grid-cols-5" data-kpis>
        {k.today_headcount !== undefined && (
          <Kpi label="Headcount today" value={count(k.today_headcount)} icon={Users} href="/dashboard/headcount" may={may}
            change={a.headcount?.total_change} note={a.headcount ? `${count(a.headcount.total)} served in the period` : "People served across all meals"} />
        )}
        {k.stock_value !== undefined && (
          <Kpi label="Inventory value" value={inr(k.stock_value)} icon={IndianRupee} href="/dashboard/items" may={may}
            note={`${count(k.total_items ?? 0)} active items${k.unvalued_items ? ` · ${k.unvalued_items} without a cost` : ""}`} />
        )}
        {c.purchases && (
          <Kpi label="Total purchases" value={inr(c.purchases.total)} icon={ShoppingCart} href="/dashboard/purchases" may={may}
            change={a.purchase_change} note={`${count(c.purchases.bills)} bill${c.purchases.bills === 1 ? "" : "s"} · vs ${vs}`} />
        )}
        {a.consumption && (
          <Kpi label="Food consumption" value={`${count(a.consumption.records)}`} icon={CookingPot} href="/dashboard/consumption" may={may}
            change={a.consumption.records_change} note={c.consumption ? `records · ${inr(c.consumption.total)} of stock used` : "records in the period"} />
        )}
        {a.waste && (
          <Kpi label="Food waste" value={inr(a.waste.cost)} icon={Trash2} href="/dashboard/waste" may={may} better="down" tone="red"
            change={a.waste.cost_change} health={a.waste.entries ? "warning" : "good"}
            note={`${count(a.waste.entries)} entr${a.waste.entries === 1 ? "y" : "ies"} in the period`} />
        )}
        {o.purchase_orders && (
          <Kpi label="Pending purchase orders" value={count(openOrders)} icon={ClipboardList} href="/dashboard/purchase-orders" may={may}
            tone="slate" health={lateOrders ? "warning" : "neutral"}
            note={lateOrders ? `${count(lateOrders)} late` : `${count(o.purchase_orders.counts.draft ?? 0)} draft · ${count(o.purchase_orders.counts.placed ?? 0)} placed`} />
        )}
        <Kpi label="Pending tasks" value={count(k.pending_tasks)} icon={ListTodo} href="/dashboard/tasks" may={may} tone="slate"
          note={c.tasks?.overdue ? `${count(c.tasks.overdue)} overdue` : "None overdue"} health={c.tasks?.overdue ? "critical" : "good"} />
        {k.low_stock_items !== undefined && (
          <Kpi label="Low-stock items" value={count(k.low_stock_items)} icon={PackageX} href="/dashboard/items" may={may} tone="amber"
            health={k.low_stock_items ? "warning" : "good"} note={inv ? `${count(inv.out)} out of stock` : "Below their minimum"} />
        )}
        {k.expiring_items !== undefined && (
          <Kpi label="Expiring & expired" value={count(k.expiring_items)} icon={CalendarClock} href="/dashboard/alerts?view=detected&type=EXPIRING" may={may}
            tone="red" health={k.expired_items ? "critical" : k.expiring_items ? "warning" : "good"}
            note={`${count(k.expired_items ?? 0)} expired · ${count((k.expiring_items ?? 0) - (k.expired_items ?? 0))} expiring soon`} />
        )}
        {o.bills && (
          <Kpi label="Pending bills" value={inr(o.bills.outstanding)} icon={Wallet} href="/dashboard/supplier-balances" may={may} tone="amber"
            health={Number(o.bills.outstanding) > 0 ? "warning" : "good"}
            note={unpaid === null ? "Owed to suppliers" : `${count(unpaid)} bill${unpaid === 1 ? "" : "s"} in the period not fully paid`} />
        )}
      </section>

      {/* 2. Headcount and expenditure */}
      {(c.headcount || c.purchases) && (
        <section className="space-y-3">
          <SectionTitle title="Headcount and expenditure" description="How many people were served and what was spent, over the period." />
          <div className="grid gap-4 xl:grid-cols-2">
            <HeadcountTrend data={data} may={may} />
            <SpendTrend data={data} may={may} />
          </div>
        </section>
      )}

      {/* 3. Inventory and purchases */}
      {(inv || c.purchases || o.purchase_orders) && (
        <section className="space-y-3">
          <SectionTitle title="Inventory and purchases" description="Stock as it stands today, its value over time, and where purchase money went." />
          <div className="grid gap-4 lg:grid-cols-2 xl:grid-cols-3">
            <InventoryStatus data={data} may={may} />
            {a.stock_by_category && <div className="min-w-0 xl:col-span-2"><StockByCategory analytics={a} may={may} /></div>}
            {c.stock && <div className="min-w-0 xl:col-span-2"><InventoryValue data={data} may={may} /></div>}
            <OrderStatus overview={o} may={may} />
            {c.purchases && <div className="min-w-0 lg:col-span-2 xl:col-span-3"><SpendBreakdown data={data} may={may} /></div>}
          </div>
        </section>
      )}

      {/* 4. Consumption and food waste */}
      {(a.consumption || a.waste) && (
        <section className="space-y-3">
          <SectionTitle title="Consumption and food waste" description="What the kitchen used, what was thrown away, and why." />
          <div className="grid gap-4 lg:grid-cols-2">
            <ConsumptionTrend data={data} may={may} />
            <WasteTrend data={data} may={may} />
            <ConsumptionByMeal analytics={a} may={may} />
            <WasteBreakdown data={data} may={may} />
            <TopIngredients data={data} may={may} />
            <ConsumptionVsWaste data={data} may={may} />
          </div>
        </section>
      )}

      {/* 5. Menu and meal insights */}
      {(a.menu || a.headcount || o.menu_today || o.headcount_today) && (
        <section className="space-y-3">
          <SectionTitle title="Menu and meals" description="How well meals were planned, what was served most, and today's kitchen." />
          <div className="grid gap-4 lg:grid-cols-2 xl:grid-cols-4">
            <MenuCoverage analytics={a} may={may} />
            <TopDishes analytics={a} may={may} />
            <PlannedVsActual analytics={a} may={may} />
            <TodayPanel overview={o} may={may} />
          </div>
        </section>
      )}

      {/* 6. Tasks and operational status */}
      <section className="space-y-3">
        <SectionTitle title="Tasks and operations" description="Work in progress, money owed to suppliers, alerts and hygiene." />
        <div className="grid gap-4 lg:grid-cols-2 xl:grid-cols-3">
          <TaskProgress data={data} may={may} />
          <TaskCompletions analytics={a} may={may} />
          <BillsStatus data={data} may={may} />
        </div>
        <Panel title="Operations status" subtitle="Every module at a glance. Select a row to open it." flush>
          <ul className="divide-y divide-slate-100" data-status-board>
            {inv && (
              <StatusRow icon={PackageX} label="Inventory" href="/dashboard/items" may={may}
                health={inv.out > 0 ? "critical" : inv.low > 0 ? "warning" : "good"}
                value={`${count(inv.in_stock)} in stock`} detail={`${count(inv.low)} low · ${count(inv.out)} out of stock of ${count(inv.total)}`} />
            )}
            {inv && (
              <StatusRow icon={CalendarClock} label="Expiry" href="/dashboard/alerts?view=detected&type=EXPIRING" may={may}
                health={inv.expired > 0 ? "critical" : inv.expiring > 0 ? "warning" : "good"}
                value={inv.expired ? `${count(inv.expired)} expired` : `${count(inv.expiring)} expiring`}
                detail={inv.expired ? `${count(inv.expiring)} more expiring soon` : "Within their expiry window"} />
            )}
            {o.purchase_orders && (
              <StatusRow icon={ClipboardList} label="Purchase orders" href="/dashboard/purchase-orders" may={may}
                health={lateOrders ? "warning" : "good"} value={`${count(openOrders)} open`}
                detail={`${count(o.purchase_orders.counts.placed ?? 0)} placed · ${count(o.purchase_orders.counts.draft ?? 0)} draft · ${count(k.overdue_deliveries ?? 0)} overdue deliveries`} />
            )}
            {o.bills && (
              <StatusRow icon={Wallet} label="Bills and payments" href="/dashboard/supplier-balances" may={may}
                health={Number(o.bills.outstanding) > 0 ? "warning" : "good"} value={`${inr(o.bills.outstanding)} owed`}
                detail={`${inr(o.bills.billed_period)} billed · ${inr(o.bills.paid_period)} paid in the period`} />
            )}
            {o.consumption && (
              <StatusRow icon={CookingPot} label="Consumption" href="/dashboard/consumption" may={may} health="neutral"
                value={`${count(o.consumption.records_period)} records`}
                detail={c.consumption ? `${inr(c.consumption.total)} of stock used in the period` : "In the period"} />
            )}
            {o.waste && (
              <StatusRow icon={Trash2} label="Food waste" href="/dashboard/waste" may={may}
                health={o.waste.entries > 0 ? "warning" : "good"} value={inr(o.waste.cost)}
                detail={`${count(o.waste.entries)} entr${o.waste.entries === 1 ? "y" : "ies"} in the period`} />
            )}
            {o.headcount_today && (
              <StatusRow icon={Users} label="Headcount" href="/dashboard/headcount" may={may} health="neutral"
                value={`${count(o.headcount_today.reduce((t, m) => t + m.headcount, 0))} today`}
                detail={o.headcount_today.map((m) => `${m.label} ${count(m.headcount)}`).join(" · ")} />
            )}
            <StatusRow icon={ListTodo} label="Tasks" href="/dashboard/tasks" may={may}
              health={c.tasks?.overdue ? "critical" : k.pending_tasks ? "warning" : "good"} value={`${count(k.pending_tasks)} open`}
              detail={c.tasks ? `${count(c.tasks.open)} not started · ${count(c.tasks.in_progress)} in progress · ${count(c.tasks.overdue)} overdue` : "Assigned to you"} />
            {o.alerts && (
              <StatusRow icon={BellRing} label="Alerts" href="/dashboard/alerts" may={may}
                health={criticalAlerts ? "critical" : o.alerts.open ? "warning" : "good"} value={`${count(o.alerts.open)} unresolved`}
                detail={`${count(criticalAlerts)} high or critical · ${count(o.alerts.detected_issues)} detected issues`} />
            )}
            {o.hygiene && (
              <StatusRow icon={ShieldCheck} label="Hygiene" href="/dashboard/kitchen-staff" may={may}
                health={o.hygiene.failed ? "critical" : o.hygiene.total ? "good" : "neutral"}
                value={o.hygiene.total ? `${Math.round((o.hygiene.passed / o.hygiene.total) * 100)}% passed` : "No inspections"}
                detail={`Last 30 days: ${count(o.hygiene.passed)} passed, ${count(o.hygiene.failed)} failed${o.hygiene.last_inspection ? ` · last ${formatDay(o.hygiene.last_inspection)}` : ""}`} />
            )}
          </ul>
        </Panel>
      </section>

      {/* 7. What needs attention */}
      {(l.critical_alerts || o.low_stock || o.expiring) && (
        <section className="space-y-3">
          <SectionTitle title="Needs attention" description="Stock alerts and other items to act on now." />
          <div className="grid gap-4 lg:grid-cols-2">
            {l.critical_alerts && (
              <ListPanel title="Alerts" icon={AlertTriangle} href="/dashboard/alerts?view=detected" may={may}
                empty="Nothing urgent outside stock. Deliveries and other checks are clear.">
                {l.critical_alerts.filter((x) => !(o.low_stock || o.expiring) || !STOCK_TYPES.includes(x.type)).map((x, i) => (
                  <Row key={`${x.type}-${i}`} href={x.link} may={may}>
                    <Badge tone={SEVERITY_TONE[x.severity]}>{SEVERITY_LABEL[x.severity]}</Badge>
                    <span className="min-w-0 flex-1">
                      <span className="block truncate text-[13px] font-medium text-slate-800">{x.title}</span>
                      <span className="block truncate text-xs text-slate-500">{x.message}</span>
                    </span>
                  </Row>
                ))}
              </ListPanel>
            )}
            {(o.low_stock || o.expiring) && (
              <ListPanel title="Stock watch" icon={PackageX} href="/dashboard/items" may={may} empty="Every item is above its minimum and in date.">
                {[...(o.expiring ?? []).slice(0, 4), ...(o.low_stock ?? []).slice(0, 4)].map((x, i) => (
                  <Row key={`${x.title}-${i}`} href={x.link} may={may}>
                    <Dot health={x.type === "EXPIRED" || x.severity === "CRITICAL" ? "critical" : "warning"} />
                    <span className="min-w-0 flex-1">
                      <span className="block truncate text-[13px] font-medium text-slate-800">{x.title}</span>
                      <span className="block truncate text-xs text-slate-500">{x.type_label}</span>
                    </span>
                  </Row>
                ))}
              </ListPanel>
            )}
          </div>
        </section>
      )}

      {/* 8. Records */}
      <section className="space-y-3">
        <SectionTitle title="Records" description="The latest entries behind the figures above." />
        <div className="grid gap-4 lg:grid-cols-2">
          {o.purchase_orders && (
            <TablePanel title="Open purchase orders" icon={ClipboardList} href="/dashboard/purchase-orders" may={may}
              empty="No open purchase orders." head={["Order", "Supplier", "Expected", "Status"]}
              rows={o.purchase_orders.open.map((p) => ({
                key: p.id, href: `/dashboard/purchase-orders/${p.id}`,
                cells: [<span key="n" className="font-medium text-slate-800">{p.number}</span>, p.supplier ?? "—",
                  p.expected_date ? formatDay(p.expected_date) : "—",
                  <Badge key="s" tone={p.late ? "danger" : p.status === "PLACED" ? "brand" : "neutral"}>{p.late ? "Late" : p.status === "PLACED" ? "Placed" : "Draft"}</Badge>],
              }))} />
          )}
          {l.recent_purchases && (
            <TablePanel title="Recent supplier bills" icon={ShoppingCart} href="/dashboard/purchases" may={may}
              empty="No supplier bills yet." head={["Bill", "Supplier", "Date", "Amount"]}
              rows={l.recent_purchases.map((p) => ({
                key: p.id, href: `/dashboard/purchases?purchase=${p.id}`,
                cells: [<span key="r" className="font-medium text-slate-800">{p.reference ?? `#${p.id}`}</span>, p.supplier ?? "—",
                  formatDay(p.date), <span key="a" className="tabular-nums">{inr(p.amount)}</span>],
              }))} />
          )}
          {o.consumption && (
            <TablePanel title="Recent consumption" icon={ChefHat} href="/dashboard/consumption" may={may}
              empty="No consumption recorded yet." head={["Date", "Meal", "Food", "Items"]}
              rows={o.consumption.recent.map((r) => ({
                key: r.id, href: "/dashboard/consumption",
                cells: [formatDay(r.date), r.meal ? MEAL_NAMES[r.meal] ?? r.meal : "—", r.food ?? <span key="f" className="text-slate-400">Not assigned</span>,
                  <span key="i" className="tabular-nums">{r.items}</span>],
              }))} />
          )}
          <TablePanel title="Pending tasks" icon={ListTodo} href="/dashboard/tasks" may={may}
            empty="No open tasks." head={["Task", "Assigned to", "Due"]}
            rows={l.pending_tasks.map((t) => ({
              key: t.id, href: "/dashboard/tasks",
              cells: [<span key="t" className="font-medium text-slate-800">{t.title}</span>, t.assigned_to ?? "—",
                t.overdue ? <Badge key="d" tone="danger">{t.due_date ? formatDay(t.due_date) : "Overdue"}</Badge> : t.due_date ? formatDay(t.due_date) : "—"],
            }))} />
        </div>
      </section>
    </>
  );
}

function TodayPanel({ overview, may }: { overview: DashboardOverview; may: May }) {
  if (!overview.menu_today && !overview.headcount_today) return null;
  const menus = overview.menu_today ?? [];
  const heads = Object.fromEntries((overview.headcount_today ?? []).map((h) => [h.meal, h.headcount]));
  const meals = ["BREAKFAST", "LUNCH", "SNACK", "DINNER"] as const;
  return (
    <Panel title="Today's kitchen" subtitle="Menu and people served today" href="/dashboard/daily-menu" may={may} flush>
      <ul className="divide-y divide-slate-100">
        {meals.map((m) => {
          const menu = menus.find((x) => x.meal === m);
          return (
            <li key={m} className="flex items-start gap-3 px-5 py-2.5">
              <span className="w-24 shrink-0 text-[13px] font-medium text-slate-700">{MEAL_NAMES[m]}</span>
              <span className="min-w-0 flex-1 text-[13px] text-slate-600">
                {menu?.items.length ? <span className="line-clamp-2">{menu.items.join(", ")}</span> : <span className="text-slate-400">No menu</span>}
              </span>
              {overview.headcount_today && (
                <span className="shrink-0 text-right text-[13px] font-semibold text-slate-900 tabular-nums" title="People served">
                  {count(heads[m] ?? 0)}
                </span>
              )}
            </li>
          );
        })}
      </ul>
    </Panel>
  );
}
