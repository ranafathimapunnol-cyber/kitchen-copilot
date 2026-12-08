"use client";

import { Suspense, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { ArrowLeft, ArrowRight, Plus, Trash2, Workflow, X } from "lucide-react";

import { api } from "@/lib/api/client";
import { errorMessage } from "@/lib/payments";
import { alertAccess, titleCase } from "@/lib/ops";
import {
  ACTION_LABEL, AUTOMATION_API, BUILDER_STEPS, COOLDOWNS, OTHER_SOURCE, SCHEDULES, SCOPE_LABEL, addEmails, draftFromRule, draftProblem, emptyDraft, isOther,
  newAction, rulePayload, stepProblem, type ActionDraft, type ActionType, type Catalogue, type ConditionRow, type Group,
  type Operator, type Preview, type Recipients, type RuleDraft, type SavedRule, type StepId,
} from "@/lib/automation";
import { useAuthorization } from "@/components/layout/AuthorizationContext";
import PreviewSummary from "@/components/alerts/PreviewSummary";
import Alert from "@/components/ui/Alert";
import Badge from "@/components/ui/Badge";
import Button from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { Field, SelectInput, TextArea, TextInput } from "@/components/ui/Field";
import IconButton from "@/components/ui/IconButton";
import PageHeader from "@/components/ui/PageHeader";
import { ErrorState, TableSkeleton } from "@/components/ui/States";
import { cn } from "@/components/ui/cn";
import { useToast } from "@/components/ui/Toast";

const TASK_CATEGORIES = ["GENERAL", "INVENTORY", "PURCHASE", "STOCK_COUNT", "GOODS_RECEIPT", "MEAL_PREPARATION", "CLEANING", "WASTE"];

export default function RuleBuilderPage() {
  return (
    <Suspense fallback={<TableSkeleton rows={4} columns={2} />}>
      <RuleBuilder />
    </Suspense>
  );
}

function RuleBuilder() {
  const router = useRouter();
  const toast = useToast();
  const params = useSearchParams();
  const ruleId = Number(params.get("id")) || null;
  const { role, permissions } = useAuthorization();
  const can = alertAccess(role, permissions);
  const [cat, setCat] = useState<Catalogue | null>(null);
  const [saved, setSaved] = useState<SavedRule | null>(null);
  const [draft, setDraft] = useState<RuleDraft>(emptyDraft);
  const [step, setStep] = useState<StepId>("source");
  const [error, setError] = useState("");
  const [preview, setPreview] = useState<Preview | null>(null);
  const [previewError, setPreviewError] = useState("");
  const [busy, setBusy] = useState(false);
  const [confirmed, setConfirmed] = useState(false);

  useEffect(() => {
    let active = true;
    Promise.all([api.get<Catalogue>(`${AUTOMATION_API}/catalogue`),
      ruleId ? api.get<SavedRule>(`${AUTOMATION_API}/rules/${ruleId}`) : Promise.resolve(null)])
      .then(([c, r]) => {
        if (!active) return;
        setCat(c);
        if (r) { setSaved(r); setDraft(draftFromRule(r)); }
      })
      .catch((err: unknown) => active && setError(errorMessage(err, "Unable to load the rule builder.")));
    return () => { active = false; };
  }, [ruleId]);

  const source = useMemo(() => cat?.sources.find((s) => s.key === draft.data_source), [cat, draft.data_source]);
  // An "Other" source has no scope or conditions to set, so those steps are skipped.
  const steps = isOther(draft) ? BUILDER_STEPS.filter((s) => s.id !== "scope" && s.id !== "conditions") : BUILDER_STEPS;
  const index = steps.findIndex((s) => s.id === step);
  const problem = stepProblem(step, draft, source);
  const update = (patch: Partial<RuleDraft>) => { setDraft((d) => ({ ...d, ...patch })); setPreview(null); setConfirmed(false); };

  async function loadPreview() {
    setPreview(null);
    setPreviewError("");
    try {
      setPreview(await api.post<Preview>(`${AUTOMATION_API}/rules/preview`, rulePayload(draft, source)));
    } catch (err: unknown) {
      setPreviewError(errorMessage(err, "The preview could not be built."));
    }
  }

  function go(to: StepId) {
    setStep(to);
    if (to === "preview" || to === "confirm") void loadPreview();
  }

  async function save(activate: boolean) {
    const blocking = draftProblem(draft, source);
    if (blocking) { setStep(blocking.step); toast.error(blocking.message); return; }
    setBusy(true);
    try {
      const body = rulePayload(draft, source, true);
      const rule = saved
        ? await api.put<SavedRule>(`${AUTOMATION_API}/rules/${saved.id}`, body)
        : await api.post<SavedRule>(`${AUTOMATION_API}/rules`, body);
      if (activate && !rule.is_enabled) await api.post(`${AUTOMATION_API}/rules/${rule.id}/activate`, { confirm: true });
      toast.success(activate ? "Rule saved and active." : saved?.is_enabled ? "Changes saved; the rule stays active." : "Rule saved (inactive).");
      router.push("/dashboard/alert-rules");
    } catch (err: unknown) {
      toast.error(errorMessage(err, "The rule could not be saved."));
    } finally {
      setBusy(false);
    }
  }

  if (!can.createRule && !can.editRule) {
    return <div className="space-y-6"><Alert tone="warning" title="Not available">You do not have permission to manage alert rules.</Alert></div>;
  }

  return (
    <div className="space-y-6 pb-6">
      <PageHeader eyebrow="Alerts" icon={Workflow} title={saved ? `Edit “${saved.name}”` : "New automation rule"}
        description="Seven steps: what to watch, where, when it counts, how urgent, what happens, what it finds now, and saving." />
      {error ? <ErrorState message={error} onRetry={() => window.location.reload()} /> : !cat ? <TableSkeleton rows={5} columns={2} /> : (
        <div className="grid gap-6 lg:grid-cols-[220px_minmax(0,1fr)]">
          <nav aria-label="Rule builder steps">
            <ol className="flex gap-1 overflow-x-auto lg:flex-col">
              {steps.map((s, i) => {
                const reachable = i <= index || steps.slice(0, i).every((p) => !stepProblem(p.id, draft, source));
                return (
                  <li key={s.id} className="shrink-0">
                    <button type="button" disabled={!reachable} onClick={() => go(s.id)} aria-current={s.id === step ? "step" : undefined}
                      className={cn("flex w-full items-center gap-2 rounded-xl px-3 py-2 text-left text-sm transition-colors",
                        s.id === step ? "bg-brand-50 font-medium text-brand-800" : "text-slate-600 hover:bg-slate-50 disabled:opacity-40")}>
                      <span className={cn("flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-xs tabular-nums",
                        s.id === step ? "bg-brand-600 text-white" : "bg-slate-100 text-slate-600")}>{i + 1}</span>
                      {s.label}
                    </button>
                  </li>
                );
              })}
            </ol>
          </nav>

          <Card className="min-w-0 space-y-5 p-5">
            {step === "source" && <SourceStep cat={cat} draft={draft} update={update} />}
            {step === "scope" && source && <ScopeStep cat={cat} draft={draft} update={update} source={source} />}
            {step === "conditions" && source && <ConditionsStep cat={cat} draft={draft} update={update} metrics={source.metrics} />}
            {step === "timing" && <TimingStep cat={cat} draft={draft} update={update} />}
            {step === "actions" && <ActionsStep cat={cat} draft={draft} update={update} />}
            {(step === "preview" || step === "confirm") && (
              previewError ? <Alert tone="error" title="Preview failed">{previewError}</Alert>
                : !preview ? <TableSkeleton rows={3} columns={3} /> : <PreviewSummary preview={preview} />
            )}
            {step === "confirm" && preview && (
              <div className="space-y-3 rounded-xl border border-slate-200 bg-slate-50/60 p-4">
                <label className="flex items-start gap-2 text-sm text-slate-700">
                  <input type="checkbox" className="mt-0.5" checked={confirmed} onChange={(e) => setConfirmed(e.target.checked)} />
                  I have checked the preview. {preview.expected_alerts > 0
                    ? `${saved?.is_enabled ? "Saving" : "Activating"} raises ${preview.expected_alerts} alert${preview.expected_alerts === 1 ? "" : "s"} now and runs the actions.`
                    : "Nothing matches now; the rule starts checking on its schedule."}
                </label>
                <div className="flex flex-wrap gap-2">
                  {saved?.is_enabled ? (
                    <Button loading={busy} disabled={!confirmed} onClick={() => void save(false)}>Save changes</Button>
                  ) : (<>
                    <Button loading={busy} disabled={!confirmed} onClick={() => void save(true)}>Save and activate</Button>
                    <Button variant="secondary" loading={busy} onClick={() => void save(false)}>Save as inactive</Button>
                  </>)}
                </div>
              </div>
            )}

            {problem && step !== "preview" && step !== "confirm" && <p className="text-sm text-amber-700" role="status">{problem}</p>}
            <div className="flex justify-between border-t border-slate-100 pt-4">
              {index > 0 ? <Button variant="secondary" icon={<ArrowLeft size={15} aria-hidden />} onClick={() => go(steps[index - 1].id)}>Back</Button>
                : <Link href="/dashboard/alert-rules" className="text-sm font-medium text-slate-600 hover:underline">Cancel</Link>}
              {index < steps.length - 1 && (
                <Button icon={<ArrowRight size={15} aria-hidden />} disabled={!!problem && step !== "preview"} onClick={() => go(steps[index + 1].id)}>Next</Button>
              )}
            </div>
          </Card>
        </div>
      )}
    </div>
  );
}

type StepProps = { cat: Catalogue; draft: RuleDraft; update: (p: Partial<RuleDraft>) => void };

function SourceStep({ cat, draft, update }: StepProps) {
  return (
    <>
      <Field label="Rule name">
        {({ id }) => <TextInput id={id} maxLength={150} value={draft.name} onChange={(e) => update({ name: e.target.value })} placeholder="Food waste above 15%" />}
      </Field>
      <Field label="Description" hint="Optional: why this rule exists.">
        {({ id, describedBy }) => <TextArea id={id} aria-describedby={describedBy} rows={2} maxLength={1000} value={draft.description} onChange={(e) => update({ description: e.target.value })} />}
      </Field>
      <fieldset>
        <legend className="mb-2 text-sm font-medium text-slate-800">What should the rule watch?</legend>
        <div className="grid gap-2 sm:grid-cols-2">
          {cat.sources.map((s) => (
            <label key={s.key} className={cn("cursor-pointer rounded-xl border px-3 py-2.5 transition-colors",
              draft.data_source === s.key ? "border-brand-400 bg-brand-50/60 ring-2 ring-brand-500/15" : "border-slate-200 hover:border-slate-300")}>
              <input type="radio" name="source" className="sr-only" checked={draft.data_source === s.key}
                onChange={() => update({ data_source: s.key, scope: {}, groups: [{ logic: "AND", conditions: [{ metric: "", operator: "gt", value: "" }] }] })} />
              <span className="block text-sm font-medium text-slate-900">{s.label}</span>
              <span className="block text-xs text-slate-600">{s.description}</span>
            </label>
          ))}
          {cat.other_source && (
            <label className={cn("rounded-xl border px-3 py-2.5 transition-colors",
              cat.other_source.ready ? "cursor-pointer" : "cursor-not-allowed opacity-60",
              isOther(draft) ? "border-brand-400 bg-brand-50/60 ring-2 ring-brand-500/15" : "border-slate-200 hover:border-slate-300")}>
              <input type="radio" name="source" className="sr-only" checked={isOther(draft)} disabled={!cat.other_source.ready}
                onChange={() => update({ data_source: OTHER_SOURCE, scope: {} })} />
              <span className="flex items-center gap-2 text-sm font-medium text-slate-900">
                {cat.other_source.label}
                {!cat.other_source.ready && <Badge tone="warning">Awaiting migration</Badge>}
              </span>
              <span className="block text-xs text-slate-600">{cat.other_source.description}</span>
            </label>
          )}
        </div>
        {isOther(draft) && (
          <div className="mt-3">
            <Field label="Data source name" hint="2 to 100 characters. The rule is recorded under this name; it is not checked automatically.">
              {({ id, describedBy }) => <TextInput id={id} aria-describedby={describedBy} maxLength={100} value={draft.other_source}
                onChange={(e) => update({ other_source: e.target.value })} placeholder="Gas cylinder deliveries" />}
            </Field>
          </div>
        )}
        <p className="mt-2 text-xs text-slate-500">Menus and ingredient availability are not offered: the app has no ingredient-requirement calculation to base them on.</p>
      </fieldset>
    </>
  );
}

function ScopeStep({ cat, draft, update, source }: StepProps & { source: NonNullable<Catalogue["sources"][number]> }) {
  return (
    <>
      <p className="text-sm text-slate-600">Each <span className="font-medium">{source.subject}</span> is checked on its own and can raise its own alert.</p>
      {source.windowed && (
        <Field label="Period" hint="Figures are added up over this many days, ending today (campus time).">
          {({ id, describedBy }) => (
            <SelectInput id={id} aria-describedby={describedBy} value={draft.window_days} onChange={(e) => update({ window_days: e.target.value })}>
              {[["1", "Today"], ["7", "Last 7 days"], ["14", "Last 14 days"], ["30", "Last 30 days"], ["90", "Last 90 days"]].map(([v, l]) => <option key={v} value={v}>{l}</option>)}
            </SelectInput>
          )}
        </Field>
      )}
      {source.scopes.length === 0 && <p className="text-sm text-slate-500">This data source covers the whole campus.</p>}
      {source.scopes.map((k) => (
        <Field key={k} label={`${SCOPE_LABEL[k]} (optional)`}>
          {({ id }) => (
            <SelectInput id={id} value={draft.scope[k] ?? ""} onChange={(e) => update({ scope: { ...draft.scope, [k]: e.target.value } })}>
              <option value="">All</option>
              {cat.scopes[k].map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}
            </SelectInput>
          )}
        </Field>
      ))}
    </>
  );
}

function ConditionsStep({ cat, draft, update, metrics }: StepProps & { metrics: Catalogue["sources"][number]["metrics"] }) {
  const setGroup = (i: number, g: Group) => update({ groups: draft.groups.map((x, j) => (j === i ? g : x)) });
  const setRow = (gi: number, ri: number, row: ConditionRow) =>
    setGroup(gi, { ...draft.groups[gi], conditions: draft.groups[gi].conditions.map((c, j) => (j === ri ? row : c)) });
  return (
    <>
      {draft.groups.length > 1 && (
        <Field label="Groups are combined with">
          {({ id }) => <SelectInput id={id} value={draft.logic} onChange={(e) => update({ logic: e.target.value as RuleDraft["logic"] })}>
            <option value="AND">AND: every group must hold</option><option value="OR">OR: any group is enough</option></SelectInput>}
        </Field>
      )}
      {draft.groups.map((g, gi) => (
        <fieldset key={gi} className="space-y-3 rounded-xl border border-slate-200 p-3">
          <div className="flex items-center justify-between gap-2">
            <legend className="text-sm font-medium text-slate-800">Group {gi + 1}</legend>
            <div className="flex items-center gap-2">
              {g.conditions.length > 1 && (
                <SelectInput aria-label={`Combine conditions of group ${gi + 1}`} value={g.logic} onChange={(e) => setGroup(gi, { ...g, logic: e.target.value as Group["logic"] })}>
                  <option value="AND">All must hold (AND)</option><option value="OR">Any is enough (OR)</option></SelectInput>
              )}
              {draft.groups.length > 1 && <IconButton label={`Remove group ${gi + 1}`} icon={<Trash2 size={15} />} onClick={() => update({ groups: draft.groups.filter((_, j) => j !== gi) })} />}
            </div>
          </div>
          {g.conditions.map((c, ri) => {
            const metric = metrics.find((m) => m.key === c.metric);
            const ops = cat.operators.filter((o) => metric?.kind !== "status" || ["eq", "ne"].includes(o.key));
            return (
              <div key={ri} className="grid gap-2 sm:grid-cols-[minmax(0,2fr)_minmax(0,1.2fr)_minmax(0,1fr)_auto]">
                <SelectInput aria-label="Measure" value={c.metric} onChange={(e) => {
                  const m = metrics.find((x) => x.key === e.target.value);
                  setRow(gi, ri, { metric: e.target.value, operator: m?.kind === "status" ? "eq" : c.operator, value: "" });
                }}>
                  <option value="">Choose a measure…</option>
                  {metrics.map((m) => <option key={m.key} value={m.key}>{m.label}</option>)}
                </SelectInput>
                <SelectInput aria-label="Comparison" value={c.operator} onChange={(e) => setRow(gi, ri, { ...c, operator: e.target.value as Operator })}>
                  {ops.map((o) => <option key={o.key} value={o.key}>{o.label}</option>)}
                </SelectInput>
                {metric?.kind === "status" ? (
                  <SelectInput aria-label="Value" value={c.value} onChange={(e) => setRow(gi, ri, { ...c, value: e.target.value })}>
                    <option value="">Choose…</option>
                    {metric.choices.map((v) => <option key={v} value={v}>{titleCase(v)}</option>)}
                  </SelectInput>
                ) : (
                  <TextInput aria-label="Value" value={c.value} onChange={(e) => setRow(gi, ri, { ...c, value: e.target.value })}
                    placeholder={metric?.kind === "date" ? "today-7" : metric?.kind === "percent" ? "15" : "0"}
                    inputMode={metric?.kind === "date" ? "text" : "decimal"} />
                )}
                <IconButton label="Remove condition" icon={<Trash2 size={15} />} disabled={g.conditions.length === 1}
                  onClick={() => setGroup(gi, { ...g, conditions: g.conditions.filter((_, j) => j !== ri) })} />
                {metric?.description && <p className="text-xs text-slate-500 sm:col-span-4">{metric.description}{metric.kind === "percent" ? " (in %)" : metric.kind === "money" ? " (in ₹)" : ""}</p>}
              </div>
            );
          })}
          {g.conditions.length < cat.limits.conditions && (
            <Button size="sm" variant="ghost" icon={<Plus size={14} aria-hidden />} onClick={() => setGroup(gi, { ...g, conditions: [...g.conditions, { metric: "", operator: "gt", value: "" }] })}>Add condition</Button>
          )}
        </fieldset>
      ))}
      {draft.groups.length < cat.limits.groups && (
        <Button size="sm" variant="secondary" icon={<Plus size={14} aria-hidden />} onClick={() => update({ groups: [...draft.groups, { logic: "AND", conditions: [{ metric: "", operator: "gt", value: "" }] }] })}>Add group</Button>
      )}
      <p className="text-xs text-slate-500">A measure with no value (for example a waste percentage when no food was used) never meets a condition.</p>
    </>
  );
}

function TimingStep({ cat, draft, update }: StepProps) {
  return (
    <>
      <Field label="Severity">
        {({ id }) => <SelectInput id={id} value={draft.severity} onChange={(e) => update({ severity: e.target.value as RuleDraft["severity"] })}>
          {cat.severities.map((s) => <option key={s} value={s}>{titleCase(s)}</option>)}</SelectInput>}
      </Field>
      <Field label="Check" hint="Rules about stock, waste and inspections are also checked straight after those records change.">
        {({ id, describedBy }) => <SelectInput id={id} aria-describedby={describedBy} value={draft.schedule_minutes} onChange={(e) => update({ schedule_minutes: e.target.value })}>
          {SCHEDULES.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}</SelectInput>}
      </Field>
      <Field label="Cooldown" hint="After an alert, the same record does not alert again for this long, even once it is resolved.">
        {({ id, describedBy }) => <SelectInput id={id} aria-describedby={describedBy} value={draft.cooldown_minutes} onChange={(e) => update({ cooldown_minutes: e.target.value })}>
          {COOLDOWNS.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}</SelectInput>}
      </Field>
      <label className="flex items-start gap-2 text-sm text-slate-700">
        <input type="checkbox" className="mt-0.5" checked={draft.notify_recovery} onChange={(e) => update({ notify_recovery: e.target.checked })} />
        Tell the email and in-app recipients when the condition clears (the alert is then resolved automatically either way).
      </label>
    </>
  );
}

function ActionsStep({ cat, draft, update }: StepProps) {
  const set = (i: number, a: ActionDraft) => update({ actions: draft.actions.map((x, j) => (j === i ? a : x)) });
  const available = cat.action_types.filter((t) => !["CREATE_TASK", "ESCALATE", "REQUIRE_ACK"].includes(t.key) || !draft.actions.some((a) => a.type === t.key));
  return (
    <>
      {!cat.email_configured && <Alert tone="warning" title="Email is not configured">Email actions are recorded as failed until SMTP is set up on the server.</Alert>}
      {draft.actions.map((a, i) => (
        <fieldset key={i} className="space-y-3 rounded-xl border border-slate-200 p-3">
          <div className="flex items-center justify-between">
            <legend className="text-sm font-medium text-slate-800">{i + 1}. {ACTION_LABEL[a.type]}</legend>
            <IconButton label={`Remove ${ACTION_LABEL[a.type]}`} icon={<Trash2 size={15} />} onClick={() => update({ actions: draft.actions.filter((_, j) => j !== i) })} />
          </div>
          <ActionFields cat={cat} action={a} onChange={(next) => set(i, next)} />
        </fieldset>
      ))}
      {draft.actions.length < cat.limits.actions && (
        <div className="flex flex-wrap gap-2">
          {available.map((t) => <Button key={t.key} size="sm" variant="secondary" icon={<Plus size={14} aria-hidden />}
            onClick={() => update({ actions: [...draft.actions, newAction(t.key as ActionType)] })}>{t.label}</Button>)}
        </div>
      )}
      <p className="text-xs text-slate-500">Alerts only inform and create tasks. They never approve, pay, receive or adjust anything.</p>
    </>
  );
}

function ActionFields({ cat, action: a, onChange }: { cat: Catalogue; action: ActionDraft; onChange: (a: ActionDraft) => void }) {
  if (a.type === "EMAIL") return (
    <>
      <RecipientPicker cat={cat} value={a.recipients} onChange={(r) => onChange({ ...a, recipients: r })} emailOnly />
      <ExtraEmails value={a.emails} onChange={(emails) => onChange({ ...a, emails })} />
      <p className="text-xs text-slate-500">Sent in the Kitchen Copilot alert email design, with the alert details and a View Alert button.</p>
      <Field label="Subject (optional)" hint={`Leave empty for “[HIGH] Food Waste Alert – Campus”. Placeholders: ${cat.placeholders.slice(0, 4).map((p) => `{{${p}}}`).join(" ")}`}>
        {({ id, describedBy }) => <TextInput id={id} aria-describedby={describedBy} maxLength={200} value={a.subject} onChange={(e) => onChange({ ...a, subject: e.target.value })} />}
      </Field>
      <Field label="Opening line (optional)">
        {({ id }) => <TextInput id={id} maxLength={500} value={a.intro} onChange={(e) => onChange({ ...a, intro: e.target.value })} />}
      </Field>
      <label className="flex items-center gap-2 text-sm text-slate-700">
        <input type="checkbox" checked={a.attach} onChange={(e) => onChange({ ...a, attach: e.target.checked })} /> Attach a report
      </label>
      {a.attach && <ReportFields cat={cat} report={a.report} format={a.format} days={a.period_days} onChange={(r) => onChange({ ...a, ...r })} />}
    </>
  );
  if (a.type === "IN_APP") return <RecipientPicker cat={cat} value={a.recipients} onChange={(r) => onChange({ ...a, recipients: r })} />;
  if (a.type === "REQUIRE_ACK") return (
    <>
      <RecipientPicker cat={cat} value={a.recipients} onChange={(r) => onChange({ ...a, recipients: r })} />
      <Field label="Remind after (minutes, optional)" hint="Those who have not acknowledged are reminded once, in-app and by email.">
        {({ id, describedBy }) => <TextInput id={id} aria-describedby={describedBy} inputMode="numeric" value={a.remind_after_minutes} onChange={(e) => onChange({ ...a, remind_after_minutes: e.target.value })} />}
      </Field>
    </>
  );
  if (a.type === "CREATE_TASK") return (
    <div className="grid gap-3 sm:grid-cols-2">
      <Field label="Assign to">
        {({ id }) => <SelectInput id={id} value={a.assignee_id} onChange={(e) => onChange({ ...a, assignee_id: e.target.value })}>
          <option value="">Choose…</option>
          {cat.users.filter((u) => u.assignable).map((u) => <option key={u.id} value={u.id}>{u.name} ({titleCase(u.role)})</option>)}
        </SelectInput>}
      </Field>
      <Field label="Priority">
        {({ id }) => <SelectInput id={id} value={a.priority} onChange={(e) => onChange({ ...a, priority: e.target.value })}>
          {cat.task_priorities.map((p) => <option key={p} value={p}>{titleCase(p)}</option>)}</SelectInput>}
      </Field>
      <Field label="Category">
        {({ id }) => <SelectInput id={id} value={a.category} onChange={(e) => onChange({ ...a, category: e.target.value })}>
          {TASK_CATEGORIES.map((c) => <option key={c} value={c}>{titleCase(c)}</option>)}</SelectInput>}
      </Field>
      <Field label="Due (days after the alert)">
        {({ id }) => <TextInput id={id} inputMode="numeric" value={a.due_in_days} onChange={(e) => onChange({ ...a, due_in_days: e.target.value })} />}
      </Field>
      <Field label="Task title (optional)" hint="Defaults to the alert's title. One open task per rule and record.">
        {({ id, describedBy }) => <TextInput id={id} aria-describedby={describedBy} maxLength={150} value={a.title} onChange={(e) => onChange({ ...a, title: e.target.value })} />}
      </Field>
    </div>
  );
  if (a.type === "GENERATE_REPORT") return <ReportFields cat={cat} report={a.report} format={a.format} days={a.period_days} onChange={(r) => onChange({ ...a, ...r })} />;
  // ESCALATE
  return (
    <>
      <Field label="Stop escalating when the alert is">
        {({ id }) => <SelectInput id={id} value={a.stop_when} onChange={(e) => onChange({ ...a, stop_when: e.target.value as "ACKNOWLEDGED" | "RESOLVED" })}>
          <option value="ACKNOWLEDGED">Acknowledged (or resolved)</option><option value="RESOLVED">Resolved</option></SelectInput>}
      </Field>
      {a.levels.map((l, li) => (
        <div key={li} className="space-y-2 rounded-lg bg-slate-50 p-3">
          <div className="flex items-center justify-between">
            <p className="text-sm font-medium text-slate-800">Level {li + 1}</p>
            {a.levels.length > 1 && <IconButton label={`Remove level ${li + 1}`} icon={<Trash2 size={14} />} onClick={() => onChange({ ...a, levels: a.levels.filter((_, j) => j !== li) })} />}
          </div>
          <Field label="After (minutes)">
            {({ id }) => <TextInput id={id} inputMode="numeric" value={l.delay_minutes} onChange={(e) => onChange({ ...a, levels: a.levels.map((x, j) => (j === li ? { ...x, delay_minutes: e.target.value } : x)) })} />}
          </Field>
          <div className="flex gap-4 text-sm text-slate-700">
            {(["EMAIL", "IN_APP"] as const).map((ch) => (
              <label key={ch} className="flex items-center gap-1.5">
                <input type="checkbox" checked={l.channels.includes(ch)} onChange={(e) => onChange({ ...a, levels: a.levels.map((x, j) => (j === li
                  ? { ...x, channels: e.target.checked ? [...x.channels, ch] : x.channels.filter((c) => c !== ch) } : x)) })} />
                {ch === "EMAIL" ? "Email" : "In-app"}
              </label>
            ))}
          </div>
          <RecipientPicker cat={cat} value={l.recipients} onChange={(r) => onChange({ ...a, levels: a.levels.map((x, j) => (j === li ? { ...x, recipients: r } : x)) })} />
        </div>
      ))}
      {a.levels.length < cat.limits.escalation_levels && (
        <Button size="sm" variant="ghost" icon={<Plus size={14} aria-hidden />} onClick={() => onChange({ ...a, levels: [...a.levels,
          { delay_minutes: String((+(a.levels.at(-1)?.delay_minutes ?? 0) || 0) * 2 || 30), recipients: { users: [], roles: [] }, channels: ["EMAIL", "IN_APP"] }] })}>Add level</Button>
      )}
    </>
  );
}

function ReportFields({ cat, report, format, days, onChange }: { cat: Catalogue; report: string; format: "PDF" | "CSV"; days: string;
  onChange: (r: { report: string; format: "PDF" | "CSV"; period_days: string }) => void }) {
  return (
    <div className="grid gap-3 sm:grid-cols-3">
      <Field label="Report">
        {({ id }) => <SelectInput id={id} value={report} onChange={(e) => onChange({ report: e.target.value, format, period_days: days })}>
          <option value="">Choose…</option>{cat.reports.map((r) => <option key={r.key} value={r.key}>{r.title}</option>)}</SelectInput>}
      </Field>
      <Field label="Format">
        {({ id }) => <SelectInput id={id} value={format} onChange={(e) => onChange({ report, format: e.target.value as "PDF" | "CSV", period_days: days })}>
          <option value="PDF">PDF</option><option value="CSV">CSV</option></SelectInput>}
      </Field>
      <Field label="Period (days)">
        {({ id }) => <TextInput id={id} inputMode="numeric" value={days} onChange={(e) => onChange({ report, format, period_days: e.target.value })} />}
      </Field>
    </div>
  );
}

/** Addresses typed by hand: they receive the email only, with no account. */
function ExtraEmails({ value, onChange }: { value: string[]; onChange: (emails: string[]) => void }) {
  const [text, setText] = useState("");
  const [errors, setErrors] = useState<string[]>([]);
  const commit = () => {
    if (!text.trim()) return;
    const result = addEmails(value, text);
    setErrors(result.errors);
    if (result.emails.length !== value.length) onChange(result.emails);
    // Keep only what was refused, so it can be corrected.
    setText(result.rejected.join(", "));
  };
  return (
    <div className="space-y-2">
      <Field label="Additional email recipients" hint="Addresses outside the app, separated by commas. They get the email only; no account or access.">
        {({ id, describedBy }) => (
          <div className="flex gap-2">
            <TextInput id={id} aria-describedby={describedBy} aria-invalid={errors.length > 0 || undefined} type="text" inputMode="email"
              autoComplete="off" placeholder="manager@example.com, supervisor@example.com" value={text}
              onChange={(e) => { setText(e.target.value); if (errors.length) setErrors([]); }}
              onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); commit(); } }}
              onBlur={commit} />
            <Button type="button" variant="secondary" onClick={commit} disabled={!text.trim()}>Add</Button>
          </div>
        )}
      </Field>
      {errors.length > 0 && (
        <ul className="space-y-0.5 text-xs text-red-700" role="alert">{errors.map((m) => <li key={m}>{m}</li>)}</ul>
      )}
      {value.length > 0 && (
        <ul className="flex flex-wrap gap-1.5" aria-label="Additional email recipients">
          {value.map((email) => (
            <li key={email} className="inline-flex items-center gap-1 rounded-full border border-slate-200 bg-slate-50 py-0.5 pr-1 pl-2.5 text-xs text-slate-700">
              {email}
              <button type="button" aria-label={`Remove ${email}`} onClick={() => onChange(value.filter((x) => x !== email))}
                className="rounded-full p-0.5 text-slate-400 hover:bg-slate-200 hover:text-slate-700">
                <X className="h-3 w-3" aria-hidden />
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function RecipientPicker({ cat, value, onChange, emailOnly = false }: { cat: Catalogue; value: Recipients; onChange: (r: Recipients) => void; emailOnly?: boolean }) {
  const toggle = <T,>(list: T[], item: T, on: boolean) => (on ? [...list, item] : list.filter((x) => x !== item));
  return (
    <div className="space-y-2">
      <p className="text-sm font-medium text-slate-800">Recipients</p>
      <div className="flex flex-wrap gap-3 text-sm text-slate-700">
        {cat.recipient_roles.map((r) => (
          <label key={r.key} className="flex items-center gap-1.5">
            <input type="checkbox" checked={value.roles.includes(r.key)} onChange={(e) => onChange({ ...value, roles: toggle(value.roles, r.key, e.target.checked) })} />
            All {r.label}
          </label>
        ))}
      </div>
      <details className="rounded-lg border border-slate-200 px-3 py-2">
        <summary className="cursor-pointer text-sm text-slate-700">People ({value.users.length} chosen)</summary>
        <div className="mt-2 grid max-h-48 gap-1 overflow-y-auto sm:grid-cols-2">
          {cat.users.map((u) => (
            <label key={u.id} className="flex items-center gap-1.5 text-sm text-slate-700">
              <input type="checkbox" checked={value.users.includes(u.id)} onChange={(e) => onChange({ ...value, users: toggle(value.users, u.id, e.target.checked) })} />
              {u.name} <span className="text-xs text-slate-500">({titleCase(u.role)}{emailOnly && !u.has_email ? ", no email" : ""})</span>
            </label>
          ))}
        </div>
      </details>
    </div>
  );
}
