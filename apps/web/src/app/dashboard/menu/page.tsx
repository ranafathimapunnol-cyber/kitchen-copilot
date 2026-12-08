"use client";

import { useEffect, useState } from "react";
import { BookOpen, CalendarDays, ChevronLeft, ChevronRight, Pencil, Plus, Trash2 } from "lucide-react";

import { api } from "@/lib/api/client";
import { errorMessage, formatDay } from "@/lib/payments";
import { MEAL_TYPES, SIMPLE_API, can, mealLabel, todayISO, type DailyMenu, type MealType } from "@/lib/simple";
import { SESSION_ROWS, WEEK_DAYS, addDays, cellKey, dayLabel, menuGrid, weekDates, weekLabel, weekStart } from "@/lib/weeklyMenu";
import { useAuthorization } from "@/components/layout/AuthorizationContext";
import Badge from "@/components/ui/Badge";
import Button from "@/components/ui/Button";
import { Card, CardHeader } from "@/components/ui/Card";
import ConfirmDialog from "@/components/ui/ConfirmDialog";
import { SelectInput, TextInput } from "@/components/ui/Field";
import IconButton from "@/components/ui/IconButton";
import PageHeader from "@/components/ui/PageHeader";
import Pagination from "@/components/ui/Pagination";
import SearchInput from "@/components/ui/SearchInput";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/ui/States";
import { cn } from "@/components/ui/cn";
import { useToast } from "@/components/ui/Toast";
import MenuFormModal, { MEAL_TONE, type MenuFormState as FormState } from "@/components/menu/MenuFormModal";

type ListResponse = { items: DailyMenu[]; total: number; page: number; page_size: number };

export default function MenuPage() {
  const { role, permissions } = useAuthorization();
  const toast = useToast();
  // Menus are written by ADMIN and KITCHEN_MANAGER only; STAFF view (the API
  // refuses STAFF writes whatever older grants exist).
  const manager = role === "ADMIN" || role === "KITCHEN_MANAGER";
  const canCreate = manager && can(role, permissions, "menu.create");
  const canUpdate = manager && can(role, permissions, "menu.update");
  const today = todayISO();

  const [reloadKey, setReloadKey] = useState(0);
  const reload = () => setReloadKey((k) => k + 1);
  const [form, setForm] = useState<FormState | null>(null);
  const [deleting, setDeleting] = useState<DailyMenu | null>(null);
  const [deleteBusy, setDeleteBusy] = useState(false);

  // ---- the week grid ----
  const [monday, setMonday] = useState(() => weekStart(today));
  const dates = weekDates(monday);
  const [week, setWeek] = useState<DailyMenu[] | null>(null);
  const [weekError, setWeekError] = useState("");
  useEffect(() => {
    let active = true;
    const q = new URLSearchParams({ date_from: monday, date_to: addDays(monday, 6), page_size: "100" });
    api.get<ListResponse>(`${SIMPLE_API}/menus?${q.toString()}`)
      .then((r) => { if (active) { setWeek(r.items); setWeekError(""); } })
      .catch((err: unknown) => active && setWeekError(errorMessage(err, "Unable to load the weekly menu.")));
    return () => { active = false; };
  }, [monday, reloadKey]);
  const grid = menuGrid(week ?? [], dates);

  // ---- every saved menu (search and filters) ----
  const [data, setData] = useState<ListResponse | null>(null);
  const [error, setError] = useState("");
  const [search, setSearch] = useState("");
  const [debounced, setDebounced] = useState("");
  const [filterMeal, setFilterMeal] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [page, setPage] = useState(1);
  const pageSize = 20;
  useEffect(() => { const t = setTimeout(() => setDebounced(search), 300); return () => clearTimeout(t); }, [search]);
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

  function openNew(date = dates.includes(today) ? today : monday, mealType: MealType = "LUNCH") {
    setForm({ editing: null, mealType, date, itemsText: "", description: "" });
  }
  function openEdit(menu: DailyMenu) {
    setForm({ editing: menu, mealType: menu.meal_type, date: menu.menu_date, itemsText: menu.items.join("\n"),
      description: menu.description ?? "" });
  }

  async function confirmDelete() {
    if (!deleting) return;
    setDeleteBusy(true);
    try {
      await api.delete(`${SIMPLE_API}/menus/${deleting.id}`);
      toast.success("Menu deleted.");
      setDeleting(null);
      reload();
    } catch (err: unknown) {
      toast.error(errorMessage(err, "Unable to delete the menu."));
    } finally {
      setDeleteBusy(false);
    }
  }

  return (
    <div className="space-y-6 pb-6">
      <PageHeader eyebrow="Menu" icon={BookOpen} title="Weekly Menu"
        description="What is served for breakfast, lunch, snacks and dinner on each day of the week."
        actions={canCreate ? <Button icon={<Plus size={16} aria-hidden />} onClick={() => openNew()}>Add Menu</Button> : undefined} />

      <Card>
        <div className="flex flex-col gap-3 p-4 sm:flex-row sm:items-center sm:justify-between">
          <div className="flex items-center gap-2.5">
            <CalendarDays size={18} aria-hidden className="text-brand-700" />
            <p className="font-semibold text-slate-900" data-week-label>{weekLabel(monday)}</p>
          </div>
          <div className="flex items-center gap-2">
            <IconButton size="sm" icon={<ChevronLeft size={16} />} label="Previous week" onClick={() => setMonday(addDays(monday, -7))} />
            <Button size="sm" variant="secondary" disabled={monday === weekStart(today)} onClick={() => setMonday(weekStart(today))}>This week</Button>
            <IconButton size="sm" icon={<ChevronRight size={16} />} label="Next week" onClick={() => setMonday(addDays(monday, 7))} />
          </div>
        </div>
        {weekError ? <ErrorState className="m-4" message={weekError} onRetry={reload} />
          : !week ? <div className="p-4"><TableSkeleton rows={4} columns={8} /></div>
          : (
            <div className="overflow-x-auto border-t border-slate-100">
              <table className="w-full min-w-[960px] table-fixed border-collapse text-sm" data-weekly-menu>
                <thead>
                  <tr>
                    <th scope="col" className="w-28 border-b border-slate-100 bg-slate-50/70 px-3 py-2.5 text-left text-[11px] font-semibold tracking-wide text-slate-500 uppercase">Session</th>
                    {dates.map((d, i) => (
                      <th key={d} scope="col" className={cn("border-b border-l border-slate-100 px-3 py-2.5 text-left",
                        d === today ? "bg-brand-50" : "bg-slate-50/70")}>
                        <span className="block text-[11px] font-semibold tracking-wide text-slate-500 uppercase">{WEEK_DAYS[i]}</span>
                        <span className={cn("block text-sm", d === today ? "font-semibold text-brand-800" : "text-slate-700")}>
                          {dayLabel(d)}{d === today && <span className="sr-only"> (today)</span>}
                        </span>
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {SESSION_ROWS.map((row) => (
                    <tr key={row.value} className="align-top">
                      <th scope="row" className="border-b border-slate-100 px-3 py-3 text-left">
                        <Badge tone={MEAL_TONE[row.value]}>{row.label}</Badge>
                      </th>
                      {dates.map((d) => {
                        const m = grid.get(cellKey(d, row.value));
                        return (
                          <td key={d} data-cell={cellKey(d, row.value)}
                            className={cn("border-b border-l border-slate-100 px-3 py-3", d === today && "bg-brand-50/40")}>
                            {m ? (
                              <div className="group flex flex-col gap-1.5">
                                <ul className="space-y-0.5 text-[13px] leading-snug text-slate-800">
                                  {m.items.map((item) => <li key={item} className="break-words">{item}</li>)}
                                </ul>
                                {m.description && <p className="text-[11px] text-slate-500">{m.description}</p>}
                                {canUpdate && (
                                  <div className="flex gap-1">
                                    <IconButton size="sm" icon={<Pencil size={14} />} label={`Edit ${row.label} menu of ${d}`} onClick={() => openEdit(m)} />
                                    <IconButton size="sm" tone="danger" icon={<Trash2 size={14} />} label={`Delete ${row.label} menu of ${d}`} onClick={() => setDeleting(m)} />
                                  </div>
                                )}
                              </div>
                            ) : canCreate ? (
                              <button type="button" onClick={() => openNew(d, row.value)} aria-label={`Add ${row.label} menu for ${d}`}
                                className="flex h-full min-h-10 w-full items-center justify-center rounded-lg border border-dashed border-slate-200 text-slate-400 transition-colors hover:border-brand-300 hover:bg-brand-50/50 hover:text-brand-700">
                                <Plus size={15} aria-hidden />
                              </button>
                            ) : <span className="text-slate-300">—</span>}
                          </td>
                        );
                      })}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
      </Card>

      <Card>
        <CardHeader icon={BookOpen} title="All saved menus" subtitle={data ? `${data.total} menu${data.total === 1 ? "" : "s"}` : undefined} />
        <div className="flex flex-col gap-3 border-t border-slate-100 p-4 lg:flex-row lg:items-center">
          <SearchInput label="Search menus" placeholder="Search dishes or description" value={search}
            onChange={(v) => { setSearch(v); setPage(1); }} className="lg:max-w-xs" />
          <div className="flex flex-wrap items-center gap-2 text-sm text-slate-500">
            <label className="sr-only" htmlFor="menu-meal">Meal session</label>
            <div className="w-40 shrink-0"><SelectInput id="menu-meal" value={filterMeal} onChange={(e) => { setFilterMeal(e.target.value); setPage(1); }}>
              <option value="">All sessions</option>
              {MEAL_TYPES.map((m) => <option key={m.value} value={m.value}>{m.label}</option>)}
            </SelectInput></div>
            <label htmlFor="menu-from">From</label>
            <div className="w-40 shrink-0"><TextInput id="menu-from" type="date" value={from} onChange={(e) => { setFrom(e.target.value); setPage(1); }} /></div>
            <label htmlFor="menu-to">to</label>
            <div className="w-40 shrink-0"><TextInput id="menu-to" type="date" value={to} onChange={(e) => { setTo(e.target.value); setPage(1); }} /></div>
          </div>
        </div>
        {error ? <ErrorState className="m-4" message={error} onRetry={reload} />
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
                          <IconButton size="sm" icon={<Pencil size={15} />} label={`Edit ${mealLabel(m.meal_type)} menu of ${m.menu_date}`} onClick={() => openEdit(m)} />
                          <IconButton size="sm" tone="danger" icon={<Trash2 size={15} />} label={`Delete ${mealLabel(m.meal_type)} menu of ${m.menu_date}`} onClick={() => setDeleting(m)} />
                        </div>
                      )}
                    </div>
                    <ul className="mt-3 flex-1 list-disc space-y-0.5 pl-5 text-sm text-slate-700">
                      {m.items.map((item) => <li key={item}>{item}</li>)}
                    </ul>
                    {m.description && <p className="mt-3 text-xs text-slate-500">{m.description}</p>}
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

      {form && (canCreate || (form.editing && canUpdate)) && (
        <MenuFormModal key={form.editing ? `edit-${form.editing.id}` : `new-${form.date}-${form.mealType}`} initial={form} weekGrid={grid} onClose={() => setForm(null)}
          onEditExisting={(m) => openEdit(m)}
          onSaved={(saved) => { setForm(null); setMonday(weekStart(saved.date)); reload(); }} />
      )}

      <ConfirmDialog open={!!deleting} title="Delete this menu?" tone="danger" confirmLabel="Delete" busy={deleteBusy}
        description={deleting ? `The ${mealLabel(deleting.meal_type).toLowerCase()} menu of ${formatDay(deleting.menu_date)} will be removed. The deletion is recorded in the audit log.` : ""}
        onConfirm={() => void confirmDelete()} onCancel={() => setDeleting(null)} />
    </div>
  );
}
