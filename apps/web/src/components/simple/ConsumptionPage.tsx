"use client";

import { Fragment, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ChevronDown, CookingPot, ListPlus, Pencil, Trash2, UtensilsCrossed } from "lucide-react";

import { api } from "@/lib/api/client";
import { errorMessage, formatDay } from "@/lib/payments";
import {
  CONSUMPTION_MEALS, SIMPLE_API, availableForEdit, can, consumptionMealLabel, plainQty, todayISO, type ConsumptionMeal,
  type SimpleItem,
} from "@/lib/simple";
import { useAuthorization } from "@/components/layout/AuthorizationContext";
import ItemAvatar from "@/components/simple/ItemAvatar";
import Alert from "@/components/ui/Alert";
import Badge from "@/components/ui/Badge";
import Button from "@/components/ui/Button";
import { Field, TextInput } from "@/components/ui/Field";
import IconButton from "@/components/ui/IconButton";
import Modal from "@/components/ui/Modal";
import PageHeader from "@/components/ui/PageHeader";
import SearchInput from "@/components/ui/SearchInput";
import SearchSelect from "@/components/ui/SearchSelect";
import SegmentedControl from "@/components/ui/SegmentedControl";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/ui/States";
import { useToast } from "@/components/ui/Toast";
import { cn } from "@/components/ui/cn";

type Mode = "single" | "bulk";
type Line = { item_id: number; item_name: string; quantity: string; unit: string };
type Record_ = { id: number; number: string; date: string; type: string | null; menu_id: number | null; food: string | null;
  reference: string | null; notes: string | null; recorded_by: string | null; lines: Line[] };
type Listing = { items: Record_[]; can_edit?: boolean; can_delete?: boolean };
type Food = { id: number; name: string; on_menu: boolean };

/** Thousandths, so "2.5" and "2.500" compare equal without float drift. */
const milli = (v: string | number) => Math.round(Number(v) * 1000);

function quantityProblem(value: string, stock: string): string | null {
  if (!value.trim()) return null;
  const n = Number(value);
  if (!Number.isFinite(n) || n <= 0) return "Enter a quantity above 0.";
  if (!/^\d*\.?\d{0,3}$/.test(value.trim())) return "Use at most 3 decimal places.";
  if (milli(value) > milli(stock)) return `More than the ${plainQty(stock)} available.`;
  return null;
}

/**
 * Inventory > Consumption (redesigned 7 Dec 2026): the records as a table
 * with their meal or time and the food they were for, each expandable to its
 * ingredients, with Edit and Delete. A saved record is never rewritten: the
 * API reverses it and posts the corrected one, so stock always agrees with
 * the ledger. Delete is for Admins and Kitchen Managers and asks for a reason.
 */
export default function ConsumptionPage({ mode: initialMode = null }: { mode?: Mode | null }) {
  const { role, permissions } = useAuthorization();
  const canRecord = can(role, permissions, "consumption.create", "consumption.update");
  const canReadList = can(role, permissions, "consumption.read");
  const [open, setOpen] = useState<Mode | null>(initialMode);
  const [editing, setEditing] = useState<Record_ | null>(null);
  const [listKey, setListKey] = useState(0);
  const refresh = () => setListKey((k) => k + 1);

  return (
    <div className="space-y-6 pb-6">
      <PageHeader eyebrow="Inventory" icon={CookingPot} title="Consumption"
        description="Food taken from stock, with the meal or time and the dish it was for. Record one item or several at once."
        actions={canRecord ? (
          <div className="flex flex-wrap gap-2" role="group" aria-label="Record consumption">
            <Button variant="secondary" icon={<CookingPot size={15} aria-hidden />} onClick={() => setOpen("single")}>Single Item Consumption</Button>
            <Button icon={<ListPlus size={15} aria-hidden />} onClick={() => setOpen("bulk")}>Bulk Consumption</Button>
          </div>
        ) : undefined} />
      {!canRecord && <Alert tone="warning">Recording consumption needs the consumption create and update permissions. Ask your Admin.</Alert>}
      {canReadList ? <ConsumptionRecords refreshKey={listKey} onEdit={setEditing} onChanged={refresh} />
        : <Alert tone="info">Saved consumption is listed for users with consumption read access.</Alert>}
      {canRecord && open && (
        <ConsumptionModal key={open} mode={open} onClose={() => setOpen(null)} onSaved={() => { setOpen(null); refresh(); }} />
      )}
      {editing && (
        <ConsumptionModal key={`edit-${editing.id}`} mode="bulk" editing={editing} onClose={() => setEditing(null)}
          onSaved={() => { setEditing(null); refresh(); }} />
      )}
    </div>
  );
}

function ConsumptionModal({ mode, editing, onClose, onSaved }: {
  mode: Mode; editing?: Record_; onClose: () => void; onSaved: () => void;
}) {
  const toast = useToast();
  const used = useMemo(() => new Map((editing?.lines ?? []).map((l) => [String(l.item_id), l.quantity])), [editing]);
  const [items, setItems] = useState<SimpleItem[] | null>(null);
  const [loadError, setLoadError] = useState("");
  const [date, setDate] = useState(editing?.date ?? todayISO());
  const [type, setType] = useState<ConsumptionMeal>((editing?.type as ConsumptionMeal | null) ?? "LUNCH");
  const [foodId, setFoodId] = useState(editing?.menu_id ? String(editing.menu_id) : "");
  const [foods, setFoods] = useState<Food[]>([]);
  const [reference, setReference] = useState(editing?.reference ?? "");
  const [notes, setNotes] = useState(editing?.notes ?? "");
  const [itemId, setItemId] = useState("");
  const [quantity, setQuantity] = useState("");
  const [bulk, setBulk] = useState<Record<number, string>>(() =>
    Object.fromEntries((editing?.lines ?? []).map((l) => [l.item_id, plainQty(l.quantity)])));
  const [search, setSearch] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const submitting = useRef(false);

  const [itemsKey, setItemsKey] = useState(0);
  const loadItems = useCallback(() => setItemsKey((k) => k + 1), []);
  useEffect(() => {
    let active = true;
    // An edit also lists the record's own items, even if none is left in stock now.
    api.get<{ items: SimpleItem[] }>(`${SIMPLE_API}/items?status=active${editing ? "" : "&in_stock=true"}`)
      .then((r) => {
        if (!active) return;
        const list = editing
          ? r.items.filter((i) => Number(i.stock) > 0 || used.has(String(i.id))).map((i) => ({ ...i, stock: availableForEdit(i.stock, used.get(String(i.id))) }))
          : r.items;
        setItems(list); setLoadError("");
      })
      .catch((err: unknown) => active && setLoadError(errorMessage(err, "Unable to load the items in stock.")));
    return () => { active = false; };
  }, [itemsKey, editing, used]);

  useEffect(() => {
    let active = true;
    const q = date ? `?on=${date}&meal=${type}` : "";
    api.get<{ items: Food[] }>(`${SIMPLE_API}/consumption/foods${q}`)
      .then((r) => active && setFoods(r.items))
      .catch(() => active && setFoods([]));
    return () => { active = false; };
  }, [date, type]);

  const byId = useMemo(() => new Map((items ?? []).map((i) => [String(i.id), i])), [items]);
  const selected = byId.get(itemId);
  const singleProblem = selected ? quantityProblem(quantity, selected.stock) : null;
  const options = useMemo(() => (items ?? []).map((i) => ({ value: String(i.id), label: `${i.emoji ? `${i.emoji} ` : ""}${i.name}`,
    detail: `${plainQty(i.stock)} ${i.unit_symbol ?? ""} available` })), [items]);
  const foodOptions = useMemo(() => foods.map((f) => ({ value: String(f.id), label: f.name,
    detail: f.on_menu ? "On this meal's menu" : undefined })), [foods]);
  const shown = useMemo(() => {
    const needle = search.trim().toLowerCase();
    return (items ?? []).filter((i) => !needle || i.name.toLowerCase().includes(needle) || (i.category_name ?? "").toLowerCase().includes(needle));
  }, [items, search]);
  const bulkLines = Object.entries(bulk).filter(([, v]) => v.trim() !== "" && Number(v) !== 0);
  const bulkProblems = bulkLines.filter(([id, v]) => { const i = byId.get(id); return !i || quantityProblem(v, i.stock); });

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (submitting.current) return;                       // no double submission
    setError("");
    if (!date) { setError("Choose the date."); return; }
    if (date > todayISO()) { setError("The date cannot be in the future."); return; }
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
    const body = { consumption_date: date, consumption_type: type, menu_id: foodId ? Number(foodId) : null,
      reference: reference.trim() || null, notes: notes.trim() || null, lines };
    submitting.current = true;
    setBusy(true);
    try {
      if (editing) {
        const saved = await api.put<{ number: string; replaces: string }>(`${SIMPLE_API}/consumption/${editing.id}`, body);
        toast.success(`Consumption updated. ${saved.replaces} was replaced by ${saved.number}; stock was adjusted.`);
      } else {
        const saved = await api.post<{ id: number; number: string; lines: number }>(`${SIMPLE_API}/consumption`, body);
        toast.success(`Consumption ${saved.number} recorded: ${saved.lines} item${saved.lines === 1 ? "" : "s"} taken out of stock.`);
      }
      onSaved();                                          // closes the modal; its state is discarded
    } catch (err: unknown) {
      setError(errorMessage(err, editing ? "Unable to save the changes." : "Unable to record the consumption."));
      loadItems();                                        // stock may have changed meanwhile
    } finally {
      submitting.current = false;
      setBusy(false);
    }
  }

  return (
    <Modal open onClose={onClose} dismissible={!busy} size={mode === "bulk" ? "xl" : "lg"}
      title={editing ? `Edit consumption ${editing.number}` : mode === "single" ? "Single Item Consumption" : "Bulk Consumption"}
      description={editing ? "Change the meal, food, date or quantities. The original record's stock comes back and the corrected record is posted."
        : mode === "single" ? "One item taken from stock for a meal." : "Several items used for a meal. Only items in stock are listed."}>
        <form onSubmit={submit} noValidate className="space-y-5">
          {error && <Alert tone="error">{error}</Alert>}
          <div className="space-y-1.5">
            <p className="text-sm font-medium text-slate-700">Meal or time <span className="text-red-600">*</span></p>
            <div className="overflow-x-auto"><SegmentedControl<ConsumptionMeal> label="Meal or time" value={type} onChange={setType} options={CONSUMPTION_MEALS} /></div>
          </div>
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <Field label="Date" required>
              {({ id }) => <TextInput id={id} type="date" required max={todayISO()} value={date} onChange={(e) => setDate(e.target.value)} />}
            </Field>
            <Field label="Food" hint={foods.some((f) => f.on_menu) ? "Dishes on this meal's menu are listed first." : "From Menu Items. Optional."}>
              {({ id, describedBy }) => <SearchSelect id={id} value={foodId} onChange={setFoodId} options={foodOptions}
                emptyLabel="No food assigned" placeholder="Choose a dish…" noun="dishes" aria-describedby={describedBy} />}
            </Field>
            <Field label="Reference" hint="e.g. a requisition or event name">
              {({ id, describedBy }) => <TextInput id={id} aria-describedby={describedBy} maxLength={100} value={reference} onChange={(e) => setReference(e.target.value)} />}
            </Field>
            <Field label="Notes" hint={type === "OTHER" ? "Say what the time or occasion was." : undefined}>
              {({ id, describedBy }) => <TextInput id={id} aria-describedby={describedBy} maxLength={500} value={notes} onChange={(e) => setNotes(e.target.value)} />}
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
                  <SearchInput label="Search items" placeholder="Search items" value={search} onChange={setSearch} className="sm:max-w-xs" />
                  <p className="text-sm text-slate-500">{bulkLines.length} item{bulkLines.length === 1 ? "" : "s"} entered</p>
                </div>
                <ul className="max-h-[22rem] divide-y divide-slate-100 overflow-y-auto rounded-xl border border-slate-200">
                  {shown.length === 0 && <li className="p-4 text-sm text-slate-500">No items match the search.</li>}
                  {shown.map((i) => {
                    const value = bulk[i.id] ?? "";
                    const problem = quantityProblem(value, i.stock);
                    return (
                      <li key={i.id} className={cn("flex flex-wrap items-center gap-3 px-3 py-2.5", value && !problem && "bg-brand-50/40")}>
                        <ItemAvatar id={i.id} emoji={i.emoji} photo={i.photo} name={i.name} />
                        <div className="min-w-0 flex-1">
                          <p className="truncate font-medium text-slate-900">{i.name}</p>
                          <p className="text-xs text-slate-500">{plainQty(i.stock)} {i.unit_symbol} available{i.category_name ? ` · ${i.category_name}` : ""}</p>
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
            <Button variant="secondary" onClick={onClose} disabled={busy}>Cancel</Button>
            <Button type="submit" loading={busy} disabled={busy || !items?.length || (mode === "bulk" && (!bulkLines.length || bulkProblems.length > 0))}>
              {editing ? "Save changes"
                : mode === "bulk" && bulkLines.length ? `Record Consumption (${bulkLines.length} item${bulkLines.length === 1 ? "" : "s"})` : "Record Consumption"}
            </Button>
          </div>
        </form>
    </Modal>
  );
}

function ConsumptionRecords({ refreshKey, onEdit, onChanged }: {
  refreshKey: number; onEdit: (r: Record_) => void; onChanged: () => void;
}) {
  const toast = useToast();
  const [data, setData] = useState<Listing | null>(null);
  const [error, setError] = useState("");
  const [meal, setMeal] = useState<"" | ConsumptionMeal>("");
  const [search, setSearch] = useState("");
  const [openId, setOpenId] = useState<number | null>(null);
  const [removing, setRemoving] = useState<Record_ | null>(null);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [removeError, setRemoveError] = useState("");

  useEffect(() => {
    let active = true;
    api.get<Listing>(`${SIMPLE_API}/consumption?limit=100`)
      .then((r) => { if (active) { setData(r); setError(""); } })
      .catch((err: unknown) => active && setError(errorMessage(err, "Unable to load consumption records.")));
    return () => { active = false; };
  }, [refreshKey]);

  const rows = useMemo(() => {
    const needle = search.trim().toLowerCase();
    return (data?.items ?? []).filter((r) => (!meal || r.type === meal) && (!needle
      || [r.number, r.food, r.reference, r.notes, ...r.lines.map((l) => l.item_name)].some((v) => v?.toLowerCase().includes(needle))));
  }, [data, meal, search]);

  async function remove() {
    if (!removing) return;
    if (reason.trim().length < 3) { setRemoveError("Give a short reason (at least 3 characters)."); return; }
    setBusy(true);
    try {
      await api.post(`${SIMPLE_API}/consumption/${removing.id}/remove`, { reason: reason.trim() });
      toast.success(`Consumption ${removing.number} deleted. Its stock was returned.`);
      setRemoving(null);
      onChanged();
    } catch (err: unknown) {
      setRemoveError(errorMessage(err, "Unable to delete this record."));
    } finally {
      setBusy(false);
    }
  }

  const canEdit = Boolean(data?.can_edit);
  const canDelete = Boolean(data?.can_delete);

  return (
    <section className="overflow-hidden rounded-2xl border border-slate-200/80 bg-white shadow-xs" data-consumption-records>
      <div className="flex flex-col gap-3 border-b border-slate-100 px-4 py-3 lg:flex-row lg:items-center lg:justify-between">
        <div>
          <h2 className="text-[15px] font-semibold text-slate-900">Consumption records</h2>
          <p className="text-xs text-slate-500">Newest first. Select a row to see its ingredients.</p>
        </div>
        <div className="flex flex-col gap-2 sm:flex-row sm:items-center">
          <div className="overflow-x-auto">
            <SegmentedControl<"" | ConsumptionMeal> label="Meal or time" value={meal} onChange={setMeal}
              options={[{ value: "", label: "All" }, ...CONSUMPTION_MEALS]} />
          </div>
          <SearchInput label="Search records" value={search} onChange={setSearch} placeholder="Item, dish or reference" className="sm:w-56" />
        </div>
      </div>
      {error ? <ErrorState className="m-4" message={error} onRetry={onChanged} />
        : data === null ? <div className="p-4"><TableSkeleton rows={4} columns={6} /></div>
        : rows.length === 0 ? (
          <EmptyState compact className="m-4" icon={CookingPot} title={data.items.length ? "No records match" : "Nothing recorded yet"}
            description={data.items.length ? "Change the meal filter or the search." : "Record consumption with the buttons above."} />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[760px] text-left text-[13px]">
              <thead className="bg-slate-50/80 text-xs text-slate-500">
                <tr>
                  <th scope="col" className="px-4 py-2.5 font-medium">Date</th>
                  <th scope="col" className="px-4 py-2.5 font-medium">Meal or time</th>
                  <th scope="col" className="px-4 py-2.5 font-medium">Food</th>
                  <th scope="col" className="px-4 py-2.5 font-medium">Ingredients</th>
                  <th scope="col" className="px-4 py-2.5 font-medium">Recorded by</th>
                  <th scope="col" className="px-4 py-2.5 text-right font-medium">{canEdit || canDelete ? "Actions" : <span className="sr-only">Details</span>}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {rows.map((r) => {
                  const expanded = openId === r.id;
                  return (
                    <Fragment key={r.id}>
                      <tr className={cn("text-slate-700", expanded ? "bg-slate-50/70" : "hover:bg-slate-50/60")} data-consumption-row={r.number}>
                        <td className="px-4 py-3 align-top">
                          <button type="button" onClick={() => setOpenId(expanded ? null : r.id)} aria-expanded={expanded}
                            className="flex items-center gap-2 text-left font-medium text-slate-900">
                            <ChevronDown size={14} aria-hidden className={cn("text-slate-400 transition-transform", expanded && "rotate-180")} />
                            <span>{formatDay(r.date)}<span className="block text-[11px] font-normal text-slate-500">{r.number}</span></span>
                          </button>
                        </td>
                        <td className="px-4 py-3 align-top"><Badge tone={r.type === "OTHER" ? "neutral" : "brand"}>{consumptionMealLabel(r.type)}</Badge></td>
                        <td className="px-4 py-3 align-top">
                          {r.food ? <span className="inline-flex items-center gap-1.5 text-slate-800"><UtensilsCrossed size={13} aria-hidden className="text-slate-400" />{r.food}</span>
                            : <span className="text-slate-400">Not assigned</span>}
                        </td>
                        <td className="max-w-[18rem] px-4 py-3 align-top">
                          <span className="line-clamp-2">{r.lines.map((l) => `${l.item_name} ${plainQty(l.quantity)} ${l.unit}`).join(", ")}</span>
                        </td>
                        <td className="px-4 py-3 align-top text-slate-600">{r.recorded_by ?? "—"}</td>
                        <td className="px-4 py-2 text-right align-top whitespace-nowrap">
                          {canEdit && <IconButton label={`Edit ${r.number}`} icon={<Pencil size={14} aria-hidden />} onClick={() => onEdit(r)} />}
                          {canDelete && <IconButton label={`Delete ${r.number}`} icon={<Trash2 size={14} aria-hidden />}
                            className="text-red-700 hover:bg-red-50" onClick={() => { setRemoving(r); setReason(""); setRemoveError(""); }} />}
                        </td>
                      </tr>
                      {expanded && (
                        <tr className="bg-slate-50/70">
                          <td colSpan={6} className="px-4 pb-4">
                            <div className="grid gap-4 rounded-xl border border-slate-200 bg-white p-4 md:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
                              <table className="w-full text-[13px]" aria-label={`Ingredients of ${r.number}`}>
                                <thead className="text-xs text-slate-500"><tr><th className="pb-1.5 text-left font-medium">Ingredient</th><th className="pb-1.5 text-right font-medium">Quantity</th></tr></thead>
                                <tbody className="divide-y divide-slate-100">
                                  {r.lines.map((l) => (
                                    <tr key={l.item_id}><td className="py-1.5 text-slate-800">{l.item_name}</td>
                                      <td className="py-1.5 text-right tabular-nums">{plainQty(l.quantity)} {l.unit}</td></tr>
                                  ))}
                                </tbody>
                              </table>
                              <dl className="space-y-2 text-[13px]">
                                <div><dt className="text-xs text-slate-500">Meal or time</dt><dd className="text-slate-800">{consumptionMealLabel(r.type)}</dd></div>
                                <div><dt className="text-xs text-slate-500">Food</dt><dd className="text-slate-800">{r.food ?? "Not assigned"}</dd></div>
                                {r.reference && <div><dt className="text-xs text-slate-500">Reference</dt><dd className="text-slate-800">{r.reference}</dd></div>}
                                {r.notes && <div><dt className="text-xs text-slate-500">Notes</dt><dd className="text-slate-800">{r.notes}</dd></div>}
                              </dl>
                            </div>
                          </td>
                        </tr>
                      )}
                    </Fragment>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}

      <Modal open={removing !== null} onClose={() => !busy && setRemoving(null)} size="sm" dismissible={!busy}
        title={removing ? `Delete consumption ${removing.number}?` : "Delete consumption"}
        description="Its ingredients go back into stock and the record leaves this list. It stays in the stock movements and the audit log."
        footer={<><Button variant="secondary" onClick={() => setRemoving(null)} disabled={busy}>Cancel</Button>
          <Button variant="danger" loading={busy} onClick={remove}>Delete</Button></>}>
        <Field label="Reason" required error={removeError || undefined}>
          {({ id, describedBy }) => <TextInput id={id} aria-describedby={describedBy} value={reason} maxLength={300}
            onChange={(e) => setReason(e.target.value)} placeholder="e.g. Entered twice" />}
        </Field>
      </Modal>
    </section>
  );
}
