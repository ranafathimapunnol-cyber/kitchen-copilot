"use client";

import { useEffect, useMemo, useState } from "react";
import { Boxes, ChartColumn, CookingPot, PackageX, ShoppingCart, Trash2, TriangleAlert, Warehouse } from "lucide-react";

import { api } from "@/lib/api/client";
import { errorMessage, formatDay } from "@/lib/payments";
import { INVENTORY_API } from "@/lib/ops";
import { periodQuery, plainQty, rupees, todayISO, type PeriodValue } from "@/lib/simple";
import { SERIES } from "@/components/charts/tokens";
import ItemAvatar from "@/components/simple/ItemAvatar";
import PeriodFilter from "@/components/simple/PeriodFilter";
import Alert from "@/components/ui/Alert";
import { Card, CardHeader } from "@/components/ui/Card";
import PageHeader from "@/components/ui/PageHeader";
import SearchInput from "@/components/ui/SearchInput";
import StatCard from "@/components/ui/StatCard";
import { ErrorState, Skeleton } from "@/components/ui/States";
import { TBody, TD, TH, THead, TR, Table } from "@/components/ui/Table";

type StockRow = { item_id: number; item_name: string; emoji: string | null; category: string | null; unit: string | null;
  stock: string; minimum: string; value: string | null };
type Report = {
  period: { date_from: string; date_to: string };
  summary: { items_tracked: number; in_stock: number; low_stock: number; out_of_stock: number; stock_value: string | null };
  activity: { purchases: { count: number; total: string | null }; consumption: { entries: number; lines: number; cost: string | null };
    waste: { entries: number; cost: string | null } };
  current_stock: StockRow[]; low_stock: StockRow[]; out_of_stock: StockRow[]; show_money: boolean;
};

export default function InventoryReportsPage() {
  const [period, setPeriod] = useState<PeriodValue>({ period: "this_month", date_from: "", date_to: todayISO() });
  const [report, setReport] = useState<Report | null>(null);
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0);
  const [search, setSearch] = useState("");
  const query = periodQuery(period);
  const incomplete = period.period === "custom" && (!period.date_from || !period.date_to);

  useEffect(() => {
    if (incomplete) return;
    let active = true;
    api.get<Report>(`${INVENTORY_API}/report${query}`)
      .then((r) => { if (active) { setReport(r); setError(""); } })
      .catch((err: unknown) => active && setError(errorMessage(err, "Unable to load the inventory report.")));
    return () => { active = false; };
  }, [query, incomplete, retry]);

  const stock = useMemo(() => {
    const needle = search.trim().toLowerCase();
    return (report?.current_stock ?? []).filter((r) => !needle || r.item_name.toLowerCase().includes(needle)
      || (r.category ?? "").toLowerCase().includes(needle));
  }, [report, search]);
  const s = report?.summary;
  const act = report?.activity;
  const money = (v: string | null | undefined) => (v == null ? "—" : rupees(v));

  return (
    <div className="space-y-6 pb-6">
      <PageHeader eyebrow="Inventory" icon={ChartColumn} title="Inventory Reports"
        description="Current stock, items running low or out, and what was bought, used and wasted in the period." />
      <Card className="p-4">
        <PeriodFilter value={period} onChange={setPeriod} />
        {report && <p className="mt-3 text-xs text-slate-500">Activity from {formatDay(report.period.date_from)} to {formatDay(report.period.date_to)}. Stock figures are as of now.</p>}
      </Card>

      {incomplete ? <Alert tone="info">Choose both dates for the custom range.</Alert>
        : error ? <ErrorState message={error} onRetry={() => setRetry((r) => r + 1)} />
        : !report || !s || !act ? (
          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">{Array.from({ length: 8 }, (_, i) => <Skeleton key={i} className="h-28 rounded-2xl" />)}</div>
        ) : (
          <>
            <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
              <StatCard label="Items in stock" value={`${s.in_stock}`} icon={Boxes} description={`of ${s.items_tracked} active items`} />
              <StatCard label="Low stock" value={`${s.low_stock}`} icon={TriangleAlert} accent={SERIES.dusk} description="Below their minimum stock" />
              <StatCard label="Out of stock" value={`${s.out_of_stock}`} icon={PackageX} accent={SERIES.dusk} description="Stocked before, none left" />
              <StatCard label="Stock value" value={money(s.stock_value)} icon={Warehouse}
                description={report.show_money ? "At average purchase price" : "Needs supplier-bill access"} />
              <StatCard label="Purchases" value={`${act.purchases.count}`} icon={ShoppingCart}
                description={act.purchases.total != null ? `${rupees(act.purchases.total)} in the period` : "Bills in the period"} />
              <StatCard label="Consumption" value={`${act.consumption.entries}`} icon={CookingPot}
                description={act.consumption.cost != null ? `${rupees(act.consumption.cost)} of food used` : `${act.consumption.lines} item lines`} />
              <StatCard label="Waste" value={`${act.waste.entries}`} icon={Trash2} accent={SERIES.dusk}
                description={act.waste.cost != null ? `${rupees(act.waste.cost)} estimated cost` : "Waste entries"} />
            </div>

            <div className="grid gap-6 lg:grid-cols-2">
              <ShortList title="Low stock" icon={TriangleAlert} rows={report.low_stock} empty="No item is below its minimum." />
              <ShortList title="Out of stock" icon={PackageX} rows={report.out_of_stock} empty="Nothing has run out." />
            </div>

            <Card>
              <CardHeader icon={Warehouse} title="Current stock" subtitle={`${report.current_stock.length} item${report.current_stock.length === 1 ? "" : "s"} in stock`} />
              <div className="border-t border-slate-100 p-4">
                <SearchInput label="Search current stock" placeholder="Item or category" value={search} onChange={setSearch} className="sm:max-w-sm" />
              </div>
              {stock.length === 0 ? <p className="px-4 pb-4 text-sm text-slate-500">{report.current_stock.length ? "No items match the search." : "Nothing is in stock."}</p> : (
                <Table minWidth="640px">
                  <THead><TR><TH>Item</TH><TH>Category</TH><TH align="right">In stock</TH><TH align="right">Minimum</TH>{report.show_money && <TH align="right">Value</TH>}</TR></THead>
                  <TBody>
                    {stock.map((r) => (
                      <TR key={r.item_id}>
                        <TD><span className="flex items-center gap-2"><ItemAvatar emoji={r.emoji} name={r.item_name} size="sm" /><span className="font-medium text-slate-900">{r.item_name}</span></span></TD>
                        <TD className="text-slate-600">{r.category ?? "—"}</TD>
                        <TD align="right" className="tabular-nums">{plainQty(r.stock)} {r.unit}</TD>
                        <TD align="right" className="tabular-nums text-slate-500">{plainQty(r.minimum)}</TD>
                        {report.show_money && <TD align="right" className="tabular-nums">{money(r.value)}</TD>}
                      </TR>
                    ))}
                  </TBody>
                </Table>
              )}
            </Card>
          </>
        )}
    </div>
  );
}

function ShortList({ title, icon, rows, empty }: { title: string; icon: typeof Boxes; rows: StockRow[]; empty: string }) {
  return (
    <Card>
      <CardHeader icon={icon} title={title} subtitle={`${rows.length} item${rows.length === 1 ? "" : "s"}`} />
      <div className="border-t border-slate-100">
        {rows.length === 0 ? <p className="p-4 text-sm text-slate-500">{empty}</p> : (
          <ul className="max-h-80 divide-y divide-slate-100 overflow-y-auto">
            {rows.map((r) => (
              <li key={r.item_id} className="flex items-center gap-3 px-4 py-2.5">
                <ItemAvatar emoji={r.emoji} name={r.item_name} size="sm" />
                <span className="min-w-0 flex-1 truncate text-sm font-medium text-slate-900">{r.item_name}</span>
                <span className="text-sm tabular-nums text-slate-600">{plainQty(r.stock)} {r.unit}
                  {Number(r.minimum) > 0 && <span className="text-xs text-slate-400"> / min {plainQty(r.minimum)}</span>}</span>
              </li>
            ))}
          </ul>
        )}
      </div>
    </Card>
  );
}
