"use client";

import { useEffect, useState } from "react";
import { Pencil, Save, Trash2, UtensilsCrossed } from "lucide-react";

import { api } from "@/lib/api/client";
import {
  DAILY_MEALS_API, checkDailyMeal, dailyMealBody, type DailyMealDraft, type DailyMealErrors, type DailyMealList,
  type DailyMealRow,
} from "@/lib/dailyMeals";
import { errorMessage, formatDay } from "@/lib/payments";
import { MEAL_TYPES, can, mealLabel, todayISO, type MealType } from "@/lib/simple";
import { useAuthorization } from "@/components/layout/AuthorizationContext";
import Alert from "@/components/ui/Alert";
import Button from "@/components/ui/Button";
import { Card, CardHeader } from "@/components/ui/Card";
import ConfirmDialog from "@/components/ui/ConfirmDialog";
import { Field, SelectInput, TextInput } from "@/components/ui/Field";
import IconButton from "@/components/ui/IconButton";
import Modal from "@/components/ui/Modal";
import PageHeader from "@/components/ui/PageHeader";
import SegmentedControl from "@/components/ui/SegmentedControl";
import Pagination from "@/components/ui/Pagination";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/ui/States";
import { TBody, TD, TH, THead, TR, Table } from "@/components/ui/Table";
import { useToast } from "@/components/ui/Toast";

const blank = (date: string): DailyMealDraft => ({ meal_date: date, meal_type: "", menu_item: "", headcount: "" });

export default function DailyMealsPage() {
  const { role, permissions } = useAuthorization();
  const toast = useToast();
  const canRead = can(role, permissions, "meal.read");
  const canCreate = can(role, permissions, "meal.create");
  const canUpdate = can(role, permissions, "meal.update");
  const canDelete = role === "ADMIN" || role === "KITCHEN_MANAGER";
  const today = todayISO();

  const [reloadKey, setReloadKey] = useState(0);
  const [draft, setDraft] = useState<DailyMealDraft>(blank(today));
  const [showErrors, setShowErrors] = useState(false);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState("");
  const [editing, setEditing] = useState<DailyMealRow | null>(null);
  const [deleting, setDeleting] = useState<DailyMealRow | null>(null);
  const [deleteBusy, setDeleteBusy] = useState(false);

  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [session, setSession] = useState("");
  const [page, setPage] = useState(1);
  const pageSize = 25;
  const [data, setData] = useState<DailyMealList | null>(null);
  const [error, setError] = useState("");

  const q = new URLSearchParams({ page: String(page), page_size: String(pageSize) });
  if (from) q.set("date_from", from);
  if (to) q.set("date_to", to);
  if (session) q.set("meal_type", session);
  const url = `${DAILY_MEALS_API}?${q.toString()}`;
  useEffect(() => {
    if (!canRead) return;
    let active = true;
    api.get<DailyMealList>(url)
      .then((r) => { if (active) { setData(r); setError(""); } })
      .catch((err: unknown) => active && setError(errorMessage(err, "Unable to load the meal records.")));
    return () => { active = false; };
  }, [url, reloadKey, canRead]);

  const errors = checkDailyMeal(draft, today);

  async function save() {
    setShowErrors(true);
    setSaveError("");
    if (Object.keys(errors).length || saving) return;
    setSaving(true);
    try {
      await api.post(DAILY_MEALS_API, dailyMealBody(draft));
      toast.success(`${mealLabel(draft.meal_type)} on ${formatDay(draft.meal_date)} recorded.`);
      // Keep the date and session for the next item of the same meal.
      setDraft({ ...draft, menu_item: "", headcount: "" });
      setShowErrors(false);
      setReloadKey((k) => k + 1);
    } catch (err: unknown) {
      setSaveError(errorMessage(err, "Unable to save the meal."));
    } finally {
      setSaving(false);
    }
  }

  async function confirmDelete() {
    if (!deleting) return;
    setDeleteBusy(true);
    try {
      await api.delete(`${DAILY_MEALS_API}/${deleting.id}`);
      toast.success("Meal entry deleted.");
      setDeleting(null);
      setReloadKey((k) => k + 1);
    } catch (err: unknown) {
      toast.error(errorMessage(err, "Unable to delete the meal entry."));
    } finally {
      setDeleteBusy(false);
    }
  }

  return (
    <div className="space-y-6 pb-6">
      <PageHeader eyebrow="Menu" icon={UtensilsCrossed} title="Meal Records"
        description="Record each meal of the day: the date, the session, the menu item served and the headcount." />

      <SegmentedControl<string> label="Meal session" value={session} onChange={(v) => {
        setSession(v); setPage(1);
        if (v) setDraft((d) => (d.meal_type === v ? d : { ...d, meal_type: v as MealType, menu_item: "" }));
      }} options={[{ value: "", label: "All sessions" }, ...MEAL_TYPES.map((m) => ({ value: m.value, label: m.label }))]} />

      {canCreate && (
        <Card>
          <CardHeader icon={UtensilsCrossed} iconTone="brand" title="Record a meal" />
          <div className="space-y-4 border-t border-slate-100 p-4 sm:p-5">
            {saveError && <Alert tone="error" onDismiss={() => setSaveError("")}>{saveError}</Alert>}
            <MealFields draft={draft} onChange={setDraft} errors={showErrors ? errors : {}} today={today} idPrefix="new" />
            <div className="flex justify-end">
              <Button icon={<Save size={16} aria-hidden />} loading={saving} onClick={() => void save()}>Save meal</Button>
            </div>
          </div>
        </Card>
      )}

      {canRead && (
        <Card>
          <CardHeader icon={UtensilsCrossed} title={session ? `${mealLabel(session)} records` : "All meal records"}
            subtitle={data ? `${data.total} entr${data.total === 1 ? "y" : "ies"} · ${data.headcount_total.toLocaleString("en-IN")} people served` : undefined} />
          <div className="flex flex-wrap items-center gap-2 border-t border-slate-100 p-4 text-sm text-slate-500">
            <label htmlFor="dm-from">From</label>
            <div className="w-40 shrink-0"><TextInput id="dm-from" type="date" value={from} max={today} onChange={(e) => { setFrom(e.target.value); setPage(1); }} /></div>
            <label htmlFor="dm-to">to</label>
            <div className="w-40 shrink-0"><TextInput id="dm-to" type="date" value={to} max={today} onChange={(e) => { setTo(e.target.value); setPage(1); }} /></div>
            {(from || to || session) && <Button size="sm" variant="ghost" onClick={() => { setFrom(""); setTo(""); setSession(""); setPage(1); }}>Clear</Button>}
          </div>
          {error ? <ErrorState className="m-4" message={error} onRetry={() => setReloadKey((k) => k + 1)} />
            : !data ? <div className="p-4"><TableSkeleton rows={4} columns={4} /></div>
            : data.items.length === 0 ? <EmptyState compact className="m-4" icon={UtensilsCrossed} title="No meals recorded"
                description={from || to || session ? "Change the filters to see other days." : "Recorded meals appear here, newest first."} />
            : (
              <>
                <Table minWidth="560px">
                  <THead>
                    <TR><TH>Date</TH><TH>Session</TH><TH>Menu item</TH><TH align="right">Headcount</TH>
                      {(canUpdate || canDelete) && <TH align="right"><span className="sr-only">Actions</span></TH>}</TR>
                  </THead>
                  <TBody>
                    {data.items.map((r) => (
                      <TR key={r.id}>
                        <TD>{formatDay(r.meal_date)}</TD>
                        <TD>{mealLabel(r.meal_type)}</TD>
                        <TD className="font-medium text-slate-900">{r.menu_item}</TD>
                        <TD align="right" className="tabular-nums">{r.headcount.toLocaleString("en-IN")}</TD>
                        {(canUpdate || canDelete) && (
                          <TD align="right">
                            <div className="flex justify-end gap-1">
                              {canUpdate && <IconButton size="sm" icon={<Pencil size={14} />} label={`Edit ${r.menu_item} on ${r.meal_date}`} onClick={() => setEditing(r)} />}
                              {canDelete && <IconButton size="sm" tone="danger" icon={<Trash2 size={14} />} label={`Delete ${r.menu_item} on ${r.meal_date}`} onClick={() => setDeleting(r)} />}
                            </div>
                          </TD>
                        )}
                      </TR>
                    ))}
                  </TBody>
                </Table>
                <div className="border-t border-slate-100 p-3">
                  <Pagination page={page} pageCount={Math.max(1, Math.ceil(data.total / pageSize))} total={data.total}
                    pageSize={pageSize} onPageChange={setPage} noun="entries" />
                </div>
              </>
            )}
        </Card>
      )}

      {editing && <EditModal row={editing} today={today} onClose={() => setEditing(null)}
        onSaved={() => { setEditing(null); setReloadKey((k) => k + 1); }} />}

      <ConfirmDialog open={!!deleting} title="Delete this meal entry?" tone="danger" confirmLabel="Delete" busy={deleteBusy}
        description={deleting ? `${deleting.menu_item} (${mealLabel(deleting.meal_type)}, ${formatDay(deleting.meal_date)}) will be removed. The deletion is recorded in the audit log.` : ""}
        onConfirm={() => void confirmDelete()} onCancel={() => setDeleting(null)} />
    </div>
  );
}

/** Date, session, menu item (from the Weekly Menu for that day) and headcount. */
function MealFields({ draft, onChange, errors, today, idPrefix }: {
  draft: DailyMealDraft; onChange: (d: DailyMealDraft) => void; errors: DailyMealErrors; today: string; idPrefix: string;
}) {
  const [menu, setMenu] = useState<{ key: string; items: string[]; has_menu: boolean } | null>(null);
  const key = draft.meal_date && draft.meal_type ? `${draft.meal_date}|${draft.meal_type}` : "";
  useEffect(() => {
    if (!key) return;
    let active = true;
    const q = new URLSearchParams({ meal_date: draft.meal_date, meal_type: draft.meal_type });
    api.get<{ items: string[]; has_menu: boolean }>(`${DAILY_MEALS_API}/menu-items?${q.toString()}`)
      .then((r) => active && setMenu({ key, ...r }))
      .catch(() => active && setMenu({ key, items: [], has_menu: false }));
    return () => { active = false; };
  }, [key, draft.meal_date, draft.meal_type]);
  const options = menu && menu.key === key ? menu.items : null;
  // The saved item stays selectable when editing, even if the menu changed since.
  const choices = options && draft.menu_item && !options.some((o) => o.toLowerCase() === draft.menu_item.toLowerCase())
    ? [...options, draft.menu_item] : options;
  const typed = options !== null && options.length === 0;

  return (
    <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
      <Field label="Date" required error={errors.meal_date}>
        {({ id, describedBy }) => <TextInput id={id} type="date" max={today} aria-describedby={describedBy} value={draft.meal_date}
          aria-invalid={!!errors.meal_date} onChange={(e) => onChange({ ...draft, meal_date: e.target.value })} />}
      </Field>
      <Field label="Meal session" required error={errors.meal_type}>
        {({ id, describedBy }) => (
          <SelectInput id={id} aria-describedby={describedBy} aria-invalid={!!errors.meal_type} value={draft.meal_type}
            data-field={`${idPrefix}-session`} onChange={(e) => onChange({ ...draft, meal_type: e.target.value as MealType | "", menu_item: "" })}>
            <option value="" disabled>Select meal session</option>
            {MEAL_TYPES.map((m) => <option key={m.value} value={m.value}>{m.label}</option>)}
          </SelectInput>
        )}
      </Field>
      <Field label="Menu item" required error={errors.menu_item}
        hint={typed ? "No menu is saved for this day and session: type the item, or add it on Weekly Menu." : undefined}>
        {({ id, describedBy }) => typed ? (
          <TextInput id={id} aria-describedby={describedBy} aria-invalid={!!errors.menu_item} maxLength={150} value={draft.menu_item}
            data-field={`${idPrefix}-item`} onChange={(e) => onChange({ ...draft, menu_item: e.target.value })} />
        ) : (
          <SelectInput id={id} aria-describedby={describedBy} aria-invalid={!!errors.menu_item} value={draft.menu_item}
            data-field={`${idPrefix}-item`} disabled={!key || choices === null} onChange={(e) => onChange({ ...draft, menu_item: e.target.value })}>
            <option value="" disabled>{!key ? "Choose the date and session first" : choices === null ? "Loading the menu…" : "Select menu item"}</option>
            {(choices ?? []).map((item) => <option key={item} value={item}>{item}</option>)}
          </SelectInput>
        )}
      </Field>
      <Field label="Headcount" required error={errors.headcount}>
        {({ id, describedBy }) => <TextInput id={id} inputMode="numeric" aria-describedby={describedBy} aria-invalid={!!errors.headcount}
          value={draft.headcount} data-field={`${idPrefix}-headcount`} onChange={(e) => onChange({ ...draft, headcount: e.target.value })} />}
      </Field>
    </div>
  );
}

function EditModal({ row, today, onClose, onSaved }: { row: DailyMealRow; today: string; onClose: () => void; onSaved: () => void }) {
  const toast = useToast();
  const [draft, setDraft] = useState<DailyMealDraft>({ meal_date: row.meal_date, meal_type: row.meal_type, menu_item: row.menu_item,
    headcount: String(row.headcount) });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [showErrors, setShowErrors] = useState(false);
  const errors = checkDailyMeal(draft, today);

  async function save() {
    setShowErrors(true);
    if (Object.keys(errors).length) return;
    setBusy(true);
    setError("");
    try {
      await api.put(`${DAILY_MEALS_API}/${row.id}`, dailyMealBody(draft));
      toast.success("Meal entry updated.");
      onSaved();
    } catch (err: unknown) {
      setError(errorMessage(err, "Unable to save the meal entry."));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal open onClose={onClose} dismissible={!busy} size="lg" title="Edit meal entry"
      footer={<><Button variant="secondary" onClick={onClose} disabled={busy}>Cancel</Button>
        <Button loading={busy} onClick={() => void save()}>Save changes</Button></>}>
      {error && <Alert tone="error" className="mb-4">{error}</Alert>}
      <MealFields draft={draft} onChange={setDraft} errors={showErrors ? errors : {}} today={today} idPrefix="edit" />
    </Modal>
  );
}
