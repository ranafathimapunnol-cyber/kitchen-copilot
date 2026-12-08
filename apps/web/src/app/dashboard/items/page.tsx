"use client";

import { Suspense, useMemo, type ReactElement } from "react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { Boxes, FileText, History, LayoutGrid, Package, ShoppingCart } from "lucide-react";

import { canAccessPath } from "@/lib/auth/permissions";
import { chooseTab, visibleTabs, type InventoryTab } from "@/lib/inventory";
import { useAuthorization } from "@/components/layout/AuthorizationContext";
import ItemsPanel from "@/components/inventory/ItemsPanel";
import LedgerPanel from "@/components/inventory/LedgerPanel";
import PurchaseOrdersPanel from "@/components/inventory/PurchaseOrdersPanel";
import StockOverviewPanel from "@/components/inventory/StockOverviewPanel";
import SupplierBillsPanel from "@/components/inventory/SupplierBillsPanel";
import { cn } from "@/components/ui/cn";
import { SUB_TAB, SUB_TAB_OFF, SUB_TAB_ON, SUB_TABS_TRAY } from "@/components/ui/subTabs";
import PageHeader, { EmbeddedHeader } from "@/components/ui/PageHeader";
import { EmptyState, Skeleton } from "@/components/ui/States";

const ICONS = { overview: LayoutGrid, items: Package, movements: History, orders: ShoppingCart, bills: FileText };
const PANELS: Record<InventoryTab, () => ReactElement> = {
  overview: StockOverviewPanel, items: ItemsPanel, movements: LedgerPanel, orders: PurchaseOrdersPanel,
  bills: SupplierBillsPanel,
};

/** Inventory: stock, items, movements, purchase orders and supplier bills
 * as tabs of one page. Each tab follows the access rule of its own screen,
 * and the tab is kept in the address (?tab=) so it can be linked to. */
function InventoryWorkspace() {
  const { role, permissions } = useAuthorization();
  const router = useRouter();
  const pathname = usePathname();
  const params = useSearchParams();
  const tabs = useMemo(() => visibleTabs((path) => canAccessPath(role, path, permissions)), [role, permissions]);
  const current = chooseTab(params.get("tab"), tabs);

  const open = (tab: InventoryTab) => {
    // A new tab starts with its own filters: only the tab is kept.
    router.replace(`${pathname}?tab=${tab}`, { scroll: false });
  };

  const Panel = current ? PANELS[current] : null;
  return (
    <div className="space-y-5">
      <PageHeader title="Inventory" eyebrow="Inventory" icon={Boxes}
        description="Stock on hand, items, movements, purchase orders and supplier bills in one place." />

      {tabs.length > 1 && (
        <div className="-mx-1 overflow-x-auto px-1">
          <div role="tablist" aria-label="Inventory sections"
            className={SUB_TABS_TRAY}>
            {tabs.map((tab) => {
              const Icon = ICONS[tab.id];
              const selected = tab.id === current;
              return (
                <button key={tab.id} type="button" role="tab" id={`tab-${tab.id}`} aria-selected={selected}
                  aria-controls={`panel-${tab.id}`} onClick={() => open(tab.id)}
                  className={cn(SUB_TAB, selected ? SUB_TAB_ON : SUB_TAB_OFF)}>
                  <Icon size={15} aria-hidden className={selected ? "text-brand-700" : "text-slate-400"} />
                  {tab.label}
                </button>
              );
            })}
          </div>
        </div>
      )}

      {Panel ? (
        <section role="tabpanel" id={`panel-${current}`} aria-labelledby={`tab-${current}`} className="space-y-5">
          <EmbeddedHeader.Provider value={true}>
            <Panel key={current} />
          </EmbeddedHeader.Provider>
        </section>
      ) : (
        <EmptyState title="Nothing to show" description="Your account has no access to inventory records." />
      )}
    </div>
  );
}

export default function InventoryPage() {
  return (
    <Suspense fallback={<Skeleton className="h-40 w-full" />}>
      <InventoryWorkspace />
    </Suspense>
  );
}
