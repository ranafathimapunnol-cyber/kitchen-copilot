"use client";

import { useEffect, useRef, useState } from "react";
import { Pencil, Plus } from "lucide-react";

import { api } from "@/lib/api/client";
import { errorMessage } from "@/lib/payments";
import { SIMPLE_API, categoryEmoji, type SimpleCategory } from "@/lib/simple";
import Alert from "@/components/ui/Alert";
import Badge from "@/components/ui/Badge";
import Button from "@/components/ui/Button";
import { Field, TextInput } from "@/components/ui/Field";
import IconButton from "@/components/ui/IconButton";
import Modal from "@/components/ui/Modal";
import { EmptyState, Skeleton } from "@/components/ui/States";
import { useToast } from "@/components/ui/Toast";
import { cn } from "@/components/ui/cn";

type Draft = { id: number | null; name: string; description: string };

/**
 * Items > Manage Categories. Categories are added, renamed and switched
 * active or inactive through the API, which refuses duplicate names (any
 * letter case). There is no delete: a category keeps its items, and an
 * inactive one is simply no longer offered for new items.
 */
export default function ManageCategories({ canCreate, canUpdate, onClose, onChanged }: {
  canCreate: boolean; canUpdate: boolean; onClose: () => void; onChanged: () => void;
}) {
  const toast = useToast();
  const [rows, setRows] = useState<SimpleCategory[] | null>(null);
  const [loadError, setLoadError] = useState("");
  const [reloadKey, setReloadKey] = useState(0);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [busy, setBusy] = useState<number | "draft" | null>(null);
  const [error, setError] = useState("");
  const working = useRef(false);

  useEffect(() => {
    let active = true;
    api.get<{ items: SimpleCategory[] }>(`${SIMPLE_API}/categories`)
      .then((r) => { if (active) { setRows(r.items); setLoadError(""); } })
      .catch((err: unknown) => active && setLoadError(errorMessage(err, "Unable to load categories.")));
    return () => { active = false; };
  }, [reloadKey]);

  async function run(key: number | "draft", action: () => Promise<string>) {
    if (working.current) return;
    working.current = true;
    setBusy(key);
    setError("");
    try {
      toast.success(await action());
      setReloadKey((k) => k + 1);
      onChanged();
      return true;
    } catch (err: unknown) {
      setError(errorMessage(err, "The category could not be saved."));
      return false;
    } finally {
      working.current = false;
      setBusy(null);
    }
  }

  async function saveDraft(event: React.FormEvent) {
    event.preventDefault();
    if (!draft) return;
    const current = draft.id ? rows?.find((c) => c.id === draft.id) : null;
    const body = { name: draft.name.trim(), description: draft.description.trim() || null, is_active: current?.is_active ?? true };
    const ok = await run("draft", async () => {
      const saved = draft.id
        ? await api.put<SimpleCategory>(`${SIMPLE_API}/categories/${draft.id}`, body)
        : await api.post<SimpleCategory>(`${SIMPLE_API}/categories`, body);
      return draft.id ? `${saved.name} updated.` : `${saved.name} added.`;
    });
    if (ok) setDraft(null);
  }

  const toggle = (c: SimpleCategory) => run(c.id, async () => {
    await api.put(`${SIMPLE_API}/categories/${c.id}`, { name: c.name, description: c.description, is_active: !c.is_active });
    return `${c.name} ${c.is_active ? "deactivated" : "activated"}.`;
  });

  return (
    <Modal open onClose={onClose} dismissible={busy === null} size="xl" title="Manage Categories"
      description="Organize your inventory items by category">
      <div className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <p className="text-sm text-slate-500">{rows ? `${rows.length} categor${rows.length === 1 ? "y" : "ies"} · ${rows.filter((c) => c.is_active).length} active` : " "}</p>
          {canCreate && !draft && (
            <Button size="sm" icon={<Plus size={15} aria-hidden />} onClick={() => { setError(""); setDraft({ id: null, name: "", description: "" }); }}>Add Category</Button>
          )}
        </div>
        {error && <Alert tone="error">{error}</Alert>}

        {draft && (
          <form onSubmit={saveDraft} className="rounded-xl border border-brand-200 bg-brand-50/40 p-4">
            <p className="mb-3 text-sm font-semibold text-slate-800">{draft.id ? "Edit category" : "Add Category"}</p>
            <div className="grid gap-3 sm:grid-cols-[minmax(0,1fr)_minmax(0,1.4fr)]">
              <Field label="Name" required>
                {({ id }) => <TextInput id={id} required minLength={2} maxLength={100} value={draft.name} autoFocus
                  onChange={(e) => setDraft({ ...draft, name: e.target.value })} />}
              </Field>
              <Field label="Description">
                {({ id }) => <TextInput id={id} maxLength={500} value={draft.description}
                  onChange={(e) => setDraft({ ...draft, description: e.target.value })} />}
              </Field>
            </div>
            <div className="mt-3 flex justify-end gap-2">
              <Button size="sm" variant="secondary" onClick={() => { setDraft(null); setError(""); }} disabled={busy === "draft"}>Cancel</Button>
              <Button size="sm" type="submit" loading={busy === "draft"}>{draft.id ? "Save" : "Add Category"}</Button>
            </div>
          </form>
        )}

        {loadError ? <Alert tone="error">{loadError}</Alert>
          : rows === null ? <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">{Array.from({ length: 6 }, (_, i) => <Skeleton key={i} className="h-24 rounded-xl" />)}</div>
          : rows.length === 0 ? <EmptyState compact title="No categories yet" description="Add a category such as Grains or Vegetables." />
          : (
            <ul className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
              {rows.map((c) => (
                <li key={c.id} className={cn("flex flex-col rounded-xl border bg-white p-4 transition-colors",
                  c.is_active ? "border-slate-200" : "border-dashed border-slate-200 bg-slate-50/60")}>
                  <div className="flex items-start gap-3">
                    <span className={cn("flex h-11 w-11 shrink-0 items-center justify-center rounded-xl text-2xl", c.is_active ? "bg-brand-50" : "bg-slate-100 grayscale")} aria-hidden>
                      {categoryEmoji(c.name, c.item_emoji)}
                    </span>
                    <div className="min-w-0 flex-1">
                      <p className={cn("truncate font-medium", c.is_active ? "text-slate-900" : "text-slate-500")} title={c.name}>{c.name}</p>
                      <p className="text-xs text-slate-500">{c.item_count} item{c.item_count === 1 ? "" : "s"}</p>
                    </div>
                    {canUpdate && (
                      <IconButton size="sm" icon={<Pencil size={14} />} label={`Edit ${c.name}`}
                        onClick={() => { setError(""); setDraft({ id: c.id, name: c.name, description: c.description ?? "" }); }} />
                    )}
                  </div>
                  {c.description && <p className="mt-2 line-clamp-2 text-xs text-slate-500">{c.description}</p>}
                  <div className="mt-3 flex items-center justify-between gap-2 border-t border-slate-100 pt-3">
                    <Badge tone={c.is_active ? "success" : "neutral"} dot>{c.is_active ? "Active" : "Inactive"}</Badge>
                    {canUpdate && (
                      <button type="button" role="switch" aria-checked={c.is_active} disabled={busy !== null}
                        aria-label={`${c.is_active ? "Deactivate" : "Activate"} ${c.name}`} onClick={() => void toggle(c)}
                        className={cn("relative inline-flex h-6 w-11 items-center rounded-full transition-colors disabled:opacity-50",
                          c.is_active ? "bg-brand-600" : "bg-slate-300")}>
                        <span className={cn("inline-block h-5 w-5 rounded-full bg-white shadow transition-transform", c.is_active ? "translate-x-5" : "translate-x-0.5")} />
                      </button>
                    )}
                  </div>
                </li>
              ))}
            </ul>
          )}
        <p className="text-xs text-slate-500">Categories are never deleted. Deactivate one to stop it being offered for new items; existing items keep it.</p>
      </div>
    </Modal>
  );
}
