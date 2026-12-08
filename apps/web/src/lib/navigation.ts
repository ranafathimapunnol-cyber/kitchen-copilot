import type { LucideIcon } from "lucide-react";
import {
  BarChart3,
  BellRing,
  BookOpen,
  Bot,
  Building2,
  CalendarDays,
  CalendarRange,
  ChartColumn,
  ChartLine,
  ClipboardCheck,
  ClipboardList,
  CookingPot,
  FileBarChart,
  History,
  LayoutDashboard,
  ListChecks,
  ListTodo,
  Package,
  PlugZap,
  ScrollText,
  Settings,
  ShieldCheck,
  ShoppingCart,
  SlidersHorizontal,
  Trash2,
  Truck,
  UserCog,
  Users,
  UtensilsCrossed,
  Wallet,
  Zap,
} from "lucide-react";

/**
 * The application's navigation (owner request 4 Dec 2026): exactly ten
 * top-level sections, each with its own sub-navigation. Who may see each
 * entry is decided by canAccessPath in lib/auth/permissions.ts; `roles`
 * only hides an entry from the menu for other roles (the page itself stays
 * reachable where canAccessPath allows it). A section opens its first entry
 * the viewer may use; a section with no usable entry is not shown, so the
 * navigation never grants anything.
 */

export type NavItem = {
  label: string;
  href: string;
  icon: LucideIcon;
  /** Shown instead when `href` is not allowed but this page is. */
  alternate?: { label: string; href: string };
  /** Menu only: show this entry to these roles only. */
  roles?: string[];
  /** Listed after the main entries of the section. */
  secondary?: boolean;
};

export type NavGroup = {
  label: string;
  /** The section's icon in the sidebar. */
  icon: LucideIcon;
  items: NavItem[];
};

export const NAV_GROUPS: NavGroup[] = [
  { label: "Dashboard", icon: LayoutDashboard, items: [{ label: "Dashboard", href: "/dashboard", icon: LayoutDashboard }] },
  { label: "Kitchen Copilot", icon: Bot, items: [{ label: "Kitchen Copilot", href: "/dashboard/copilot", icon: Bot }] },
  {
    label: "Task",
    icon: ListTodo,
    items: [
      { label: "Assigned Tasks", href: "/dashboard/tasks", icon: ListTodo },
      { label: "System Tasks", href: "/dashboard/system-tasks", icon: ListChecks },
      { label: "Approvals", href: "/dashboard/approvals", icon: ClipboardCheck },
    ],
  },
  {
    label: "Alert",
    icon: BellRing,
    items: [
      // One place each (owner request 6 Dec 2026): Alerts also shows the
      // issues detected live (/dashboard/alerts?view=detected).
      { label: "Alerts", href: "/dashboard/alerts", icon: BellRing },
      { label: "Alert Rules", href: "/dashboard/alert-rules", icon: SlidersHorizontal },
      { label: "Alert Actions", href: "/dashboard/alert-actions", icon: Zap },
    ],
  },
  {
    label: "Inventory",
    icon: Package,
    items: [
      { label: "Items", href: "/dashboard/items", icon: Package },
      { label: "Purchases", href: "/dashboard/purchases", icon: ShoppingCart },
      { label: "Suppliers", href: "/dashboard/supplier-directory", icon: Truck },
      { label: "Stock Movements", href: "/dashboard/ledger", icon: History },
      // Daily stock work keeps its entries (interim, see the report).
      { label: "Consumption", href: "/dashboard/consumption", icon: CookingPot, secondary: true },
      { label: "Waste", href: "/dashboard/waste", icon: Trash2, secondary: true },
    ],
  },
  {
    label: "Menu",
    icon: BookOpen,
    items: [
      { label: "Menu Items", href: "/dashboard/menus", icon: ClipboardList },
      { label: "Daily Menu", href: "/dashboard/daily-menu", icon: CalendarDays },
      { label: "Weekly Menu", href: "/dashboard/menu", icon: CalendarRange },
      { label: "Outsourced Food", href: "/dashboard/outsourced-food", icon: Truck },
      { label: "Meal Records", href: "/dashboard/daily-meals", icon: UtensilsCrossed },
      { label: "Headcounts", href: "/dashboard/headcount", icon: Users },
    ],
  },
  {
    label: "Staff",
    icon: Users,
    items: [
      { label: "User Management", href: "/dashboard/staff", icon: UserCog },
      { label: "Kitchen Staff", href: "/dashboard/kitchen-staff", icon: Users },
    ],
  },
  {
    label: "Analysis",
    icon: ChartLine,
    items: [
      { label: "Headcount Trends", href: "/dashboard/analysis/headcount", icon: Users },
      { label: "Inventory Trends", href: "/dashboard/analysis/inventory", icon: Package },
      { label: "Purchase Analysis", href: "/dashboard/analysis/purchases", icon: ShoppingCart },
      { label: "Food Cost", href: "/dashboard/cost-tracking", icon: Wallet },
      { label: "Outsourced Food", href: "/dashboard/analysis/outsourced", icon: Truck },
      { label: "Consumption", href: "/dashboard/analysis/consumption", icon: CookingPot },
      { label: "Price Analysis", href: "/dashboard/price-analysis", icon: BarChart3, secondary: true },
    ],
  },
  {
    label: "Report",
    icon: FileBarChart,
    items: [
      { label: "All Reports", href: "/dashboard/reports", icon: FileBarChart },
      { label: "Inventory Reports", href: "/dashboard/inventory-reports", icon: ChartColumn },
      { label: "Purchases & Payments", href: "/dashboard/purchase-payment-report", icon: Wallet },
      { label: "Kitchen Reports", href: "/dashboard/kitchen-reports", icon: ClipboardList },
    ],
  },
  {
    label: "Administration",
    icon: Settings,
    items: [
      { label: "Campus Settings", href: "/dashboard/admin/campus", icon: Building2 },
      { label: "ERP Integration", href: "/dashboard/admin/erp", icon: PlugZap },
      { label: "Audit Log", href: "/dashboard/audit", icon: ScrollText, roles: ["ADMIN"] },
      { label: "System Settings", href: "/dashboard/admin/system", icon: Settings },
      { label: "User Accounts", href: "/dashboard/users", icon: UserCog },
      { label: "Account Security", href: "/dashboard/account", icon: ShieldCheck, roles: ["ADMIN"] },
    ],
  },
];

/** A section's landing page: its first entry the viewer may see. */
export function sectionHref(group: NavGroup): string {
  return group.items[0]?.href ?? "/dashboard";
}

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

/** The menu for a role: entries hidden by `roles`, or not allowed by
 * canAccessPath, are left out; empty groups are dropped. */
export function visibleNavGroups(
  role: string,
  permissions: string[],
  canAccessPath: (role: string, path: string, permissions: string[]) => boolean,
): NavGroup[] {
  return NAV_GROUPS.map((group) => ({
    ...group,
    items: group.items.flatMap((item) => {
      if (item.roles && !item.roles.includes(role.toUpperCase())) return [];
      if (canAccessPath(role, item.href, permissions)) return [item];
      const alternate = item.alternate;
      return alternate && canAccessPath(role, alternate.href, permissions) ? [{ ...item, ...alternate }] : [];
    }),
  })).filter((group) => group.items.length > 0);
}
