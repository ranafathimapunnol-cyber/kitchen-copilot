"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { Boxes, ImagePlus, Pencil, Plus, Tag, Tags, Trash2 } from "lucide-react";

import { api, apiRequest } from "@/lib/api/client";
import { errorMessage } from "@/lib/payments";
import { canClassifyItems, KIND_LABELS } from "@/lib/planning";
import { FOOD_EMOJIS, SIMPLE_API, can, plainQty, type SimpleItem, type UnitChoice } from "@/lib/simple";
import { useAuthorization } from "@/components/layout/AuthorizationContext";
import { KindModal } from "@/components/items/ItemsResourcePage";
import ManageCategories from "@/components/items/ManageCategories";
import ItemAvatar from "@/components/simple/ItemAvatar";
import Alert from "@/components/ui/Alert";
import Badge from "@/components/ui/Badge";
import Button from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { Field, SelectInput, TextArea, TextInput } from "@/components/ui/Field";
import IconButton from "@/components/ui/IconButton";
import Modal from "@/components/ui/Modal";
import PageHeader from "@/components/ui/PageHeader";
import SearchInput from "@/components/ui/SearchInput";
import SegmentedControl from "@/components/ui/SegmentedControl";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/ui/States";
import { TBody, TD, TH, THead, TR, Table } from "@/components/ui/Table";
import { useToast } from "@/components/ui/Toast";

type Status = "active" | "inactive" | "all";
type Category = { id: number; name: string; is_active?: boolean };
type Editing = { item: SimpleItem | null };

export default function ItemsPanel() {
  const { role, permissions } = useAuthorization();
  const [items, setItems] = useState<SimpleItem[] | null>(null);
  const [categories, setCategories] = useState<Category[]>([]);
  const [units, setUnits] = useState<UnitChoice[]>([]);
  const [error, setError] = useState("");
  const [search, setSearch] = useState("");
  const [category, setCategory] = useState("");
  const [status, setStatus] = useState<Status>("active");
  const [editing, setEditing] = useState<Editing | null>(null);
  const [classify, setClassify] = useState<SimpleItem | null>(null);
  const [managing, setManaging] = useState(false);

  const [reloadKey, setReloadKey] = useState(0);
  const load = useCallback(async () => { setReloadKey((k) => k + 1); }, []);

  useEffect(() => {
    let active = true;
    Promise.all([
      api.get<{ items: SimpleItem[] }>(`${SIMPLE_API}/items?status=all`),
      api.get<{ items: Category[] }>(`${SIMPLE_API}/categories`).then((r) => ({ rows: r.items })),
      api.get<{ items: UnitChoice[] }>(`${SIMPLE_API}/units`),
    ])
      .then(([list, cats, unitList]) => {
        if (!active) return;
        setItems(list.items); setCategories(cats.rows); setUnits(unitList.items); setError("");
      })
      .catch((err: unknown) => active && setError(errorMessage(err, "Unable to load items.")));
    return () => { active = false; };
  }, [reloadKey]);

  const rows = useMemo(() => {
    const needle = search.trim().toLowerCase();
    return (items ?? []).filter((i) =>
      (status === "all" || i.is_active === (status === "active")) &&
      (!category || String(i.category_id) === category) &&
      (!needle || i.name.toLowerCase().includes(needle) || (i.category_name ?? "").toLowerCase().includes(needle)));
  }, [items, search, category, status]);

  const canCreate = can(role, permissions, "inventory.create");
  const canUpdate = can(role, permissions, "inventory.update");
  const counts = {
    active: (items ?? []).filter((i) => i.is_active).length,
    inactive: (items ?? []).filter((i) => !i.is_active).length,
  };

  return (
    <div className="space-y-6 pb-6">
      <PageHeader eyebrow="Inventory" icon={Boxes} title="Items"
        description="Every ingredient and product the kitchen stocks: its category, unit, picture and current stock."
        actions={
          <div className="flex flex-wrap gap-2">
            {canCreate && <Button icon={<Plus size={16} aria-hidden />} onClick={() => setEditing({ item: null })}>Add Item</Button>}
            <Button variant="secondary" icon={<Tags size={16} aria-hidden />} onClick={() => setManaging(true)}>Manage Categories</Button>
          </div>
        } />

      <Card className="p-4">
        <div className="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
          <SearchInput label="Search items" placeholder="Search by name or category" value={search} onChange={setSearch} className="lg:max-w-sm" />
          <div className="flex flex-wrap items-center gap-3">
            <label className="sr-only" htmlFor="item-category">Category</label>
            <div className="w-48 shrink-0"><SelectInput id="item-category" value={category} onChange={(e) => setCategory(e.target.value)}>
              <option value="">All categories</option>
              {categories.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
            </SelectInput></div>
            <SegmentedControl<Status> label="Status" value={status} onChange={setStatus} options={[
              { value: "active", label: "Active", count: counts.active },
              { value: "inactive", label: "Inactive", count: counts.inactive },
              { value: "all", label: "All" },
            ]} />
          </div>
        </div>
      </Card>

      {error ? (
        <ErrorState message={error} onRetry={() => void load()} />
      ) : items === null ? (
        <TableSkeleton rows={6} columns={6} />
      ) : rows.length === 0 ? (
        <EmptyState icon={Boxes} title={items.length ? "No items match these filters" : "No items yet"}
          description={items.length ? "Change the search, category or status." : "Add the first ingredient to start tracking stock."}
          action={!items.length && canCreate ? <Button icon={<Plus size={16} aria-hidden />} onClick={() => setEditing({ item: null })}>Add item</Button> : undefined} />
      ) : (
        <Card className="overflow-hidden">
          <Table minWidth="760px">
            <THead>
              <TR>
                <TH>Item</TH><TH>Category</TH><TH>Unit</TH><TH align="right">In stock</TH><TH align="right">Minimum</TH><TH>Status</TH>
                {(canUpdate || canClassifyItems(role)) && <TH align="right"><span className="sr-only">Actions</span></TH>}
              </TR>
            </THead>
            <TBody>
              {rows.map((i) => {
                const low = Number(i.minimum_stock) > 0 && Number(i.stock) < Number(i.minimum_stock);
                return (
                  <TR key={i.id} muted={!i.is_active}>
                    <TD>
                      <div className="flex items-center gap-3">
                        <ItemAvatar id={i.id} emoji={i.emoji} photo={i.photo} name={i.name} />
                        <div className="min-w-0">
                          <p className="font-medium text-slate-900">{i.name}</p>
                          {i.item_kind && <p className="text-xs text-slate-500">{KIND_LABELS[i.item_kind]}</p>}
                        </div>
                      </div>
                    </TD>
                    <TD>{i.category_name ?? "—"}</TD>
                    <TD>{i.unit_symbol ?? "—"}</TD>
                    <TD align="right" className="tabular-nums">
                      <span className={low ? "font-semibold text-amber-700" : Number(i.stock) <= 0 ? "text-slate-400" : ""}>{plainQty(i.stock)}</span>
                    </TD>
                    <TD align="right" className="tabular-nums text-slate-500">{plainQty(i.minimum_stock)}</TD>
                    <TD>
                      {!i.is_active ? <Badge tone="neutral">Inactive</Badge>
                        : Number(i.stock) <= 0 ? <Badge tone="danger">Out of stock</Badge>
                        : low ? <Badge tone="warning">Low</Badge> : <Badge tone="success">In stock</Badge>}
                    </TD>
                    {(canUpdate || canClassifyItems(role)) && (
                      <TD align="right">
                        <div className="flex justify-end gap-1">
                          {canClassifyItems(role) && i.is_active && (
                            <IconButton size="sm" tone="brand" icon={<Tag size={15} />} label={`Classify ${i.name}`} onClick={() => setClassify(i)} />
                          )}
                          {canUpdate && <IconButton size="sm" icon={<Pencil size={15} />} label={`Edit ${i.name}`} onClick={() => setEditing({ item: i })} />}
                        </div>
                      </TD>
                    )}
                  </TR>
                );
              })}
            </TBody>
          </Table>
        </Card>
      )}

      {editing && (
        <ItemModal key={editing.item?.id ?? "new"} item={editing.item} categories={categories.filter((c) => c.is_active !== false || c.id === editing.item?.category_id)}
          onCategoryAdded={(c) => setCategories((list) => [...list, c].sort((x, y) => x.name.localeCompare(y.name)))}
          units={units} onClose={() => setEditing(null)} onSaved={load} />
      )}
      {managing && (
        <ManageCategories canCreate={canCreate} canUpdate={canUpdate} onClose={() => setManaging(false)} onChanged={() => void load()} />
      )}
      {classify && (
        <KindModal key={classify.id} target={{ id: classify.id, name: classify.name, kind: classify.item_kind, refresh: load }}
          onClose={() => setClassify(null)} />
      )}
    </div>
  );
}

function unitKeyFor(item: SimpleItem | null, units: UnitChoice[]): string {
  if (!item) return "";
  return units.find((u) => u.unit_id === item.unit_id)?.key ?? `unit:${item.unit_id}`;
}

function ItemModal({ item, categories, units, onClose, onSaved, onCategoryAdded }: {
  item: SimpleItem | null; categories: Category[]; units: UnitChoice[]; onClose: () => void; onSaved: () => Promise<void>;
  onCategoryAdded: (c: Category) => void;
}) {
  const toast = useToast();
  const [name, setName] = useState(item?.name ?? "");
  const [categoryId, setCategoryId] = useState(item ? String(item.category_id) : "");
  const [unit, setUnit] = useState(unitKeyFor(item, units));
  const [emoji, setEmoji] = useState(item?.emoji ?? "");
  const [minimum, setMinimum] = useState(item ? plainQty(item.minimum_stock) : "0");
  const [description, setDescription] = useState(item?.description ?? "");
  const [active, setActive] = useState(item?.is_active ?? true);
  const [photo, setPhoto] = useState<File | null>(null);
  const [removePhoto, setRemovePhoto] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [addingCategory, setAddingCategory] = useState(false);
  const [newCategory, setNewCategory] = useState("");
  const [categoryBusy, setCategoryBusy] = useState(false);

  async function addCategory() {
    const name = newCategory.trim();
    if (name.length < 2) { setError("Enter a category name of at least 2 characters."); return; }
    setCategoryBusy(true);
    setError("");
    try {
      const made = await api.post<Category>(`${SIMPLE_API}/categories`, { name });
      onCategoryAdded(made);
      setCategoryId(String(made.id));
      setAddingCategory(false);
      setNewCategory("");
    } catch (err: unknown) {
      setError(errorMessage(err, "Unable to add the category."));
    } finally {
      setCategoryBusy(false);
    }
  }
  const preview = useMemo(() => (photo ? URL.createObjectURL(photo) : null), [photo]);
  useEffect(() => () => { if (preview) URL.revokeObjectURL(preview); }, [preview]);

  async function save(event: React.FormEvent) {
    event.preventDefault();
    if (!categoryId || !unit) { setError("Choose a category and a unit."); return; }
    setBusy(true);
    setError("");
    const body = { name: name.trim(), category_id: Number(categoryId), unit, emoji: emoji.trim() || null,
      minimum_stock: minimum || "0", description: description.trim() || null, is_active: active };
    try {
      const saved = item
        ? await api.put<SimpleItem>(`${SIMPLE_API}/items/${item.id}`, body)
        : await api.post<SimpleItem>(`${SIMPLE_API}/items`, body);
      let photoNote = "";
      try {
        if (photo) {
          const form = new FormData();
          form.append("file", photo);
          await apiRequest(`${SIMPLE_API}/items/${saved.id}/photo`, { method: "PUT", body: form });
        } else if (removePhoto && item?.photo) {
          await api.delete(`${SIMPLE_API}/items/${saved.id}/photo`);
        }
      } catch (err: unknown) {
        photoNote = ` The photo was not saved: ${errorMessage(err, "upload failed")}`;
      }
      await onSaved();
      if (photoNote) toast.error(`${saved.name} saved.${photoNote}`);
      else toast.success(item ? `${saved.name} updated.` : `${saved.name} added.`);
      onClose();
    } catch (err: unknown) {
      setError(errorMessage(err, "Unable to save the item."));
    } finally {
      setBusy(false);
    }
  }

  const showPhoto = preview ?? (item?.photo && !removePhoto ? "existing" : null);

  return (
    <Modal open onClose={onClose} dismissible={!busy} size="lg" title={item ? `Edit ${item.name}` : "Add item"}
      description="The unit is how the item is bought and counted; it cannot change once the item has stock or purchases."
      footer={<>
        <Button variant="secondary" onClick={onClose} disabled={busy}>Cancel</Button>
        <Button type="submit" form="item-form" loading={busy}>{item ? "Save changes" : "Add item"}</Button>
      </>}>
      <form id="item-form" onSubmit={save} className="space-y-4">
        {error && <Alert tone="error">{error}</Alert>}
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Item name" required className="sm:col-span-2">
            {({ id }) => <TextInput id={id} required minLength={2} maxLength={150} value={name} placeholder="Basmati rice"
              onChange={(e) => setName(e.target.value)} data-autofocus />}
          </Field>
          <Field label="Category" required hint={addingCategory ? undefined : <button type="button" className="font-medium text-brand-700 hover:underline" onClick={() => setAddingCategory(true)}>+ New category</button>}>
            {({ id }) => addingCategory ? (
              <div className="flex gap-2">
                <TextInput id={id} maxLength={100} value={newCategory} placeholder="Category name" autoFocus
                  onChange={(e) => setNewCategory(e.target.value)}
                  onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); void addCategory(); } }} />
                <Button size="sm" className="h-10" onClick={() => void addCategory()} loading={categoryBusy}>Add</Button>
                <Button size="sm" variant="ghost" className="h-10" onClick={() => { setAddingCategory(false); setNewCategory(""); }}>Cancel</Button>
              </div>
            ) : (
              <SelectInput id={id} required value={categoryId} onChange={(e) => setCategoryId(e.target.value)}>
                <option value="">Choose…</option>
                {categories.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
              </SelectInput>
            )}
          </Field>
          <Field label="Unit" required>
            {({ id }) => (
              <SelectInput id={id} required value={unit} onChange={(e) => setUnit(e.target.value)}>
                <option value="">Choose…</option>
                {units.map((u) => <option key={u.key} value={u.key}>{u.name} ({u.symbol})</option>)}
              </SelectInput>
            )}
          </Field>
          <Field label="Minimum stock" hint="A warning shows when stock falls below this. 0 for none.">
            {({ id, describedBy }) => <TextInput id={id} aria-describedby={describedBy} type="number" min="0" step="0.001"
              inputMode="decimal" value={minimum} onChange={(e) => setMinimum(e.target.value)} />}
          </Field>
          {item && (
            <Field label="Status">
              {({ id }) => (
                <SelectInput id={id} value={active ? "1" : "0"} onChange={(e) => setActive(e.target.value === "1")}>
                  <option value="1">Active</option>
                  <option value="0">Inactive</option>
                </SelectInput>
              )}
            </Field>
          )}
        </div>

        <div className="rounded-xl border border-slate-200 p-4">
          <p className="text-sm font-medium text-slate-800">Picture</p>
          <p className="mt-0.5 text-xs text-slate-500">An emoji, or a photo (PNG, JPEG or WebP, up to 5 MB). A photo is shown instead of the emoji.</p>
          <div className="mt-3 flex flex-col gap-4 sm:flex-row">
            <div className="flex items-start gap-3">
              {showPhoto === "existing" && item ? <ItemAvatar id={item.id} photo={item.photo} name={name} size="lg" />
                : preview ? (
                  // eslint-disable-next-line @next/next/no-img-element -- local preview of the chosen file
                  <img src={preview} alt="" className="h-16 w-16 rounded-xl border border-slate-200 object-cover" />
                ) : <ItemAvatar emoji={emoji || null} name={name} size="lg" />}
              <div className="flex flex-col gap-2">
                <label className="inline-flex h-8 cursor-pointer items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 text-[13px] font-medium text-slate-700 hover:bg-slate-50">
                  <ImagePlus size={15} aria-hidden /> {showPhoto ? "Replace photo" : "Upload photo"}
                  <input type="file" accept="image/png,image/jpeg,image/webp" className="sr-only"
                    onChange={(e) => { setPhoto(e.target.files?.[0] ?? null); setRemovePhoto(false); e.target.value = ""; }} />
                </label>
                {showPhoto && (
                  <Button size="sm" variant="ghost" icon={<Trash2 size={14} aria-hidden />}
                    onClick={() => { setPhoto(null); setRemovePhoto(true); }}>Remove photo</Button>
                )}
              </div>
            </div>
            <div className="min-w-0 flex-1">
              <Field label="Emoji">
                {({ id }) => <TextInput id={id} className="max-w-24 text-center text-lg" maxLength={16} value={emoji} placeholder="🍚"
                  onChange={(e) => setEmoji(e.target.value)} />}
              </Field>
              <div className="mt-2 flex flex-wrap gap-1" role="group" aria-label="Quick emoji">
                {FOOD_EMOJIS.map((e) => (
                  <button key={e} type="button" onClick={() => setEmoji(e)} aria-label={`Use ${e}`}
                    className={`h-8 w-8 rounded-lg text-lg hover:bg-slate-100 ${emoji === e ? "bg-brand-50 ring-1 ring-brand-300" : ""}`}>{e}</button>
                ))}
              </div>
            </div>
          </div>
        </div>

        <Field label="Description">
          {({ id }) => <TextArea id={id} rows={2} maxLength={500} value={description} onChange={(e) => setDescription(e.target.value)} />}
        </Field>
      </form>
    </Modal>
  );
}
