from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.dependencies import (
    KITCHEN_MANAGER_PERMISSIONS,
    require_permission,
    staff_code_effective,
)
from app.api.routes.supplier_payments import (
    balance_totals,
    bill_balance,
    bill_paid_subquery,
    money_text,
    serialize_supplier_balance,
    supplier_balance_subquery,
)
from app.core.clock import campus_today
from app.db.session import get_db
from app.models import Campus
from app.models.authorization import Permission, StaffAccessAssignment
from app.models.audit_log import AuditLog
from app.services import dashboard_sections as sections
from app.models.master_data import Item, Menu, MealSession, Supplier, Unit
from app.models.purchases import (
    GoodsReceipt,
    Purchase,
    StockMovement,
    SupplierPayment,
)
from app.models.user import User, UserRole
from app.models.waste import WasteRecord, WasteItem

router = APIRouter(prefix="/api/dashboard", tags=["Dashboard"])

# Money in the overview is returned as decimal strings with two places,
# matching the supplier payment endpoints.


def get_user_permissions(db: Session, user: User) -> set[str]:
    role = getattr(user.role, "value", user.role)

    if role == UserRole.SUPER_ADMIN.value:
        return set()

    if role == UserRole.ADMIN.value:
        return {
            row[0]
            for row in db.query(Permission.permission_code).all()
        }

    if role == UserRole.KITCHEN_MANAGER.value:
        return set(KITCHEN_MANAGER_PERMISSIONS)

    if role == UserRole.STAFF.value:
        rows = (
            db.query(Permission.permission_code)
            .join(
                StaffAccessAssignment,
                StaffAccessAssignment.permission_id == Permission.id,
            )
            .filter(
                StaffAccessAssignment.staff_user_id == user.id,
                StaffAccessAssignment.is_active.is_(True),
            )
            .all()
        )
        # Only assignable codes apply to STAFF; kept rows grant nothing.
        return {row[0] for row in rows if staff_code_effective(row[0])}

    return set()


def has_permission(permissions: set[str], code: str) -> bool:
    return code in permissions


def safe_count(query) -> int:
    return int(query.scalar() or 0)


@router.get("/overview")
def dashboard_overview(
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("dashboard.read")),
):
    campus_id = user.campus_id
    # Campus-local date: the server clock is UTC in the Docker image.
    today = campus_today()
    week_start = today - timedelta(days=6)
    month_start = today.replace(day=1)

    permissions = get_user_permissions(db, user)

    can_headcount = has_permission(permissions, "headcount.read")
    can_inventory = has_permission(permissions, "inventory.read")
    can_purchases = has_permission(permissions, "purchase_bill.read")
    can_orders = has_permission(permissions, "purchase_order.read")
    can_menu = has_permission(permissions, "menu.read")
    can_waste = has_permission(permissions, "waste_tracking.read")
    can_audit = has_permission(permissions, "audit.read")

    role = getattr(user.role, "value", user.role)

    result = {
        "campus_id": campus_id,
        "campus_name": db.query(Campus.name)
        .filter(Campus.id == campus_id)
        .scalar(),
        "role": role,
        "generated_at": datetime.now(timezone.utc),
        "permissions": sorted(permissions),
        "kpis": {},
    }

    # --------------------------------------------------
    # HEADCOUNT (Stage 9: from meal records, the single source of
    # headcounts; daily_headcounts is no longer read)
    # --------------------------------------------------

    if can_headcount or has_permission(permissions, "meal.read"):
        result["headcount"] = sections.headcount(db, campus_id, today)
        result["kpis"]["headcount_today"] = result["headcount"]["today"]

    # --------------------------------------------------
    # INVENTORY
    # --------------------------------------------------

    if can_inventory:
        active_items = safe_count(
            db.query(func.count(Item.id)).filter(
                Item.campus_id == campus_id,
                Item.is_active.is_(True),
            )
        )

        active_suppliers = safe_count(
            db.query(func.count(Supplier.id)).filter(
                Supplier.campus_id == campus_id,
                Supplier.is_active.is_(True),
            )
        )

        movements = (
            db.query(StockMovement, Item.name, Unit.symbol)
            .join(
                Item,
                (Item.id == StockMovement.item_id)
                & (Item.campus_id == campus_id),
            )
            .join(
                Unit,
                (Unit.id == StockMovement.unit_id)
                & (Unit.campus_id == campus_id),
            )
            .filter(StockMovement.campus_id == campus_id)
            .order_by(StockMovement.created_at.desc())
            .limit(6)
            .all()
        )

        result["inventory"] = {
            "active_items": active_items,
            "active_suppliers": active_suppliers,
            "recent_movements": [
                {
                    "id": movement.id,
                    "item_name": item_name,
                    "movement_type": movement.movement_type,
                    "direction": movement.direction,
                    "quantity": movement.quantity,
                    "unit": unit_symbol,
                    "created_at": movement.created_at,
                }
                for movement, item_name, unit_symbol in movements
            ],
        }

        result["kpis"]["inventory_items"] = active_items
        result["kpis"]["active_suppliers"] = active_suppliers

    # --------------------------------------------------
    # PURCHASES
    # --------------------------------------------------

    if can_purchases:
        purchase_query = db.query(Purchase).filter(
            Purchase.campus_id == campus_id
        )

        monthly_purchases = purchase_query.filter(
            Purchase.purchase_date >= month_start,
            Purchase.purchase_date <= today,
        )

        purchase_count = safe_count(
            db.query(func.count(Purchase.id)).filter(
                Purchase.campus_id == campus_id,
                Purchase.purchase_date >= month_start,
                Purchase.purchase_date <= today,
            )
        )

        monthly_total = money_text(
            monthly_purchases.with_entities(
                func.coalesce(func.sum(Purchase.grand_total), 0)
            ).scalar()
        )

        paid_by_bill = bill_paid_subquery(db, campus_id)

        recent_purchases = (
            db.query(
                Purchase,
                func.coalesce(paid_by_bill.c.paid, 0),
                Supplier.name,
            )
            .outerjoin(
                paid_by_bill, paid_by_bill.c.purchase_id == Purchase.id
            )
            .outerjoin(
                Supplier,
                (Supplier.id == Purchase.supplier_id)
                & (Supplier.campus_id == campus_id),
            )
            .filter(Purchase.campus_id == campus_id)
            .order_by(
                Purchase.purchase_date.desc(),
                Purchase.id.desc(),
            )
            .limit(6)
            .all()
        )

        recent_rows = []
        for purchase, paid, supplier_name in recent_purchases:
            balance = bill_balance(purchase, paid, supplier_name)
            recent_rows.append({
                "id": purchase.id,
                "invoice_number": purchase.invoice_number,
                "supplier_name": supplier_name,
                "purchase_date": purchase.purchase_date,
                "grand_total": balance["grand_total"],
                "paid_total": balance["paid_total"],
                "outstanding": balance["outstanding"],
                "payment_status": balance["payment_status"],
                "status": purchase.status,
            })

        result["purchases"] = {
            "count_this_month": purchase_count,
            "total_this_month": monthly_total,
            "recent": recent_rows,
        }

        result["kpis"]["purchases_this_month"] = purchase_count
        result["kpis"]["purchase_spending_this_month"] = monthly_total

        # ----------------------------------------------
        # SUPPLIER PAYMENTS AND BALANCES (PUR04)
        # Same permission as supplier bills.
        # ----------------------------------------------

        balances = supplier_balance_subquery(db, campus_id)
        totals = balance_totals(db, balances)

        top_suppliers = (
            db.query(balances, Supplier.name)
            .outerjoin(
                Supplier,
                (Supplier.id == balances.c.supplier_id)
                & (Supplier.campus_id == campus_id),
            )
            .filter(balances.c.outstanding > 0)
            .order_by(balances.c.outstanding.desc(), Supplier.name)
            .limit(5)
            .all()
        )

        suppliers_owed = safe_count(
            db.query(func.count()).select_from(balances).filter(
                balances.c.outstanding > 0
            )
        )

        monthly_payments = db.query(SupplierPayment).filter(
            SupplierPayment.campus_id == campus_id,
            SupplierPayment.payment_date >= month_start,
            SupplierPayment.payment_date <= today,
        )

        paid_this_month = money_text(
            monthly_payments.with_entities(
                func.coalesce(func.sum(SupplierPayment.amount), 0)
            ).scalar()
        )

        recent_payments = (
            db.query(SupplierPayment, Purchase.invoice_number, Supplier.name)
            .join(
                Purchase,
                (Purchase.id == SupplierPayment.purchase_id)
                & (Purchase.campus_id == campus_id),
            )
            .outerjoin(
                Supplier,
                (Supplier.id == Purchase.supplier_id)
                & (Supplier.campus_id == campus_id),
            )
            .filter(SupplierPayment.campus_id == campus_id)
            .order_by(
                SupplierPayment.payment_date.desc(),
                SupplierPayment.id.desc(),
            )
            .limit(6)
            .all()
        )

        result["payments"] = {
            "paid_this_month": paid_this_month,
            "count_this_month": safe_count(
                monthly_payments.with_entities(func.count(SupplierPayment.id))
            ),
            "total_billed": totals["total_billed"],
            "total_paid": totals["total_paid"],
            "outstanding": totals["outstanding"],
            "overpaid": totals["overpaid"],
            "open_bill_count": totals["open_bill_count"],
            "suppliers_owed": suppliers_owed,
            "top_outstanding": [
                serialize_supplier_balance(row, row.name)
                for row in top_suppliers
            ],
            "recent": [
                {
                    "id": payment.id,
                    "purchase_id": payment.purchase_id,
                    "invoice_number": invoice_number,
                    "supplier_name": supplier_name,
                    "payment_date": payment.payment_date,
                    "amount": money_text(payment.amount),
                    "payment_method": payment.payment_method,
                }
                for payment, invoice_number, supplier_name in recent_payments
            ],
        }

        result["kpis"]["outstanding_payables"] = totals["outstanding"]
        result["kpis"]["supplier_payments_this_month"] = paid_this_month

    # --------------------------------------------------
    # GOODS RECEIPTS
    # --------------------------------------------------

    if can_inventory:
        receipt_count = safe_count(
            db.query(func.count(GoodsReceipt.id)).filter(
                GoodsReceipt.campus_id == campus_id,
                GoodsReceipt.receipt_date >= month_start,
                GoodsReceipt.receipt_date <= today,
            )
        )

        recent_receipts = (
            db.query(GoodsReceipt)
            .filter(GoodsReceipt.campus_id == campus_id)
            .order_by(
                GoodsReceipt.receipt_date.desc(),
                GoodsReceipt.id.desc(),
            )
            .limit(6)
            .all()
        )

        result["receipts"] = {
            "count_this_month": receipt_count,
            "recent": [
                {
                    "id": receipt.id,
                    "purchase_id": receipt.purchase_id,
                    "receipt_date": receipt.receipt_date,
                    "status": receipt.status,
                }
                for receipt in recent_receipts
            ],
        }

        result["kpis"]["receipts_this_month"] = receipt_count

    # --------------------------------------------------
    # MENUS
    # --------------------------------------------------

    if can_menu:
        menus = (
            db.query(Menu, MealSession.name)
            .join(
                MealSession,
                (MealSession.id == Menu.meal_session_id)
                & (MealSession.campus_id == campus_id),
            )
            .filter(
                Menu.campus_id == campus_id,
                Menu.is_active.is_(True),
            )
            .order_by(Menu.id.desc())
            .limit(8)
            .all()
        )

        menu_count = safe_count(
            db.query(func.count(Menu.id)).filter(
                Menu.campus_id == campus_id,
                Menu.is_active.is_(True),
            )
        )

        result["menus"] = {
            "active_count": menu_count,
            "recent": [
                {
                    "id": menu.id,
                    "name": menu.name,
                    "meal_session": session_name,
                }
                for menu, session_name in menus
            ],
        }

        result["kpis"]["active_menus"] = menu_count

    # --------------------------------------------------
    # WASTE TRACKING
    # --------------------------------------------------

    if can_waste:
        waste_today_count = safe_count(
            db.query(func.count(WasteRecord.id)).filter(
                WasteRecord.campus_id == campus_id,
                WasteRecord.waste_date == today,
            )
        )

        # Quantities are recorded in different units (kg, litres,
        # pieces), so they are counted as lines, never summed.
        waste_totals = (
            db.query(
                func.count(WasteItem.id),
                func.coalesce(func.sum(WasteItem.estimated_cost), 0),
            )
            .join(
                WasteRecord,
                (WasteRecord.id == WasteItem.waste_record_id)
                & (WasteRecord.campus_id == campus_id),
            )
            .filter(
                WasteItem.campus_id == campus_id,
                WasteRecord.waste_date == today,
            )
            .first()
        )

        waste_trend_rows = (
            db.query(
                WasteRecord.waste_date,
                func.coalesce(func.sum(WasteItem.estimated_cost), 0),
            )
            .join(
                WasteItem,
                (WasteItem.waste_record_id == WasteRecord.id)
                & (WasteItem.campus_id == campus_id),
            )
            .filter(
                WasteRecord.campus_id == campus_id,
                WasteRecord.waste_date >= week_start,
                WasteRecord.waste_date <= today,
            )
            .group_by(WasteRecord.waste_date)
            .order_by(WasteRecord.waste_date)
            .all()
        )

        recent_waste = (
            db.query(WasteRecord)
            .filter(WasteRecord.campus_id == campus_id)
            .order_by(
                WasteRecord.waste_date.desc(),
                WasteRecord.id.desc(),
            )
            .limit(6)
            .all()
        )

        waste_cost_today = money_text(waste_totals[1])

        result["waste"] = {
            "records_today": waste_today_count,
            "items_today": int(waste_totals[0] or 0),
            "estimated_cost_today": waste_cost_today,
            "cost_trend": [
                {"date": row[0], "estimated_cost": money_text(row[1])}
                for row in waste_trend_rows
            ],
            "recent": [
                {
                    "id": record.id,
                    "waste_date": record.waste_date,
                    "notes": record.notes,
                }
                for record in recent_waste
            ],
        }

        result["kpis"]["waste_records_today"] = waste_today_count
        result["kpis"]["waste_cost_today"] = waste_cost_today

    # --------------------------------------------------
    # STAGE 9 SECTIONS: stock, meals, planning, outsourced food,
    # kitchen issues, counts and spending (each with its own permission)
    # --------------------------------------------------

    if can_inventory:
        result["stock"] = sections.stock(db, campus_id)
        result["kpis"]["below_minimum"] = result["stock"]["below_minimum"]
    if has_permission(permissions, "meal.read"):
        result["meals"] = sections.meals(db, campus_id, today)
    if role in (UserRole.ADMIN.value, UserRole.KITCHEN_MANAGER.value) and has_permission(permissions, "portion_standard.read"):
        result["planning"] = sections.planning(db, campus_id, today)
    if has_permission(permissions, "outsourced_food.read"):
        result["outsourced"] = sections.outsourced(db, campus_id, today, can_purchases)
    if has_permission(permissions, "consumption.read"):
        result["kitchen"] = sections.kitchen(db, campus_id, today)
    if has_permission(permissions, "stock_count.read"):
        result["counts"] = sections.counts(db, campus_id)
    if can_purchases:
        result["spending"] = sections.spending(db, campus_id, today)

    # --------------------------------------------------
    # TEAM AND ACCESS (ADMIN only: users and permissions
    # are managed by ADMIN alone)
    # --------------------------------------------------

    if role == UserRole.ADMIN.value:
        role_counts = dict(
            db.query(User.role, func.count(User.id))
            .filter(User.campus_id == campus_id, User.is_active.is_(True))
            .group_by(User.role)
            .all()
        )

        def active_count(member_role: UserRole) -> int:
            return int(
                role_counts.get(member_role)
                or role_counts.get(member_role.value)
                or 0
            )

        inactive_users = safe_count(
            db.query(func.count(User.id)).filter(
                User.campus_id == campus_id,
                User.is_active.is_(False),
            )
        )

        staff_with_access = select(StaffAccessAssignment.staff_user_id).where(
            StaffAccessAssignment.is_active.is_(True)
        )

        staff_without_access = safe_count(
            db.query(func.count(User.id)).filter(
                User.campus_id == campus_id,
                User.is_active.is_(True),
                User.role == UserRole.STAFF,
                User.id.notin_(staff_with_access),
            )
        )

        result["team"] = {
            "active_admins": active_count(UserRole.ADMIN),
            "active_kitchen_managers": active_count(UserRole.KITCHEN_MANAGER),
            "active_staff": active_count(UserRole.STAFF),
            "inactive_users": inactive_users,
            "staff_without_access": staff_without_access,
        }

        result["kpis"]["active_users"] = sum(
            active_count(member_role) for member_role in UserRole
        )

    # --------------------------------------------------
    # RECENT AUDIT ACTIVITY
    # --------------------------------------------------

    if can_audit:
        activity_query = (
            db.query(AuditLog, User.full_name)
            .outerjoin(User, User.id == AuditLog.user_id)
            .filter(AuditLog.campus_id == campus_id)
        )

        # Bill, payment and report-export entries carry invoice numbers or
        # amounts, so they appear only to users who may read supplier bills.
        if not can_purchases:
            activity_query = activity_query.filter(
                AuditLog.entity_type.notin_(
                    ("PURCHASE", "SUPPLIER_PAYMENT", "PURCHASE_REPORT",
                     "PURCHASE_ATTACHMENT")
                )
            )
        # Purchase-order entries appear only to users who may read orders.
        if not can_orders:
            activity_query = activity_query.filter(
                AuditLog.entity_type != "PURCHASE_ORDER"
            )

        activity_rows = (
            activity_query
            .order_by(AuditLog.created_at.desc())
            .limit(10)
            .all()
        )

        result["activity"] = [
            {
                "id": log.id,
                "user_name": user_name or "System",
                "action": log.action,
                "entity_type": log.entity_type,
                "entity_id": log.entity_id,
                "details": (
                    log.details if can_orders else {
                        key: value for key, value in (log.details or {}).items()
                        if key not in ("purchase_order_id", "purchase_order_number")
                    }
                ),
                "created_at": log.created_at,
            }
            for log, user_name in activity_rows
        ]

    return result


# ============================================================
# ANALYTICS (1 Dec 2026): date-range charts for the home dashboard
# ============================================================

@router.get("/analytics")
def dashboard_analytics(
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    category_id: int | None = Query(default=None, gt=0),
    supplier_id: int | None = Query(default=None, gt=0),
    item_id: int | None = Query(default=None, gt=0),
    meal_session_id: int | None = Query(default=None, gt=0),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("dashboard.read")),
):
    """One read-only, campus-scoped request for the dashboard charts. Each
    section appears only with the permission that already guards its data;
    the default range is the last 30 days, at most 366."""
    from app.services import dashboard_analytics as da
    from app.services.alerts import alerts_ready

    today = campus_today()
    end = date_to or today
    start = date_from or end - timedelta(days=29)
    if start > end:
        raise HTTPException(status_code=422, detail="The start date must be on or before the end date.")
    if (end - start).days > 365:
        raise HTTPException(status_code=422, detail="Choose a range of at most one year.")
    permissions = get_user_permissions(db, user)
    role = getattr(user.role, "value", user.role)
    manager = role in (UserRole.ADMIN.value, UserRole.KITCHEN_MANAGER.value)
    campus_id = user.campus_id
    can = lambda code: has_permission(permissions, code)  # noqa: E731

    out: dict = {"range": {"date_from": start.isoformat(), "date_to": end.isoformat(), "days": (end - start).days + 1},
                 "today": today.isoformat()}
    if can("headcount.read") or can("meal.read"):
        out["headcount"] = da.headcount_series(db, campus_id, start, end)
    if can("inventory.read"):
        out["inventory_health"] = da.inventory_health(db, campus_id)
    if can("purchase_bill.read"):
        out["monthly_spend"] = da.monthly_spend(db, campus_id, end, da.months_between(start, end) if (end - start).days > 62 else 6)
        out["spend_in_range"] = pa_money(db, campus_id, start, end)
    if can("consumption.read"):
        out["consumption"] = da.consumption(db, campus_id, start, end, with_cost=can("purchase_bill.read"))
    if can("purchase_order.read"):
        out["purchase_orders"] = da.purchase_orders(db, campus_id)
    if can("task.read"):
        out["overdue_tasks"] = da.overdue_tasks(db, campus_id, today, None if manager else user.id)
    if manager and alerts_ready(db):
        out["alerts"] = da.alerts(db, campus_id)
    out.update(dashboard_kpis_sections(db, user, campus_id, start, end, today, can, manager, category_id=category_id,
                                       supplier_id=supplier_id, item_id=item_id, meal_session_id=meal_session_id))
    return out


def dashboard_kpis_sections(db: Session, user: User, campus_id: int, start: date, end: date, today: date, can,
                            manager: bool, **filters) -> dict:
    """KPIs, charts, insights, a plain summary and the filter choices (5 Dec
    2026). Filters are checked against this campus; a section the user may
    not read is absent."""
    from app.models.master_data import Category, Item, MealSession, Supplier
    from app.services import dashboard_analytics as da
    from app.services import dashboard_kpis as dk

    category_id, supplier_id = filters.get("category_id"), filters.get("supplier_id")
    item_id, meal_session_id = filters.get("item_id"), filters.get("meal_session_id")
    for model, value in ((Category, category_id), (Supplier, supplier_id), (Item, item_id),
                         (MealSession, meal_session_id)):
        if value and not db.query(model.id).filter(model.id == value, model.campus_id == campus_id).first():
            raise HTTPException(status_code=404, detail=f"{model.__name__} filter not found on this campus")
    bills, orders, stock = can("purchase_bill.read"), can("purchase_order.read"), can("inventory.read")
    kpis: dict = {}
    charts: dict = {}
    if stock:
        kpis["inventory"] = dk.inventory_kpis(db, campus_id, today, with_cost=bills, category_id=category_id,
                                              item_id=item_id)
        charts["stock_by_category"] = dk.stock_by_category(db, campus_id, category_id)
        charts["stock_vs_minimum"] = dk.stock_vs_minimum(db, campus_id, category_id, item_id)
        charts["movement_trend"] = dk.movement_trend(db, campus_id, start, end, item_id=item_id, category_id=category_id)
        charts["frequent_adjustments"] = dk.frequent_adjustments(db, campus_id, start, end)
    if bills or orders:
        kpis["purchases"] = dk.purchase_kpis(db, campus_id, start, end, today, with_bills=bills, with_orders=orders,
                                             supplier_id=supplier_id)
    if bills:
        line_filters = {"supplier_id": supplier_id, "category_id": category_id, "item_id": item_id}
        charts["spend_series"] = dk.spend_series(db, campus_id, start, end, **line_filters)
        charts["spend_by_supplier"] = dk.spend_by(db, campus_id, start, end, "supplier", **line_filters)
        charts["spend_by_category"] = dk.spend_by(db, campus_id, start, end, "category", **line_filters)
    if orders:
        charts["order_status"] = (kpis.get("purchases") or {}).get("orders")
    headcount_change = None
    if can("headcount.read") or can("meal.read"):
        charts["session_headcount"] = dk.session_headcounts(db, campus_id, start, end, today, meal_session_id)
        now_days = da.headcount_series(db, campus_id, start, end)["days"]
        before_days = da.headcount_series(db, campus_id, *dk.previous_period(start, end))["days"]
        if now_days and before_days:
            average = lambda days: Decimal(sum(d["count"] or 0 for d in days)) / len(days)  # noqa: E731
            headcount_change = dk.change(average(now_days), average(before_days))
        kpis["headcount"] = {"today": charts["session_headcount"]["today"],
                             "planned_vs_actual": charts["session_headcount"]["planned_vs_actual"],
                             "change": headcount_change}
    if can("task.read"):
        kpis["tasks"] = dk.task_analytics(db, campus_id, start, end, today, user.id, only_own=not manager)
    allowed = set()
    if stock:
        allowed |= {"LOW_STOCK", "EXPIRING", "EXPIRED"}
    if orders:
        allowed |= {"OVERDUE_DELIVERY", "NOT_RECEIVED", "DELAYED_DELIVERY"}
    if manager:
        allowed |= {"OVERDUE_TASK", "PENDING_APPROVAL"}
    sections = {"inventory": kpis.get("inventory"), "purchases": kpis.get("purchases"), "tasks": kpis.get("tasks"),
                "headcount_change": headcount_change}
    found = dk.insights(db, campus_id, today, sections, allowed)
    choices: dict = {}
    if stock or bills:
        choices["categories"] = [{"id": i, "name": n} for i, n in db.query(Category.id, Category.name).filter(
            Category.campus_id == campus_id).order_by(func.lower(Category.name))]
        choices["items"] = [{"id": i, "name": n} for i, n in db.query(Item.id, Item.name).filter(
            Item.campus_id == campus_id, Item.is_active.is_(True)).order_by(func.lower(Item.name)).limit(500)]
    if bills or orders:
        choices["suppliers"] = [{"id": i, "name": n} for i, n in db.query(Supplier.id, Supplier.name).filter(
            Supplier.campus_id == campus_id).order_by(func.lower(Supplier.name))]
    if can("headcount.read") or can("meal.read"):
        choices["meal_sessions"] = [{"id": i, "name": n} for i, n in db.query(MealSession.id, MealSession.name).filter(
            MealSession.campus_id == campus_id, MealSession.is_active.is_(True)).order_by(MealSession.id)]
    return {"kpis": kpis, "charts": charts, "insights": found,
            "summary": dk.summary_text(sections, found),
            "filters": {"category_id": category_id, "supplier_id": supplier_id, "item_id": item_id,
                        "meal_session_id": meal_session_id},
            "filter_choices": choices}


def pa_money(db: Session, campus_id: int, start: date, end: date) -> dict:
    from app.services import purchase_analytics as pa

    totals = pa.bill_totals(db, campus_id, start, end)
    return {"total": pa.money_text(totals["grand_total"]), "bills": totals["bill_count"]}
