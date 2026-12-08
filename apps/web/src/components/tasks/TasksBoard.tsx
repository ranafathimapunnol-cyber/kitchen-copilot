"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import {
  BellRing, Bot, CheckCheck, CheckCircle2, Download, ListChecks, ListTodo, MessageSquare, Paperclip, Pencil, Play, Plus,
  RefreshCw, RotateCcw, ShieldCheck, XCircle,
} from "lucide-react";

import { api } from "@/lib/api/client";
import { canAccessPath } from "@/lib/auth/permissions";
import { formatRole } from "@/lib/navigation";
import { errorMessage, formatDateTime, formatDay } from "@/lib/payments";
import { formatBytes } from "@/lib/attachments";
import { announceTasksChanged } from "@/lib/useTaskSummary";
import { useAuthorization } from "@/components/layout/AuthorizationContext";
import { downloadFile } from "@/components/simple/download";
import Badge from "@/components/ui/Badge";
import Button from "@/components/ui/Button";
import { Field, SelectInput, TextArea, TextInput } from "@/components/ui/Field";
import Modal from "@/components/ui/Modal";
import PageHeader from "@/components/ui/PageHeader";
import SegmentedControl from "@/components/ui/SegmentedControl";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/ui/States";
import { cn } from "@/components/ui/cn";
import { useToast } from "@/components/ui/Toast";

type Status = "OPEN" | "IN_PROGRESS" | "DONE" | "CANCELLED";
export type Task = {
  id: number; title: string; description: string | null; category: string; priority: "LOW" | "NORMAL" | "HIGH";
  status: Status; assigned_to: number; assigned_to_name: string | null;
  due_date: string | null; staff_note: string | null; created_by_name: string | null; created_at: string;
  updated_at: string; completed_at: string | null; version: number;
  assigned_to_me: boolean; can_edit: boolean; acknowledged_at: string | null; overdue: boolean;
  source: "ADMIN" | "SYSTEM"; issue_type: string | null; issue_label: string | null;
  issue_details: Record<string, unknown> | null; resolution: "MANUAL" | "SYSTEM_VERIFIED" | null; last_checked_at: string | null;
  comments: number; attachments: number;
};
type Listing = { items: Task[]; can_manage: boolean; is_admin: boolean; can_update_own: boolean;
  staff: { id: number; full_name: string; role?: string }[]; categories: string[]; priorities: string[] };
type Form = { id?: number; version?: number; title: string; description: string; category: string; priority: string;
  assigned_to: string; due_date: string };
type Activity = { comments: { id: number; body: string; user_name: string | null; created_at: string }[];
  attachments: { id: number; file_name: string; size_bytes: number; uploaded_by: string | null; uploaded_at: string }[];
  max_attachments: number; max_bytes: number };

const TASKS = "/api/tasks";
const CATEGORY_LABELS: Record<string, string> = {
  PURCHASE: "Purchase", INVENTORY: "Inventory", STOCK_COUNT: "Stock counting", GOODS_RECEIPT: "Goods receipt",
  MEAL_PREPARATION: "Meal preparation", CLEANING: "Cleaning", WASTE: "Waste", GENERAL: "General kitchen work",
};
/** Pending, In progress and Completed (the API keeps OPEN, IN_PROGRESS and DONE). */
export const STATUS_LABEL: Record<Status, string> = { OPEN: "Pending", IN_PROGRESS: "In progress", DONE: "Completed", CANCELLED: "Cancelled" };
const STATUS_TONE = { OPEN: "neutral", IN_PROGRESS: "warning", DONE: "success", CANCELLED: "neutral" } as const;
const EMPTY: Form = { title: "", description: "", category: "GENERAL", priority: "NORMAL", assigned_to: "", due_date: "" };
const DETAIL_LABELS: [string, string][] = [
  ["item_name", "Item"], ["supplier", "Supplier"], ["reference", "Reference"], ["quantity", "Quantity"], ["stock_on_hand", "Stock on hand"],
  ["minimum", "Minimum"], ["shortfall", "Short by"], ["expiry_date", "Expiry date"], ["expected_date", "Expected delivery"],
  ["days_overdue", "Days overdue"], ["order_date", "Ordered on"], ["purchase_date", "Billed on"], ["days_waiting", "Days waiting"],
  ["location", "Location"],
];

/** The Task section (4 Dec 2026). source ADMIN: tasks people assign (Admin to
 * Kitchen Manager, managers to Staff). source SYSTEM: operational tasks the
 * system raises for the Kitchen Manager and closes once the issue is fixed. */
export default function TasksBoard({ source }: { source: "ADMIN" | "SYSTEM" }) {
  const toast = useToast();
  const { role, permissions } = useAuthorization();
  const system = source === "SYSTEM";
  const [filter, setFilter] = useState<"ACTIVE" | "DONE" | "CANCELLED" | "ALL">("ACTIVE");
  // "" = every task of the people this manager oversees, "MINE", or a person's id.
  const [whose, setWhose] = useState("");
  const [data, setData] = useState<Listing | null>(null);
  const [error, setError] = useState("");
  const [form, setForm] = useState<Form | null>(null);
  const [formError, setFormError] = useState("");
  const [note, setNote] = useState<{ task: Task; status: Status; text: string } | null>(null);
  const [opened, setOpened] = useState<Task | null>(null);
  const [busy, setBusy] = useState(false);
  const [checking, setChecking] = useState(false);

  const load = useCallback(() => {
    const q = new URLSearchParams({ source });
    if (filter !== "ALL") q.set("status", filter);
    if (whose === "MINE") q.set("mine", "true");
    else if (whose) q.set("assigned_to", whose);
    api.get<Listing>(`${TASKS}?${q.toString()}`).then((d) => { setData(d); setError(""); })
      .catch((err: unknown) => setError(errorMessage(err, "Unable to load tasks.")));
  }, [filter, whose, source]);
  useEffect(() => { load(); }, [load]);

  async function save() {
    if (!form) return;
    setBusy(true);
    setFormError("");
    const body = { title: form.title.trim(), description: form.description.trim() || null, category: form.category,
      priority: form.priority, assigned_to: Number(form.assigned_to), due_date: form.due_date || null };
    try {
      if (form.id) await api.put(`${TASKS}/${form.id}?version=${form.version}`, body);
      else await api.post(TASKS, body);
      toast.success(form.id ? "Task updated." : "Task assigned.");
      setForm(null);
      load();
      announceTasksChanged();
    } catch (err) {
      setFormError(errorMessage(err, "The task could not be saved."));
    } finally {
      setBusy(false);
    }
  }

  async function move(task: Task, status: Status, text?: string) {
    setBusy(true);
    try {
      await api.post(`${TASKS}/${task.id}/status`, { status, version: task.version, note: text?.trim() || null });
      toast.success(`Task ${STATUS_LABEL[status].toLowerCase()}.`);
      setNote(null);
      load();
      announceTasksChanged();
    } catch (err) {
      toast.error(errorMessage(err, "The status could not be changed."));
      load();
    } finally {
      setBusy(false);
    }
  }

  async function acknowledge(task: Task) {
    setBusy(true);
    try {
      await api.post(`${TASKS}/${task.id}/acknowledge`);
      toast.success("Task acknowledged.");
      load();
      announceTasksChanged();
    } catch (err) {
      toast.error(errorMessage(err, "The task could not be acknowledged."));
      load();
    } finally {
      setBusy(false);
    }
  }

  async function checkNow() {
    setChecking(true);
    try {
      const r = await api.post<{ created: number; updated: number; resolved: number }>(`${TASKS}/check`);
      toast.success(r.created || r.resolved || r.updated
        ? `${r.created} new, ${r.updated} updated, ${r.resolved} resolved.` : "Checked every issue: nothing changed.");
      load();
      announceTasksChanged();
    } catch (err) {
      toast.error(errorMessage(err, "The check could not run."));
    } finally {
      setChecking(false);
    }
  }

  const manage = Boolean(data?.can_manage);
  const own = Boolean(data?.can_update_own) && !manage;
  const waiting = data ? data.items.filter((t) => t.assigned_to_me && !t.acknowledged_at && (t.status === "OPEN" || t.status === "IN_PROGRESS")).length : 0;
  const active = (t: Task) => t.status === "OPEN" || t.status === "IN_PROGRESS";

  return (
    <div className="space-y-6">
      <PageHeader eyebrow="Task" icon={system ? ListChecks : ListTodo} title={system ? "System Tasks" : "Assigned Tasks"}
        description={system
          ? "Raised automatically for the Kitchen Manager from live records: expiring or expired stock, stock not received, overdue or delayed deliveries and low stock. Each closes itself once the issue is fixed."
          : manage ? "Assign work, follow progress and review comments and files. Tasks assigned to you are marked as yours."
            : "Work assigned to you. Acknowledge each task; mark it started and completed as you go."}
        actions={system ? (manage ? <Button variant="secondary" icon={<RefreshCw size={15} aria-hidden />} loading={checking} onClick={() => void checkNow()}>Check now</Button> : undefined)
          : manage ? <Button icon={<Plus size={16} />} onClick={() => { setFormError(""); setForm({ ...EMPTY, assigned_to: String(data?.staff[0]?.id ?? "") }); }}>New task</Button> : undefined} />
      {!system && waiting > 0 && (
        <div role="status" className="flex items-center gap-2.5 rounded-2xl border border-brand-200 bg-brand-50/70 px-4 py-3 text-sm text-slate-800">
          <BellRing size={17} aria-hidden className="shrink-0 text-brand-700" />
          {waiting === 1 ? "A task assigned to you is waiting for your acknowledgement." : `${waiting} tasks assigned to you are waiting for your acknowledgement.`}
        </div>
      )}
      <div className="flex flex-wrap items-center gap-3">
        <SegmentedControl label="Show" value={filter} onChange={setFilter}
          options={[{ value: "ACTIVE", label: "Pending and in progress" }, { value: "DONE", label: "Completed" },
            ...(system ? [] : [{ value: "CANCELLED" as const, label: "Cancelled" }]), { value: "ALL", label: "All" }]} />
        {manage && !system && (
          <div className="flex items-center gap-2 text-sm text-slate-600">
            <label htmlFor="task-assignee">Assigned to</label>
            <div className="w-56 shrink-0">
              <SelectInput id="task-assignee" value={whose} onChange={(e) => setWhose(e.target.value)}>
                <option value="">All assignees</option>
                <option value="MINE">Me</option>
                {(data?.staff ?? []).map((s) => <option key={s.id} value={String(s.id)}>{s.full_name}{s.role ? ` (${formatRole(s.role)})` : ""}</option>)}
              </SelectInput>
            </div>
          </div>
        )}
      </div>

      {error ? <ErrorState message={error} onRetry={load} /> : !data ? <TableSkeleton rows={4} /> : data.items.length === 0 ? (
        <div className="rounded-2xl border border-slate-200 bg-white"><EmptyState icon={system ? ShieldCheck : ListTodo}
          title={system ? "No operational issues need a task" : "No tasks here"}
          description={system ? "Tasks appear here automatically when stock runs low or expires, or deliveries are late."
            : manage && whose === "" ? (data.staff.length ? "Assign the first task with New task." : "Add Staff or a Kitchen Manager on User Accounts first.")
            : manage && whose !== "MINE" ? "Nothing assigned to this person in this view." : "Nothing assigned to you in this view."} /></div>
      ) : (
        <ul className="grid gap-3 lg:grid-cols-2" data-task-list>
          {data.items.map((t) => (
            <li key={t.id} className="flex flex-col gap-3 rounded-2xl border border-slate-200 bg-white p-4" data-task={t.status} data-source={t.source}>
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div className="min-w-0">
                  <p className="flex items-center gap-1.5 text-[11px] font-semibold tracking-[0.12em] text-slate-500 uppercase">
                    {t.source === "SYSTEM" && <Bot size={12} aria-hidden />}
                    {t.source === "SYSTEM" ? (t.issue_label ?? "System task") : (CATEGORY_LABELS[t.category] ?? t.category)}
                  </p>
                  <p className="mt-0.5 font-semibold text-slate-900">{t.title}</p>
                </div>
                <div className="flex shrink-0 flex-wrap justify-end gap-1.5">
                  {t.source === "ADMIN" && !t.acknowledged_at && active(t) && (t.assigned_to_me || manage) && (
                    <Badge tone={t.assigned_to_me ? "brand" : "neutral"}>{t.assigned_to_me ? "Awaiting your acknowledgement" : "Not acknowledged yet"}</Badge>
                  )}
                  {t.overdue && <Badge tone="danger">Overdue</Badge>}
                  {t.priority === "HIGH" && <Badge tone="danger">{t.source === "SYSTEM" ? "Urgent" : "High"}</Badge>}
                  <Badge tone={STATUS_TONE[t.status]} dot>{STATUS_LABEL[t.status]}</Badge>
                </div>
              </div>
              {t.description && <p className="text-sm whitespace-pre-line text-slate-600">{t.description}</p>}
              {t.source === "SYSTEM" && t.issue_details && <IssueFacts details={t.issue_details} role={role} permissions={permissions} />}
              <p className="text-xs text-slate-500">
                {manage && <>For <span className="font-medium text-slate-700">{t.assigned_to_me ? "you" : t.assigned_to_name}</span> · </>}
                {t.due_date ? `Due ${formatDay(t.due_date)}` : "No due date"} · {t.source === "SYSTEM" ? "raised by the system" : `assigned by ${t.created_by_name}`} {formatDateTime(t.created_at)}
                {t.acknowledged_at && <> · acknowledged {formatDateTime(t.acknowledged_at)}</>}
                {t.completed_at && <> · completed {formatDateTime(t.completed_at)}{t.resolution === "SYSTEM_VERIFIED" ? " (issue verified as fixed)" : ""}</>}
              </p>
              {t.staff_note && <p className="rounded-lg bg-slate-50 px-3 py-2 text-sm text-slate-700"><span className="font-medium">Note:</span> {t.staff_note}</p>}
              <div className="flex flex-wrap gap-2">
                {t.source === "ADMIN" && t.assigned_to_me && !t.acknowledged_at && active(t) && (
                  <Button size="sm" icon={<CheckCheck size={14} />} loading={busy} onClick={() => acknowledge(t)}>Acknowledge</Button>
                )}
                {manage && active(t) && <>
                  {t.status === "OPEN" && (t.source === "SYSTEM" || t.assigned_to_me) && <Button size="sm" variant="secondary" icon={<Play size={14} />} loading={busy} onClick={() => move(t, "IN_PROGRESS")}>Start</Button>}
                  {(t.source === "SYSTEM" || t.assigned_to_me) && <Button size="sm" icon={<CheckCircle2 size={14} />} onClick={() => setNote({ task: t, status: "DONE", text: t.staff_note ?? "" })}>Mark completed</Button>}
                  {t.can_edit && <Button size="sm" variant="secondary" icon={<Pencil size={14} />} onClick={() => { setFormError(""); setForm({ id: t.id, version: t.version, title: t.title, description: t.description ?? "", category: t.category, priority: t.priority, assigned_to: String(t.assigned_to), due_date: t.due_date ?? "" }); }}>Edit</Button>}
                  {t.source === "ADMIN" && (data.is_admin || !t.assigned_to_me) && <Button size="sm" variant="ghost" icon={<XCircle size={14} />} loading={busy} onClick={() => move(t, "CANCELLED")}>Cancel task</Button>}
                </>}
                {manage && t.source === "ADMIN" && (data.is_admin || !t.assigned_to_me) && (t.status === "DONE" || t.status === "CANCELLED") && <Button size="sm" variant="ghost" icon={<RotateCcw size={14} />} loading={busy} onClick={() => move(t, "OPEN")}>Reopen</Button>}
                {own && t.status === "OPEN" && <Button size="sm" variant="secondary" icon={<Play size={14} />} loading={busy} onClick={() => move(t, "IN_PROGRESS")}>Start</Button>}
                {own && active(t) && <Button size="sm" icon={<CheckCircle2 size={14} />} onClick={() => setNote({ task: t, status: "DONE", text: t.staff_note ?? "" })}>Mark completed</Button>}
                {own && t.status === "DONE" && <Button size="sm" variant="ghost" icon={<RotateCcw size={14} />} loading={busy} onClick={() => move(t, "IN_PROGRESS")}>Not finished</Button>}
                <Button size="sm" variant="ghost" icon={<MessageSquare size={14} />} onClick={() => setOpened(t)}>
                  Comments &amp; files{t.comments + t.attachments > 0 ? ` (${t.comments + t.attachments})` : ""}
                </Button>
              </div>
            </li>
          ))}
        </ul>
      )}

      <Modal open={form !== null} onClose={() => !busy && setForm(null)} size="lg" dismissible={!busy}
        title={form?.id ? "Edit task" : "New task"} description="The person assigned gets a notification and sees the task under Task."
        footer={<><Button variant="secondary" onClick={() => setForm(null)} disabled={busy}>Cancel</Button>
          <Button loading={busy} disabled={!form || form.title.trim().length < 3 || !form.assigned_to} onClick={save}>{form?.id ? "Save" : "Assign task"}</Button></>}>
        {formError && <p className="mb-4 rounded-xl border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800" role="alert">{formError}</p>}
        {form && data && (
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Title" required className="sm:col-span-2">{({ id }) => <TextInput id={id} value={form.title} maxLength={200} onChange={(e) => setForm({ ...form, title: e.target.value })} data-autofocus />}</Field>
            <Field label="Type of work">{({ id }) => (
              <SelectInput id={id} value={form.category} onChange={(e) => setForm({ ...form, category: e.target.value })}>
                {data.categories.map((c) => <option key={c} value={c}>{CATEGORY_LABELS[c] ?? c}</option>)}
              </SelectInput>)}</Field>
            <Field label="Assign to" required>{({ id }) => (
              <SelectInput id={id} value={form.assigned_to} onChange={(e) => setForm({ ...form, assigned_to: e.target.value })}>
                {data.staff.length === 0 && <option value="">Nobody to assign</option>}
                {data.staff.map((s) => <option key={s.id} value={s.id}>{s.full_name}{s.role === "KITCHEN_MANAGER" ? " (Kitchen Manager)" : ""}</option>)}
              </SelectInput>)}</Field>
            <Field label="Priority">{({ id }) => (
              <SelectInput id={id} value={form.priority} onChange={(e) => setForm({ ...form, priority: e.target.value })}>
                <option value="LOW">Low</option><option value="NORMAL">Normal</option><option value="HIGH">High</option>
              </SelectInput>)}</Field>
            <Field label="Due date">{({ id }) => <TextInput id={id} type="date" value={form.due_date} onChange={(e) => setForm({ ...form, due_date: e.target.value })} />}</Field>
            <Field label="Description" className="sm:col-span-2">{({ id }) => <TextArea id={id} rows={3} maxLength={2000} value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} />}</Field>
            {!form.id && <p className="text-xs text-slate-500 sm:col-span-2">Files can be attached after the task is created, under Comments &amp; files.</p>}
          </div>
        )}
      </Modal>

      <Modal open={note !== null} onClose={() => !busy && setNote(null)} size="sm" title="Mark the task completed?"
        description={note?.task.source === "SYSTEM" ? "The system checks the issue first; the task stays open while the issue is still there." : note?.task.title}
        footer={<><Button variant="secondary" onClick={() => setNote(null)} disabled={busy}>Cancel</Button>
          <Button loading={busy} onClick={() => note && move(note.task, note.status, note.text)}>Mark completed</Button></>}>
        <Field label="Completion note (optional)">{({ id }) => <TextArea id={id} rows={3} maxLength={1000} value={note?.text ?? ""} onChange={(e) => note && setNote({ ...note, text: e.target.value })} data-autofocus />}</Field>
      </Modal>

      {opened && <ActivityModal task={opened} onClose={() => { setOpened(null); load(); }} />}
    </div>
  );
}

function IssueFacts({ details, role, permissions }: { details: Record<string, unknown>; role: string; permissions: string[] }) {
  const facts = DETAIL_LABELS.filter(([key]) => details[key] !== undefined && details[key] !== null && details[key] !== "")
    .map(([key, label]) => [label, key === "expiry_date" || key === "expected_date" || key === "order_date" || key === "purchase_date"
      ? formatDay(String(details[key])) : `${details[key]}${(key === "quantity" || key === "stock_on_hand" || key === "minimum" || key === "shortfall") && details.unit ? ` ${details.unit}` : ""}`]);
  const lines = Array.isArray(details.lines) ? (details.lines as { item_name: string; ordered: string; pending: string; unit: string }[]) : [];
  const link = typeof details.link === "string" ? details.link : null;
  return (
    <div className="rounded-xl bg-slate-50 px-3 py-2.5 text-sm" data-issue-facts>
      {facts.length > 0 && (
        <dl className="grid grid-cols-2 gap-x-4 gap-y-1 sm:grid-cols-3">
          {facts.map(([label, value]) => (
            <div key={label} className="min-w-0"><dt className="text-[11px] text-slate-500">{label}</dt><dd className="truncate font-medium text-slate-800">{value}</dd></div>
          ))}
        </dl>
      )}
      {lines.length > 0 && (
        <ul className="mt-2 space-y-0.5 text-xs text-slate-700">
          {lines.slice(0, 5).map((l) => <li key={l.item_name}>{l.item_name}: ordered {l.ordered} {l.unit}, pending <span className="font-semibold">{l.pending} {l.unit}</span></li>)}
        </ul>
      )}
      {link && canAccessPath(role, link.split("?")[0], permissions) && (
        <Link href={link} className="mt-2 inline-block text-xs font-medium text-brand-700 hover:underline">Open the record</Link>
      )}
    </div>
  );
}

function ActivityModal({ task, onClose }: { task: Task; onClose: () => void }) {
  const toast = useToast();
  const [data, setData] = useState<Activity | null>(null);
  const [error, setError] = useState("");
  const [comment, setComment] = useState("");
  const [busy, setBusy] = useState(false);
  const fileRef = useRef<HTMLInputElement>(null);

  const load = useCallback(() => {
    api.get<Activity>(`${TASKS}/${task.id}/activity`).then((d) => { setData(d); setError(""); })
      .catch((err: unknown) => setError(errorMessage(err, "Unable to load the comments and files.")));
  }, [task.id]);
  useEffect(() => { load(); }, [load]);

  async function addComment() {
    if (!comment.trim()) return;
    setBusy(true);
    try {
      await api.post(`${TASKS}/${task.id}/comments`, { body: comment.trim() });
      setComment("");
      load();
    } catch (err) {
      toast.error(errorMessage(err, "The comment could not be saved."));
    } finally {
      setBusy(false);
    }
  }

  async function upload(file: File) {
    setBusy(true);
    try {
      const form = new FormData();
      form.append("file", file);
      await api.upload(`${TASKS}/${task.id}/attachments`, form);
      toast.success(`${file.name} attached.`);
      load();
    } catch (err) {
      toast.error(errorMessage(err, "The file could not be attached."));
    } finally {
      setBusy(false);
      if (fileRef.current) fileRef.current.value = "";
    }
  }

  return (
    <Modal open onClose={() => !busy && onClose()} size="lg" title="Comments & files" description={task.title} dismissible={!busy}
      footer={<Button variant="secondary" onClick={onClose} disabled={busy}>Close</Button>}>
      {error ? <ErrorState message={error} onRetry={load} /> : !data ? <TableSkeleton rows={3} /> : (
        <div className="space-y-5">
          <section>
            <h3 className="mb-2 text-sm font-semibold text-slate-900">Comments</h3>
            {data.comments.length === 0 ? <p className="text-sm text-slate-500">No comments yet.</p> : (
              <ul className="space-y-2">
                {data.comments.map((c) => (
                  <li key={c.id} className="rounded-xl bg-slate-50 px-3 py-2">
                    <p className="text-xs text-slate-500"><span className="font-medium text-slate-700">{c.user_name}</span> · {formatDateTime(c.created_at)}</p>
                    <p className="mt-0.5 text-sm whitespace-pre-line text-slate-800">{c.body}</p>
                  </li>
                ))}
              </ul>
            )}
            <div className="mt-3 flex flex-col gap-2 sm:flex-row sm:items-end">
              <Field label="Add a comment" className="flex-1">{({ id }) => <TextArea id={id} rows={2} maxLength={2000} value={comment} onChange={(e) => setComment(e.target.value)} />}</Field>
              <Button loading={busy} disabled={!comment.trim()} onClick={() => void addComment()}>Post</Button>
            </div>
          </section>
          <section>
            <div className="mb-2 flex items-center justify-between gap-2">
              <h3 className="text-sm font-semibold text-slate-900">Files</h3>
              <span className="text-xs text-slate-500">PDF, JPEG, PNG or WebP · up to {formatBytes(data.max_bytes)} · {data.attachments.length}/{data.max_attachments}</span>
            </div>
            {data.attachments.length === 0 ? <p className="text-sm text-slate-500">No files yet.</p> : (
              <ul className="divide-y divide-slate-100 rounded-xl border border-slate-200">
                {data.attachments.map((f) => (
                  <li key={f.id} className="flex items-center justify-between gap-3 px-3 py-2 text-sm">
                    <span className="min-w-0"><span className="block truncate font-medium text-slate-800">{f.file_name}</span>
                      <span className="text-xs text-slate-500">{formatBytes(f.size_bytes)} · {f.uploaded_by} · {formatDateTime(f.uploaded_at)}</span></span>
                    <Button size="sm" variant="ghost" icon={<Download size={14} />}
                      onClick={() => void downloadFile(`${TASKS}/${task.id}/attachments/${f.id}/file`, f.file_name).catch((err: unknown) => toast.error(errorMessage(err, "The file could not be downloaded.")))}>Download</Button>
                  </li>
                ))}
              </ul>
            )}
            <input ref={fileRef} type="file" accept="application/pdf,image/jpeg,image/png,image/webp" className="sr-only" id={`task-file-${task.id}`}
              onChange={(e) => { const f = e.target.files?.[0]; if (f) void upload(f); }} />
            <Button className={cn("mt-3")} size="sm" variant="secondary" icon={<Paperclip size={14} />} loading={busy}
              disabled={data.attachments.length >= data.max_attachments} onClick={() => fileRef.current?.click()}>Attach a file</Button>
          </section>
        </div>
      )}
    </Modal>
  );
}
