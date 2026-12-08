"use client";

import { useEffect, useMemo, useState } from "react";
import {
  CalendarDays, ChartColumn, CookingPot, FileSpreadsheet, IndianRupee, Receipt, ShoppingCart, Trash2, Warehouse, X,
} from "lucide-react";

import { api } from "@/lib/api/client";
import { errorMessage, formatDay } from "@/lib/payments";
import { INSIGHTS_API, periodQuery, plainQty, rupees, todayISO, type PeriodValue } from "@/lib/simple";
import BarList from "@/components/charts/BarList";
import { SERIES } from "@/components/charts/tokens";
import DailyBars from "@/components/simple/DailyBars";
import ItemAvatar from "@/components/simple/ItemAvatar";
import PeriodFilter from "@/components/simple/PeriodFilter";
import { downloadFile } from "@/components/simple/download";
import Alert from "@/components/ui/Alert";
import Button from "@/components/ui/Button";
import { Card, CardHeader } from "@/components/ui/Card";
import IconButton from "@/components/ui/IconButton";
import PageHeader from "@/components/ui/PageHeader";
import StatCard from "@/components/ui/StatCard";
import { EmptyState, ErrorState, Skeleton } from "@/components/ui/States";
import { TBody, TD, TH, THead, TR, Table } from "@/components/ui/Table";
import { useToast } from "@/components/ui/Toast";

type Named = { name: string; cost: string };
type CostReport = {
  period: { date_from: string; date_to: string; days: number };
  kpis: { food_used: string; average_daily: string; busiest_day: { date: string; cost: string } | null; food_wasted: string;
    total_purchases: string; bill_count: number; purchase_expenses: string; stock_value: string };
  daily: { date: string; used: string; wasted: string }[];
  by_meal: Named[]; by_category: Named[]; waste_by_reason: Named[];
  top_items: { item_id: number; item_name: string; emoji: string | null; unit: string | null; quantity: string; cost: string; unit_cost: string | null }[];
  not_costed: string[]; basis: string;
};
type DayDetail = {
  date: string; used_total: string; wasted_total: string;
  used: { item_name: string; emoji: string | null; meal: string; quantity: string; unit: string | null; reference: string | null; cost: string | null }[];
  wasted: { food_name: string; reason: string; quantity: string; unit: string | null; cost: string }[];
};

const rows = (list: Named[]) => list.map((r) => ({ id: r.name, label: r.name, value: Number(r.cost), display: rupees(r.cost) }));

export default function CostTrackingPage() {
  const toast = useToast();
  const [period, setPeriod] = useState<PeriodValue>({ period: "this_month", date_from: "", date_to: todayISO() });
  const [report, setReport] = useState<CostReport | null>(null);
  const [loadedKey, setLoadedKey] = useState("");
  const [error, setError] = useState("");
  const [day, setDay] = useState<string | null>(null);
  const [exporting, setExporting] = useState(false);
  const [retry, setRetry] = useState(0);

  const query = periodQuery(period);
  const incomplete = period.period === "custom" && (!period.date_from || !period.date_to);
  const requestKey = `${query}#${retry}`;
  const loading = loadedKey !== requestKey;

  useEffect(() => {
    if (incomplete) return;
    let active = true;
    api.get<CostReport>(`${INSIGHTS_API}/cost${query}`)
      .then((r) => { if (active) { setReport(r); setError(""); setDay(null); } })
      .catch((err: unknown) => active && setError(errorMessage(err, "Unable to load cost tracking.")))
      .finally(() => active && setLoadedKey(requestKey));
    return () => { active = false; };
  }, [query, incomplete, requestKey]);

  async function exportExcel() {
    setExporting(true);
    try {
      const name = await downloadFile(`${INSIGHTS_API}/cost.xlsx${query}`, "cost-tracking.xlsx");
      toast.success(`Excel file downloaded: ${name}`);
    } catch (err: unknown) {
      toast.error(errorMessage(err, "The Excel file could not be created."));
    } finally {
      setExporting(false);
    }
  }

  const points = useMemo(() => (report?.daily ?? []).map((d) => ({ date: d.date, used: Number(d.used), wasted: Number(d.wasted) })), [report]);
  const k = report?.kpis;

  return (
    <div className="space-y-6 pb-6">
      <PageHeader eyebrow="Inventory reports" icon={ChartColumn} title="Cost Tracking"
        description="What the kitchen's food cost, what was wasted and what was spent on purchases."
        actions={<Button variant="secondary" icon={<FileSpreadsheet size={15} aria-hidden />} loading={exporting}
          disabled={!report || loading || incomplete || !!error} onClick={() => void exportExcel()}>Download Excel</Button>} />


      <Card className="p-4">
        <PeriodFilter value={period} onChange={setPeriod} />
        {report && <p className="mt-3 text-xs text-slate-500">{formatDay(report.period.date_from)} – {formatDay(report.period.date_to)} · {report.period.days} day{report.period.days === 1 ? "" : "s"}</p>}
      </Card>

      {incomplete ? <Alert tone="info">Choose both dates for the custom range.</Alert>
        : error ? <ErrorState message={error} onRetry={() => setRetry((r) => r + 1)} />
        : !report || !k ? (
          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">{Array.from({ length: 8 }, (_, i) => <Skeleton key={i} className="h-28 rounded-2xl" />)}</div>
        ) : (
          <div className={loading ? "space-y-6 opacity-60 transition-opacity" : "space-y-6"}>
            <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
              <StatCard label="Food used" value={rupees(k.food_used)} icon={CookingPot} description="Ingredients taken from stock, at purchase price" />
              <StatCard label="Average daily cost" value={rupees(k.average_daily)} icon={IndianRupee} description={`Food used ÷ ${report.period.days} days`} />
              <StatCard label="Busiest day" value={k.busiest_day ? rupees(k.busiest_day.cost) : "—"} icon={CalendarDays}
                description={k.busiest_day ? formatDay(k.busiest_day.date) : "No food used in this period"} />
              <StatCard label="Food wasted" value={rupees(k.food_wasted)} icon={Trash2} accent={SERIES.dusk} description="Estimated cost on waste entries" />
              <StatCard label="Total purchases" value={rupees(k.total_purchases)} icon={ShoppingCart} description={`${k.bill_count} supplier bill${k.bill_count === 1 ? "" : "s"}`} />
              <StatCard label="Purchase expenses" value={rupees(k.purchase_expenses)} icon={Receipt} description="Extra charges added to bills (e.g. transport)" />
              <StatCard label="Current stock value" value={rupees(k.stock_value)} icon={Warehouse} description="Stock on hand today, at average price" />
            </div>

            <Card>
              <CardHeader icon={ChartColumn} title="Daily food used and wasted" />
              <div className="border-t border-slate-100 p-4">
                {points.some((p) => p.used > 0 || p.wasted > 0)
                  ? <DailyBars points={points} selected={day} onSelect={(d) => setDay(d === day ? null : d)} />
                  : <EmptyState compact icon={ChartColumn} title="No food used or wasted in this period" />}
              </div>
              {day && <DayPanel key={day} date={day} onClose={() => setDay(null)} />}
            </Card>

            <div className="grid gap-6 lg:grid-cols-2">
              <Card>
                <CardHeader icon={CookingPot} title="Cost by meal" />
                <div className="border-t border-slate-100 p-4"><BarList rows={rows(report.by_meal)} color={SERIES.coffee} measureLabel="Food cost" /></div>
              </Card>
              <Card>
                <CardHeader icon={ChartColumn} title="Cost by category" />
                <div className="border-t border-slate-100 p-4"><BarList rows={rows(report.by_category)} color={SERIES.coffee} measureLabel="Food cost" /></div>
              </Card>
            </div>

            <div className="grid gap-6 lg:grid-cols-5">
              <Card className="lg:col-span-3">
                <CardHeader icon={CookingPot} title="Top 10 items by cost" />
                {report.top_items.length === 0 ? <p className="border-t border-slate-100 p-4 text-sm text-slate-500">Nothing used in this period.</p> : (
                  <Table minWidth="520px">
                    <THead><TR><TH>Item</TH><TH align="right">Used</TH><TH align="right">Avg price</TH><TH align="right">Cost</TH></TR></THead>
                    <TBody>
                      {report.top_items.map((t) => (
                        <TR key={t.item_id}>
                          <TD><span className="flex items-center gap-2"><ItemAvatar emoji={t.emoji} name={t.item_name} size="sm" />{t.item_name}</span></TD>
                          <TD align="right" className="tabular-nums">{plainQty(t.quantity)} {t.unit}</TD>
                          <TD align="right" className="tabular-nums text-slate-500">{t.unit_cost ? `${rupees(t.unit_cost)}/${t.unit ?? "unit"}` : "—"}</TD>
                          <TD align="right" className="font-medium tabular-nums">{rupees(t.cost)}</TD>
                        </TR>
                      ))}
                    </TBody>
                  </Table>
                )}
              </Card>
              <Card className="lg:col-span-2">
                <CardHeader icon={Trash2} title="Waste cost by reason" />
                <div className="border-t border-slate-100 p-4"><BarList rows={rows(report.waste_by_reason)} color={SERIES.dusk} measureLabel="Waste cost" /></div>
              </Card>
            </div>

            {report.not_costed.length > 0 && (
              <Alert tone="warning" title="Some items have no purchase price yet">
                {report.not_costed.join(", ")} were used but never bought, so their cost is not counted.
              </Alert>
            )}
            <p className="text-xs text-slate-500">{report.basis}</p>
          </div>
        )}
    </div>
  );
}

function DayPanel({ date, onClose }: { date: string; onClose: () => void }) {
  const [detail, setDetail] = useState<DayDetail | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    api.get<DayDetail>(`${INSIGHTS_API}/cost/day?date=${date}`)
      .then((d) => { if (active) { setDetail(d); setError(""); } })
      .catch((err: unknown) => active && setError(errorMessage(err, "Unable to load the day.")));
    return () => { active = false; };
  }, [date]);

  return (
    <div className="border-t border-slate-100 bg-slate-50/60 p-4">
      <div className="mb-3 flex items-center justify-between">
        <h3 className="font-medium text-slate-900">{formatDay(date)}</h3>
        <IconButton size="sm" icon={<X size={15} />} label="Close day details" onClick={onClose} />
      </div>
      {error ? <p className="text-sm text-red-700">{error}</p> : !detail ? <Skeleton className="h-24" /> : (
        <div className="grid gap-4 lg:grid-cols-2">
          <div>
            <p className="mb-2 text-sm font-semibold text-slate-700">Used · {rupees(detail.used_total)}</p>
            {detail.used.length === 0 ? <p className="text-sm text-slate-500">Nothing used.</p> : (
              <ul className="divide-y divide-slate-200/70 rounded-lg border border-slate-200 bg-white text-sm">
                {detail.used.map((u, i) => (
                  <li key={i} className="flex items-center justify-between gap-2 px-3 py-2">
                    <span className="flex min-w-0 items-center gap-2"><ItemAvatar emoji={u.emoji} name={u.item_name} size="sm" />
                      <span className="truncate">{u.item_name} <span className="text-xs text-slate-500">· {u.meal}{u.reference ? ` · ${u.reference}` : ""}</span></span></span>
                    <span className="shrink-0 tabular-nums text-slate-600">{plainQty(u.quantity)} {u.unit} <span className="ml-2 font-medium text-slate-900">{u.cost ? rupees(u.cost) : "—"}</span></span>
                  </li>
                ))}
              </ul>
            )}
          </div>
          <div>
            <p className="mb-2 text-sm font-semibold text-slate-700">Wasted · {rupees(detail.wasted_total)}</p>
            {detail.wasted.length === 0 ? <p className="text-sm text-slate-500">No waste recorded.</p> : (
              <ul className="divide-y divide-slate-200/70 rounded-lg border border-slate-200 bg-white text-sm">
                {detail.wasted.map((w, i) => (
                  <li key={i} className="flex items-center justify-between gap-2 px-3 py-2">
                    <span className="min-w-0 truncate">{w.food_name} <span className="text-xs text-slate-500">· {w.reason}</span></span>
                    <span className="shrink-0 tabular-nums text-slate-600">{plainQty(w.quantity)} {w.unit} <span className="ml-2 font-medium text-slate-900">{rupees(w.cost)}</span></span>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
