"use client";

import { useEffect, useState } from "react";
import { CalendarDays, ChevronLeft, ChevronRight, Pencil, Plus, Trash2 } from "lucide-react";

import { api } from "@/lib/api/client";
import { errorMessage, formatDay } from "@/lib/payments";
import { SIMPLE_API, can, mealLabel, todayISO, type DailyMenu, type MealType } from "@/lib/simple";
import { SESSION_ROWS, WEEK_DAYS, addDays, cellKey, menuGrid } from "@/lib/weeklyMenu";
import { useAuthorization } from "@/components/layout/AuthorizationContext";
import MenuFormModal, { MEAL_TONE, type MenuFormState } from "@/components/menu/MenuFormModal";
import Badge from "@/components/ui/Badge";
import Button from "@/components/ui/Button";
import ConfirmDialog from "@/components/ui/ConfirmDialog";
import { TextInput } from "@/components/ui/Field";
import IconButton from "@/components/ui/IconButton";
import PageHeader from "@/components/ui/PageHeader";
import { ErrorState, Skeleton } from "@/components/ui/States";
import { useToast } from "@/components/ui/Toast";

type ListResponse = { items: DailyMenu[]; total: number };

/** Menu section: one day's menu, session by session (the same dated menus
 * as the Weekly Menu; one menu per day and session). */
export default function DailyMenuPage() {
  const { role, permissions } = useAuthorization();
  const toast = useToast();
  const manager = role === "ADMIN" || role === "KITCHEN_MANAGER";
  const canCreate = manager && can(role, permissions, "menu.create");
  const canUpdate = manager && can(role, permissions, "menu.update");
  const today = todayISO();
  const [day, setDay] = useState(today);
  const [menus, setMenus] = useState<DailyMenu[] | null>(null);
  const [error, setError] = useState("");
  const [reloadKey, setReloadKey] = useState(0);
  const [form, setForm] = useState<MenuFormState | null>(null);
  const [deleting, setDeleting] = useState<DailyMenu | null>(null);
  const [deleteBusy, setDeleteBusy] = useState(false);

  useEffect(() => {
    let active = true;
    api.get<ListResponse>(`${SIMPLE_API}/menus?date_from=${day}&date_to=${day}&page_size=100`)
      .then((r) => { if (active) { setMenus(r.items); setError(""); } })
      .catch((err: unknown) => active && setError(errorMessage(err, "Unable to load the menu.")));
    return () => { active = false; };
  }, [day, reloadKey]);

  const grid = menuGrid(menus ?? [], [day]);
  const weekday = WEEK_DAYS[(new Date(`${day}T00:00:00`).getDay() + 6) % 7];

  async function confirmDelete() {
    if (!deleting) return;
    setDeleteBusy(true);
    try {
      await api.delete(`${SIMPLE_API}/menus/${deleting.id}`);
      toast.success("Menu deleted.");
      setDeleting(null);
      setReloadKey((k) => k + 1);
    } catch (err: unknown) {
      toast.error(errorMessage(err, "Unable to delete the menu."));
    } finally {
      setDeleteBusy(false);
    }
  }

  return (
    <div className="space-y-6 pb-6">
      <PageHeader eyebrow="Menu" icon={CalendarDays} title="Daily Menu"
        description="What is served at each meal of one day. Pick a day to see or change its breakfast, lunch, snacks and dinner." />

      <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-200/80 bg-white p-3 shadow-card">
        <div className="flex items-center gap-2">
          <IconButton size="sm" icon={<ChevronLeft size={16} />} label="Previous day" onClick={() => setDay(addDays(day, -1))} />
          <label className="sr-only" htmlFor="daily-menu-date">Day</label>
          <div className="w-44"><TextInput id="daily-menu-date" type="date" value={day} onChange={(e) => e.target.value && setDay(e.target.value)} /></div>
          <IconButton size="sm" icon={<ChevronRight size={16} />} label="Next day" onClick={() => setDay(addDays(day, 1))} />
          <Button size="sm" variant="secondary" disabled={day === today} onClick={() => setDay(today)}>Today</Button>
        </div>
        <p className="text-sm font-medium text-slate-700" data-day-label>{weekday}, {formatDay(day)}{day === today ? " · today" : ""}</p>
      </div>

      {error ? <ErrorState message={error} onRetry={() => setReloadKey((k) => k + 1)} /> : !menus ? (
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">{SESSION_ROWS.map((r) => <Skeleton key={r.value} className="h-44 rounded-2xl" />)}</div>
      ) : (
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4" data-daily-menu>
          {SESSION_ROWS.map((row) => {
            const m = grid.get(cellKey(day, row.value));
            return (
              <section key={row.value} className="flex flex-col rounded-2xl border border-slate-200/80 bg-white p-4 shadow-card" data-session={row.value}>
                <div className="flex items-start justify-between gap-2">
                  <Badge tone={MEAL_TONE[row.value]}>{row.label}</Badge>
                  {m && canUpdate && (
                    <div className="flex gap-1">
                      <IconButton size="sm" icon={<Pencil size={14} />} label={`Edit ${row.label} menu`}
                        onClick={() => setForm({ editing: m, mealType: m.meal_type, date: m.menu_date, itemsText: m.items.join("\n"), description: m.description ?? "" })} />
                      <IconButton size="sm" tone="danger" icon={<Trash2 size={14} />} label={`Delete ${row.label} menu`} onClick={() => setDeleting(m)} />
                    </div>
                  )}
                </div>
                {m ? (
                  <>
                    <ul className="mt-3 flex-1 list-disc space-y-0.5 pl-5 text-sm text-slate-800">
                      {m.items.map((item) => <li key={item}>{item}</li>)}
                    </ul>
                    {m.description && <p className="mt-3 text-xs text-slate-500">{m.description}</p>}
                  </>
                ) : (
                  <div className="mt-3 flex flex-1 flex-col items-center justify-center gap-2 rounded-xl border border-dashed border-slate-200 py-6 text-center">
                    <p className="text-sm text-slate-500">No {row.label.toLowerCase()} menu</p>
                    {canCreate && (
                      <Button size="sm" variant="secondary" icon={<Plus size={14} />}
                        onClick={() => setForm({ editing: null, mealType: row.value as MealType, date: day, itemsText: "", description: "" })}>Add menu</Button>
                    )}
                  </div>
                )}
              </section>
            );
          })}
        </div>
      )}

      {form && (canCreate || (form.editing && canUpdate)) && (
        <MenuFormModal key={form.editing ? `edit-${form.editing.id}` : `new-${form.date}-${form.mealType}`} initial={form} weekGrid={grid}
          onClose={() => setForm(null)}
          onEditExisting={(m) => setForm({ editing: m, mealType: m.meal_type, date: m.menu_date, itemsText: m.items.join("\n"), description: m.description ?? "" })}
          onSaved={(saved) => { setForm(null); setDay(saved.date); setReloadKey((k) => k + 1); }} />
      )}
      <ConfirmDialog open={!!deleting} title="Delete this menu?" tone="danger" confirmLabel="Delete" busy={deleteBusy}
        description={deleting ? `The ${mealLabel(deleting.meal_type).toLowerCase()} menu of ${formatDay(deleting.menu_date)} will be removed. The deletion is recorded in the audit log.` : ""}
        onConfirm={() => void confirmDelete()} onCancel={() => setDeleting(null)} />
    </div>
  );
}
