"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

import { canAccessPath } from "@/lib/auth/permissions";
import { useAuthorization } from "@/components/layout/AuthorizationContext";
import { cn } from "@/components/ui/cn";
import { SUB_TAB, SUB_TAB_OFF, SUB_TAB_ON, SUB_TABS_TRAY } from "@/components/ui/subTabs";

const TABS = [
  { href: "/dashboard/inventory-reports", label: "Stock & activity" },
  { href: "/dashboard/cost-tracking", label: "Cost Tracking" },
  { href: "/dashboard/price-analysis", label: "Price Analysis" },
];

/** Inventory > Reports: one section with three views. */
export default function ReportTabs() {
  const pathname = usePathname();
  const { role, permissions } = useAuthorization();
  const tabs = TABS.filter((t) => canAccessPath(role, t.href, permissions));
  if (tabs.length < 2) return null;
  return (
    <nav aria-label="Inventory reports" className={SUB_TABS_TRAY}>
      {tabs.map((t) => {
        const active = pathname === t.href;
        return (
          <Link key={t.href} href={t.href} aria-current={active ? "page" : undefined}
            className={cn(SUB_TAB, active ? SUB_TAB_ON : SUB_TAB_OFF)}>
            {t.label}
          </Link>
        );
      })}
    </nav>
  );
}
