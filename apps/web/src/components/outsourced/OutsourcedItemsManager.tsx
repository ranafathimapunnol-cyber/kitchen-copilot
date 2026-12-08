"use client";

import { useEffect, useState } from "react";
import { PencilLine, Plus, Soup } from "lucide-react";

import { api } from "@/lib/api/client";
import { OUTSOURCED_OPTIONS_ENDPOINT } from "@/lib/api/endpoints";
import type { OutsourcedItem, OutsourcedOptions } from "@/lib/outsourced";
import { errorMessage, formatRupees } from "@/lib/payments";
import OutsourcedItemModal from "@/components/outsourced/OutsourcedItemModal";
import Badge from "@/components/ui/Badge";
import Button from "@/components/ui/Button";
import { TextInput } from "@/components/ui/Field";
import Modal from "@/components/ui/Modal";
import { EmptyState, ErrorState, Spinner } from "@/components/ui/States";
import { TBody, TD, TH, THead, TR, Table } from "@/components/ui/Table";

/**
 * The campus's outsourced food items: search, add, edit and deactivate
 * (Admin / Kitchen Manager). Deactivated items stay on past orders.
 */
export default function OutsourcedItemsManager({ onClose, onChanged }: { onClose: () => void; onChanged?: () => void }) {
  const [options, setOptions] = useState<OutsourcedOptions | null>(null);
  const [error, setError] = useState("");
  const [reloadKey, setReloadKey] = useState(0);
  const [search, setSearch] = useState("");
  // null: closed; "new": adding; an item: editing it.
  const [editing, setEditing] = useState<OutsourcedItem | "new" | null>(null);

  useEffect(() => {
    let active = true;
    api
      .get<OutsourcedOptions>(OUTSOURCED_OPTIONS_ENDPOINT)
      .then((response) => {
        if (active) {
          setOptions(response);
          setError("");
        }
      })
      .catch((err: unknown) => {
        if (active) setError(errorMessage(err, "Unable to load outsourced items."));
      });
    return () => {
      active = false;
    };
  }, [reloadKey]);

  const suppliers = new Map((options?.suppliers ?? []).map((s) => [s.id, s.name]));
  const term = search.trim().toLowerCase();
  const rows = (options?.items ?? []).filter(
    (item) => !term || item.name.toLowerCase().includes(term) || (item.category_name ?? "").toLowerCase().includes(term),
  );
  const canManage = Boolean(options?.can_manage_items);

  return (
    <>
      <Modal
        open={editing === null}
        onClose={onClose}
        size="xl"
        title="Outsourced food items"
        description="Items ordered ready-made from suppliers. They are names to order by and never create stock."
        footer={
          canManage ? (
            <Button icon={<Plus size={15} aria-hidden />} onClick={() => setEditing("new")}>
              Add New Item
            </Button>
          ) : undefined
        }
      >
        {error ? (
          <ErrorState title="Couldn't load items" message={error} onRetry={() => setReloadKey((key) => key + 1)} />
        ) : !options ? (
          <Spinner label="Loading outsourced items" />
        ) : options.items.length === 0 ? (
          <EmptyState
            icon={Soup}
            title="No outsourced food items yet"
            description={canManage ? "Add the first item you order ready-made from a supplier." : "An Admin or Kitchen Manager can add them."}
            action={
              canManage ? (
                <Button icon={<Plus size={15} aria-hidden />} onClick={() => setEditing("new")}>
                  Add New Item
                </Button>
              ) : undefined
            }
          />
        ) : (
          <div className="space-y-3" data-outsourced-items>
            <TextInput type="search" aria-label="Search items" placeholder="Search by name or category"
              value={search} onChange={(e) => setSearch(e.target.value)} />
            <div className="overflow-hidden rounded-lg border border-slate-200">
              <Table minWidth="760px">
                <THead>
                  <tr>
                    <TH>Item</TH>
                    <TH>Unit</TH>
                    <TH>Default supplier</TH>
                    {options.costs_visible && <TH align="right">Default price</TH>}
                    <TH>Status</TH>
                    {canManage && <TH align="right">Actions</TH>}
                  </tr>
                </THead>
                <TBody>
                  {rows.length === 0 && (
                    <tr>
                      <td colSpan={6} className="px-5 py-4 text-sm text-slate-500">No item matches “{search}”.</td>
                    </tr>
                  )}
                  {rows.map((item) => (
                    <TR key={item.id}>
                      <TD>
                        <span className="block font-medium text-slate-900">{item.name}</span>
                        <span className="block text-xs text-slate-500">
                          {[item.category_name, item.description].filter(Boolean).join(" · ")}
                        </span>
                      </TD>
                      <TD>{item.standard_unit_symbol ?? "—"}</TD>
                      <TD>{item.default_supplier_id ? suppliers.get(item.default_supplier_id) ?? "—" : "—"}</TD>
                      {options.costs_visible && (
                        <TD align="right" className="tabular-nums">
                          {item.default_unit_price ? formatRupees(item.default_unit_price) : "—"}
                        </TD>
                      )}
                      <TD>
                        <Badge tone={item.is_active ? "success" : "neutral"} dot>
                          {item.is_active ? "Active" : "Inactive"}
                        </Badge>
                      </TD>
                      {canManage && (
                        <TD align="right">
                          <Button size="sm" variant="ghost" icon={<PencilLine size={14} aria-hidden />} onClick={() => setEditing(item)}>
                            Edit
                          </Button>
                        </TD>
                      )}
                    </TR>
                  ))}
                </TBody>
              </Table>
            </div>
          </div>
        )}
      </Modal>
      {editing !== null && options && (
        <OutsourcedItemModal
          options={options}
          item={editing === "new" ? null : editing}
          onClose={() => setEditing(null)}
          onSaved={() => {
            setEditing(null);
            setReloadKey((key) => key + 1);
            onChanged?.();
          }}
        />
      )}
    </>
  );
}
