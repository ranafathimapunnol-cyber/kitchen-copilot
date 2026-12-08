"use client";

import { useState } from "react";

import { api } from "@/lib/api/client";
import { errorMessage, formatDay } from "@/lib/payments";
import { MEAL_TYPES, SIMPLE_API, mealLabel, menuLines, type DailyMenu, type MealType } from "@/lib/simple";
import { cellKey } from "@/lib/weeklyMenu";
import Alert from "@/components/ui/Alert";
import { type BadgeTone } from "@/components/ui/Badge";
import Button from "@/components/ui/Button";
import { Field, SelectInput, TextArea, TextInput } from "@/components/ui/Field";
import Modal from "@/components/ui/Modal";
import { useToast } from "@/components/ui/Toast";

export type MenuFormState = { editing: DailyMenu | null; mealType: MealType; date: string; itemsText: string; description: string };
export const MEAL_TONE: Record<MealType, BadgeTone> = { BREAKFAST: "warning", LUNCH: "success", SNACK: "neutral", DINNER: "brand" };

/** The menu form (meal session, date, items one per line, description) in a modal. */
export default function MenuFormModal({ initial, weekGrid, onClose, onSaved, onEditExisting }: {
  initial: MenuFormState; weekGrid: Map<string, DailyMenu>; onClose: () => void;
  onSaved: (saved: { date: string }) => void; onEditExisting: (menu: DailyMenu) => void;
}) {
  const toast = useToast();
  const { editing } = initial;
  const [mealType, setMealType] = useState<MealType>(initial.mealType);
  const [date, setDate] = useState(initial.date);
  const [itemsText, setItemsText] = useState(initial.itemsText);
  const [description, setDescription] = useState(initial.description);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  // One menu per day and session: point to the one already saved (when it is in the loaded week).
  const existing = weekGrid.get(cellKey(date, mealType));
  const clash = existing && existing.id !== editing?.id ? existing : null;

  async function save() {
    const items = menuLines(itemsText);
    if (!date) { setError("Choose the date."); return; }
    if (!items.length) { setError("Enter at least one menu item, one per line."); return; }
    setBusy(true);
    setError("");
    const body = { meal_type: mealType, menu_date: date, items, description: description.trim() || null };
    try {
      if (editing) await api.put(`${SIMPLE_API}/menus/${editing.id}`, body);
      else await api.post(`${SIMPLE_API}/menus`, body);
      toast.success(`${mealLabel(mealType)} menu for ${formatDay(date)} ${editing ? "updated" : "saved"}.`);
      onSaved({ date });
    } catch (err: unknown) {
      setError(errorMessage(err, "Unable to save the menu."));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal open onClose={onClose} dismissible={!busy} size="lg"
      title={editing ? `Edit ${mealLabel(editing.meal_type).toLowerCase()} menu of ${formatDay(editing.menu_date)}` : "Add menu"}
      description="One menu per day and meal session."
      footer={<><Button variant="secondary" onClick={onClose} disabled={busy}>Cancel</Button>
        <Button loading={busy} disabled={!!clash} onClick={() => void save()}>{editing ? "Save changes" : "Add Menu"}</Button></>}>
      <div className="space-y-4">
        {error && <Alert tone="error">{error}</Alert>}
        {clash && (
          <Alert tone="warning" title="This day and session already has a menu">
            <span className="block">{clash.items.join(", ")}</span>
            <button type="button" className="mt-1 font-medium text-brand-800 underline" onClick={() => onEditExisting(clash)}>Edit that menu</button>
          </Alert>
        )}
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Meal session" required>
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
          {({ id, describedBy }) => <TextArea id={id} aria-describedby={describedBy} rows={6} value={itemsText} data-autofocus
            placeholder={"Chicken biryani\nRaita\nSalad\nGulab jamun"} onChange={(e) => setItemsText(e.target.value)} />}
        </Field>
        <Field label="Description">
          {({ id }) => <TextArea id={id} rows={2} maxLength={1000} value={description} onChange={(e) => setDescription(e.target.value)} />}
        </Field>
      </div>
    </Modal>
  );
}
