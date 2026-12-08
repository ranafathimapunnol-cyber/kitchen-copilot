// A page opens when the user holds the code, or any one of the codes listed.
const PATH_PERMISSIONS: Record<string, string | string[]> = {
  "/dashboard/categories": "inventory.read",
  "/dashboard/units": "inventory.read",
  "/dashboard/unit-conversions": "inventory.read",
  "/dashboard/items": "inventory.read",
  "/dashboard/suppliers": "inventory.read",

  "/dashboard/meal-sessions": "menu.read",
  "/dashboard/menus": "menu.read",
  "/dashboard/menu-main-items": "menu.read",

  "/dashboard/waste-tracking": "waste_tracking.read",

  // Supplier payments and balances follow the supplier-bill permission
  // (purchase_bill.*, split from purchase_order.* on 18 November 2026),
  // the same check the API applies. ADMIN and KITCHEN_MANAGER hold it;
  // STAFF only through an explicit assignment. Recording a payment also
  // needs purchase_bill.create, checked on the page and by the API.
  "/dashboard/supplier-payments": "purchase_bill.read",
  "/dashboard/supplier-balances": "purchase_bill.read",

  // Supplier bills follow the same codes the bill API checks. The entry
  // page must come before the list: the first matching prefix wins.
  "/dashboard/supplier-bills/new": "purchase_bill.create",
  "/dashboard/supplier-bills": "purchase_bill.read",
  "/dashboard/purchase-payment-report": "purchase_bill.read",

  // Genuine purchase orders (Stage 3). Editing, placing, closing and
  // cancelling (purchase_order.update) are checked on the page and by the API.
  "/dashboard/purchase-orders/new": "purchase_order.create",
  "/dashboard/purchase-orders": "purchase_order.read",

  // Goods receipts and the stock log use the codes the receipts API checks.
  // Correcting, accepting and cancelling (inventory.update) are checked on
  // the receipt page and by the API.
  // Since 27 Nov 2026 receipts also have their own codes (goods_receipt.*),
  // assignable to STAFF without opening items and suppliers.
  "/dashboard/receipts/new": ["goods_receipt.create", "inventory.create"],
  "/dashboard/receipts": ["goods_receipt.read", "inventory.read"],
  "/dashboard/stock-movements": "inventory.read",

  // Stock ledger (Stage 4): balances, replenishment list and item ledgers.
  "/dashboard/stock": "inventory.read",

  // Kitchen issues and unused returns (slice 4b). Editing, cancelling and
  // confirming (consumption.update) and reversing (ADMIN and KITCHEN_MANAGER)
  // are checked on the page and by the API.
  "/dashboard/kitchen-issues/new": "consumption.create",
  "/dashboard/kitchen-issues": "consumption.read",

  // Physical stock counts and adjustments (slice 4c, decision S1). Raising an
  // adjustment needs stock_count.create; approving and rejecting are ADMIN
  // and KITCHEN_MANAGER who did not count, checked on the page and by the API.
  "/dashboard/stock-counts/new": "stock_count.create",
  "/dashboard/stock-counts": "stock_count.read",
  "/dashboard/stock-adjustments": "stock_count.read",

  // Meal records (Stage 5, decision 5-1). Editing, closing and cancelling
  // (meal.update) and reopening (ADMIN and KITCHEN_MANAGER) are checked on
  // the page and by the API.
  "/dashboard/meals/new": "meal.create",
  "/dashboard/meals": "meal.read",

  // Outsourced food (Stage 8a, P8-3 option b): viewing, the report and
  // recording deliveries follow outsourced_food.*; creating orders is
  // ADMIN and KITCHEN_MANAGER only (ROLE_PATHS below). Editing, placing and
  // cancelling orders, confirming and cancelling deliveries and linking bill
  // lines are checked on the page and by the API.
  "/dashboard/outsourced-food": "outsourced_food.read",

  // Stage 9: spending analysis needs supplier-bill access (amounts); the
  // report catalogue needs the dashboard code, and each report checks its
  // own module permission in the API.
  "/dashboard/analytics": "purchase_bill.read",
  // 27 Nov 2026: the Reports screen needs report.read (ADMIN and
  // KITCHEN_MANAGER hold it; STAFF by assignment).
  "/dashboard/reports": "report.read",

  // Daily meal log (3 Dec 2026): meal.read lists, meal.create records.
  "/dashboard/daily-meals": ["meal.read", "meal.create"],
  // Navigation of 4 Dec 2026: the new pages follow the codes of the data
  // they show; the API checks the same.
  "/dashboard/operational-alerts": "alert.read",
  // Kitchen Copilot approval requests (4 Dec 2026): whoever may use Copilot
  // (ADMIN and KITCHEN_MANAGER always; STAFF with copilot.read); the API
  // shows each person their own requests and those they may decide.
  "/dashboard/approvals": "copilot.read",
  "/dashboard/daily-menu": "menu.read",
  "/dashboard/analysis/headcount": "meal.read",
  "/dashboard/analysis/inventory": "inventory.read",
  "/dashboard/analysis/purchases": "purchase_bill.read",
  "/dashboard/analysis/outsourced": "outsourced_food.read",
  "/dashboard/analysis/consumption": "consumption.read",

  // Kitchen Copilot (27 Nov 2026): STAFF need copilot.read; ADMIN and
  // KITCHEN_MANAGER hold it.
  "/dashboard/copilot": "copilot.read",

  // Stage 10: the audit viewer (ADMIN and KITCHEN_MANAGER hold audit.read;
  // it is never STAFF-assignable).
  "/dashboard/audit": "audit.read",

  // Navigation redesign (30 Nov 2026): the simplified screens use the same
  // codes as the detailed ones. Recording a purchase also needs
  // purchase_bill.create plus goods_receipt.create (or inventory.create);
  // posting consumption also needs consumption.update. The pages and the API
  // check those.
  "/dashboard/supplier-directory": "inventory.read",
  "/dashboard/purchases": "purchase_bill.read",
  "/dashboard/menu": "menu.read",
  "/dashboard/consumption": "consumption.create",
  "/dashboard/cost-tracking": "purchase_bill.read",
  "/dashboard/price-analysis": "purchase_bill.read",

  // Inventory > Waste, Reports and Ledger (1 Dec 2026). Recording waste
  // needs waste_tracking.create, checked on the page and by the API.
  "/dashboard/waste": "waste_tracking.read",
  "/dashboard/inventory-reports": "inventory.read",
  "/dashboard/ledger": "inventory.read",

  // Alerts and alert rules (1 Dec 2026, migration f6b2d8e4a1c9): STAFF may be
  // assigned alert.read and alert_rule.read; ADMIN and KITCHEN_MANAGER hold
  // them. Acknowledge, resolve and rule changes are checked on the page and
  // by the API. Actions (history and email retries) stay role-only below.
  "/dashboard/alerts": "alert.read",
  "/dashboard/alert-rules": "alert_rule.read",
  // Automation engine (M10): templates are read by anyone who reads rules.
  "/dashboard/alert-templates": "alert_rule.read",
};

// Pages decided by role, not by an assignable code. Opening stock is
// ADMIN and KITCHEN_MANAGER work (decision S3); the API checks the same.
const ROLE_PATHS: Record<string, string[]> = {
  "/dashboard/opening-stock": ["ADMIN", "KITCHEN_MANAGER"],
  // Meal planning (Stage 6, decisions 6-3 to 6-5): ADMIN and KITCHEN_MANAGER
  // only. The planning codes (portion_standard.*, meal_plan.*) are not
  // STAFF-assignable, and the API refuses STAFF whatever grants exist.
  "/dashboard/portion-standards": ["ADMIN", "KITCHEN_MANAGER"],
  // Outsourced orders are created by ADMIN and KITCHEN_MANAGER only, whatever
  // outsourced_food.* grants STAFF hold (Stage 8a, P8-3 option b).
  "/dashboard/outsourced-food/new": ["ADMIN", "KITCHEN_MANAGER"],
  // Kitchen operations (1 Dec 2026, migration d9f1b3a7c5e2): the staff
  // roster, alerts and kitchen reports are ADMIN and KITCHEN_MANAGER work;
  // the API checks the same roles. Not STAFF-assignable.
  "/dashboard/kitchen-staff": ["ADMIN", "KITCHEN_MANAGER"],
  "/dashboard/alert-actions": ["ADMIN", "KITCHEN_MANAGER"],
  // Automation engine (M10): email history, SMTP and execution history.
  "/dashboard/alert-emails": ["ADMIN", "KITCHEN_MANAGER"],
  "/dashboard/alert-history": ["ADMIN", "KITCHEN_MANAGER"],
  "/dashboard/kitchen-reports": ["ADMIN", "KITCHEN_MANAGER"],
  // Headcount (1 Dec 2026): ADMIN and KITCHEN_MANAGER; the list API also
  // needs meal.read, which both hold. STAFF permissions are unchanged.
  "/dashboard/headcount": ["ADMIN", "KITCHEN_MANAGER"],
  // Tasks (3 Dec 2026): everyone on a campus sees the tasks assigned to
  // them; ADMIN and KITCHEN_MANAGER assign. The API checks the same.
  "/dashboard/tasks": ["ADMIN", "KITCHEN_MANAGER", "STAFF"],
  // System-generated tasks are worked by ADMIN and KITCHEN_MANAGER (M8).
  "/dashboard/system-tasks": ["ADMIN", "KITCHEN_MANAGER"],
  // Administration pages (campus, ERP and system settings): ADMIN only.
  "/dashboard/admin": ["ADMIN"],
  // Stage 10: campus user accounts are managed by the campus ADMIN only.
  "/dashboard/users": ["ADMIN"],
  // Everyone signed in manages their own sessions.
  "/dashboard/account": ["SUPER_ADMIN", "ADMIN", "KITCHEN_MANAGER", "STAFF"],
};

/** Where each role lands; SUPER_ADMIN has no campus dashboard (Stage 11). */
export function homePath(role: string): string {
  return role === "SUPER_ADMIN" ? "/platform" : "/dashboard";
}

export function canAccessPath(
  role: string,
  pathname: string,
  permissions: string[]
): boolean {
  // SUPER_ADMIN uses the separate platform app (/platform, its own sign-in
  // and session) and never the campus dashboard (Stage 11).
  if (role === "SUPER_ADMIN") {
    return false;
  }
  if (pathname === "/dashboard/platform" || pathname.startsWith("/dashboard/platform/")) {
    return false;
  }

  if (pathname === "/dashboard") {
    return true;
  }

  if (
    pathname === "/dashboard/staff" ||
    pathname.startsWith("/dashboard/staff/")
  ) {
    return role === "ADMIN";
  }

  const rolePath = Object.keys(ROLE_PATHS).find(
    (path) => pathname === path || pathname.startsWith(`${path}/`)
  );

  if (rolePath) {
    return ROLE_PATHS[rolePath].includes(role);
  }

  if (role === "ADMIN") {
    return true;
  }

  const matchingPath = Object.keys(PATH_PERMISSIONS).find(
    (path) =>
      pathname === path || pathname.startsWith(`${path}/`)
  );

  if (!matchingPath) {
    return false;
  }

  const needed = PATH_PERMISSIONS[matchingPath];
  return Array.isArray(needed) ? needed.some((code) => permissions.includes(code)) : permissions.includes(needed);
}
