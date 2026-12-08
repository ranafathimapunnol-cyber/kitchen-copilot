"use client";

import { useState } from "react";
import type { SubmitEvent } from "react";
import { Save } from "lucide-react";

import { api } from "@/lib/api/client";
import { OUTSOURCED_ITEMS_ENDPOINT, outsourcedItemEndpoint } from "@/lib/api/endpoints";
import type { OutsourcedItem, OutsourcedOptions } from "@/lib/outsourced";
import { errorMessage } from "@/lib/payments";
import Alert from "@/components/ui/Alert";
import Button from "@/components/ui/Button";
import { Field, SelectInput, TextArea, TextInput } from "@/components/ui/Field";
import Modal from "@/components/ui/Modal";
import SearchSelect from "@/components/ui/SearchSelect";

const PRICE = /^\d{1,14}(\.\d{1,4})?$/;

type Draft = {
  name: string;
  categoryId: string;
  unitId: string;
  description: string;
  supplierId: string;
  price: string;
  active: boolean;
};

function draftOf(item: OutsourcedItem | null, initialName: string): Draft {
  return {
    name: item?.name ?? initialName,
    categoryId: item?.category_id ? String(item.category_id) : "",
    unitId: item ? String(item.standard_unit_id) : "",
    description: item?.description ?? "",
    supplierId: item?.default_supplier_id ? String(item.default_supplier_id) : "",
    price: item?.default_unit_price ? String(Number(item.default_unit_price)) : "",
    active: item ? item.is_active : true,
  };
}

/** Errors shown before saving; the API repeats every check. */
export function outsourcedItemErrors(draft: Draft): Partial<Record<keyof Draft, string>> {
  const errors: Partial<Record<keyof Draft, string>> = {};
  const name = draft.name.trim();
  if (!name) errors.name = "Enter the item name.";
  else if (name.length > 150) errors.name = "Use at most 150 characters.";
  if (!draft.categoryId) errors.categoryId = "Choose a category.";
  if (!draft.unitId) errors.unitId = "Choose a unit.";
  if (draft.description.length > 500) errors.description = "Use at most 500 characters.";
  if (draft.price.trim() && !PRICE.test(draft.price.trim())) {
    errors.price = "Enter a price of 0 or more with up to 4 decimal places.";
  }
  return errors;
}

/**
 * Add or edit an outsourced food item (Admin / Kitchen Manager). The item
 * is only a name to order by: it never creates or shows stock.
 */
export default function OutsourcedItemModal({
  options,
  item = null,
  initialName = "",
  onClose,
  onSaved,
}: {
  options: OutsourcedOptions;
  /** null adds a new item. */
  item?: OutsourcedItem | null;
  /** Pre-fills the name, e.g. from what was typed in the item search. */
  initialName?: string;
  onClose: () => void;
  onSaved: (item: OutsourcedItem) => void;
}) {
  const [draft, setDraft] = useState<Draft>(() => draftOf(item, initialName));
  const [showErrors, setShowErrors] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const errors = showErrors ? outsourcedItemErrors(draft) : {};
  const costs = options.costs_visible;
  const categories = options.categories ?? [];
  const suppliers = options.suppliers.filter((s) => s.is_active || String(s.id) === draft.supplierId);
  const formId = item ? `outsourced-item-${item.id}` : "outsourced-item-new";

  function set<K extends keyof Draft>(key: K, value: Draft[K]) {
    setDraft((current) => ({ ...current, [key]: value }));
  }

  function submit(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault();
    setShowErrors(true);
    setError("");
    if (Object.keys(outsourcedItemErrors(draft)).length) return;
    setSaving(true);
    const payload = {
      name: draft.name.trim(),
      category_id: Number(draft.categoryId),
      unit_id: Number(draft.unitId),
      description: draft.description.trim() || null,
      default_supplier_id: draft.supplierId ? Number(draft.supplierId) : null,
      // Without cost visibility the price is neither sent nor changed.
      ...(costs ? { default_unit_price: draft.price.trim() || null } : {}),
      is_active: draft.active,
    };
    const request = item
      ? api.put<OutsourcedItem>(outsourcedItemEndpoint(item.id), payload)
      : api.post<OutsourcedItem>(OUTSOURCED_ITEMS_ENDPOINT, payload);
    request
      .then((saved) => onSaved(saved))
      .catch((err: unknown) => setError(errorMessage(err, "The item could not be saved.")))
      .finally(() => setSaving(false));
  }

  return (
    <Modal
      open
      onClose={onClose}
      size="lg"
      title={item ? `Edit ${item.name}` : "Add outsourced food item"}
      description="Outsourced items are ordered from a supplier and served as delivered. They never create stock."
      footer={
        <>
          <Button variant="ghost" onClick={onClose} disabled={saving}>
            Cancel
          </Button>
          <Button type="submit" form={formId} icon={<Save size={15} aria-hidden />} loading={saving}>
            {item ? "Save item" : "Add item"}
          </Button>
        </>
      }
    >
      <form id={formId} onSubmit={submit} noValidate className="grid grid-cols-1 gap-4 sm:grid-cols-2" data-outsourced-item-form>
        {error && (
          <Alert tone="error" title="Not saved" className="sm:col-span-2">
            {error}
          </Alert>
        )}
        <Field label="Item name" required error={errors.name} className="sm:col-span-2">
          {({ id, describedBy }) => (
            <TextInput id={id} aria-describedby={describedBy} aria-invalid={Boolean(errors.name)} data-autofocus
              maxLength={150} value={draft.name} disabled={saving} onChange={(e) => set("name", e.target.value)} />
          )}
        </Field>
        <Field label="Category" required error={errors.categoryId}>
          {({ id, describedBy }) => (
            <SelectInput id={id} aria-describedby={describedBy} aria-invalid={Boolean(errors.categoryId)}
              value={draft.categoryId} disabled={saving} onChange={(e) => set("categoryId", e.target.value)}>
              <option value="">{categories.length ? "Choose a category" : "No active categories"}</option>
              {categories.map((c) => (
                <option key={c.id} value={c.id}>{c.name}</option>
              ))}
            </SelectInput>
          )}
        </Field>
        <Field label="Unit" required error={errors.unitId}
          hint={item ? "Locked once the item is on an order." : "The unit it is ordered in."}>
          {({ id, describedBy }) => (
            <SelectInput id={id} aria-describedby={describedBy} aria-invalid={Boolean(errors.unitId)}
              value={draft.unitId} disabled={saving} onChange={(e) => set("unitId", e.target.value)}>
              <option value="">Choose a unit</option>
              {options.units.map((u) => (
                <option key={u.id} value={u.id}>{u.name} ({u.symbol})</option>
              ))}
            </SelectInput>
          )}
        </Field>
        <Field label="Default supplier" hint="Pre-filled on new orders. Optional.">
          {({ id, describedBy }) => (
            <SearchSelect id={id} aria-describedby={describedBy} value={draft.supplierId} disabled={saving}
              noun="suppliers" emptyLabel="No default supplier"
              options={suppliers.map((s) => ({ value: String(s.id), label: s.name }))}
              onChange={(value) => set("supplierId", value)} />
          )}
        </Field>
        {costs ? (
          <Field label="Default price (₹ per unit)" error={errors.price} hint="Pre-fills the rate. Optional.">
            {({ id, describedBy }) => (
              <TextInput id={id} aria-describedby={describedBy} aria-invalid={Boolean(errors.price)}
                inputMode="decimal" autoComplete="off" placeholder="0.00" className="tabular-nums"
                value={draft.price} disabled={saving} onChange={(e) => set("price", e.target.value)} />
            )}
          </Field>
        ) : (
          <div />
        )}
        <Field label="Description" error={errors.description} className="sm:col-span-2">
          {({ id, describedBy }) => (
            <TextArea id={id} aria-describedby={describedBy} rows={2} maxLength={500}
              value={draft.description} disabled={saving} onChange={(e) => set("description", e.target.value)} />
          )}
        </Field>
        <label className="flex items-center gap-2 text-sm text-slate-700 sm:col-span-2">
          <input type="checkbox" className="h-4 w-4" checked={draft.active} disabled={saving}
            onChange={(e) => set("active", e.target.checked)} data-outsourced-item-active />
          Active (can be chosen on new orders)
        </label>
      </form>
    </Modal>
  );
}
