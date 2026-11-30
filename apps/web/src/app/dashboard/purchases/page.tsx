"use client";

import { Fragment, useCallback, useEffect, useMemo, useState } from "react";
import { ChevronDown, ChevronRight, Plus, ShoppingCart, Trash2 } from "lucide-react";

import { api } from "@/lib/api/client";
import { ENDPOINTS } from "@/lib/api/endpoints";
import { fetchAllRecords } from "@/lib/api/list";
import { errorMessage, formatDay } from "@/lib/payments";
import {
  SIMPLE_API, can, lineTotal, plainQty, rupees, todayISO,
  type RecordedPurchase, type SimpleItem, type SimpleSupplier, type UnitChoice,
} from "@/lib/simple";
import { useAuthorization } from "@/components/layout/AuthorizationContext";
import ItemAvatar from "@/components/simple/ItemAvatar";
import Alert from "@/components/ui/Alert";
import Button from "@/components/ui/Button";
import { Card, CardHeader } from "@/components/ui/Card";
import { Field, SelectInput, TextArea, TextInput } from "@/components/ui/Field";
import IconButton from "@/components/ui/IconButton";
import PageHeader from "@/components/ui/PageHeader";
import Pagination from "@/components/ui/Pagination";
import SearchInput from "@/components/ui/SearchInput";
import SearchSelect from "@/components/ui/SearchSelect";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/ui/States";
import { TBody, TD, TH, THead, TR, Table } from "@/components/ui/Table";
import { useToast } from "@/components/ui/Toast";

type Category = { id: number; name: string; is_active?: boolean };
type Line = {
  key: number; mode: "existing" | "new"; item_id: string; new_name: string; new_category: string; new_unit: string;
  quantity: string; rate: string; expiry: string;
};
type ListResponse = { items: RecordedPurchase[]; total: number; page: number; page_size: number };

let nextKey = 1;
const blankLine = (): Line => ({ key: nextKey++, mode: "existing", item_id: "", new_name: "", new_category: "", new_unit: "",
  quantity: "", rate: "", expiry: "" });

export default function PurchasesPage() {
  const { role, permissions } = useAuthorization();
  const canRecord = can(role, permissions, "purchase_bill.create") &&
    (can(role, permissions, "goods_receipt.create") || can(role, permissions, "inventory.create"));
  const canAddItems = can(role, permissions, "inventory.create");
  const [refreshKey, setRefreshKey] = useState(0);

  return (
    <div className="space-y-6 pb-6">
      <PageHeader eyebrow="Purchasing" icon={ShoppingCart} title="Purchases"
        description="Record what was bought from each supplier. Saving a purchase adds the items to stock straight away." />
      {canRecord && <RecordPurchase canAddItems={canAddItems} onSaved={() => setRefreshKey((k) => k + 1)} />}
      <PurchaseList refreshKey={refreshKey} />
    </div>
  );
}

function RecordPurchase({ canAddItems, onSaved }: { canAddItems: boolean; onSaved: () => void }) {
  const toast = useToast();
  const [suppliers, setSuppliers] = useState<SimpleSupplier[]>([]);
  const [items, setItems] = useState<SimpleItem[]>([]);
  const [categories, setCategories] = useState<Category[]>([]);
  const [units, setUnits] = useState<UnitChoice[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  const [supplierId, setSupplierId] = useState("");
  const [date, setDate] = useState(todayISO());
  const [invoice, setInvoice] = useState("");
  const [notes, setNotes] = useState("");
  const [lines, setLines] = useState<Line[]>([blankLine()]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const [optionsKey, setOptionsKey] = useState(0);
  const loadOptions = useCallback(() => setOptionsKey((k) => k + 1), []);
  useEffect(() => {
    let active = true;
    Promise.all([
        api.get<{ items: SimpleSupplier[] }>(`${SIMPLE_API}/suppliers?status=active`),
        api.get<{ items: SimpleItem[] }>(`${SIMPLE_API}/items?status=active`),
        // Categories are only needed to add a new item (inventory.create).
        canAddItems ? fetchAllRecords<Category>(ENDPOINTS.categories) : Promise.resolve({ rows: [] as Category[] }),
        api.get<{ items: UnitChoice[] }>(`${SIMPLE_API}/units`),
    ])
      .then(([s, i, c, u]) => {
        if (!active) return;
        setSuppliers(s.items); setItems(i.items); setCategories(c.rows.filter((x) => x.is_active !== false)); setUnits(u.items);
        setLoadError("");
      })
      .catch((err: unknown) => active && setLoadError(errorMessage(err, "Unable to load suppliers and items.")))
      .finally(() => active && setLoading(false));
    return () => { active = false; };
  }, [canAddItems, optionsKey]);

  const itemById = useMemo(() => new Map(items.map((i) => [String(i.id), i])), [items]);
  const itemOptions = useMemo(() => items.map((i) => ({ value: String(i.id), label: `${i.emoji ? `${i.emoji} ` : ""}${i.name}`,
    detail: [i.category_name, i.unit_symbol].filter(Boolean).join(" · ") })), [items]);
  const supplierOptions = useMemo(() => suppliers.map((s) => ({ value: String(s.id), label: s.name,
    detail: [s.contact_person, s.city].filter(Boolean).join(" · ") || undefined })), [suppliers]);
  const unitSymbol = (key: string) => units.find((u) => u.key === key)?.symbol ?? "";
  const total = lines.reduce((sum, l) => sum + lineTotal(l.quantity, l.rate), 0);

  const update = (key: number, patch: Partial<Line>) => setLines((ls) => ls.map((l) => (l.key === key ? { ...l, ...patch } : l)));

  function reset() {
    setSupplierId(""); setInvoice(""); setNotes(""); setDate(todayISO()); setLines([blankLine()]); setError("");
  }

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setError("");
    if (!supplierId) { setError("Choose the supplier."); return; }
    const chosen = lines.filter((l) => l.mode === "existing").map((l) => l.item_id);
    if (chosen.some((id) => !id)) { setError("Choose an item on every line, or remove the empty line."); return; }
    if (new Set(chosen).size !== chosen.length) { setError("The same item is on two lines. Combine them into one line."); return; }
    if (lines.some((l) => l.mode === "new" && (!l.new_name.trim() || !l.new_category || !l.new_unit))) {
      setError("A new item needs a name, category and unit."); return;
    }
    setBusy(true);
    try {
      const body = {
        supplier_id: Number(supplierId), purchase_date: date, invoice_number: invoice.trim(), notes: notes.trim() || null,
        lines: lines.map((l) => ({
          ...(l.mode === "existing" ? { item_id: Number(l.item_id) }
            : { new_item: { name: l.new_name.trim(), category_id: Number(l.new_category), unit: l.new_unit } }),
          quantity: l.quantity, unit_rate: l.rate || "0", expiry_date: l.expiry || null,
        })),
      };
      const saved = await api.post<RecordedPurchase>(`${SIMPLE_API}/purchases`, body);
      toast.success(`Purchase ${saved.invoice_number} saved (${rupees(saved.total)}). Stock updated.`);
      reset();
      onSaved();
      loadOptions();
    } catch (err: unknown) {
      setError(errorMessage(err, "Unable to save the purchase."));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card>
      <CardHeader icon={Plus} iconTone="brand" title="Record purchase" subtitle="One supplier bill. Prices are per unit of each item." />
      <form onSubmit={submit} className="space-y-5 border-t border-slate-100 p-4 sm:p-5">
        {loadError && <Alert tone="error">{loadError}</Alert>}
        {error && <Alert tone="error">{error}</Alert>}
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          <Field label="Supplier" required>
            {({ id }) => <SearchSelect id={id} value={supplierId} onChange={setSupplierId} options={supplierOptions} required
              placeholder="Choose a supplier…" noun="suppliers" loading={loading} />}
          </Field>
          <Field label="Purchase date" required>
            {({ id }) => <TextInput id={id} type="date" required max={todayISO()} value={date} onChange={(e) => setDate(e.target.value)} />}
          </Field>
          <Field label="Invoice number" required>
            {({ id }) => <TextInput id={id} required maxLength={100} value={invoice} placeholder="INV-1024" onChange={(e) => setInvoice(e.target.value)} />}
          </Field>
        </div>

        <div className="space-y-3">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-semibold text-slate-800">Items</h3>
            <span className="text-xs text-slate-500">{lines.length} line{lines.length === 1 ? "" : "s"}</span>
          </div>
          {lines.map((l, index) => {
            const item = itemById.get(l.item_id);
            const unit = l.mode === "existing" ? item?.unit_symbol ?? "" : unitSymbol(l.new_unit);
            return (
              <div key={l.key} className="rounded-xl border border-slate-200 bg-slate-50/50 p-3 sm:p-4">
                <div className="mb-3 flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <span className="text-xs font-semibold text-slate-500">Line {index + 1}</span>
                    {canAddItems && (
                      <div className="inline-flex rounded-lg border border-slate-200 bg-white p-0.5 text-xs" role="group" aria-label={`Line ${index + 1} item source`}>
                        {(["existing", "new"] as const).map((mode) => (
                          <button key={mode} type="button" aria-pressed={l.mode === mode} onClick={() => update(l.key, { mode })}
                            className={`rounded-md px-2.5 py-1 font-medium ${l.mode === mode ? "bg-brand-50 text-brand-800" : "text-slate-600 hover:text-slate-900"}`}>
                            {mode === "existing" ? "Existing item" : "New item"}
                          </button>
                        ))}
                      </div>
                    )}
                  </div>
                  {lines.length > 1 && (
                    <IconButton size="sm" tone="danger" icon={<Trash2 size={15} />} label={`Remove line ${index + 1}`}
                      onClick={() => setLines((ls) => ls.filter((x) => x.key !== l.key))} />
                  )}
                </div>
                <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-12">
                  {l.mode === "existing" ? (
                    <Field label="Item" required className="lg:col-span-4">
                      {({ id }) => <SearchSelect id={id} value={l.item_id} onChange={(v) => update(l.key, { item_id: v })} options={itemOptions}
                        placeholder="Choose an item…" noun="items" loading={loading} required />}
                    </Field>
                  ) : (
                    <>
                      <Field label="New item name" required className="lg:col-span-4">
                        {({ id }) => <TextInput id={id} required minLength={2} maxLength={150} value={l.new_name}
                          onChange={(e) => update(l.key, { new_name: e.target.value })} />}
                      </Field>
                      <Field label="Category" required className="lg:col-span-2">
                        {({ id }) => (
                          <SelectInput id={id} required value={l.new_category} onChange={(e) => update(l.key, { new_category: e.target.value })}>
                            <option value="">Choose…</option>
                            {categories.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
                          </SelectInput>
                        )}
                      </Field>
                      <Field label="Unit" required className="lg:col-span-2">
                        {({ id }) => (
                          <SelectInput id={id} required value={l.new_unit} onChange={(e) => update(l.key, { new_unit: e.target.value })}>
                            <option value="">Choose…</option>
                            {units.map((u) => <option key={u.key} value={u.key}>{u.symbol}</option>)}
                          </SelectInput>
                        )}
                      </Field>
                    </>
                  )}
                  <Field label={`Quantity${unit ? ` (${unit})` : ""}`} required className="lg:col-span-2">
                    {({ id }) => <TextInput id={id} type="number" required min="0.001" step="0.001" inputMode="decimal" value={l.quantity}
                      onChange={(e) => update(l.key, { quantity: e.target.value })} />}
                  </Field>
                  <Field label={`Price per ${unit || "unit"} (₹)`} required className="lg:col-span-2">
                    {({ id }) => <TextInput id={id} type="number" required min="0" step="0.01" inputMode="decimal" value={l.rate}
                      onChange={(e) => update(l.key, { rate: e.target.value })} />}
                  </Field>
                  {l.mode === "existing" && (
                    <Field label="Expiry date" className="lg:col-span-2">
                      {({ id }) => <TextInput id={id} type="date" min={date} value={l.expiry} onChange={(e) => update(l.key, { expiry: e.target.value })} />}
                    </Field>
                  )}
                  <div className="flex flex-col justify-end lg:col-span-2">
                    {l.mode === "new" && (
                      <Field label="Expiry date">
                        {({ id }) => <TextInput id={id} type="date" min={date} value={l.expiry} onChange={(e) => update(l.key, { expiry: e.target.value })} />}
                      </Field>
                    )}
                  </div>
                </div>
                <div className="mt-3 flex items-center justify-between text-sm">
                  <span className="text-slate-500">{item ? `In stock now: ${plainQty(item.stock)} ${item.unit_symbol ?? ""}` : ""}</span>
                  <span className="text-slate-600">Line total <span className="ml-1 font-semibold text-slate-900 tabular-nums">{rupees(lineTotal(l.quantity, l.rate))}</span></span>
                </div>
              </div>
            );
          })}
          <Button variant="secondary" size="sm" icon={<Plus size={15} aria-hidden />} onClick={() => setLines((ls) => [...ls, blankLine()])}
            disabled={lines.length >= 100}>Add another item</Button>
        </div>

        <Field label="Notes">
          {({ id }) => <TextArea id={id} rows={2} maxLength={500} value={notes} onChange={(e) => setNotes(e.target.value)} />}
        </Field>

        <div className="flex flex-col gap-3 border-t border-slate-100 pt-4 sm:flex-row sm:items-center sm:justify-between">
          <p className="text-sm text-slate-600">Purchase total <span className="ml-2 font-display text-2xl font-medium text-slate-900 tabular-nums">{rupees(total)}</span></p>
          <div className="flex gap-2">
            <Button variant="secondary" onClick={reset} disabled={busy}>Clear</Button>
            <Button type="submit" loading={busy} disabled={loading}>Save purchase</Button>
          </div>
        </div>
      </form>
    </Card>
  );
}

function PurchaseList({ refreshKey }: { refreshKey: number }) {
  const [data, setData] = useState<ListResponse | null>(null);
  const [error, setError] = useState("");
  const [search, setSearch] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);
  const [open, setOpen] = useState<number | null>(null);
  const [debounced, setDebounced] = useState("");

  useEffect(() => { const t = setTimeout(() => setDebounced(search), 300); return () => clearTimeout(t); }, [search]);

  const [retry, setRetry] = useState(0);
  const q = new URLSearchParams({ page: String(page), page_size: String(pageSize) });
  if (debounced.trim()) q.set("q", debounced.trim());
  if (from) q.set("date_from", from);
  if (to) q.set("date_to", to);
  const url = `${SIMPLE_API}/purchases?${q.toString()}`;

  useEffect(() => {
    let active = true;
    api.get<ListResponse>(url)
      .then((r) => { if (active) { setData(r); setError(""); } })
      .catch((err: unknown) => active && setError(errorMessage(err, "Unable to load purchases.")));
    return () => { active = false; };
  }, [url, refreshKey, retry]);

  return (
    <Card>
      <CardHeader icon={ShoppingCart} title="Recorded purchases" subtitle={data ? `${data.total} purchase${data.total === 1 ? "" : "s"}` : undefined} />
      <div className="flex flex-col gap-3 border-t border-slate-100 p-4 sm:flex-row sm:items-center">
        <SearchInput label="Search by invoice number" placeholder="Invoice number" value={search}
          onChange={(v) => { setSearch(v); setPage(1); }} className="sm:max-w-xs" />
        <div className="flex flex-wrap items-center gap-2 text-sm text-slate-500">
          <label htmlFor="pur-from">From</label>
          <div className="w-40 shrink-0"><TextInput id="pur-from" type="date" value={from} onChange={(e) => { setFrom(e.target.value); setPage(1); }} /></div>
          <label htmlFor="pur-to">to</label>
          <div className="w-40 shrink-0"><TextInput id="pur-to" type="date" value={to} onChange={(e) => { setTo(e.target.value); setPage(1); }} /></div>
        </div>
      </div>
      {error ? <ErrorState className="m-4" message={error} onRetry={() => setRetry((r) => r + 1)} />
        : !data ? <div className="p-4"><TableSkeleton rows={4} columns={5} /></div>
        : data.items.length === 0 ? <EmptyState compact icon={ShoppingCart} title="No purchases found" className="m-4" />
        : (
          <>
            <Table minWidth="720px">
              <THead>
                <TR><TH><span className="sr-only">Expand</span></TH><TH>Date</TH><TH>Invoice</TH><TH>Supplier</TH><TH align="right">Items</TH><TH align="right">Total</TH></TR>
              </THead>
              <TBody>
                {data.items.map((p) => (
                  <Fragment key={p.id}>
                    <TR>
                      <TD className="w-10">
                        <IconButton size="sm" icon={open === p.id ? <ChevronDown size={15} /> : <ChevronRight size={15} />}
                          label={`${open === p.id ? "Hide" : "Show"} items of ${p.invoice_number}`} onClick={() => setOpen(open === p.id ? null : p.id)} />
                      </TD>
                      <TD>{formatDay(p.purchase_date)}</TD>
                      <TD className="font-medium text-slate-900">{p.invoice_number}</TD>
                      <TD>{p.supplier_name ?? "—"}</TD>
                      <TD align="right">{p.lines.length}</TD>
                      <TD align="right" className="font-medium tabular-nums">{rupees(p.total)}</TD>
                    </TR>
                    {open === p.id && (
                      <tr>
                        <td colSpan={6} className="bg-slate-50/70 px-4 py-3">
                          <ul className="divide-y divide-slate-200/70 text-sm">
                            {p.lines.map((l, i) => (
                              <li key={i} className="flex flex-wrap items-center justify-between gap-2 py-2">
                                <span className="flex items-center gap-2"><ItemAvatar name={l.item_name} size="sm" />{l.item_name}</span>
                                <span className="text-slate-600 tabular-nums">
                                  {plainQty(l.quantity)} {l.unit} × {rupees(l.unit_rate)}
                                  {l.expiry_date && <span className="ml-3 text-xs text-slate-500">expires {formatDay(l.expiry_date)}</span>}
                                  <span className="ml-3 font-medium text-slate-900">{rupees(l.line_total)}</span>
                                </span>
                              </li>
                            ))}
                          </ul>
                          {p.notes && <p className="mt-2 text-xs text-slate-500">Notes: {p.notes}</p>}
                        </td>
                      </tr>
                    )}
                  </Fragment>
                ))}
              </TBody>
            </Table>
            <div className="border-t border-slate-100 p-3">
              <Pagination page={page} pageCount={Math.max(1, Math.ceil(data.total / pageSize))} total={data.total} pageSize={pageSize}
                onPageChange={setPage} noun="purchases" pageSizeOptions={[20, 50, 100]} onPageSizeChange={(s) => { setPageSize(s); setPage(1); }} />
            </div>
          </>
        )}
    </Card>
  );
}
