"use client";

import { useEffect, useMemo, useState } from "react";
import { BarChart3, FileSpreadsheet, IndianRupee, PiggyBank, TrendingDown, TrendingUp, X } from "lucide-react";

import { api } from "@/lib/api/client";
import { errorMessage, formatDay } from "@/lib/payments";
import { INSIGHTS_API, periodQuery, plainQty, rupees, todayISO, type PeriodValue } from "@/lib/simple";
import BarList from "@/components/charts/BarList";
import { INK, SERIES } from "@/components/charts/tokens";
import ItemAvatar from "@/components/simple/ItemAvatar";
import PeriodFilter from "@/components/simple/PeriodFilter";
import { downloadFile } from "@/components/simple/download";
import Alert from "@/components/ui/Alert";
import Badge from "@/components/ui/Badge";
import Button from "@/components/ui/Button";
import { Card, CardHeader } from "@/components/ui/Card";
import IconButton from "@/components/ui/IconButton";
import PageHeader from "@/components/ui/PageHeader";
import SearchInput from "@/components/ui/SearchInput";
import StatCard from "@/components/ui/StatCard";
import { EmptyState, ErrorState, Skeleton } from "@/components/ui/States";
import { TBody, TD, TH, THead, TR, Table } from "@/components/ui/Table";
import { useToast } from "@/components/ui/Toast";

type PriceRow = {
  item_id: number; item_name: string; emoji: string | null; unit: string | null; category: string | null; purchases: number;
  quantity: string; spent: string; average_price: string; last_price: string; last_purchase_date: string;
  change_percent: string | null; supplier_count: number; cheapest_supplier: string | null; cheapest_price: string; possible_savings: string;
};
type PriceReport = {
  period: { date_from: string; date_to: string };
  kpis: { total_spent: string; items_bought: number; going_up: number; going_down: number; possible_savings: string };
  biggest_changes: PriceRow[]; savings_by_item: PriceRow[]; items: PriceRow[]; basis: string;
};
type ItemDetail = {
  item_id: number; item_name: string | null; emoji: string | null; unit: string | null;
  suppliers: { supplier_id: number; supplier_name: string | null; purchases: number; quantity: string; spent: string; average_price: string;
    lowest_price: string; highest_price: string; last_price: string; last_date: string }[];
  history: { date: string; supplier_name: string | null; invoice_number: string; quantity: string; price: string; line_total: string }[];
};

function Change({ value }: { value: string | null }) {
  if (value === null) return <span className="text-slate-400">—</span>;
  const n = Number(value);
  if (n === 0) return <span className="text-slate-500 tabular-nums">0%</span>;
  const Icon = n > 0 ? TrendingUp : TrendingDown;
  return (
    <span className="inline-flex items-center gap-1 font-medium tabular-nums" style={{ color: n > 0 ? INK.negative : INK.positive }}>
      <Icon size={13} aria-hidden />{n > 0 ? "+" : ""}{value}%<span className="sr-only">{n > 0 ? " (price up)" : " (price down)"}</span>
    </span>
  );
}

export default function PriceAnalysisPage() {
  const toast = useToast();
  const [period, setPeriod] = useState<PeriodValue>({ period: "last_3_months", date_from: "", date_to: todayISO() });
  const [report, setReport] = useState<PriceReport | null>(null);
  const [loadedKey, setLoadedKey] = useState("");
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0);
  const [search, setSearch] = useState("");
  const [selected, setSelected] = useState<number | null>(null);
  const [exporting, setExporting] = useState(false);

  const query = periodQuery(period);
  const incomplete = period.period === "custom" && (!period.date_from || !period.date_to);
  const requestKey = `${query}#${retry}`;
  const loading = loadedKey !== requestKey;

  useEffect(() => {
    if (incomplete) return;
    let active = true;
    api.get<PriceReport>(`${INSIGHTS_API}/prices${query}`)
      .then((r) => { if (active) { setReport(r); setError(""); } })
      .catch((err: unknown) => active && setError(errorMessage(err, "Unable to load price analysis.")))
      .finally(() => active && setLoadedKey(requestKey));
    return () => { active = false; };
  }, [query, incomplete, requestKey]);

  const rows = useMemo(() => {
    const needle = search.trim().toLowerCase();
    return (report?.items ?? []).filter((r) => !needle || r.item_name.toLowerCase().includes(needle) ||
      (r.category ?? "").toLowerCase().includes(needle) || (r.cheapest_supplier ?? "").toLowerCase().includes(needle));
  }, [report, search]);

  async function exportExcel() {
    setExporting(true);
    try {
      const name = await downloadFile(`${INSIGHTS_API}/prices.xlsx${query}`, "price-analysis.xlsx");
      toast.success(`Excel file downloaded: ${name}`);
    } catch (err: unknown) {
      toast.error(errorMessage(err, "The Excel file could not be created."));
    } finally {
      setExporting(false);
    }
  }

  const k = report?.kpis;
  const open = (id: number) => { setSelected(id); setTimeout(() => document.querySelector("[data-panel='price-detail']")?.scrollIntoView({ behavior: "smooth", block: "start" }), 50); };

  return (
    <div className="space-y-6 pb-6">
      <PageHeader eyebrow="Inventory reports" icon={BarChart3} title="Price Analysis"
        description="How purchase prices are moving, which supplier is cheapest and where money could be saved."
        actions={<Button variant="secondary" icon={<FileSpreadsheet size={15} aria-hidden />} loading={exporting}
          disabled={!report || loading || incomplete || !!error} onClick={() => void exportExcel()}>Download Excel</Button>} />


      <Card className="p-4">
        <PeriodFilter value={period} onChange={setPeriod} />
        {report && <p className="mt-3 text-xs text-slate-500">{formatDay(report.period.date_from)} – {formatDay(report.period.date_to)}</p>}
      </Card>

      {incomplete ? <Alert tone="info">Choose both dates for the custom range.</Alert>
        : error ? <ErrorState message={error} onRetry={() => setRetry((r) => r + 1)} />
        : !report || !k ? (
          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">{Array.from({ length: 4 }, (_, i) => <Skeleton key={i} className="h-28 rounded-2xl" />)}</div>
        ) : (
          <div className={loading ? "space-y-6 opacity-60 transition-opacity" : "space-y-6"}>
            <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
              <StatCard label="Total spent" value={rupees(k.total_spent)} icon={IndianRupee} description={`${k.items_bought} item${k.items_bought === 1 ? "" : "s"} bought`} />
              <StatCard label="Prices going up" value={String(k.going_up)} icon={TrendingUp} accent={SERIES.dusk} description="Last price above the first in the period" />
              <StatCard label="Prices going down" value={String(k.going_down)} icon={TrendingDown} description="Last price below the first in the period" />
              <StatCard label="Possible savings" value={rupees(k.possible_savings)} icon={PiggyBank} description="Buying the same quantity at the cheapest supplier" />
            </div>

            <div className="grid gap-6 lg:grid-cols-2">
              <Card>
                <CardHeader icon={TrendingUp} title="Biggest price changes" />
                <div className="border-t border-slate-100">
                  {report.biggest_changes.length === 0 ? <p className="p-4 text-sm text-slate-500">An item needs two or more purchases in the period to show a change.</p> : (
                    <ul className="divide-y divide-slate-100">
                      {report.biggest_changes.map((r) => (
                        <li key={r.item_id}>
                          <button type="button" onClick={() => open(r.item_id)} className="flex w-full items-center gap-3 px-4 py-2.5 text-left hover:bg-slate-50">
                            <ItemAvatar emoji={r.emoji} name={r.item_name} size="sm" />
                            <span className="min-w-0 flex-1 truncate text-sm font-medium text-slate-900">{r.item_name}</span>
                            <span className="text-xs text-slate-500 tabular-nums">{rupees(r.last_price)}/{r.unit}</span>
                            <span className="w-20 text-right text-sm"><Change value={r.change_percent} /></span>
                          </button>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              </Card>
              <Card>
                <CardHeader icon={PiggyBank} title="Savings by item" />
                <div className="border-t border-slate-100 p-4">
                  {report.savings_by_item.length === 0 ? (
                    <p className="text-sm text-slate-500">No savings found: no item was bought from a cheaper supplier in this period.</p>
                  ) : <BarList measureLabel="Possible savings" color={SERIES.coffee}
                    rows={report.savings_by_item.map((r) => ({ id: r.item_id, label: r.item_name, meta: r.cheapest_supplier ? `Cheapest: ${r.cheapest_supplier} at ${rupees(r.cheapest_price)}/${r.unit}` : undefined,
                      value: Number(r.possible_savings), display: rupees(r.possible_savings) }))} />}
                </div>
              </Card>
            </div>

            <Card>
              <CardHeader icon={BarChart3} title="Price list" subtitle="Select an item to compare suppliers and see its price history." />
              <div className="border-t border-slate-100 p-4">
                <SearchInput label="Search price list" placeholder="Item, category or supplier" value={search} onChange={setSearch} className="sm:max-w-sm" />
              </div>
              {report.items.length === 0 ? <EmptyState compact className="m-4" icon={BarChart3} title="No purchases in this period" />
                : rows.length === 0 ? <p className="px-4 pb-4 text-sm text-slate-500">No items match the search.</p> : (
                  <Table minWidth="900px">
                    <THead>
                      <TR><TH>Item</TH><TH align="right">Average price</TH><TH align="right">Last price</TH><TH align="right">Change</TH>
                        <TH align="right">Suppliers</TH><TH>Cheapest supplier</TH><TH align="right">Savings</TH></TR>
                    </THead>
                    <TBody>
                      {rows.map((r) => (
                        <TR key={r.item_id} className={selected === r.item_id ? "bg-brand-50/50" : undefined}>
                          <TD>
                            <button type="button" onClick={() => open(r.item_id)} className="flex items-center gap-2 text-left font-medium text-slate-900 hover:text-brand-700 hover:underline">
                              <ItemAvatar emoji={r.emoji} name={r.item_name} size="sm" />{r.item_name}
                            </button>
                          </TD>
                          <TD align="right" className="tabular-nums">{rupees(r.average_price)}<span className="text-xs text-slate-500">/{r.unit}</span></TD>
                          <TD align="right" className="tabular-nums">{rupees(r.last_price)}</TD>
                          <TD align="right"><Change value={r.change_percent} /></TD>
                          <TD align="right">{r.supplier_count}</TD>
                          <TD>{r.supplier_count > 1 ? <>{r.cheapest_supplier} <span className="text-xs text-slate-500">{rupees(r.cheapest_price)}</span></> : <span className="text-slate-500">{r.cheapest_supplier}</span>}</TD>
                          <TD align="right" className="tabular-nums">{Number(r.possible_savings) > 0 ? <span className="font-medium text-emerald-700">{rupees(r.possible_savings)}</span> : <span className="text-slate-400">—</span>}</TD>
                        </TR>
                      ))}
                    </TBody>
                  </Table>
                )}
            </Card>

            {selected !== null && <ItemPanel key={`${selected}${query}`} itemId={selected} query={query} onClose={() => setSelected(null)} />}
            <p className="text-xs text-slate-500">{report.basis}</p>
          </div>
        )}
    </div>
  );
}

function ItemPanel({ itemId, query, onClose }: { itemId: number; query: string; onClose: () => void }) {
  const [detail, setDetail] = useState<ItemDetail | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    api.get<ItemDetail>(`${INSIGHTS_API}/prices/items/${itemId}${query}`)
      .then((d) => active && setDetail(d))
      .catch((err: unknown) => active && setError(errorMessage(err, "Unable to load the item.")));
    return () => { active = false; };
  }, [itemId, query]);

  const cheapest = detail?.suppliers[0]?.supplier_id;

  return (
    <Card data-panel="price-detail" className="scroll-mt-20">
      <div className="flex items-center justify-between gap-3 p-4">
        <div className="flex items-center gap-3">
          {detail && <ItemAvatar emoji={detail.emoji} name={detail.item_name ?? ""} />}
          <div>
            <h2 className="font-display text-lg font-medium text-slate-900">{detail?.item_name ?? "Item"}</h2>
            <p className="text-xs text-slate-500">Prices per {detail?.unit ?? "unit"} in the selected period</p>
          </div>
        </div>
        <IconButton size="sm" icon={<X size={15} />} label="Close item details" onClick={onClose} />
      </div>
      {error ? <p className="border-t border-slate-100 p-4 text-sm text-red-700">{error}</p>
        : !detail ? <div className="border-t border-slate-100 p-4"><Skeleton className="h-32" /></div> : (
          <div className="space-y-4 border-t border-slate-100 pb-2">
            <div>
              <h3 className="px-4 pt-4 text-sm font-semibold text-slate-700">Supplier comparison</h3>
              <Table minWidth="720px">
                <THead><TR><TH>Supplier</TH><TH align="right">Average</TH><TH align="right">Lowest</TH><TH align="right">Highest</TH><TH align="right">Last price</TH><TH align="right">Bought</TH><TH align="right">Spent</TH></TR></THead>
                <TBody>
                  {detail.suppliers.map((s) => (
                    <TR key={s.supplier_id}>
                      <TD className="font-medium text-slate-900">{s.supplier_name}{s.supplier_id === cheapest && detail.suppliers.length > 1 && <Badge tone="success" className="ml-2">Cheapest</Badge>}</TD>
                      <TD align="right" className="tabular-nums">{rupees(s.average_price)}</TD>
                      <TD align="right" className="tabular-nums text-slate-600">{rupees(s.lowest_price)}</TD>
                      <TD align="right" className="tabular-nums text-slate-600">{rupees(s.highest_price)}</TD>
                      <TD align="right" className="tabular-nums">{rupees(s.last_price)} <span className="text-xs text-slate-500">{formatDay(s.last_date)}</span></TD>
                      <TD align="right" className="tabular-nums">{plainQty(s.quantity)} {detail.unit} <span className="text-xs text-slate-500">({s.purchases})</span></TD>
                      <TD align="right" className="tabular-nums">{rupees(s.spent)}</TD>
                    </TR>
                  ))}
                </TBody>
              </Table>
            </div>
            <div>
              <h3 className="px-4 text-sm font-semibold text-slate-700">Price history</h3>
              <Table minWidth="640px">
                <THead><TR><TH>Date</TH><TH>Supplier</TH><TH>Invoice</TH><TH align="right">Quantity</TH><TH align="right">Price</TH><TH align="right">Line total</TH></TR></THead>
                <TBody>
                  {[...detail.history].reverse().map((h, i) => (
                    <TR key={i}>
                      <TD>{formatDay(h.date)}</TD>
                      <TD>{h.supplier_name}</TD>
                      <TD className="text-slate-600">{h.invoice_number}</TD>
                      <TD align="right" className="tabular-nums">{plainQty(h.quantity)} {detail.unit}</TD>
                      <TD align="right" className="tabular-nums font-medium">{rupees(h.price)}</TD>
                      <TD align="right" className="tabular-nums">{rupees(h.line_total)}</TD>
                    </TR>
                  ))}
                </TBody>
              </Table>
            </div>
          </div>
        )}
    </Card>
  );
}
