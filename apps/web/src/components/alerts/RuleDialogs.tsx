"use client";

import { useEffect, useState } from "react";

import { api } from "@/lib/api/client";
import { errorMessage, formatDateTime } from "@/lib/payments";
import {
  ALERTS_API, conditionFields, ruleProblem, titleCase, type AlertOptions, type AlertRule, type Condition, type Severity,
} from "@/lib/ops";
import { AUTOMATION_API, type Preview, type SavedRule } from "@/lib/automation";
import PreviewSummary from "@/components/alerts/PreviewSummary";
import Alert from "@/components/ui/Alert";
import Button from "@/components/ui/Button";
import { Field, SelectInput, TextArea, TextInput } from "@/components/ui/Field";
import Modal from "@/components/ui/Modal";
import { TableSkeleton } from "@/components/ui/States";
import { useToast } from "@/components/ui/Toast";

type Version = { id: number; version: number; change: string; changed_by: string | null; changed_at: string;
  snapshot: { name: string; severity: string; is_enabled: boolean; conditions: unknown } };

/* Dialogs of the Alert Rules page (owner request 6 Dec 2026: one rule
 * list). Automation rules are activated after a preview and keep a version
 * history; rules made with the earlier simple form stay editable here. */

export function ActivateModal({ rule, onClose, onDone }: { rule: SavedRule; onClose: () => void; onDone: () => void }) {
  const toast = useToast();
  const [preview, setPreview] = useState<Preview | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let active = true;
    api.post<Preview>(`${AUTOMATION_API}/rules/${rule.id}/preview`)
      .then((p) => active && setPreview(p))
      .catch((err: unknown) => active && setError(errorMessage(err, "The preview could not be built.")));
    return () => { active = false; };
  }, [rule.id]);

  async function activate() {
    setBusy(true);
    try {
      await api.post(`${AUTOMATION_API}/rules/${rule.id}/activate`, { confirm: true });
      toast.success("Rule activated.");
      onDone();
      onClose();
    } catch (err: unknown) {
      setError(errorMessage(err, "The rule could not be activated."));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal open size="lg" onClose={onClose} dismissible={!busy} title={`Activate “${rule.name}”`}
      description="This is what the rule finds right now. Nothing has been sent yet."
      footer={<><Button variant="secondary" onClick={onClose} disabled={busy}>Cancel</Button>
        <Button onClick={() => void activate()} loading={busy} disabled={!preview}>Confirm and activate</Button></>}>
      {error && <p className="mb-3 text-sm text-red-700">{error}</p>}
      {preview ? <PreviewSummary preview={preview} /> : !error && <TableSkeleton rows={3} columns={3} />}
    </Modal>
  );
}

export function VersionsModal({ rule, onClose }: { rule: SavedRule; onClose: () => void }) {
  const [items, setItems] = useState<Version[] | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    api.get<{ items: Version[] }>(`${AUTOMATION_API}/rules/${rule.id}/versions`)
      .then((r) => active && setItems(r.items))
      .catch((err: unknown) => active && setError(errorMessage(err, "Unable to load the history.")));
    return () => { active = false; };
  }, [rule.id]);
  return (
    <Modal open onClose={onClose} title="Version history" description={rule.name}>
      {error ? <p className="text-sm text-red-700">{error}</p> : !items ? <TableSkeleton rows={3} columns={3} /> : (
        <ol className="space-y-2">
          {items.map((v) => (
            <li key={v.id} className="rounded-xl border border-slate-200 px-3 py-2">
              <p className="text-sm font-medium text-slate-900">v{v.version} · {titleCase(v.change)}</p>
              <p className="text-xs text-slate-500">{v.changed_by ?? "—"} · {formatDateTime(v.changed_at)} · {v.snapshot.name} · {titleCase(v.snapshot.severity)} · {v.snapshot.is_enabled ? "active" : "inactive"}</p>
            </li>
          ))}
        </ol>
      )}
    </Modal>
  );
}

export function ClassicRuleModal({ rule, options, onClose, onSaved }: { rule: AlertRule | null; options: AlertOptions; onClose: () => void; onSaved: () => void }) {
  const toast = useToast();
  const [form, setForm] = useState({
    name: rule?.name ?? "", description: rule?.description ?? "", condition_type: (rule?.condition_type ?? "LOW_STOCK") as Condition,
    threshold: rule?.threshold ?? "", period_days: rule?.period_days ? String(rule.period_days) : "",
    waste_measure: rule?.waste_measure ?? "COST", scope: rule?.item_id ? `item:${rule.item_id}` : rule?.category_id ? `category:${rule.category_id}` : "",
    staff_id: rule?.staff_id ? String(rule.staff_id) : "", severity: (rule?.severity ?? "MEDIUM") as Severity,
    is_enabled: rule?.is_enabled ?? true, send_email: rule?.send_email ?? false, notify_managers: rule?.notify_managers ?? true,
    notify_in_app: rule?.notify_in_app ?? true, recipient_user_ids: rule?.recipient_user_ids ?? [],
  });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const f = conditionFields(form.condition_type);
  const set = <K extends keyof typeof form>(key: K, value: (typeof form)[K]) => setForm((x) => ({ ...x, [key]: value }));

  async function save(event: React.FormEvent) {
    event.preventDefault();
    if (busy) return;
    const invalid = ruleProblem(form);
    if (invalid) { setError(invalid); return; }
    setBusy(true);
    setError("");
    const [kind, id] = form.scope.split(":");
    const body = {
      name: form.name.trim(), description: form.description.trim() || null, condition_type: form.condition_type,
      threshold: f.threshold && form.threshold !== "" ? form.threshold : null,
      period_days: f.period && form.period_days !== "" ? Number(form.period_days) : null,
      waste_measure: f.measure ? form.waste_measure : null,
      item_id: f.scopeItem && kind === "item" ? Number(id) : null, category_id: f.scopeItem && kind === "category" ? Number(id) : null,
      staff_id: f.scopeStaff && form.staff_id ? Number(form.staff_id) : null, severity: form.severity, is_enabled: form.is_enabled,
      send_email: form.send_email, notify_managers: form.notify_managers, notify_in_app: form.notify_in_app,
      recipient_user_ids: form.recipient_user_ids,
    };
    try {
      const saved = rule ? await api.put<AlertRule>(`${ALERTS_API}/rules/${rule.id}`, body) : await api.post<AlertRule>(`${ALERTS_API}/rules`, body);
      toast.success(`${saved.name} saved${saved.is_enabled ? ` and checked: ${saved.open_alerts} open alert${saved.open_alerts === 1 ? "" : "s"}` : ""}.`);
      onSaved();
      onClose();
    } catch (err: unknown) {
      setError(errorMessage(err, "Unable to save the rule."));
    } finally {
      setBusy(false);
    }
  }

  const toggleRecipient = (id: number) => set("recipient_user_ids",
    form.recipient_user_ids.includes(id) ? form.recipient_user_ids.filter((x) => x !== id) : [...form.recipient_user_ids, id]);

  return (
    <Modal open onClose={onClose} dismissible={!busy} size="lg" title={rule ? `Edit ${rule.name}` : "New alert rule"}
      description="The rule is checked straight away and again after every purchase, consumption, waste entry and inspection."
      footer={<><Button variant="secondary" onClick={onClose} disabled={busy}>Cancel</Button>
        <Button type="submit" form="rule-form" loading={busy}>{rule ? "Save rule" : "Create rule"}</Button></>}>
      <form id="rule-form" onSubmit={save} noValidate className="space-y-5">
        {error && <Alert tone="error">{error}</Alert>}
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Rule name" required className="sm:col-span-2">
            {({ id }) => <TextInput id={id} required minLength={2} maxLength={150} value={form.name} onChange={(e) => set("name", e.target.value)} data-autofocus />}
          </Field>
          <Field label="Description" className="sm:col-span-2">
            {({ id }) => <TextArea id={id} rows={2} maxLength={1000} value={form.description} onChange={(e) => set("description", e.target.value)} />}
          </Field>
          <Field label="Condition" required>
            {({ id }) => (
              <SelectInput id={id} value={form.condition_type} onChange={(e) => set("condition_type", e.target.value as Condition)}>
                {options.conditions.map((c) => <option key={c.value} value={c.value}>{c.label}</option>)}
              </SelectInput>
            )}
          </Field>
          <Field label="Severity" required>
            {({ id }) => (
              <SelectInput id={id} value={form.severity} onChange={(e) => set("severity", e.target.value as Severity)}>
                {options.severities.map((s) => <option key={s} value={s}>{titleCase(s)}</option>)}
              </SelectInput>
            )}
          </Field>
          {f.scopeItem && (
            <Field label="Applies to" hint="An item, a category, or all items.">
              {({ id, describedBy }) => (
                <SelectInput id={id} aria-describedby={describedBy} value={form.scope} onChange={(e) => set("scope", e.target.value)}>
                  <option value="">All items</option>
                  <optgroup label="Categories">{options.categories.map((c) => <option key={c.id} value={`category:${c.id}`}>{c.name}</option>)}</optgroup>
                  <optgroup label="Items">{options.items.map((i) => <option key={i.id} value={`item:${i.id}`}>{i.name}</option>)}</optgroup>
                </SelectInput>
              )}
            </Field>
          )}
          {f.scopeStaff && (
            <Field label="Staff member">
              {({ id }) => (
                <SelectInput id={id} value={form.staff_id} onChange={(e) => set("staff_id", e.target.value)}>
                  <option value="">Any staff member</option>
                  {options.staff.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
                </SelectInput>
              )}
            </Field>
          )}
          {f.measure && (
            <Field label="Measure">
              {({ id }) => (
                <SelectInput id={id} value={form.waste_measure} onChange={(e) => set("waste_measure", e.target.value as "COST" | "QUANTITY")}>
                  <option value="COST">Estimated cost (₹)</option>
                  <option value="QUANTITY">Quantity of one item</option>
                </SelectInput>
              )}
            </Field>
          )}
          {f.threshold && (
            <Field label={f.thresholdLabel} required={form.condition_type === "WASTE_LIMIT"} hint={f.thresholdHint}>
              {({ id, describedBy }) => <TextInput id={id} aria-describedby={describedBy} type="number" min="0"
                step={form.condition_type === "NEAR_EXPIRY" || form.condition_type === "TASK_OVERDUE" ? "1" : "0.001"}
                max={form.condition_type === "NEAR_EXPIRY" || form.condition_type === "TASK_OVERDUE" ? "365" : undefined} inputMode="decimal"
                required={form.condition_type === "WASTE_LIMIT"} value={form.threshold} onChange={(e) => set("threshold", e.target.value)} />}
            </Field>
          )}
          {f.period && (
            <Field label={f.periodLabel} hint={form.condition_type === "WASTE_LIMIT" ? "1 = today only." : "Default 30."}>
              {({ id, describedBy }) => <TextInput id={id} aria-describedby={describedBy} type="number" min="1" max="90" step="1"
                value={form.period_days} onChange={(e) => set("period_days", e.target.value)} />}
            </Field>
          )}
        </div>

        <fieldset className="rounded-xl border border-slate-200 p-4">
          <legend className="px-1 text-sm font-medium text-slate-800">Actions</legend>
          <div className="space-y-2.5 text-sm">
            <label className="flex items-start gap-2.5"><input type="checkbox" className="mt-0.5 h-4 w-4 accent-brand-600" checked={form.notify_managers}
              onChange={(e) => set("notify_managers", e.target.checked)} /><span><span className="font-medium text-slate-800">Notify the Kitchen Managers</span><span className="block text-xs text-slate-500">In-app notification and email to every active Kitchen Manager of the campus.</span></span></label>
            <label className="flex items-start gap-2.5"><input type="checkbox" className="mt-0.5 h-4 w-4 accent-brand-600" checked={form.notify_in_app}
              onChange={(e) => set("notify_in_app", e.target.checked)} /><span><span className="font-medium text-slate-800">In-app notification</span><span className="block text-xs text-slate-500">To the recipients chosen below.</span></span></label>
            <label className="flex items-start gap-2.5"><input type="checkbox" className="mt-0.5 h-4 w-4 accent-brand-600" checked={form.send_email}
              onChange={(e) => set("send_email", e.target.checked)} /><span><span className="font-medium text-slate-800">Send email</span><span className="block text-xs text-slate-500">To the recipients chosen below{options.email_configured ? "" : " (email is not configured: these will show as failed)"}.</span></span></label>
          </div>
          <p className="mt-4 mb-2 text-xs font-semibold tracking-wide text-slate-500 uppercase">Recipients</p>
          <div className="grid max-h-44 gap-1 overflow-y-auto sm:grid-cols-2">
            {options.users.map((u) => (
              <label key={u.id} className="flex items-center gap-2 rounded-lg px-2 py-1.5 text-sm hover:bg-slate-50">
                <input type="checkbox" className="h-4 w-4 accent-brand-600" checked={form.recipient_user_ids.includes(u.id)} onChange={() => toggleRecipient(u.id)} />
                <span className="min-w-0 truncate">{u.name}</span>
                <span className={`shrink-0 text-xs ${form.send_email && !u.has_email && form.recipient_user_ids.includes(u.id) ? "font-medium text-amber-700" : "text-slate-400"}`}>
                  {titleCase(u.role)}{u.has_email ? "" : " · no email"}</span>
              </label>
            ))}
          </div>
        </fieldset>

        <label className="flex items-center gap-2.5 text-sm"><input type="checkbox" className="h-4 w-4 accent-brand-600" checked={form.is_enabled}
          onChange={(e) => set("is_enabled", e.target.checked)} /><span className="font-medium text-slate-800">Rule enabled</span></label>
      </form>
    </Modal>
  );
}
