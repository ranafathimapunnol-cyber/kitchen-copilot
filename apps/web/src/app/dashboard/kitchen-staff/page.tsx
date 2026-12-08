"use client";

import { useEffect, useState } from "react";
import { ClipboardCheck, Pencil, Plus, ShieldCheck, Trash2, Users } from "lucide-react";

import { api } from "@/lib/api/client";
import { errorMessage, formatDay } from "@/lib/payments";
import { KITCHEN_API, type Inspection, type StaffMember } from "@/lib/ops";
import { todayISO } from "@/lib/simple";
import Alert from "@/components/ui/Alert";
import Badge from "@/components/ui/Badge";
import Button from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import ConfirmDialog from "@/components/ui/ConfirmDialog";
import { Field, SelectInput, TextArea, TextInput } from "@/components/ui/Field";
import IconButton from "@/components/ui/IconButton";
import Modal from "@/components/ui/Modal";
import PageHeader from "@/components/ui/PageHeader";
import Pagination from "@/components/ui/Pagination";
import SearchInput from "@/components/ui/SearchInput";
import SegmentedControl from "@/components/ui/SegmentedControl";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/ui/States";
import { TBody, TD, TH, THead, TR, Table } from "@/components/ui/Table";
import { useToast } from "@/components/ui/Toast";

type View = "staff" | "inspections";
type Status = "ALL" | "ACTIVE" | "INACTIVE";
type StaffList = { items: StaffMember[]; total: number; counts: { ACTIVE: number; INACTIVE: number } };
type InspectionList = { items: Inspection[]; total: number };

export default function KitchenStaffPage() {
  const toast = useToast();
  const [view, setView] = useState<View>("staff");
  const [editing, setEditing] = useState<{ staff: StaffMember | null } | null>(null);
  const [deleting, setDeleting] = useState<StaffMember | null>(null);
  const [deleteBusy, setDeleteBusy] = useState(false);
  const [inspecting, setInspecting] = useState<{ staffId?: number } | null>(null);
  const [reloadKey, setReloadKey] = useState(0);
  const reload = () => setReloadKey((k) => k + 1);

  async function confirmDelete() {
    if (!deleting) return;
    setDeleteBusy(true);
    try {
      await api.delete(`${KITCHEN_API}/staff/${deleting.id}`);
      toast.success(`${deleting.full_name} removed from the staff list.`);
      setDeleting(null);
      reload();
    } catch (err: unknown) {
      toast.error(errorMessage(err, "Unable to delete the staff member."));
    } finally {
      setDeleteBusy(false);
    }
  }

  return (
    <div className="space-y-6 pb-6">
      <PageHeader eyebrow="Staff" icon={Users} title="Staff"
        description="The people who work in the kitchen, and their hygiene inspections. This list is separate from login accounts."
        actions={
          <div className="flex flex-wrap gap-2">
            <Button variant="secondary" icon={<ClipboardCheck size={16} aria-hidden />} onClick={() => setInspecting({})}>Record inspection</Button>
            <Button icon={<Plus size={16} aria-hidden />} onClick={() => setEditing({ staff: null })}>Add staff</Button>
          </div>
        } />

      <SegmentedControl<View> label="View" value={view} onChange={setView}
        options={[{ value: "staff", label: "Staff list" }, { value: "inspections", label: "Hygiene inspections" }]} />

      {view === "staff"
        ? <StaffTable reloadKey={reloadKey} onEdit={(s) => setEditing({ staff: s })} onDelete={setDeleting}
            onInspect={(s) => setInspecting({ staffId: s.id })} />
        : <InspectionTable reloadKey={reloadKey} />}

      {editing && <StaffModal key={editing.staff?.id ?? "new"} staff={editing.staff} onClose={() => setEditing(null)} onSaved={reload} />}
      {inspecting && <InspectionModal staffId={inspecting.staffId} onClose={() => setInspecting(null)} onSaved={() => { reload(); setView("inspections"); }} />}
      <ConfirmDialog open={!!deleting} tone="danger" title="Delete this staff member?" confirmLabel="Delete" busy={deleteBusy}
        description={deleting ? `${deleting.full_name} will be removed from the staff list. Their past hygiene inspections stay in the records, and alert rules that name them are switched off.` : ""}
        onConfirm={() => void confirmDelete()} onCancel={() => setDeleting(null)} />
    </div>
  );
}

function StaffTable({ reloadKey, onEdit, onDelete, onInspect }: {
  reloadKey: number; onEdit: (s: StaffMember) => void; onDelete: (s: StaffMember) => void; onInspect: (s: StaffMember) => void;
}) {
  const [search, setSearch] = useState("");
  const [debounced, setDebounced] = useState("");
  const [status, setStatus] = useState<Status>("ALL");
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);
  const [data, setData] = useState<StaffList | null>(null);
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0);

  useEffect(() => { const t = setTimeout(() => setDebounced(search), 300); return () => clearTimeout(t); }, [search]);
  const q = new URLSearchParams({ page: String(page), page_size: String(pageSize), status });
  if (debounced.trim()) q.set("q", debounced.trim());
  const url = `${KITCHEN_API}/staff?${q.toString()}`;

  useEffect(() => {
    let active = true;
    api.get<StaffList>(url)
      .then((r) => { if (active) { setData(r); setError(""); } })
      .catch((err: unknown) => active && setError(errorMessage(err, "Unable to load staff.")));
    return () => { active = false; };
  }, [url, reloadKey, retry]);

  return (
    <Card>
      <div className="flex flex-col gap-3 p-4 sm:flex-row sm:items-center sm:justify-between">
        <SearchInput label="Search staff" placeholder="Name, position or phone" value={search}
          onChange={(v) => { setSearch(v); setPage(1); }} className="sm:max-w-sm" />
        <SegmentedControl<Status> label="Status" value={status} onChange={(v) => { setStatus(v); setPage(1); }} options={[
          { value: "ALL", label: "All" },
          { value: "ACTIVE", label: "Active", count: data?.counts.ACTIVE },
          { value: "INACTIVE", label: "Inactive", count: data?.counts.INACTIVE },
        ]} />
      </div>
      {error ? <ErrorState className="m-4" message={error} onRetry={() => setRetry((r) => r + 1)} />
        : !data ? <div className="p-4"><TableSkeleton rows={5} columns={5} /></div>
        : data.items.length === 0 ? (
          <EmptyState compact className="m-4" icon={Users} title={debounced || status !== "ALL" ? "No staff match" : "No staff yet"}
            description={debounced || status !== "ALL" ? "Change the search or status." : "Add the people who work in the kitchen."} />
        ) : (
          <>
            <Table minWidth="760px">
              <THead><TR><TH>Name</TH><TH>Position</TH><TH>Phone</TH><TH>Last inspection</TH><TH>Status</TH><TH align="right">Actions</TH></TR></THead>
              <TBody>
                {data.items.map((s) => (
                  <TR key={s.id} muted={s.status === "INACTIVE"}>
                    <TD>
                      <div className="flex items-center gap-3">
                        <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-brand-50 text-xs font-semibold text-brand-800" aria-hidden>
                          {s.full_name.split(" ").map((w) => w[0]).slice(0, 2).join("").toUpperCase()}
                        </span>
                        <div className="min-w-0"><p className="font-medium text-slate-900">{s.full_name}</p>
                          {s.email && <p className="truncate text-xs text-slate-500">{s.email}</p>}</div>
                      </div>
                    </TD>
                    <TD>{s.position}</TD>
                    <TD className="tabular-nums text-slate-600">{s.phone ?? "—"}</TD>
                    <TD>{s.last_inspection ? (
                      <span className="flex items-center gap-2">
                        <Badge tone={s.last_inspection.result === "PASS" ? "success" : "danger"}>{s.last_inspection.result === "PASS" ? "Passed" : "Failed"}</Badge>
                        <span className="text-xs text-slate-500">{formatDay(s.last_inspection.date)}</span>
                      </span>) : <span className="text-xs text-slate-400">None yet</span>}</TD>
                    <TD>{s.status === "ACTIVE" ? <Badge tone="success" dot>Active</Badge> : <Badge tone="neutral" dot>Inactive</Badge>}</TD>
                    <TD align="right">
                      <div className="flex justify-end gap-1">
                        <IconButton size="sm" tone="brand" icon={<ShieldCheck size={15} />} label={`Record inspection for ${s.full_name}`} onClick={() => onInspect(s)} />
                        <IconButton size="sm" icon={<Pencil size={15} />} label={`Edit ${s.full_name}`} onClick={() => onEdit(s)} />
                        <IconButton size="sm" tone="danger" icon={<Trash2 size={15} />} label={`Delete ${s.full_name}`} onClick={() => onDelete(s)} />
                      </div>
                    </TD>
                  </TR>
                ))}
              </TBody>
            </Table>
            <div className="border-t border-slate-100 p-3">
              <Pagination page={page} pageCount={Math.max(1, Math.ceil(data.total / pageSize))} total={data.total} pageSize={pageSize}
                onPageChange={setPage} noun="staff" pageSizeOptions={[20, 50, 100]} onPageSizeChange={(v) => { setPageSize(v); setPage(1); }} />
            </div>
          </>
        )}
    </Card>
  );
}

function InspectionTable({ reloadKey }: { reloadKey: number }) {
  const [result, setResult] = useState<"" | "PASS" | "FAIL">("");
  const [page, setPage] = useState(1);
  const [data, setData] = useState<InspectionList | null>(null);
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0);
  const q = new URLSearchParams({ page: String(page), page_size: "20" });
  if (result) q.set("result", result);
  const url = `${KITCHEN_API}/inspections?${q.toString()}`;

  useEffect(() => {
    let active = true;
    api.get<InspectionList>(url)
      .then((r) => { if (active) { setData(r); setError(""); } })
      .catch((err: unknown) => active && setError(errorMessage(err, "Unable to load inspections.")));
    return () => { active = false; };
  }, [url, reloadKey, retry]);

  return (
    <Card>
      <div className="p-4">
        <SegmentedControl<"" | "PASS" | "FAIL"> label="Result" value={result} onChange={(v) => { setResult(v); setPage(1); }}
          options={[{ value: "", label: "All" }, { value: "PASS", label: "Passed" }, { value: "FAIL", label: "Failed" }]} />
      </div>
      {error ? <ErrorState className="m-4" message={error} onRetry={() => setRetry((r) => r + 1)} />
        : !data ? <div className="p-4"><TableSkeleton rows={4} columns={5} /></div>
        : data.items.length === 0 ? <EmptyState compact className="m-4" icon={ClipboardCheck} title="No inspections recorded" description="Record an inspection from the staff list." />
        : (
          <>
            <Table minWidth="720px">
              <THead><TR><TH>Date</TH><TH>Staff member</TH><TH>Result</TH><TH align="right">Score</TH><TH>Notes</TH><TH>Inspected by</TH></TR></THead>
              <TBody>
                {data.items.map((i) => (
                  <TR key={i.id}>
                    <TD>{formatDay(i.inspection_date)}</TD>
                    <TD className="font-medium text-slate-900">{i.staff_name}</TD>
                    <TD><Badge tone={i.result === "PASS" ? "success" : "danger"}>{i.result === "PASS" ? "Passed" : "Failed"}</Badge></TD>
                    <TD align="right" className="tabular-nums">{i.score ?? "—"}</TD>
                    <TD className="max-w-xs truncate text-slate-600" title={i.notes ?? undefined}>{i.notes ?? "—"}</TD>
                    <TD className="text-slate-600">{i.inspected_by}</TD>
                  </TR>
                ))}
              </TBody>
            </Table>
            <div className="border-t border-slate-100 p-3">
              <Pagination page={page} pageCount={Math.max(1, Math.ceil(data.total / 20))} total={data.total} pageSize={20} onPageChange={setPage} noun="inspections" />
            </div>
          </>
        )}
    </Card>
  );
}

function StaffModal({ staff, onClose, onSaved }: { staff: StaffMember | null; onClose: () => void; onSaved: () => void }) {
  const toast = useToast();
  const [form, setForm] = useState({ full_name: staff?.full_name ?? "", position: staff?.position ?? "", phone: staff?.phone ?? "",
    email: staff?.email ?? "", status: staff?.status ?? "ACTIVE" });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const set = (key: keyof typeof form) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) =>
    setForm((f) => ({ ...f, [key]: e.target.value }));

  async function save(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    const body = { ...form, full_name: form.full_name.trim(), position: form.position.trim(), phone: form.phone.trim() || null,
      email: form.email.trim() || null };
    try {
      const saved = staff ? await api.put<StaffMember>(`${KITCHEN_API}/staff/${staff.id}`, body)
        : await api.post<StaffMember>(`${KITCHEN_API}/staff`, body);
      toast.success(staff ? `${saved.full_name} updated.` : `${saved.full_name} added.`);
      onSaved();
      onClose();
    } catch (err: unknown) {
      setError(errorMessage(err, "Unable to save the staff member."));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal open onClose={onClose} dismissible={!busy} title={staff ? `Edit ${staff.full_name}` : "Add staff"}
      footer={<><Button variant="secondary" onClick={onClose} disabled={busy}>Cancel</Button>
        <Button type="submit" form="staff-form" loading={busy}>{staff ? "Save changes" : "Add staff"}</Button></>}>
      <form id="staff-form" onSubmit={save} className="space-y-4">
        {error && <Alert tone="error">{error}</Alert>}
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Name" required className="sm:col-span-2">
            {({ id }) => <TextInput id={id} required minLength={2} maxLength={150} value={form.full_name} onChange={set("full_name")} data-autofocus />}
          </Field>
          <Field label="Position" required>
            {({ id }) => <TextInput id={id} required minLength={2} maxLength={100} value={form.position} placeholder="Cook" onChange={set("position")} />}
          </Field>
          <Field label="Phone" hint="Digits, spaces, +, - and brackets.">
            {({ id, describedBy }) => <TextInput id={id} aria-describedby={describedBy} type="tel" maxLength={30} pattern="[0-9+()\- ]{6,30}"
              value={form.phone} onChange={set("phone")} />}
          </Field>
          <Field label="Email" hint="Optional.">
            {({ id, describedBy }) => <TextInput id={id} aria-describedby={describedBy} type="email" maxLength={255} value={form.email} onChange={set("email")} />}
          </Field>
          <Field label="Status">
            {({ id }) => (
              <SelectInput id={id} value={form.status} onChange={set("status")}>
                <option value="ACTIVE">Active</option>
                <option value="INACTIVE">Inactive</option>
              </SelectInput>
            )}
          </Field>
        </div>
      </form>
    </Modal>
  );
}

function InspectionModal({ staffId, onClose, onSaved }: { staffId?: number; onClose: () => void; onSaved: () => void }) {
  const toast = useToast();
  const [people, setPeople] = useState<StaffMember[] | null>(null);
  const [form, setForm] = useState({ staff_id: staffId ? String(staffId) : "", inspection_date: todayISO(), result: "PASS", score: "", notes: "" });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    api.get<StaffList>(`${KITCHEN_API}/staff?status=ACTIVE&page_size=100`)
      .then((r) => active && setPeople(r.items))
      .catch((err: unknown) => active && setError(errorMessage(err, "Unable to load staff.")));
    return () => { active = false; };
  }, []);

  async function save(event: React.FormEvent) {
    event.preventDefault();
    if (!form.staff_id) { setError("Choose the staff member."); return; }
    setBusy(true);
    setError("");
    try {
      await api.post(`${KITCHEN_API}/inspections`, { staff_id: Number(form.staff_id), inspection_date: form.inspection_date,
        result: form.result, score: form.score === "" ? null : Number(form.score), notes: form.notes.trim() || null });
      toast.success(form.result === "PASS" ? "Inspection recorded: passed." : "Inspection recorded: failed. Alert rules were checked.");
      onSaved();
      onClose();
    } catch (err: unknown) {
      setError(errorMessage(err, "Unable to record the inspection."));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal open onClose={onClose} dismissible={!busy} title="Record hygiene inspection"
      footer={<><Button variant="secondary" onClick={onClose} disabled={busy}>Cancel</Button>
        <Button type="submit" form="inspection-form" loading={busy}>Record inspection</Button></>}>
      <form id="inspection-form" onSubmit={save} className="space-y-4">
        {error && <Alert tone="error">{error}</Alert>}
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Staff member" required className="sm:col-span-2">
            {({ id }) => (
              <SelectInput id={id} required value={form.staff_id} onChange={(e) => setForm((f) => ({ ...f, staff_id: e.target.value }))}>
                <option value="">{people === null ? "Loading…" : "Choose…"}</option>
                {(people ?? []).map((p) => <option key={p.id} value={p.id}>{p.full_name} · {p.position}</option>)}
              </SelectInput>
            )}
          </Field>
          <Field label="Date" required>
            {({ id }) => <TextInput id={id} type="date" required max={todayISO()} value={form.inspection_date}
              onChange={(e) => setForm((f) => ({ ...f, inspection_date: e.target.value }))} />}
          </Field>
          <Field label="Result" required>
            {({ id }) => (
              <SelectInput id={id} value={form.result} onChange={(e) => setForm((f) => ({ ...f, result: e.target.value }))}>
                <option value="PASS">Passed</option>
                <option value="FAIL">Failed</option>
              </SelectInput>
            )}
          </Field>
          <Field label="Score (0–100)">
            {({ id }) => <TextInput id={id} type="number" min="0" max="100" step="1" value={form.score}
              onChange={(e) => setForm((f) => ({ ...f, score: e.target.value }))} />}
          </Field>
          <Field label="Notes" className="sm:col-span-2">
            {({ id }) => <TextArea id={id} rows={2} maxLength={1000} value={form.notes} onChange={(e) => setForm((f) => ({ ...f, notes: e.target.value }))} />}
          </Field>
        </div>
      </form>
    </Modal>
  );
}
