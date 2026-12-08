"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { MapPin, Pencil, Phone, Plus, Trash2, Truck, User } from "lucide-react";

import { api } from "@/lib/api/client";
import { errorMessage, formatDay } from "@/lib/payments";
import { SIMPLE_API, can, rupees, type SimpleSupplier } from "@/lib/simple";
import { useAuthorization } from "@/components/layout/AuthorizationContext";
import Alert from "@/components/ui/Alert";
import Badge from "@/components/ui/Badge";
import Button from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { Field, SelectInput, TextArea, TextInput } from "@/components/ui/Field";
import ConfirmDialog from "@/components/ui/ConfirmDialog";
import IconButton from "@/components/ui/IconButton";
import Modal from "@/components/ui/Modal";
import PageHeader from "@/components/ui/PageHeader";
import SearchInput from "@/components/ui/SearchInput";
import SegmentedControl from "@/components/ui/SegmentedControl";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/ui/States";
import { TBody, TD, TH, THead, TR, Table } from "@/components/ui/Table";
import { useToast } from "@/components/ui/Toast";

type Status = "active" | "inactive" | "all";

export default function SupplierDirectoryPage() {
  const { role, permissions } = useAuthorization();
  const [rows, setRows] = useState<SimpleSupplier[] | null>(null);
  const [error, setError] = useState("");
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState<Status>("active");
  const [editing, setEditing] = useState<{ supplier: SimpleSupplier | null } | null>(null);
  const [deleting, setDeleting] = useState<SimpleSupplier | null>(null);
  const [deleteBusy, setDeleteBusy] = useState(false);
  const toast = useToast();

  async function confirmDelete() {
    if (!deleting) return;
    setDeleteBusy(true);
    try {
      await api.delete(`/api/inventory/suppliers/${deleting.id}`);
      toast.success(`${deleting.name} deleted.`);
      setDeleting(null);
      await load();
    } catch (err: unknown) {
      toast.error(errorMessage(err, "Unable to delete the supplier."));
      setDeleting(null);
    } finally {
      setDeleteBusy(false);
    }
  }

  const [reloadKey, setReloadKey] = useState(0);
  const load = useCallback(async () => { setReloadKey((k) => k + 1); }, []);
  useEffect(() => {
    let active = true;
    api.get<{ items: SimpleSupplier[] }>(`${SIMPLE_API}/suppliers?status=all`)
      .then((r) => { if (active) { setRows(r.items); setError(""); } })
      .catch((err: unknown) => active && setError(errorMessage(err, "Unable to load suppliers.")));
    return () => { active = false; };
  }, [reloadKey]);

  const shown = useMemo(() => {
    const needle = search.trim().toLowerCase();
    return (rows ?? []).filter((s) => (status === "all" || s.is_active === (status === "active")) &&
      (!needle || [s.name, s.contact_person, s.phone, s.city, s.state].some((v) => (v ?? "").toLowerCase().includes(needle))));
  }, [rows, search, status]);

  const canCreate = can(role, permissions, "inventory.create");
  const canUpdate = can(role, permissions, "inventory.update");
  const showMoney = (rows ?? []).some((s) => s.purchase_total !== undefined);

  return (
    <div className="space-y-6 pb-6">
      <PageHeader eyebrow="Inventory" icon={Truck} title="Suppliers"
        description="Who the kitchen buys from: contact person, number and address."
        actions={canCreate ? <Button icon={<Plus size={16} aria-hidden />} onClick={() => setEditing({ supplier: null })}>Add supplier</Button> : undefined} />

      <Card className="p-4">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <SearchInput label="Search suppliers" placeholder="Name, contact, number or city" value={search} onChange={setSearch} className="sm:max-w-sm" />
          <SegmentedControl<Status> label="Status" value={status} onChange={setStatus} options={[
            { value: "active", label: "Active", count: (rows ?? []).filter((s) => s.is_active).length },
            { value: "inactive", label: "Inactive", count: (rows ?? []).filter((s) => !s.is_active).length },
            { value: "all", label: "All" },
          ]} />
        </div>
      </Card>

      {error ? <ErrorState message={error} onRetry={() => void load()} />
        : rows === null ? <TableSkeleton rows={5} columns={6} />
        : shown.length === 0 ? (
          <EmptyState icon={Truck} title={rows.length ? "No suppliers match" : "No suppliers yet"}
            description={rows.length ? "Change the search or status." : "Add the shops and vendors you buy from."} />
        ) : (
          <Card className="overflow-hidden">
            <Table minWidth="820px">
              <THead>
                <TR>
                  <TH>Supplier</TH><TH>Contact</TH><TH>Location</TH>
                  {showMoney && <TH align="right">Purchases</TH>}
                  <TH>Status</TH>
                  {canUpdate && <TH align="right"><span className="sr-only">Actions</span></TH>}
                </TR>
              </THead>
              <TBody>
                {shown.map((s) => (
                  <TR key={s.id} muted={!s.is_active}>
                    <TD>
                      <p className="font-medium text-slate-900">{s.name}</p>
                      {s.address && <p className="max-w-xs truncate text-xs text-slate-500" title={s.address}>{s.address}</p>}
                    </TD>
                    <TD>
                      {s.contact_person && <p className="flex items-center gap-1.5"><User size={13} className="text-slate-400" aria-hidden />{s.contact_person}</p>}
                      {s.phone && <p className="flex items-center gap-1.5 text-slate-600 tabular-nums"><Phone size={13} className="text-slate-400" aria-hidden />{s.phone}</p>}
                      {!s.contact_person && !s.phone && <span className="text-slate-400">—</span>}
                    </TD>
                    <TD>
                      {s.city || s.state ? (
                        <p className="flex items-center gap-1.5"><MapPin size={13} className="text-slate-400" aria-hidden />{[s.city, s.state].filter(Boolean).join(", ")}</p>
                      ) : <span className="text-slate-400">—</span>}
                    </TD>
                    {showMoney && (
                      <TD align="right">
                        <p className="tabular-nums">{rupees(s.purchase_total)}</p>
                        <p className="text-xs text-slate-500">{s.purchase_count} bill{s.purchase_count === 1 ? "" : "s"}{s.last_purchase_date ? ` · last ${formatDay(s.last_purchase_date)}` : ""}</p>
                      </TD>
                    )}
                    <TD>{s.is_active ? <Badge tone="success">Active</Badge> : <Badge tone="neutral">Inactive</Badge>}</TD>
                    {canUpdate && (
                      <TD align="right">
                        <div className="flex justify-end gap-1">
                          <IconButton size="sm" icon={<Pencil size={15} />} label={`Edit ${s.name}`} onClick={() => setEditing({ supplier: s })} />
                          <IconButton size="sm" tone="danger" icon={<Trash2 size={15} />} label={`Delete ${s.name}`} onClick={() => setDeleting(s)} />
                        </div>
                      </TD>
                    )}
                  </TR>
                ))}
              </TBody>
            </Table>
          </Card>
        )}

      <ConfirmDialog open={!!deleting} tone="danger" title="Delete this supplier?" confirmLabel="Delete" busy={deleteBusy}
        description={deleting ? `${deleting.name} will be deleted. A supplier with purchases or other records cannot be deleted; set it to Inactive instead.` : ""}
        onConfirm={() => void confirmDelete()} onCancel={() => setDeleting(null)} />
      {editing && <SupplierModal key={editing.supplier?.id ?? "new"} supplier={editing.supplier} onClose={() => setEditing(null)} onSaved={load} />}
    </div>
  );
}

function SupplierModal({ supplier, onClose, onSaved }: { supplier: SimpleSupplier | null; onClose: () => void; onSaved: () => Promise<void> }) {
  const toast = useToast();
  const [form, setForm] = useState({
    name: supplier?.name ?? "", contact_person: supplier?.contact_person ?? "", phone: supplier?.phone ?? "",
    address: supplier?.address ?? "", city: supplier?.city ?? "", state: supplier?.state ?? "",
    is_active: supplier?.is_active ?? true,
  });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const set = (key: keyof typeof form) => (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) =>
    setForm((f) => ({ ...f, [key]: e.target.value }));

  async function save(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    const body = { ...form, name: form.name.trim(),
      ...Object.fromEntries((["contact_person", "phone", "address", "city", "state"] as const).map((k) => [k, form[k].trim() || null])) };
    try {
      const saved = supplier
        ? await api.put<SimpleSupplier>(`${SIMPLE_API}/suppliers/${supplier.id}`, body)
        : await api.post<SimpleSupplier>(`${SIMPLE_API}/suppliers`, body);
      await onSaved();
      toast.success(supplier ? `${saved.name} updated.` : `${saved.name} added.`);
      onClose();
    } catch (err: unknown) {
      setError(errorMessage(err, "Unable to save the supplier."));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal open onClose={onClose} dismissible={!busy} size="lg" title={supplier ? `Edit ${supplier.name}` : "Add supplier"}
      footer={<>
        <Button variant="secondary" onClick={onClose} disabled={busy}>Cancel</Button>
        <Button type="submit" form="supplier-form" loading={busy}>{supplier ? "Save changes" : "Add supplier"}</Button>
      </>}>
      <form id="supplier-form" onSubmit={save} className="space-y-4">
        {error && <Alert tone="error">{error}</Alert>}
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Supplier name" required className="sm:col-span-2">
            {({ id }) => <TextInput id={id} required minLength={2} maxLength={150} value={form.name} onChange={set("name")} data-autofocus />}
          </Field>
          <Field label="Contact person">
            {({ id }) => <TextInput id={id} maxLength={150} value={form.contact_person} onChange={set("contact_person")} />}
          </Field>
          <Field label="Contact number" hint="Digits, spaces, +, - and brackets.">
            {({ id, describedBy }) => <TextInput id={id} aria-describedby={describedBy} type="tel" maxLength={30} pattern="[0-9+()\- ]{6,30}"
              value={form.phone} onChange={set("phone")} />}
          </Field>
          <Field label="Address" className="sm:col-span-2">
            {({ id }) => <TextArea id={id} rows={2} maxLength={500} value={form.address} onChange={set("address")} />}
          </Field>
          <Field label="City">
            {({ id }) => <TextInput id={id} maxLength={100} value={form.city} onChange={set("city")} />}
          </Field>
          <Field label="State">
            {({ id }) => <TextInput id={id} maxLength={100} value={form.state} onChange={set("state")} />}
          </Field>
          <Field label="Status">
            {({ id }) => (
              <SelectInput id={id} value={form.is_active ? "1" : "0"} onChange={(e) => setForm((f) => ({ ...f, is_active: e.target.value === "1" }))}>
                <option value="1">Active</option>
                <option value="0">Inactive</option>
              </SelectInput>
            )}
          </Field>
        </div>
      </form>
    </Modal>
  );
}
