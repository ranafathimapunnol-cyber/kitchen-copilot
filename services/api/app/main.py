from app.api.routes import dashboard
import hmac  # noqa: I001
import logging
import re

from fastapi import FastAPI, Request  # type: ignore
from fastapi.middleware.cors import CORSMiddleware  # type: ignore
from fastapi.responses import JSONResponse # type: ignore
from app.api.routes import waste
from app.api.routes import automation
from app.api.routes import daily_meals, headcount_sync, inventory_ops, kitchen_ops, operations
from app.api.routes import password
from app.api.routes import supplier_payments
from app.api.routes import purchase_reports
from app.api.routes import purchase_attachments
from app.api.routes import purchase_orders
from app.api.routes import stock
from app.api.routes import kitchen
from app.api.routes import stock_counts
from app.api.routes import meals
from app.api.routes import planning
from app.api.routes import outsourced
from app.api.routes import analytics
from app.api.routes import reports
from app.api.routes import admin_users, agent, audit, campus_media, insights, platform, simple_ops, tasks
from app.services.attachment_storage import StorageNotConfigured
from app.api.routes import auth, master_data, purchases, receipts
from app.core.config import settings
from app.api.routes import (
    auth,
    authorization,
    master_data,
    purchases,
    receipts,
    
)
app = FastAPI(
    title="Kitchen Copilot API",
    version="0.1.0",
    description="Kitchen and Mess Management System",
)


@app.on_event("startup")
async def start_system_task_checks() -> None:
    """System-generated operational tasks (M8): rechecked in the background.
    A PostgreSQL advisory lock per campus keeps several workers from
    checking the same campus at once; the unique index stops duplicates.

    With a Celery broker (CELERY_BROKER_URL), Celery Beat runs these checks
    and the automation tick, and this loop does not start, so the same work
    is never scheduled twice. Without one, the API runs both itself."""
    import asyncio

    from app.services.operations import sync_all_campuses

    if settings.CELERY_BROKER_URL:
        return
    systems_on = settings.SYSTEM_TASKS_ENABLED and settings.SYSTEM_TASK_INTERVAL_SECONDS > 0
    automation_on = settings.AUTOMATION_ENABLED and settings.AUTOMATION_TICK_SECONDS > 0
    if not systems_on and not automation_on:
        return

    def automation_tick(session_factory) -> None:
        from app.services.automation.engine import tick

        db = session_factory()
        try:
            tick(db)
        except Exception:  # noqa: BLE001 - logged; the next tick tries again
            db.rollback()
            logging.getLogger(__name__).exception("Automation tick failed")
        finally:
            db.close()

    async def loop() -> None:
        from app.db.session import SessionLocal

        await asyncio.sleep(30)
        step = min(i for i in (settings.SYSTEM_TASK_INTERVAL_SECONDS if systems_on else 0,
                               settings.AUTOMATION_TICK_SECONDS if automation_on else 0) if i > 0)
        last_systems = 0.0
        while True:
            now = asyncio.get_running_loop().time()
            if systems_on and settings.SYSTEM_TASKS_ENABLED and now - last_systems >= settings.SYSTEM_TASK_INTERVAL_SECONDS - 1:
                await asyncio.to_thread(sync_all_campuses, SessionLocal)
                last_systems = now
            if automation_on and settings.AUTOMATION_ENABLED:
                await asyncio.to_thread(automation_tick, SessionLocal)
            await asyncio.sleep(step)

    app.state.system_task_loop = asyncio.create_task(loop())


@app.middleware("http")
async def csrf_protection(request: Request, call_next):
    unsafe_methods = {"POST", "PUT", "PATCH", "DELETE"}

    if (
        request.url.path.startswith("/api/")
        and request.method in unsafe_methods
    ):
        csrf_cookie = request.cookies.get(settings.CSRF_COOKIE_NAME)
        csrf_header = request.headers.get(settings.CSRF_HEADER_NAME)

        if (
            not csrf_cookie
            or not csrf_header
            or not hmac.compare_digest(csrf_cookie, csrf_header)
        ):
            return JSONResponse(
                status_code=403,
                content={"detail": "CSRF token missing or invalid."},
            )

    return await call_next(request)


ATTACHMENT_UPLOAD_PATH = re.compile(r"^/api/purchases/\d+/attachments$")
# The file limit plus room for the multipart envelope and form fields.
ATTACHMENT_UPLOAD_MAX_BODY = purchase_attachments.MAX_BYTES + 512 * 1024


@app.middleware("http")
async def limit_attachment_uploads(request: Request, call_next):
    """Refuse an oversized bill attachment from its declared length,
    before the body is read. The endpoint checks the real size again.

    The form body is parsed before the user's permission is checked, so a
    body of undeclared length (chunked) is refused too: it could be any
    size. Browsers always declare the length of a file upload, and the
    server never reads past a declared length."""
    if request.method == "POST" and ATTACHMENT_UPLOAD_PATH.match(request.url.path):
        length = request.headers.get("content-length", "")
        if not length.isdigit():
            return JSONResponse(
                status_code=411,
                content={"detail": "The upload must declare its size."},
            )
        if int(length) > ATTACHMENT_UPLOAD_MAX_BODY:
            return JSONResponse(
                status_code=413,
                content={"detail": "A file can be at most 10 MB."},
            )
    return await call_next(request)


# Registered after the HTTP middlewares above so it is the outermost layer:
# their own refusals (CSRF 403, oversized upload 413) then carry the CORS
# headers too, and the browser shows the real error instead of a CORS one.
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
    "http://localhost:3000",
    "http://localhost:3001",
],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    # Lets the web app read the file name of a report export.
    expose_headers=["Content-Disposition"],
)


@app.exception_handler(StorageNotConfigured)
async def storage_not_configured(_request: Request, exc: StorageNotConfigured):
    return JSONResponse(status_code=503, content={"detail": str(exc)})


app.include_router(auth.router)
app.include_router(password.router)
app.include_router(master_data.router)
app.include_router(purchases.router)
app.include_router(supplier_payments.router)
app.include_router(purchase_reports.router)
app.include_router(purchase_attachments.router)
app.include_router(purchase_orders.router)
app.include_router(receipts.router)
app.include_router(stock.router)
app.include_router(kitchen.router)
app.include_router(stock_counts.router)
app.include_router(meals.router)
app.include_router(planning.items_router)
app.include_router(planning.standards_router)
# Meal plans were removed from the application (owner request 4 Dec 2026);
# their tables and history stay in the database.
app.include_router(outsourced.orders_router)
app.include_router(outsourced.deliveries_router)
app.include_router(outsourced.lines_router)
app.include_router(outsourced.report_router)
app.include_router(outsourced.bills_router)
app.include_router(analytics.router)
app.include_router(reports.router)
app.include_router(admin_users.router)
app.include_router(audit.router)
app.include_router(agent.router)
app.include_router(platform.router)
app.include_router(campus_media.router)
app.include_router(tasks.router)
app.include_router(simple_ops.router)
app.include_router(insights.router)
app.include_router(inventory_ops.router)
app.include_router(kitchen_ops.router)
app.include_router(automation.router)
app.include_router(daily_meals.router)
app.include_router(headcount_sync.router)
app.include_router(operations.router)
app.include_router(authorization.router)
app.include_router(waste.router)

@app.get("/")
def root():
    return {
        "message": "Kitchen Copilot API",
        "docs": "/docs",
    }


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/api/health")
def api_health():
    return {
        "status": "ok",
        "service": "Kitchen Copilot API",
    }


@app.get("/health/db")
def database_health():
    from sqlalchemy import text  # type: ignore

    from app.db.session import engine

    with engine.connect() as connection:
        connection.execute(text("SELECT 1"))

    return {
        "status": "ok",
        "database": "connected",
    }

app.include_router(dashboard.router)
