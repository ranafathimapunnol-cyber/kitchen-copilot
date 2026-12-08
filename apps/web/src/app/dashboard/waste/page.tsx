"use client";

import { useEffect, useMemo, useState } from "react";
import { Pencil, Plus, Trash2 } from "lucide-react";

import { api } from "@/lib/api/client";
import { errorMessage, formatDay } from "@/lib/payments";
import { INVENTORY_API, WASTE_REASONS, titleCase, type WasteRow } from "@/lib/ops";
import { SIMPLE_API, availableForEdit, can, plainQty, rupees, todayISO, type SimpleItem } from "@/lib/simple";
import { useAuthorization } from "@/components/layout/AuthorizationContext";
import Alert from "@/components/ui/Alert";
import Badge from "@/components/ui/Badge";
import Button from "@/components/ui/Button";
import { Card, CardHeader } from "@/components/ui/Card";
import { Field, SelectInput, TextArea, TextInput } from "@/components/ui/Field";
import IconButton from "@/components/ui/IconButton";
import Modal from "@/components/ui/Modal";
import PageHeader from "@/components/ui/PageHeader";
import Pagination from "@/components/ui/Pagination";
import SearchSelect from "@/components/ui/SearchSelect";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/ui/States";
import { TBody, TD, TH, THead, TR, Table } from "@/components/ui/Table";
import { useToast } from "@/components/ui/Toast";

type ListResponse = { items: WasteRow[]; total: number; page: number; page_size: number; can_edit?: boolean; can_delete?: boolean };
const PAGE_SIZE = 20;

export default function WastePage() {
  const { role, permissions } = useAuthorization();
  const canRecord = can(role, permissions, "waste_tracking.create");
  const [open, setOpen] = useState(false);
  const [reloadKey, setReloadKey] = useState(0);
  const [data, setData] = useState<ListResponse | null>(null);
  const [error, setError] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [page, setPage] = useState(1);
  const [editing, setEditing] = useState<WasteRow | null>(null);
  const [removing, setRemoving] = useState<WasteRow | null>(null);

  const q = new URLSearchParams({ page: String(page), page_size: String(PAGE_SIZE) });
  if (from) q.set("date_from", from);
  if (to) q.set("date_to", to);
  const url = `${INVENTORY_API}/waste?${q.toString()}`;

  useEffect(() => {
    let active = true;
    api.get<ListResponse>(url)
      .then((r) => { if (active) { setData(r); setError(""); } })
      .catch((err: unknown) => active && setError(errorMessage(err, "Unable to load waste records.")));
    return () => { active = false; };
  }, [url, reloadKey]);

  const totalCost = (data?.items ?? []).reduce((sum, w) => sum + Number(w.estimated_cost), 0);

  return (
    <div className="space-y-6 pb-6">
      <PageHeader eyebrow="Inventory" icon={Trash2} title="Waste"
        description="Stock that was thrown away. Recording waste takes it out of stock and adds a line to the ledger."
        actions={canRecord && !open ? (
          <Button icon={<Plus size={16} aria-hidden />} onClick={() => setOpen(true)}>Record Waste</Button>
        ) : undefined} />

      {canRecord && open && (
        <WasteForm onCancel={() => setOpen(false)} onSaved={() => { setOpen(false); setPage(1); setReloadKey((k) => k + 1); }} />
      )}

      <Card>
        <CardHeader icon={Trash2} title="Waste records"
          subtitle={data ? `${data.total} record${data.total === 1 ? "" : "s"}${data.items.length ? ` · ${rupees(totalCost)} on this page` : ""}` : undefined} />
        <div className="flex flex-wrap items-center gap-2 border-t border-slate-100 p-4 text-sm text-slate-500">
          <label htmlFor="waste-from">From</label>
          <div className="w-40 shrink-0"><TextInput id="waste-from" type="date" value={from} onChange={(e) => { setFrom(e.target.value); setPage(1); }} /></div>
          <label htmlFor="waste-to">to</label>
          <div className="w-40 shrink-0"><TextInput id="waste-to" type="date" value={to} onChange={(e) => { setTo(e.target.value); setPage(1); }} /></div>
        </div>
        {error ? <ErrorState className="m-4" message={error} onRetry={() => setReloadKey((k) => k + 1)} />
          : !data ? <div className="p-4"><TableSkeleton rows={4} columns={6} /></div>
          : data.items.length === 0 ? (
            <EmptyState compact className="m-4" icon={Trash2} title="No waste recorded"
              description={from || to ? "Nothing in these dates." : "Recorded waste appears here."} />
          ) : (
            <>
              <Table minWidth="860px">
                <THead>
                  <TR><TH>Date</TH><TH>Item</TH><TH align="right">Quantity</TH><TH>Reason</TH><TH>Notes</TH><TH>Recorded by</TH><TH align="right">Est. cost</TH>
                    {(data.can_edit || data.can_delete) && <TH align="right">Actions</TH>}</TR>
                </THead>
                <TBody>
                  {data.items.map((w) => (
                    <TR key={w.id}>
                      <TD>{formatDay(w.date)}</TD>
                      <TD className="font-medium text-slate-900">{w.item_name}</TD>
                      <TD align="right" className="tabular-nums">{plainQty(w.quantity)} {w.unit}</TD>
                      <TD><Badge tone={w.reason === "EXPIRED" || w.reason === "SPOILED" ? "warning" : "neutral"}>{titleCase(w.reason)}</Badge></TD>
                      <TD className="max-w-xs truncate text-slate-600" title={w.notes ?? undefined}>{w.notes ?? "—"}</TD>
                      <TD className="text-slate-600">{w.recorded_by ?? "—"}</TD>
                      <TD align="right" className="tabular-nums">{rupees(w.estimated_cost)}</TD>
                      {(data.can_edit || data.can_delete) && (
                        <TD align="right" className="whitespace-nowrap">
                          {data.can_edit && <IconButton label={`Edit waste of ${w.item_name}`} icon={<Pencil size={14} aria-hidden />} onClick={() => setEditing(w)} />}
                          {data.can_delete && <IconButton label={`Delete waste of ${w.item_name}`} icon={<Trash2 size={14} aria-hidden />}
                            className="text-red-700 hover:bg-red-50" onClick={() => setRemoving(w)} />}
                        </TD>
                      )}
                    </TR>
                  ))}
                </TBody>
              </Table>
              <div className="border-t border-slate-100 p-3">
                <Pagination page={page} pageCount={Math.max(1, Math.ceil(data.total / PAGE_SIZE))} total={data.total}
                  pageSize={PAGE_SIZE} onPageChange={setPage} noun="records" />
              </div>
            </>
          )}
      </Card>

      {editing && (
        <Modal open onClose={() => setEditing(null)} size="xl" title={`Edit waste: ${editing.item_name}`}
          description="Change the item, quantity, date, reason or notes. Stock taken out for the old entry comes back and the corrected quantity is taken out.">
          <WasteForm editing={editing} onCancel={() => setEditing(null)} onSaved={() => { setEditing(null); setReloadKey((k) => k + 1); }} />
        </Modal>
      )}
      {removing && <RemoveWaste row={removing} onClose={() => setRemoving(null)} onRemoved={() => { setRemoving(null); setReloadKey((k) => k + 1); }} />}
    </div>
  );
}

function RemoveWaste({ row, onClose, onRemoved }: { row: WasteRow; onClose: () => void; onRemoved: () => void }) {
  const toast = useToast();
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function remove() {
    if (reason.trim().length < 3) { setError("Give a short reason (at least 3 characters)."); return; }
    setBusy(true);
    try {
      const r = await api.post<{ stock_reversed: boolean }>(`${INVENTORY_API}/waste/${row.id}/remove`, { reason: reason.trim() });
      toast.success(`Waste entry deleted.${r.stock_reversed ? " Its stock was returned." : ""}`);
      onRemoved();
    } catch (err: unknown) {
      setError(errorMessage(err, "Unable to delete this entry."));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal open onClose={() => !busy && onClose()} size="sm" dismissible={!busy} title="Delete this waste entry?"
      description={`${plainQty(row.quantity)} ${row.unit} of ${row.item_name} on ${formatDay(row.date)}. The quantity goes back into stock; the audit log keeps a full copy of the entry.`}
      footer={<><Button variant="secondary" onClick={onClose} disabled={busy}>Cancel</Button>
        <Button variant="danger" loading={busy} onClick={remove}>Delete</Button></>}>
      <Field label="Reason" required error={error || undefined}>
        {({ id, describedBy }) => <TextInput id={id} aria-describedby={describedBy} value={reason} maxLength={300}
          onChange={(e) => setReason(e.target.value)} placeholder="e.g. Wrong item chosen" />}
      </Field>
    </Modal>
  );
}

function WasteForm({ editing, onCancel, onSaved }: { editing?: WasteRow; onCancel: () => void; onSaved: () => void }) {
  const toast = useToast();
  const [items, setItems] = useState<SimpleItem[] | null>(null);
  const [loadError, setLoadError] = useState("");
  const [itemId, setItemId] = useState(editing ? String(editing.item_id) : "");
  const [quantity, setQuantity] = useState(editing ? plainQty(editing.quantity) : "");
  const [date, setDate] = useState(editing?.date ?? todayISO());
  const [reason, setReason] = useState(editing?.reason ?? "SPOILED");
  const [notes, setNotes] = useState(editing?.notes ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    // An edit lists the entry's own item too; its old quantity comes back on saving.
    api.get<{ items: SimpleItem[] }>(`${SIMPLE_API}/items?status=active${editing ? "" : "&in_stock=true"}`)
      .then((r) => active && setItems(editing ? r.items.filter((i) => Number(i.stock) > 0 || i.id === editing.item_id)
        .map((i) => i.id === editing.item_id && editing.stock_posted ? { ...i, stock: availableForEdit(i.stock, editing.quantity) } : i) : r.items))
      .catch((err: unknown) => active && setLoadError(errorMessage(err, "Unable to load items in stock.")));
    return () => { active = false; };
  }, [editing]);

  const item = useMemo(() => (items ?? []).find((i) => String(i.id) === itemId), [items, itemId]);
  const options = useMemo(() => (items ?? []).map((i) => ({ value: String(i.id), label: `${i.emoji ? `${i.emoji} ` : ""}${i.name}`,
    detail: `${plainQty(i.stock)} ${i.unit_symbol ?? ""} in stock` })), [items]);
  const over = item && quantity && Math.round(Number(quantity) * 1000) > Math.round(Number(item.stock) * 1000);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setError("");
    if (!item) { setError("Choose the item."); return; }
    if (!(Number(quantity) > 0) || !/^\d*\.?\d{0,3}$/.test(quantity.trim())) { setError("Enter a quantity above 0, with at most 3 decimals."); return; }
    if (over) { setError(`Only ${plainQty(item.stock)} ${item.unit_symbol} in stock.`); return; }
    setBusy(true);
    try {
      const body = { item_id: item.id, quantity: quantity.trim(), waste_date: date, reason, notes: notes.trim() || null };
      const saved = editing ? await api.put<WasteRow>(`${INVENTORY_API}/waste/${editing.id}`, body)
        : await api.post<WasteRow>(`${INVENTORY_API}/waste`, body);
      toast.success(`Waste ${editing ? "updated" : "recorded"}: ${plainQty(saved.quantity)} ${saved.unit} of ${saved.item_name} (${rupees(saved.estimated_cost)}). Stock updated.`);
      onSaved();
    } catch (err: unknown) {
      setError(errorMessage(err, editing ? "Unable to save the changes." : "Unable to record the waste."));
    } finally {
      setBusy(false);
    }
  }

  const form = (
      <form onSubmit={submit} className={editing ? "space-y-4" : "space-y-4 border-t border-slate-100 p-4 sm:p-5"}>
        {loadError && <Alert tone="error">{loadError}</Alert>}
        {error && <Alert tone="error">{error}</Alert>}
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <Field label="Item" required className="sm:col-span-2">
            {({ id }) => <SearchSelect id={id} value={itemId} onChange={setItemId} options={options} required
              placeholder="Choose an item in stock…" noun="items" loading={items === null} />}
          </Field>
          <Field label={`Quantity${item?.unit_symbol ? ` (${item.unit_symbol})` : ""}`} required
            error={over ? `More than the ${plainQty(item!.stock)} in stock.` : undefined}
            hint={item ? `${plainQty(item.stock)} ${item.unit_symbol ?? ""} available` : undefined}>
            {({ id, describedBy }) => <TextInput id={id} aria-describedby={describedBy} aria-invalid={!!over} type="number" required
              min="0.001" step="0.001" inputMode="decimal" value={quantity} onChange={(e) => setQuantity(e.target.value)} />}
          </Field>
          <Field label="Unit">
            {({ id }) => <TextInput id={id} value={item?.unit_name ? `${item.unit_name} (${item.unit_symbol})` : ""} readOnly
              placeholder="From the item" className="bg-slate-50" />}
          </Field>
          <Field label="Date" required>
            {({ id }) => <TextInput id={id} type="date" required max={todayISO()} value={date} onChange={(e) => setDate(e.target.value)} />}
          </Field>
          <Field label="Waste reason" required>
            {({ id }) => (
              <SelectInput id={id} value={reason} onChange={(e) => setReason(e.target.value)}>
                {WASTE_REASONS.map((r) => <option key={r} value={r}>{titleCase(r)}</option>)}
              </SelectInput>
            )}
          </Field>
          <Field label="Description / notes" className="sm:col-span-2">
            {({ id }) => <TextArea id={id} rows={1} maxLength={500} value={notes} onChange={(e) => setNotes(e.target.value)} />}
          </Field>
        </div>
        <div className="flex justify-end gap-2 border-t border-slate-100 pt-4">
          <Button variant="secondary" onClick={onCancel} disabled={busy}>Cancel</Button>
          <Button type="submit" loading={busy} disabled={!!over}>{editing ? "Save changes" : "Record Waste"}</Button>
        </div>
      </form>
  );
  if (editing) return form;
  return (
    <Card>
      <CardHeader icon={Plus} iconTone="brand" title="Record Waste" subtitle="Only items in stock can be recorded." />
      {form}
    </Card>
  );
}
