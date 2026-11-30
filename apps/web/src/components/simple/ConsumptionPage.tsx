"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { CookingPot, ListPlus } from "lucide-react";

import { api } from "@/lib/api/client";
import { errorMessage, formatDay } from "@/lib/payments";
import { MEAL_TYPES, SIMPLE_API, can, mealLabel, plainQty, todayISO, type MealType, type SimpleItem } from "@/lib/simple";
import { useAuthorization } from "@/components/layout/AuthorizationContext";
import ItemAvatar from "@/components/simple/ItemAvatar";
import Alert from "@/components/ui/Alert";
import Button from "@/components/ui/Button";
import { Card, CardHeader } from "@/components/ui/Card";
import { Field, TextInput } from "@/components/ui/Field";
import PageHeader from "@/components/ui/PageHeader";
import SearchInput from "@/components/ui/SearchInput";
import SearchSelect from "@/components/ui/SearchSelect";
import SegmentedControl from "@/components/ui/SegmentedControl";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/ui/States";
import { useToast } from "@/components/ui/Toast";
import { cn } from "@/components/ui/cn";

type Mode = "single" | "bulk";
type Recent = { id: number; number: string; date: string; type: string | null; reference: string | null; notes: string | null;
  lines: { item_name: string; quantity: string; unit: string }[] };

/** Thousandths, so "2.5" and "2.500" compare equal without float drift. */
const milli = (v: string | number) => Math.round(Number(v) * 1000);

function quantityProblem(value: string, stock: string): string | null {
  if (!value.trim()) return null;
  const n = Number(value);
  if (!Number.isFinite(n) || n <= 0) return "Enter a quantity above 0.";
  if (!/^\d*\.?\d{0,3}$/.test(value.trim())) return "Use at most 3 decimal places.";
  if (milli(value) > milli(stock)) return `More than the ${plainQty(stock)} in stock.`;
  return null;
}

export default function ConsumptionPage({ mode }: { mode: Mode }) {
  const { role, permissions } = useAuthorization();
  const toast = useToast();
  const canRecord = can(role, permissions, "consumption.create", "consumption.update");
  const canReadList = can(role, permissions, "consumption.read");

  const [items, setItems] = useState<SimpleItem[] | null>(null);
  const [loadError, setLoadError] = useState("");
  const [date, setDate] = useState(todayISO());
  const [type, setType] = useState<MealType>("LUNCH");
  const [reference, setReference] = useState("");
  const [notes, setNotes] = useState("");
  const [itemId, setItemId] = useState("");
  const [quantity, setQuantity] = useState("");
  const [bulk, setBulk] = useState<Record<number, string>>({});
  const [search, setSearch] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [recentKey, setRecentKey] = useState(0);

  const [itemsKey, setItemsKey] = useState(0);
  const loadItems = useCallback(() => setItemsKey((k) => k + 1), []);
  useEffect(() => {
    let active = true;
    api.get<{ items: SimpleItem[] }>(`${SIMPLE_API}/items?status=active&in_stock=true`)
      .then((r) => { if (active) { setItems(r.items); setLoadError(""); } })
      .catch((err: unknown) => active && setLoadError(errorMessage(err, "Unable to load the items in stock.")));
    return () => { active = false; };
  }, [itemsKey]);

  const byId = useMemo(() => new Map((items ?? []).map((i) => [String(i.id), i])), [items]);
  const selected = byId.get(itemId);
  const singleProblem = selected ? quantityProblem(quantity, selected.stock) : null;
  const options = useMemo(() => (items ?? []).map((i) => ({ value: String(i.id), label: `${i.emoji ? `${i.emoji} ` : ""}${i.name}`,
    detail: `${plainQty(i.stock)} ${i.unit_symbol ?? ""} available` })), [items]);
  const shown = useMemo(() => {
    const needle = search.trim().toLowerCase();
    return (items ?? []).filter((i) => !needle || i.name.toLowerCase().includes(needle) || (i.category_name ?? "").toLowerCase().includes(needle));
  }, [items, search]);
  const bulkLines = Object.entries(bulk).filter(([, v]) => v.trim() !== "");
  const bulkProblems = bulkLines.filter(([id, v]) => { const i = byId.get(id); return !i || quantityProblem(v, i.stock); });

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setError("");
    let lines: { item_id: number; quantity: string }[];
    if (mode === "single") {
      if (!selected) { setError("Choose an item."); return; }
      if (!quantity.trim() || singleProblem) { setError(singleProblem ?? "Enter the quantity used."); return; }
      lines = [{ item_id: selected.id, quantity: quantity.trim() }];
    } else {
      if (!bulkLines.length) { setError("Enter a quantity for at least one item."); return; }
      if (bulkProblems.length) { setError("Correct the highlighted quantities first."); return; }
      lines = bulkLines.map(([id, v]) => ({ item_id: Number(id), quantity: v.trim() }));
    }
    setBusy(true);
    try {
      const saved = await api.post<{ id: number; number: string; lines: number }>(`${SIMPLE_API}/consumption`, {
        consumption_date: date, consumption_type: type, reference: reference.trim() || null, notes: notes.trim() || null, lines,
      });
      toast.success(`Consumption ${saved.number} recorded: ${saved.lines} item${saved.lines === 1 ? "" : "s"} taken out of stock.`);
      setItemId(""); setQuantity(""); setBulk({}); setReference(""); setNotes("");
      setRecentKey((k) => k + 1);
      loadItems();
    } catch (err: unknown) {
      setError(errorMessage(err, "Unable to record the consumption."));
      loadItems();
    } finally {
      setBusy(false);
    }
  }

  const header = (
    <PageHeader eyebrow="Consumption" icon={mode === "single" ? CookingPot : ListPlus}
      title={mode === "single" ? "Single item consumption" : "Bulk consumption"}
      description={mode === "single" ? "Record one item taken from stock for a meal." : "Record several items used for a meal in one go."}
      actions={<Link href={mode === "single" ? "/dashboard/consumption/bulk" : "/dashboard/consumption/single"}
        className="text-sm font-medium text-brand-700 hover:underline">{mode === "single" ? "Switch to bulk entry" : "Switch to single item"}</Link>} />
  );

  if (!canRecord) {
    return (
      <div className="space-y-6 pb-6">
        {header}
        <Alert tone="warning">Recording consumption needs the consumption create and update permissions. Ask your Admin.</Alert>
        {canReadList && <RecentConsumption refreshKey={recentKey} />}
      </div>
    );
  }

  return (
    <div className="space-y-6 pb-6">
      {header}
      <Card>
        <form onSubmit={submit} className="space-y-5 p-4 sm:p-5">
          {error && <Alert tone="error">{error}</Alert>}
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <Field label="Date" required>
              {({ id }) => <TextInput id={id} type="date" required max={todayISO()} value={date} onChange={(e) => setDate(e.target.value)} />}
            </Field>
            <div className="space-y-1.5">
              <p className="text-sm font-medium text-slate-700">Type <span className="text-red-600">*</span></p>
              <SegmentedControl<MealType> label="Meal type" value={type} onChange={setType} options={MEAL_TYPES} />
            </div>
            <Field label="Reference" hint="e.g. a requisition or event name">
              {({ id, describedBy }) => <TextInput id={id} aria-describedby={describedBy} maxLength={100} value={reference} onChange={(e) => setReference(e.target.value)} />}
            </Field>
            <Field label="Notes">
              {({ id }) => <TextInput id={id} maxLength={500} value={notes} onChange={(e) => setNotes(e.target.value)} />}
            </Field>
          </div>

          {loadError ? <ErrorState message={loadError} onRetry={loadItems} />
            : items === null ? <TableSkeleton rows={4} columns={4} />
            : items.length === 0 ? <EmptyState compact icon={CookingPot} title="Nothing in stock" description="Record a purchase first; only items with stock can be used." />
            : mode === "single" ? (
              <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
                <Field label="Item" required className="sm:col-span-2">
                  {({ id }) => <SearchSelect id={id} value={itemId} onChange={(v) => { setItemId(v); setError(""); }} options={options}
                    placeholder="Choose an item in stock…" noun="items" required />}
                </Field>
                <Field label={`Quantity${selected?.unit_symbol ? ` (${selected.unit_symbol})` : ""}`} required error={singleProblem ?? undefined}
                  hint={selected ? `${plainQty(selected.stock)} ${selected.unit_symbol ?? ""} available` : undefined}>
                  {({ id, describedBy }) => <TextInput id={id} aria-describedby={describedBy} aria-invalid={!!singleProblem} type="number" required
                    min="0.001" step="0.001" max={selected ? plainQty(selected.stock) : undefined} inputMode="decimal" value={quantity}
                    onChange={(e) => setQuantity(e.target.value)} />}
                </Field>
                {selected && (
                  <div className="flex items-end gap-3 pb-1">
                    <ItemAvatar id={selected.id} emoji={selected.emoji} photo={selected.photo} name={selected.name} />
                    <div className="text-sm"><p className="font-medium text-slate-900">{selected.name}</p><p className="text-slate-500">{selected.category_name}</p></div>
                  </div>
                )}
              </div>
            ) : (
              <div className="space-y-3">
                <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
                  <SearchInput label="Search items" placeholder="Search items in stock" value={search} onChange={setSearch} className="sm:max-w-xs" />
                  <p className="text-sm text-slate-500">{bulkLines.length} item{bulkLines.length === 1 ? "" : "s"} entered</p>
                </div>
                <ul className="divide-y divide-slate-100 rounded-xl border border-slate-200">
                  {shown.length === 0 && <li className="p-4 text-sm text-slate-500">No items in stock match the search.</li>}
                  {shown.map((i) => {
                    const value = bulk[i.id] ?? "";
                    const problem = quantityProblem(value, i.stock);
                    return (
                      <li key={i.id} className={cn("flex flex-wrap items-center gap-3 px-3 py-2.5", value && !problem && "bg-brand-50/40")}>
                        <ItemAvatar id={i.id} emoji={i.emoji} photo={i.photo} name={i.name} />
                        <div className="min-w-0 flex-1">
                          <p className="truncate font-medium text-slate-900">{i.name}</p>
                          <p className="text-xs text-slate-500">{plainQty(i.stock)} {i.unit_symbol} in stock{i.category_name ? ` · ${i.category_name}` : ""}</p>
                        </div>
                        <div className="w-36 text-right">
                          <div className="flex items-center gap-2">
                            <label className="sr-only" htmlFor={`qty-${i.id}`}>Quantity of {i.name}</label>
                            <TextInput id={`qty-${i.id}`} type="number" min="0" step="0.001" inputMode="decimal" placeholder="0"
                              aria-invalid={!!problem} className={cn("text-right", problem && "border-red-400")}
                              value={value} onChange={(e) => setBulk((b) => ({ ...b, [i.id]: e.target.value }))} />
                            <span className="w-10 text-left text-xs text-slate-500">{i.unit_symbol}</span>
                          </div>
                          {problem && <p className="mt-1 text-xs font-medium text-red-700">{problem}</p>}
                        </div>
                      </li>
                    );
                  })}
                </ul>
              </div>
            )}

          <div className="flex justify-end gap-2 border-t border-slate-100 pt-4">
            <Button type="submit" loading={busy} disabled={!items?.length || (mode === "bulk" && (!bulkLines.length || bulkProblems.length > 0))}>
              {mode === "bulk" && bulkLines.length ? `Record ${bulkLines.length} item${bulkLines.length === 1 ? "" : "s"}` : "Record consumption"}
            </Button>
          </div>
        </form>
      </Card>
      {canReadList && <RecentConsumption refreshKey={recentKey} />}
    </div>
  );
}

function RecentConsumption({ refreshKey }: { refreshKey: number }) {
  const [rows, setRows] = useState<Recent[] | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    api.get<{ items: Recent[] }>(`${SIMPLE_API}/consumption?limit=15`)
      .then((r) => { if (active) { setRows(r.items); setError(""); } })
      .catch((err: unknown) => active && setError(errorMessage(err, "Unable to load recent consumption.")));
    return () => { active = false; };
  }, [refreshKey]);

  return (
    <Card>
      <CardHeader icon={CookingPot} title="Recent consumption" subtitle="The latest confirmed entries, newest first." />
      <div className="border-t border-slate-100">
        {error ? <p className="p-4 text-sm text-red-700">{error}</p>
          : rows === null ? <div className="p-4"><TableSkeleton rows={3} columns={3} /></div>
          : rows.length === 0 ? <p className="p-4 text-sm text-slate-500">Nothing recorded yet.</p>
          : (
            <ul className="divide-y divide-slate-100">
              {rows.map((r) => (
                <li key={r.id} className="flex flex-col gap-1 px-4 py-3 sm:flex-row sm:items-start sm:justify-between">
                  <div>
                    <p className="text-sm font-medium text-slate-900">{formatDay(r.date)} · {mealLabel(r.type)}
                      <span className="ml-2 text-xs font-normal text-slate-500">{r.number}{r.reference ? ` · ${r.reference}` : ""}</span></p>
                    {r.notes && <p className="text-xs text-slate-500">{r.notes}</p>}
                  </div>
                  <p className="text-sm text-slate-600 sm:max-w-md sm:text-right">
                    {r.lines.map((l) => `${l.item_name} ${plainQty(l.quantity)} ${l.unit}`).join(", ")}
                  </p>
                </li>
              ))}
            </ul>
          )}
      </div>
    </Card>
  );
}
