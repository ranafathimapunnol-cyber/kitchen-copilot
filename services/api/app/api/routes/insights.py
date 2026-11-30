"""Cost Tracking and Price Analysis pages (navigation redesign).

Money figures need supplier-bill access (purchase_bill.read), like the
existing spending analytics. Campus comes from the session. Calculations:
app/services/cost_price.py.
"""

from datetime import date, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy.orm import Session

from app.api.routes.simple_ops import needs
from app.core.clock import campus_today
from app.db.session import get_db
from app.models.user import User
from app.services import cost_price
from app.services.purchase_analytics import shift_month

router = APIRouter(prefix="/api/insights", tags=["Cost and price analysis"])
Period = Literal["this_month", "last_month", "last_7_days", "last_3_months", "custom"]
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def resolve(period: Period, date_from: date | None, date_to: date | None) -> tuple[date, date, date]:
    today = campus_today()
    if period == "this_month":
        start, end = today.replace(day=1), today
    elif period == "last_month":
        end = today.replace(day=1) - timedelta(days=1)
        start = end.replace(day=1)
    elif period == "last_7_days":
        start, end = today - timedelta(days=6), today
    elif period == "last_3_months":
        start, end = shift_month(today.replace(day=1), -2), today
    else:
        if not date_from or not date_to:
            raise HTTPException(status_code=422, detail="Choose both dates for a custom range.")
        start, end = date_from, date_to
    if start > end:
        raise HTTPException(status_code=422, detail="The start date must be on or before the end date.")
    if (end - start).days > 366:
        raise HTTPException(status_code=422, detail="Choose a range of at most one year.")
    return start, end, today


reader = needs("purchase_bill.read")


@router.get("/cost")
def cost(period: Period = "this_month", date_from: date | None = None, date_to: date | None = None,
         db: Session = Depends(get_db), user: User = Depends(reader)):
    start, end, today = resolve(period, date_from, date_to)
    return cost_price.cost_tracking(db, user.campus_id, start, end, today)


@router.get("/cost/day")
def cost_day(day: date = Query(alias="date"), db: Session = Depends(get_db), user: User = Depends(reader)):
    return cost_price.cost_day(db, user.campus_id, day)


@router.get("/cost.xlsx")
def cost_excel(period: Period = "this_month", date_from: date | None = None, date_to: date | None = None,
               db: Session = Depends(get_db), user: User = Depends(reader)):
    start, end, today = resolve(period, date_from, date_to)
    report = cost_price.cost_tracking(db, user.campus_id, start, end, today)
    return Response(cost_price.cost_workbook(report), media_type=XLSX, headers={
        "Content-Disposition": f'attachment; filename="cost-tracking_{start}_{end}.xlsx"'})


@router.get("/prices")
def prices(period: Period = "last_3_months", date_from: date | None = None, date_to: date | None = None,
           db: Session = Depends(get_db), user: User = Depends(reader)):
    start, end, _today = resolve(period, date_from, date_to)
    return cost_price.price_analysis(db, user.campus_id, start, end)


@router.get("/prices/items/{item_id}")
def price_item(item_id: int, period: Period = "last_3_months", date_from: date | None = None, date_to: date | None = None,
               db: Session = Depends(get_db), user: User = Depends(reader)):
    start, end, _today = resolve(period, date_from, date_to)
    detail = cost_price.price_item(db, user.campus_id, item_id, start, end)
    if detail["item_name"] is None:
        raise HTTPException(status_code=404, detail="Item not found")
    return detail


@router.get("/prices.xlsx")
def prices_excel(period: Period = "last_3_months", date_from: date | None = None, date_to: date | None = None,
                 db: Session = Depends(get_db), user: User = Depends(reader)):
    start, end, _today = resolve(period, date_from, date_to)
    report = cost_price.price_analysis(db, user.campus_id, start, end)
    return Response(cost_price.price_workbook(report), media_type=XLSX, headers={
        "Content-Disposition": f'attachment; filename="price-analysis_{start}_{end}.xlsx"'})
