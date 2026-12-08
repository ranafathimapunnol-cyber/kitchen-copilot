/** The Inventory workspace (5 Dec 2026): one page, five tabs. Pure helpers,
 * unit-tested in tests/inventory.test.mjs. */

export type InventoryTab = "overview" | "items" | "movements" | "orders" | "bills";

/** Each tab, in order, with the screen whose access rule it follows. */
export const INVENTORY_TABS: { id: InventoryTab; label: string; path: string }[] = [
  { id: "overview", label: "Stock Overview", path: "/dashboard/stock" },
  { id: "items", label: "Inventory Items", path: "/dashboard/items" },
  { id: "movements", label: "Stock Movements", path: "/dashboard/ledger" },
  { id: "orders", label: "Purchase Orders", path: "/dashboard/purchase-orders" },
  { id: "bills", label: "Supplier Bills", path: "/dashboard/supplier-bills" },
];

/** The tabs a person may open, given a path check (canAccessPath). */
export function visibleTabs(allowed: (path: string) => boolean) {
  return INVENTORY_TABS.filter((tab) => allowed(tab.path));
}

/** The tab to show: the one asked for when it is visible, else the first. */
export function chooseTab(requested: string | null, visible: { id: InventoryTab }[]): InventoryTab | null {
  if (!visible.length) return null;
  return (visible.find((tab) => tab.id === requested) ?? visible[0]).id;
}

/** Where "back to the list" goes from an order or bill screen: its
 * Inventory tab when the person can open Inventory, else the old list. */
export function listHome(tab: "orders" | "bills", canOpenInventory: boolean): string {
  if (canOpenInventory) return `/dashboard/items?tab=${tab}`;
  return tab === "orders" ? "/dashboard/purchase-orders" : "/dashboard/supplier-bills";
}

export type Tone = "neutral" | "brand" | "success" | "warning" | "danger";
