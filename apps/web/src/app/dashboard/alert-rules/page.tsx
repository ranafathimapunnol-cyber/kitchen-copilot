"use client";

import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { BellRing, Copy, History, Mail, Pencil, Plus, SlidersHorizontal, Trash2 } from "lucide-react";

import { api } from "@/lib/api/client";
import { errorMessage, formatDateTime } from "@/lib/payments";
import { ALERTS_API, SEVERITY_TONE, alertAccess, titleCase, type AlertOptions, type AlertRule, type Severity } from "@/lib/ops";
import { ACTION_LABEL, AUTOMATION_API, everyText, recipientText, type Catalogue, type Recipients, type SavedRule } from "@/lib/automation";
import { rupees } from "@/lib/simple";
import { useAuthorization } from "@/components/layout/AuthorizationContext";
import { ActivateModal, ClassicRuleModal, VersionsModal } from "@/components/alerts/RuleDialogs";
import Badge from "@/components/ui/Badge";
import { Card } from "@/components/ui/Card";
import ConfirmDialog from "@/components/ui/ConfirmDialog";
import IconButton from "@/components/ui/IconButton";
import PageHeader from "@/components/ui/PageHeader";
import SearchInput from "@/components/ui/SearchInput";
import SegmentedControl from "@/components/ui/SegmentedControl";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/ui/States";
import { TBody, TD, TH, THead, TR, Table } from "@/components/ui/Table";
import { cn } from "@/components/ui/cn";
import { useToast } from "@/components/ui/Toast";

/** One row of the single rule list: an automation rule, or a rule made
 * with the earlier simple form (still evaluated and editable). */
type Row = {
  key: string; id: number; kind: "automation" | "classic"; name: string; description: string | null;
  category: string; condition: string; severity: Severity; does: string[]; who: string; enabled: boolean;
  openAlerts: number; lastChecked: string | null; canEdit: boolean; auto?: SavedRule; classic?: AlertRule;
};
type StatusFilter = "" | "ON" | "OFF";

function classicCondition(r: AlertRule): string {
  const scope = r.item_name ?? r.category_name ?? r.staff_name;
  const bits: string[] = [];
  if (r.condition_type === "LOW_STOCK") bits.push(r.threshold ? `at or below ${r.threshold}` : "below item minimum");
  if (r.condition_type === "NEAR_EXPIRY") bits.push(`within ${r.threshold ?? 7} days`);
  if (r.condition_type === "TASK_OVERDUE") bits.push(`${r.threshold ?? 0}+ days overdue`);
  if (r.condition_type === "WASTE_LIMIT") bits.push(`above ${r.waste_measure === "QUANTITY" ? r.threshold : rupees(r.threshold)} in ${r.period_days ?? 1} day${(r.period_days ?? 1) === 1 ? "" : "s"}`);
  if (r.condition_type === "HYGIENE_FAIL") bits.push(`in the last ${r.period_days ?? 30} days`);
  return [r.condition_label, scope ?? "all", ...bits].join(" · ");
}

function rows(auto: SavedRule[], classic: AlertRule[], cat: Catalogue | null): Row[] {
  const people = cat?.users ?? [];
  const roles = cat?.recipient_roles ?? [];
  const fromAuto = auto.map((r): Row => {
    const who: string[] = [];
    for (const a of r.actions) {
      if ("recipients" in a && a.recipients) {
        const text = recipientText(a.recipients as Recipients, people, roles);
        if (text !== "Nobody yet" && !who.includes(text)) who.push(text);
      }
      if (Array.isArray(a.emails) && a.emails.length) who.push(`${a.emails.length} email address${a.emails.length === 1 ? "" : "es"}`);
    }
    return {
      key: `a${r.id}`, id: r.id, kind: "automation", name: r.name, description: r.description, category: r.source_label,
      condition: r.condition_text + (r.window_days ? (r.window_days === 1 ? " · today" : ` · last ${r.window_days} days`) : ""),
      severity: r.severity as Severity, does: r.actions.map((a) => ACTION_LABEL[a.type] ?? a.type), who: who.join(" · "),
      enabled: r.is_enabled, openAlerts: r.open_alerts, lastChecked: r.last_evaluated_at, canEdit: r.can_edit, auto: r,
    };
  });
  const fromClassic = classic.map((r): Row => {
    const does = [...(r.notify_managers ? ["Notify Kitchen Managers"] : []), ...(r.send_email ? ["Send email"] : []),
      ...(r.notify_in_app && r.recipients.length ? ["In-app notification"] : [])];
    const who = [...(r.notify_managers ? ["Kitchen Managers"] : []), ...((r.send_email || r.notify_in_app) ? r.recipients : [])];
    return {
      key: `c${r.id}`, id: r.id, kind: "classic", name: r.name, description: r.description, category: r.condition_label,
      condition: classicCondition(r), severity: r.severity, does: does.length ? does : ["Alert only"], who: who.join(", "),
      enabled: r.is_enabled, openAlerts: r.open_alerts, lastChecked: r.last_evaluated_at, canEdit: true, classic: r,
    };
  });
  return [...fromAuto, ...fromClassic].sort((x, y) => Number(y.enabled) - Number(x.enabled) || x.name.localeCompare(y.name));
}

export default function AlertRulesPage() {
  const toast = useToast();
  const { role, permissions } = useAuthorization();
  const can = alertAccess(role, permissions);
  const [auto, setAuto] = useState<SavedRule[] | null>(null);
  const [classic, setClassic] = useState<AlertRule[] | null>(null);
  const [cat, setCat] = useState<Catalogue | null>(null);
  const [options, setOptions] = useState<AlertOptions | null>(null);
  const [error, setError] = useState("");
  const [reloadKey, setReloadKey] = useState(0);
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState<StatusFilter>("");
  const [busy, setBusy] = useState<string | null>(null);
  const [activating, setActivating] = useState<SavedRule | null>(null);
  const [versions, setVersions] = useState<SavedRule | null>(null);
  const [editingClassic, setEditingClassic] = useState<AlertRule | null>(null);
  const [deleting, setDeleting] = useState<Row | null>(null);
  const reload = () => setReloadKey((k) => k + 1);

  useEffect(() => {
    let active = true;
    Promise.all([
      api.get<{ items: SavedRule[] }>(`${AUTOMATION_API}/rules`),
      api.get<{ items: AlertRule[] }>(`${ALERTS_API}/rules`),
      api.get<Catalogue>(`${AUTOMATION_API}/catalogue`).catch(() => null),
    ])
      .then(([a, c, k]) => { if (active) { setAuto(a.items); setClassic(c.items); setCat(k); setError(""); } })
      .catch((err: unknown) => active && setError(errorMessage(err, "Unable to load the alert rules.")));
    return () => { active = false; };
  }, [reloadKey]);

  // The simple form's options, only when someone may edit such a rule.
  useEffect(() => {
    if (!can.editRule || options) return;
    let active = true;
    api.get<AlertOptions>(`${ALERTS_API}/options`).then((o) => active && setOptions(o)).catch(() => undefined);
    return () => { active = false; };
  }, [can.editRule, options]);

  const all = useMemo(() => (auto && classic ? rows(auto, classic, cat) : null), [auto, classic, cat]);
  const term = search.trim().toLowerCase();
  const shown = (all ?? []).filter((r) => (!status || (status === "ON") === r.enabled)
    && (!term || `${r.name} ${r.category} ${r.condition}`.toLowerCase().includes(term)));
  const counts = { all: all?.length ?? 0, on: all?.filter((r) => r.enabled).length ?? 0 };

  async function run(row: Row, work: () => Promise<unknown>, done: string) {
    setBusy(row.key);
    try {
      await work();
      toast.success(done);
      reload();
    } catch (err: unknown) {
      toast.error(errorMessage(err, "That did not work."));
    } finally {
      setBusy(null);
    }
  }

  function toggle(row: Row) {
    if (row.kind === "automation") {
      // Switching on shows what the rule finds right now before it runs.
      if (!row.enabled) setActivating(row.auto!);
      else void run(row, () => api.post(`${AUTOMATION_API}/rules/${row.id}/deactivate`), `${row.name} switched off.`);
    } else {
      void run(row, () => api.patch(`${ALERTS_API}/rules/${row.id}/enabled`, { is_enabled: !row.enabled }),
        `${row.name} switched ${row.enabled ? "off" : "on"}.`);
    }
  }

  async function confirmDelete() {
    if (!deleting) return;
    const row = deleting;
    await run(row, () => api.delete(row.kind === "automation" ? `${AUTOMATION_API}/rules/${row.id}` : `${ALERTS_API}/rules/${row.id}`),
      `${row.name} deleted.`);
    setDeleting(null);
  }

  const newRule = can.createRule ? (
    <Link href="/dashboard/alert-rules/builder"
      className="inline-flex h-10 items-center gap-1.5 rounded-xl bg-brand-600 px-4 text-sm font-medium text-white shadow-sm hover:bg-brand-700">
      <Plus size={16} aria-hidden /> New rule
    </Link>
  ) : undefined;

  return (
    <div className="space-y-5 pb-6">
      <PageHeader title="Alert Rules" description="What to watch, when it raises an alert and who is told." actions={newRule} />

      <Card className="overflow-hidden">
        <div className="flex flex-col gap-3 border-b border-slate-100 p-4 sm:flex-row sm:items-center sm:justify-between">
          <SegmentedControl<StatusFilter> label="Status" value={status} onChange={setStatus} options={[
            { value: "", label: `All ${counts.all}` }, { value: "ON", label: `On ${counts.on}` },
            { value: "OFF", label: `Off ${counts.all - counts.on}` }]} />
          <div className="w-full sm:w-64"><SearchInput value={search} onChange={setSearch} placeholder="Search rules" label="Search rules" /></div>
        </div>

        {error ? <ErrorState className="m-4" message={error} onRetry={reload} />
          : !all ? <div className="p-4"><TableSkeleton rows={5} columns={6} /></div>
          : shown.length === 0 ? (
            <EmptyState compact className="m-4" icon={SlidersHorizontal} title={all.length ? "No rules match" : "No alert rules yet"}
              description={all.length ? "Change the search or status." : "For example: food waste above 15% today emails the Kitchen Managers."}
              action={!all.length ? newRule : undefined} />
          ) : (
            <Table minWidth="1040px">
              <THead><TR>
                <TH>Rule</TH><TH>Condition</TH><TH>Severity</TH><TH>Actions and recipients</TH><TH>On</TH>
                <TH align="right"><span className="sr-only">Manage</span></TH>
              </TR></THead>
              <TBody>
                {shown.map((r) => {
                  const editable = can.editRule && r.canEdit;
                  return (
                    <TR key={r.key} muted={!r.enabled}>
                      <TD>
                        <p className="font-medium text-slate-900">{r.name}</p>
                        <p className="text-xs text-slate-500">{r.category}</p>
                        {r.openAlerts > 0 && (
                          <Link href="/dashboard/alerts" className="mt-1 inline-flex items-center gap-1 text-xs font-medium text-amber-700 hover:underline">
                            <BellRing size={12} aria-hidden /> {r.openAlerts} open alert{r.openAlerts === 1 ? "" : "s"}
                          </Link>
                        )}
                      </TD>
                      <TD>
                        <p className="max-w-xs text-sm text-slate-700">{r.condition}</p>
                        <p className="text-[11px] text-slate-400">
                          {r.auto ? `${everyText(r.auto.schedule_minutes)} · ` : ""}Last checked {r.lastChecked ? formatDateTime(r.lastChecked) : "never"}
                        </p>
                        {r.auto?.last_status === "FAILED" && <p className="text-xs text-red-700">{r.auto.last_error}</p>}
                      </TD>
                      <TD><Badge tone={SEVERITY_TONE[r.severity] ?? "neutral"}>{titleCase(r.severity)}</Badge></TD>
                      <TD>
                        <p className="flex flex-wrap gap-1">
                          {r.does.map((d, i) => (
                            <span key={i} className="inline-flex items-center gap-1 rounded-full bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-700">
                              {/email/i.test(d) && <Mail size={11} aria-hidden />}{d}
                            </span>
                          ))}
                        </p>
                        {r.who && <p className="mt-1 max-w-xs truncate text-xs text-slate-500" title={r.who}>{r.who}</p>}
                      </TD>
                      <TD>
                        <button type="button" role="switch" aria-checked={r.enabled} aria-label={`${r.enabled ? "Switch off" : "Switch on"} ${r.name}`}
                          disabled={!editable || busy === r.key} onClick={() => toggle(r)}
                          className={cn("relative inline-flex h-6 w-11 items-center rounded-full transition-colors disabled:opacity-50",
                            r.enabled ? "bg-brand-600" : "bg-slate-300")}>
                          <span className={cn("inline-block h-5 w-5 rounded-full bg-white shadow transition-transform", r.enabled ? "translate-x-5" : "translate-x-0.5")} />
                        </button>
                      </TD>
                      <TD align="right">
                        <div className="flex justify-end gap-0.5">
                          {editable && (r.kind === "automation"
                            ? <Link href={`/dashboard/alert-rules/builder?id=${r.id}`} aria-label={`Edit ${r.name}`} title="Edit"
                                className="inline-flex h-8 w-8 items-center justify-center rounded-lg text-slate-500 hover:bg-slate-100 hover:text-slate-900">
                                <Pencil size={15} aria-hidden />
                              </Link>
                            : options && <IconButton size="sm" icon={<Pencil size={15} />} label={`Edit ${r.name}`} onClick={() => setEditingClassic(r.classic!)} />)}
                          {r.kind === "automation" && can.createRule && (
                            <IconButton size="sm" icon={<Copy size={15} />} label={`Duplicate ${r.name}`} disabled={busy === r.key}
                              onClick={() => void run(r, () => api.post(`${AUTOMATION_API}/rules/${r.id}/duplicate`), "Copy created. It starts switched off.")} />
                          )}
                          {r.kind === "automation" && (
                            <IconButton size="sm" icon={<History size={15} />} label={`Version history of ${r.name}`} onClick={() => setVersions(r.auto!)} />
                          )}
                          {can.deleteRule && r.canEdit && (
                            <IconButton size="sm" tone="danger" icon={<Trash2 size={15} />} label={`Delete ${r.name}`} onClick={() => setDeleting(r)} />
                          )}
                        </div>
                      </TD>
                    </TR>
                  );
                })}
              </TBody>
            </Table>
          )}
      </Card>

      <ConfirmDialog open={!!deleting} tone="danger" title="Delete this rule?" confirmLabel="Delete rule" busy={!!deleting && busy === deleting.key}
        description={deleting ? (
          <>
            <strong>{deleting.name}</strong> will be deleted.{deleting.enabled ? " Switch it off first." : ""} A rule that has raised
            alerts is kept so their history stays complete; switch it off instead.
          </>
        ) : ""}
        onConfirm={() => void confirmDelete()} onCancel={() => setDeleting(null)} />
      {activating && <ActivateModal rule={activating} onClose={() => setActivating(null)} onDone={reload} />}
      {versions && <VersionsModal rule={versions} onClose={() => setVersions(null)} />}
      {editingClassic && options && (
        <ClassicRuleModal key={editingClassic.id} rule={editingClassic} options={options} onClose={() => setEditingClassic(null)} onSaved={reload} />
      )}
    </div>
  );
}
