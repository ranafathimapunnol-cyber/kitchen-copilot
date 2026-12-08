"use client";

import { useEffect, useState } from "react";
import { ArrowDownLeft, ArrowUpRight, History } from "lucide-react";

import { api } from "@/lib/api/client";
import { errorMessage, formatDay } from "@/lib/payments";
import { INVENTORY_API, LEDGER_TYPES, type LedgerRow } from "@/lib/ops";
import { plainQty } from "@/lib/simple";
import ItemAvatar from "@/components/simple/ItemAvatar";
import Badge, { type BadgeTone } from "@/components/ui/Badge";
import { Card } from "@/components/ui/Card";
import { SelectInput, TextInput } from "@/components/ui/Field";
import PageHeader from "@/components/ui/PageHeader";
import Pagination from "@/components/ui/Pagination";
import SearchInput from "@/components/ui/SearchInput";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/ui/States";
import { TBody, TD, TH, THead, TR, Table } from "@/components/ui/Table";

type ListResponse = { items: LedgerRow[]; total: number; page: number; page_size: number };
const TYPE_TONE: Record<string, BadgeTone> = { Purchase: "success", Consumption: "brand", Waste: "danger", Reversal: "warning" };

export default function LedgerPanel() {
  const [search, setSearch] = useState("");
  const [debounced, setDebounced] = useState("");
  const [movement, setMovement] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(25);
  const [data, setData] = useState<ListResponse | null>(null);
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0);

  useEffect(() => { const t = setTimeout(() => setDebounced(search), 300); return () => clearTimeout(t); }, [search]);

  const q = new URLSearchParams({ page: String(page), page_size: String(pageSize) });
  if (debounced.trim()) q.set("q", debounced.trim());
  if (movement) q.set("movement", movement);
  if (from) q.set("date_from", from);
  if (to) q.set("date_to", to);
  const url = `${INVENTORY_API}/ledger?${q.toString()}`;

  useEffect(() => {
    let active = true;
    api.get<ListResponse>(url)
      .then((r) => { if (active) { setData(r); setError(""); } })
      .catch((err: unknown) => active && setError(errorMessage(err, "Unable to load the ledger.")));
    return () => { active = false; };
  }, [url, retry]);

  return (
    <div className="space-y-6 pb-6">
      <PageHeader eyebrow="Inventory" icon={History} title="Ledger"
        description="Every stock movement, newest first. The ledger is append-only: a mistake is corrected by a new entry, never by changing history." />

      <Card className="p-4">
        <div className="flex flex-col gap-3 lg:flex-row lg:items-center">
          <SearchInput label="Search ledger" placeholder="Item or note" value={search}
            onChange={(v) => { setSearch(v); setPage(1); }} className="lg:max-w-xs" />
          <div className="flex flex-wrap items-center gap-2 text-sm text-slate-500">
            <label className="sr-only" htmlFor="ledger-type">Movement type</label>
            <div className="w-44 shrink-0">
              <SelectInput id="ledger-type" value={movement} onChange={(e) => { setMovement(e.target.value); setPage(1); }}>
                <option value="">All movements</option>
                {LEDGER_TYPES.map((t) => <option key={t.value} value={t.value}>{t.label}</option>)}
              </SelectInput>
            </div>
            <label htmlFor="ledger-from">From</label>
            <div className="w-40 shrink-0"><TextInput id="ledger-from" type="date" value={from} onChange={(e) => { setFrom(e.target.value); setPage(1); }} /></div>
            <label htmlFor="ledger-to">to</label>
            <div className="w-40 shrink-0"><TextInput id="ledger-to" type="date" value={to} onChange={(e) => { setTo(e.target.value); setPage(1); }} /></div>
          </div>
        </div>
      </Card>

      {error ? <ErrorState message={error} onRetry={() => setRetry((r) => r + 1)} />
        : !data ? <TableSkeleton rows={6} columns={6} />
        : data.items.length === 0 ? (
          <EmptyState icon={History} title="No stock movements found"
            description={debounced || movement || from || to ? "Change the search or filters." : "Purchases, consumption and waste appear here."} />
        ) : (
          <Card className="overflow-hidden">
            <Table minWidth="900px">
              <THead>
                <TR><TH>Date</TH><TH>Item</TH><TH>Movement</TH><TH align="right">Quantity</TH><TH>Reference</TH><TH>Recorded by</TH></TR>
              </THead>
              <TBody>
                {data.items.map((m) => (
                  <TR key={m.id}>
                    <TD className="whitespace-nowrap">{formatDay(m.date)}</TD>
                    <TD><span className="flex items-center gap-2"><ItemAvatar emoji={m.emoji} name={m.item_name} size="sm" /><span className="font-medium text-slate-900">{m.item_name}</span></span></TD>
                    <TD><Badge tone={TYPE_TONE[m.type] ?? "neutral"}>{m.type}</Badge></TD>
                    <TD align="right" className="tabular-nums">
                      <span className={`inline-flex items-center gap-1 font-medium ${m.direction > 0 ? "text-emerald-700" : "text-red-700"}`}>
                        {m.direction > 0 ? <ArrowDownLeft size={13} aria-hidden /> : <ArrowUpRight size={13} aria-hidden />}
                        {m.direction > 0 ? "+" : "−"}{plainQty(m.quantity)} {m.unit}
                        <span className="sr-only">{m.direction > 0 ? " in" : " out"}</span>
                      </span>
                    </TD>
                    <TD className="max-w-xs truncate text-slate-600" title={m.reference}>{m.reference}</TD>
                    <TD className="text-slate-600">{m.user ?? "—"}</TD>
                  </TR>
                ))}
              </TBody>
            </Table>
            <div className="border-t border-slate-100 p-3">
              <Pagination page={page} pageCount={Math.max(1, Math.ceil(data.total / pageSize))} total={data.total} pageSize={pageSize}
                onPageChange={setPage} noun="movements" pageSizeOptions={[25, 50, 100]} onPageSizeChange={(s) => { setPageSize(s); setPage(1); }} />
            </div>
          </Card>
        )}
    </div>
  );
}
