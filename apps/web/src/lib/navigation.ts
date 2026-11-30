import type { LucideIcon } from "lucide-react";
import {
  BarChart3,
  BookOpen,
  Bot,
  Boxes,
  ChartColumn,
  CookingPot,
  LayoutDashboard,
  ListPlus,
  ListTodo,
  Package,
  ScrollText,
  ShieldCheck,
  ShoppingCart,
  Tags,
  Truck,
  UserCog,
  Users,
} from "lucide-react";

/**
 * The application's navigation, grouped by module. This file only describes
 * the routes; who may see each one is decided by canAccessPath in
 * lib/auth/permissions.ts, which this file does not change.
 */

export type NavItem = {
  label: string;
  href: string;
  icon: LucideIcon;
  /** Shown instead when `href` is not allowed but this page is. */
  alternate?: { label: string; href: string };
};

export type NavGroup = {
  label: string;
  items: NavItem[];
};

export const NAV_GROUPS: NavGroup[] = [
  {
    label: "Overview",
    items: [
      { label: "Dashboard", href: "/dashboard", icon: LayoutDashboard },
      // Stage 12: the agent (campus users holding copilot.read).
      { label: "Kitchen Copilot", href: "/dashboard/copilot", icon: Bot },
      // Staff tasks (27 Nov 2026): ADMIN assigns; STAFF see their own.
      { label: "Tasks", href: "/dashboard/tasks", icon: ListTodo },
    ],
  },
  // Navigation redesign (30 Nov 2026): five simple folders. The detailed
  // screens (units, conversions, opening stock, counts, adjustments,
  // movements, purchase orders, bills, receipts, payments, balances, meal
  // sessions and planning, reports) are kept and reachable by address, but
  // no longer in the menu.
  {
    label: "Inventory",
    items: [
      { label: "Items", href: "/dashboard/items", icon: Package },
      { label: "Categories", href: "/dashboard/categories", icon: Tags },
      { label: "Suppliers", href: "/dashboard/supplier-directory", icon: Truck },
      { label: "Stock Balances", href: "/dashboard/stock", icon: Boxes },
    ],
  },
  {
    label: "Purchases",
    items: [{ label: "Purchases", href: "/dashboard/purchases", icon: ShoppingCart }],
  },
  {
    label: "Menu",
    items: [{ label: "Menus", href: "/dashboard/menu", icon: BookOpen }],
  },
  {
    label: "Consumption",
    items: [
      { label: "Single Item Consumption", href: "/dashboard/consumption/single", icon: CookingPot },
      { label: "Bulk Consumption", href: "/dashboard/consumption/bulk", icon: ListPlus },
    ],
  },
  {
    label: "Analysis",
    items: [
      { label: "Cost Tracking", href: "/dashboard/cost-tracking", icon: ChartColumn },
      { label: "Price Analysis", href: "/dashboard/price-analysis", icon: BarChart3 },
    ],
  },
  {
    label: "Administration",
    items: [
      { label: "User Accounts", href: "/dashboard/users", icon: UserCog },
      { label: "User Management", href: "/dashboard/staff", icon: Users },
      { label: "Audit Log", href: "/dashboard/audit", icon: ScrollText },
      { label: "Account Security", href: "/dashboard/account", icon: ShieldCheck },
    ],
  },
];

export function isActivePath(pathname: string, href: string): boolean {
  return (
    pathname === href ||
    (href !== "/dashboard" && pathname.startsWith(`${href}/`))
  );
}

/** The nav entry (and its group) that owns a pathname, if any. */
export function findNavEntry(
  pathname: string
): { group: NavGroup; item: NavItem } | null {
  for (const group of NAV_GROUPS) {
    for (const item of group.items) {
      if (isActivePath(pathname, item.href)) return { group, item };
    }
  }
  return null;
}

/** "KITCHEN_MANAGER" → "Kitchen Manager". */
export function formatRole(role: string): string {
  return role
    .toLowerCase()
    .split("_")
    .map((word) => word.charAt(0).toUpperCase() + word.slice(1))
    .join(" ");
}
