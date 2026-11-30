"use client";

import { useCallback, useEffect, useState } from "react";
import { BookOpen, Pencil, Plus, Trash2 } from "lucide-react";

import { api } from "@/lib/api/client";
import { errorMessage, formatDay } from "@/lib/payments";
import { MEAL_TYPES, SIMPLE_API, can, mealLabel, menuLines, todayISO, type DailyMenu, type MealType } from "@/lib/simple";
import { useAuthorization } from "@/components/layout/AuthorizationContext";
import Alert from "@/components/ui/Alert";
import Badge, { type BadgeTone } from "@/components/ui/Badge";
import Button from "@/components/ui/Button";
import { Card, CardHeader } from "@/components/ui/Card";
import ConfirmDialog from "@/components/ui/ConfirmDialog";
import { Field, SelectInput, TextArea, TextInput } from "@/components/ui/Field";
import IconButton from "@/components/ui/IconButton";
import PageHeader from "@/components/ui/PageHeader";
import Pagination from "@/components/ui/Pagination";
import SearchInput from "@/components/ui/SearchInput";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/ui/States";
import { useToast } from "@/components/ui/Toast";

type ListResponse = { items: DailyMenu[]; total: number; page: number; page_size: number };
const MEAL_TONE: Record<MealType, BadgeTone> = { BREAKFAST: "warning", LUNCH: "success", DINNER: "brand" };

export default function MenuPage() {
  const { role, permissions } = useAuthorization();
  const toast = useToast();
  const canCreate = can(role, permissions, "menu.create");
  const canUpdate = can(role, permissions, "menu.update");

  const [editing, setEditing] = useState<DailyMenu | null>(null);
  const [mealType, setMealType] = useState<MealType>("LUNCH");
  const [date, setDate] = useState(todayISO());
  const [itemsText, setItemsText] = useState("");
  const [description, setDescription] = useState("");
  const [busy, setBusy] = useState(false);
  const [formError, setFormError] = useState("");

  const [data, setData] = useState<ListResponse | null>(null);
  const [error, setError] = useState("");
  const [search, setSearch] = useState("");
  const [debounced, setDebounced] = useState("");
  const [filterMeal, setFilterMeal] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [page, setPage] = useState(1);
  const [deleting, setDeleting] = useState<DailyMenu | null>(null);
  const [deleteBusy, setDeleteBusy] = useState(false);
  const pageSize = 20;

  useEffect(() => { const t = setTimeout(() => setDebounced(search), 300); return () => clearTimeout(t); }, [search]);

  const [reloadKey, setReloadKey] = useState(0);
  const load = useCallback(async () => { setReloadKey((k) => k + 1); }, []);
  const q = new URLSearchParams({ page: String(page), page_size: String(pageSize) });
  if (debounced.trim()) q.set("q", debounced.trim());
  if (filterMeal) q.set("meal_type", filterMeal);
  if (from) q.set("date_from", from);
  if (to) q.set("date_to", to);
  const url = `${SIMPLE_API}/menus?${q.toString()}`;

  useEffect(() => {
    let active = true;
    api.get<ListResponse>(url)
      .then((r) => { if (active) { setData(r); setError(""); } })
      .catch((err: unknown) => active && setError(errorMessage(err, "Unable to load menus.")));
    return () => { active = false; };
  }, [url, reloadKey]);

  function resetForm() {
    setEditing(null); setMealType("LUNCH"); setDate(todayISO()); setItemsText(""); setDescription(""); setFormError("");
  }

  function startEdit(menu: DailyMenu) {
    setEditing(menu); setMealType(menu.meal_type); setDate(menu.menu_date); setItemsText(menu.items.join("\n"));
    setDescription(menu.description ?? ""); setFormError("");
    window.scrollTo({ top: 0, behavior: "smooth" });
  }

  async function save(event: React.FormEvent) {
    event.preventDefault();
    const items = menuLines(itemsText);
    if (!items.length) { setFormError("Enter at least one menu item, one per line."); return; }
    setBusy(true);
    setFormError("");
    const body = { meal_type: mealType, menu_date: date, items, description: description.trim() || null };
    try {
      if (editing) await api.put(`${SIMPLE_API}/menus/${editing.id}`, body);
      else await api.post(`${SIMPLE_API}/menus`, body);
      toast.success(`${mealLabel(mealType)} menu for ${formatDay(date)} ${editing ? "updated" : "saved"}.`);
      resetForm();
      setPage(1);
      await load();
    } catch (err: unknown) {
      setFormError(errorMessage(err, "Unable to save the menu."));
    } finally {
      setBusy(false);
    }
  }

  async function confirmDelete() {
    if (!deleting) return;
    setDeleteBusy(true);
    try {
      await api.delete(`${SIMPLE_API}/menus/${deleting.id}`);
      toast.success("Menu deleted.");
      if (editing?.id === deleting.id) resetForm();
      setDeleting(null);
      await load();
    } catch (err: unknown) {
      toast.error(errorMessage(err, "Unable to delete the menu."));
    } finally {
      setDeleteBusy(false);
    }
  }

  const showForm = canCreate || (editing && canUpdate);

  return (
    <div className="space-y-6 pb-6">
      <PageHeader eyebrow="Menu" icon={BookOpen} title="Menus"
        description="What is served for breakfast, lunch and dinner each day." />

      {showForm && (
        <Card>
          <CardHeader icon={editing ? Pencil : Plus} iconTone="brand" title={editing ? `Edit ${mealLabel(editing.meal_type).toLowerCase()} menu of ${formatDay(editing.menu_date)}` : "Add menu"} />
          <form onSubmit={save} className="space-y-4 border-t border-slate-100 p-4 sm:p-5">
            {formError && <Alert tone="error">{formError}</Alert>}
            <div className="grid gap-4 sm:grid-cols-2">
              <Field label="Meal type" required>
                {({ id }) => (
                  <SelectInput id={id} value={mealType} onChange={(e) => setMealType(e.target.value as MealType)}>
                    {MEAL_TYPES.map((m) => <option key={m.value} value={m.value}>{m.label}</option>)}
                  </SelectInput>
                )}
              </Field>
              <Field label="Date" required>
                {({ id }) => <TextInput id={id} type="date" required value={date} onChange={(e) => setDate(e.target.value)} />}
              </Field>
            </div>
            <Field label="Menu items" required hint="One item per line.">
              {({ id, describedBy }) => <TextArea id={id} aria-describedby={describedBy} rows={6} value={itemsText}
                placeholder={"Chicken biryani\nRaita\nSalad\nGulab jamun"} onChange={(e) => setItemsText(e.target.value)} />}
            </Field>
            <Field label="Description">
              {({ id }) => <TextArea id={id} rows={2} maxLength={1000} value={description} onChange={(e) => setDescription(e.target.value)} />}
            </Field>
            <div className="flex justify-end gap-2">
              {(editing || itemsText || description) && <Button variant="secondary" onClick={resetForm} disabled={busy}>{editing ? "Cancel edit" : "Clear"}</Button>}
              <Button type="submit" loading={busy}>{editing ? "Save changes" : "Save menu"}</Button>
            </div>
          </form>
        </Card>
      )}

      <Card>
        <CardHeader icon={BookOpen} title="Menus" subtitle={data ? `${data.total} menu${data.total === 1 ? "" : "s"}` : undefined} />
        <div className="flex flex-col gap-3 border-t border-slate-100 p-4 lg:flex-row lg:items-center">
          <SearchInput label="Search menus" placeholder="Search dishes or description" value={search}
            onChange={(v) => { setSearch(v); setPage(1); }} className="lg:max-w-xs" />
          <div className="flex flex-wrap items-center gap-2 text-sm text-slate-500">
            <label className="sr-only" htmlFor="menu-meal">Meal type</label>
            <div className="w-40 shrink-0"><SelectInput id="menu-meal" value={filterMeal} onChange={(e) => { setFilterMeal(e.target.value); setPage(1); }}>
              <option value="">All meals</option>
              {MEAL_TYPES.map((m) => <option key={m.value} value={m.value}>{m.label}</option>)}
            </SelectInput></div>
            <label htmlFor="menu-from">From</label>
            <div className="w-40 shrink-0"><TextInput id="menu-from" type="date" value={from} onChange={(e) => { setFrom(e.target.value); setPage(1); }} /></div>
            <label htmlFor="menu-to">to</label>
            <div className="w-40 shrink-0"><TextInput id="menu-to" type="date" value={to} onChange={(e) => { setTo(e.target.value); setPage(1); }} /></div>
          </div>
        </div>

        {error ? <ErrorState className="m-4" message={error} onRetry={() => void load()} />
          : !data ? <div className="p-4"><TableSkeleton rows={4} columns={3} /></div>
          : data.items.length === 0 ? <EmptyState compact className="m-4" icon={BookOpen} title="No menus found"
              description={debounced || filterMeal || from || to ? "Change the search or filters." : "Saved menus appear here."} />
          : (
            <>
              <ul className="grid gap-3 border-t border-slate-100 p-4 sm:grid-cols-2 xl:grid-cols-3">
                {data.items.map((m) => (
                  <li key={m.id} className="flex flex-col rounded-xl border border-slate-200 bg-white p-4">
                    <div className="flex items-start justify-between gap-2">
                      <div>
                        <Badge tone={MEAL_TONE[m.meal_type]}>{mealLabel(m.meal_type)}</Badge>
                        <p className="mt-1.5 font-medium text-slate-900">{formatDay(m.menu_date)}</p>
                      </div>
                      {canUpdate && (
                        <div className="flex gap-1">
                          <IconButton size="sm" icon={<Pencil size={15} />} label={`Edit ${mealLabel(m.meal_type)} menu of ${m.menu_date}`} onClick={() => startEdit(m)} />
                          <IconButton size="sm" tone="danger" icon={<Trash2 size={15} />} label={`Delete ${mealLabel(m.meal_type)} menu of ${m.menu_date}`} onClick={() => setDeleting(m)} />
                        </div>
                      )}
                    </div>
                    <ul className="mt-3 flex-1 list-disc space-y-0.5 pl-5 text-sm text-slate-700">
                      {m.items.map((item) => <li key={item}>{item}</li>)}
                    </ul>
                    {m.description && <p className="mt-3 text-xs text-slate-500">{m.description}</p>}
                    {m.created_by_name && <p className="mt-3 text-[11px] text-slate-400">Added by {m.created_by_name}</p>}
                  </li>
                ))}
              </ul>
              <div className="border-t border-slate-100 p-3">
                <Pagination page={page} pageCount={Math.max(1, Math.ceil(data.total / pageSize))} total={data.total} pageSize={pageSize}
                  onPageChange={setPage} noun="menus" />
              </div>
            </>
          )}
      </Card>

      <ConfirmDialog open={!!deleting} title="Delete this menu?" tone="danger" confirmLabel="Delete" busy={deleteBusy}
        description={deleting ? `The ${mealLabel(deleting.meal_type).toLowerCase()} menu of ${formatDay(deleting.menu_date)} will be removed. The deletion is recorded in the audit log.` : ""}
        onConfirm={() => void confirmDelete()} onCancel={() => setDeleting(null)} />
    </div>
  );
}
