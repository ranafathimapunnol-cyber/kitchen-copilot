"""Staff tasks (owner request 27 Nov 2026, migration a7d3e9b1c4f2; global
Tasks folder 3 Dec 2026, migration a1f5c7e3b9d2).

- ADMIN: creates, assigns (to an active STAFF or KITCHEN_MANAGER of the
  campus), edits, cancels and reopens tasks; sees every task of the campus.
- KITCHEN_MANAGER: the same, assigning to active STAFF only; sees every task
  of the campus.
- STAFF: always sees the tasks assigned to them (no grant needed) and may
  acknowledge them. With task.update, also moves their own task OPEN ->
  IN_PROGRESS -> DONE (or back to IN_PROGRESS) and adds a note. Never
  creates, edits, cancels, reassigns or deletes. Tasks are never deleted.
- Whoever a task is assigned to gets an in-app notification and sees it in
  GET /api/tasks/summary (the sidebar count) until they acknowledge it.
  Their own task notifications are read through /api/tasks/notifications,
  which needs no notification.read (alert notifications still do).
- A Kitchen Manager edits only tasks assigned to Staff (can_edit says so).
Campus comes from the session. Every change is in the campus audit log.
"""

from datetime import date, datetime, timezone
from typing import Literal

import hashlib
import time

from fastapi import APIRouter, Depends, File, HTTPException, Query, Response, UploadFile
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_user, require_roles, user_has_permission
from app.api.routes.master_data import record_audit
from app.core.clock import utc_iso
from app.db.session import get_db
from app.core.clock import campus_today
from app.models.kitchen_ops import Notification
from app.core.config import settings
from app.models.tasks import CATEGORIES, PRIORITIES, StaffTask, TaskAttachment, TaskComment
from app.services import operations
from app.services.attachment_storage import AttachmentStorage, get_attachment_storage
from app.models.user import User, UserRole

router = APIRouter(prefix="/api/tasks", tags=["Staff tasks"])
managers = require_roles(UserRole.ADMIN, UserRole.KITCHEN_MANAGER)
MANAGERS = (UserRole.ADMIN, UserRole.KITCHEN_MANAGER)

Category = Literal["PURCHASE", "INVENTORY", "STOCK_COUNT", "GOODS_RECEIPT", "MEAL_PREPARATION", "CLEANING", "WASTE",
                   "GENERAL"]
Priority = Literal["LOW", "NORMAL", "HIGH"]
STAFF_MOVES = {("OPEN", "IN_PROGRESS"), ("IN_PROGRESS", "DONE"), ("OPEN", "DONE"), ("DONE", "IN_PROGRESS")}


def tidy(value: str | None) -> str | None:
    value = " ".join(value.split()) if value else None
    return value or None


class TaskInput(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    category: Category
    priority: Priority = "NORMAL"
    assigned_to: int = Field(gt=0)
    due_date: date | None = None

    @field_validator("title")
    @classmethod
    def clean_title(cls, v: str) -> str:
        v = tidy(v) or ""
        if len(v) < 3:
            raise ValueError("Enter at least three characters.")
        return v

    @field_validator("description")
    @classmethod
    def clean_description(cls, v: str | None) -> str | None:
        return v.strip() or None if v else None


class StatusInput(BaseModel):
    status: Literal["OPEN", "IN_PROGRESS", "DONE", "CANCELLED"]
    note: str | None = Field(default=None, max_length=1000)
    version: int = Field(ge=1)


def reader(user: User = Depends(get_current_user)) -> User:
    """Any campus user: everyone sees the tasks assigned to them."""
    if user.role not in (UserRole.ADMIN, UserRole.KITCHEN_MANAGER, UserRole.STAFF) or not user.campus_id:
        raise HTTPException(status_code=403, detail="Tasks are available on a campus account only.")
    return user


def assignable_roles(by: User) -> tuple:
    return (UserRole.STAFF, UserRole.KITCHEN_MANAGER) if by.role == UserRole.ADMIN else (UserRole.STAFF,)


def assignee(db: Session, by: User, user_id: int) -> User:
    person = db.query(User).filter(User.id == user_id, User.campus_id == by.campus_id).first()
    if not person or person.role not in assignable_roles(by) or not person.is_active:
        who = "an active Staff member or Kitchen Manager" if by.role == UserRole.ADMIN else "an active Staff member"
        raise HTTPException(status_code=422, detail=f"Assign the task to {who} of this campus.")
    return person


TASK_LINK = "/dashboard/tasks"  # marks a task-assignment notification (no alert_id)


def notify(db: Session, task: StaffTask, by: User, reassigned: bool = False) -> None:
    due = f" Due {task.due_date.strftime('%d %b %Y')}." if task.due_date else ""
    db.add(Notification(campus_id=task.campus_id, user_id=task.assigned_to,
                        title="Task reassigned to you" if reassigned else "New task assigned",
                        body=f"{by.full_name} assigned you: {task.title}.{due}", link=TASK_LINK,
                        created_at=datetime.now(timezone.utc)))


def own_task_notes(db: Session, user: User):
    """The user's own task-assignment notifications, never anyone else's or alert ones."""
    return db.query(Notification).filter(Notification.user_id == user.id, Notification.campus_id == user.campus_id,
                                         Notification.alert_id.is_(None), Notification.link == TASK_LINK)


def can_edit(viewer: User | None, task: StaffTask, roles: dict) -> bool:
    if viewer is None or task.status not in ("OPEN", "IN_PROGRESS") or task.source == "SYSTEM":
        return False
    if viewer.role == UserRole.ADMIN:
        return True
    return viewer.role == UserRole.KITCHEN_MANAGER and roles.get(task.assigned_to) == UserRole.STAFF


def roles_of(db: Session, ids) -> dict:
    ids = {i for i in ids if i}
    return dict(db.query(User.id, User.role).filter(User.id.in_(ids or {0})))


def task_for(db: Session, user: User, task_id: int, lock: bool = False) -> StaffTask:
    query = db.query(StaffTask).filter(StaffTask.id == task_id, StaffTask.campus_id == user.campus_id)
    if user.role not in MANAGERS:
        query = query.filter(StaffTask.assigned_to == user.id)
    task = (query.with_for_update() if lock else query).first()
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    return task


def out(task: StaffTask, people: dict[int, str], viewer: User | None = None, roles: dict | None = None) -> dict:
    active = task.status in ("OPEN", "IN_PROGRESS")
    return {"assigned_to_me": viewer is not None and task.assigned_to == viewer.id,
            "can_edit": can_edit(viewer, task, roles or {}),
            "acknowledged_at": utc_iso(task.acknowledged_at) if task.acknowledged_at else None,
            "overdue": bool(active and task.due_date and task.due_date < campus_today()),
            "id": task.id, "title": task.title, "description": task.description, "category": task.category,
            "priority": task.priority, "status": task.status, "assigned_to": task.assigned_to,
            "assigned_to_name": people.get(task.assigned_to), "due_date": task.due_date.isoformat() if task.due_date else None,
            "staff_note": task.staff_note, "created_by": task.created_by, "created_by_name": people.get(task.created_by),
            "created_at": utc_iso(task.created_at), "updated_at": utc_iso(task.updated_at),
            "completed_at": utc_iso(task.completed_at) if task.completed_at else None, "version": task.version,
            # M8: Admin-assigned or system-generated, and the issue a system task tracks.
            "source": task.source or "ADMIN", "issue_type": task.issue_type,
            "issue_label": operations.TYPE_LABELS.get(task.issue_type) if task.issue_type else None,
            "issue_details": task.issue_details, "resolution": task.resolution,
            "last_checked_at": utc_iso(task.last_checked_at) if task.last_checked_at else None}


def names(db: Session, ids) -> dict[int, str]:
    ids = {i for i in ids if i}
    return dict(db.query(User.id, User.full_name).filter(User.id.in_(ids or {0})))


_last_refresh: dict[int, float] = {}
REFRESH_SECONDS = 60


def refresh_system_tasks(db: Session, campus_id: int, force: bool = False) -> dict | None:
    """Rechecks the campus's system tasks at most once a minute per campus
    when tasks are listed (the background check covers the rest)."""
    if not settings.SYSTEM_TASKS_ENABLED:
        return None
    stamp = time.monotonic()
    if not force and stamp - _last_refresh.get(campus_id, -REFRESH_SECONDS) < REFRESH_SECONDS:
        return None
    _last_refresh[campus_id] = stamp
    return operations.sync_safely(db, campus_id)


def activity_counts(db: Session, ids: list[int]) -> dict[int, dict]:
    counts: dict[int, dict] = {i: {"comments": 0, "attachments": 0} for i in ids}
    for task_id, n in db.query(TaskComment.task_id, func.count(TaskComment.id)).filter(
            TaskComment.task_id.in_(ids or [0])).group_by(TaskComment.task_id):
        counts[task_id]["comments"] = n
    for task_id, n in db.query(TaskAttachment.task_id, func.count(TaskAttachment.id)).filter(
            TaskAttachment.task_id.in_(ids or [0])).group_by(TaskAttachment.task_id):
        counts[task_id]["attachments"] = n
    return counts


@router.get("")
def list_tasks(status: Literal["OPEN", "IN_PROGRESS", "DONE", "CANCELLED", "ACTIVE"] | None = None,
               category: Category | None = None, assigned_to: int | None = Query(default=None, gt=0),
               q: str | None = Query(default=None, max_length=100), mine: bool = False,
               source: Literal["ADMIN", "SYSTEM"] | None = None,
               db: Session = Depends(get_db), user: User = Depends(reader)):
    if user.role in MANAGERS:
        refresh_system_tasks(db, user.campus_id)
    query = db.query(StaffTask).filter(StaffTask.campus_id == user.campus_id)
    if source:
        query = query.filter(StaffTask.source == source)
    if user.role not in MANAGERS or mine:
        query = query.filter(StaffTask.assigned_to == user.id)
    elif assigned_to:
        query = query.filter(StaffTask.assigned_to == assigned_to)
    if status == "ACTIVE":
        query = query.filter(StaffTask.status.in_(["OPEN", "IN_PROGRESS"]))
    elif status:
        query = query.filter(StaffTask.status == status)
    if category:
        query = query.filter(StaffTask.category == category)
    if q:
        like = f"%{q.strip().lower()}%"
        query = query.filter(or_(func.lower(StaffTask.title).like(like), func.lower(StaffTask.description).like(like)))
    rows = query.order_by(StaffTask.status.in_(["DONE", "CANCELLED"]), StaffTask.due_date.is_(None), StaffTask.due_date,
                          StaffTask.id.desc()).limit(500).all()
    people = names(db, [t.assigned_to for t in rows] + [t.created_by for t in rows])
    roles = roles_of(db, [t.assigned_to for t in rows]) if user.role in MANAGERS else {}
    counts = activity_counts(db, [t.id for t in rows])
    can_manage = user.role in MANAGERS
    staff = []
    if can_manage:
        staff = [{"id": s.id, "full_name": s.full_name, "role": s.role.value} for s in db.query(User).filter(
            User.campus_id == user.campus_id, User.role.in_(assignable_roles(user)), User.is_active.is_(True))
            .order_by(User.role.desc(), User.full_name)]
    return {"items": [{**out(t, people, user, roles), **counts.get(t.id, {"comments": 0, "attachments": 0})}
                      for t in rows], "can_manage": can_manage,
            "is_admin": user.role == UserRole.ADMIN,
            "can_update_own": can_manage or user_has_permission(db, user, "task.update"),
            "staff": staff, "categories": list(CATEGORIES), "priorities": list(PRIORITIES)}


@router.get("/summary")
def my_task_summary(db: Session = Depends(get_db), user: User = Depends(reader)):
    """The signed-in user's own active tasks: the sidebar count and the new-task alert."""
    rows = db.query(StaffTask).filter(StaffTask.campus_id == user.campus_id, StaffTask.assigned_to == user.id,
                                      StaffTask.status.in_(["OPEN", "IN_PROGRESS"])).order_by(StaffTask.id.desc()).all()
    # System tasks are not acknowledged like assigned work: they have their
    # own count (open system tasks for the person, i.e. the Kitchen Manager).
    new = [t for t in rows if t.acknowledged_at is None and (t.source or "ADMIN") == "ADMIN"]
    people = names(db, [t.created_by for t in new[:5]])
    today = campus_today()
    return {"active": len(rows), "unacknowledged": len(new),
            "system_open": sum(1 for t in rows if t.source == "SYSTEM" and t.status == "OPEN"),
            "overdue": sum(1 for t in rows if t.due_date and t.due_date < today),
            "latest": [{"id": t.id, "title": t.title, "created_by_name": people.get(t.created_by),
                        "due_date": t.due_date.isoformat() if t.due_date else None} for t in new[:5]]}


@router.post("", status_code=201)
def create_task(payload: TaskInput, db: Session = Depends(get_db), admin: User = Depends(managers)):
    person = assignee(db, admin, payload.assigned_to)
    task = StaffTask(campus_id=admin.campus_id, title=payload.title, description=payload.description,
                     category=payload.category, priority=payload.priority, assigned_to=person.id,
                     due_date=payload.due_date, created_by=admin.id, status="OPEN", version=1)
    db.add(task)
    db.flush()
    record_audit(db, admin, "CREATE", "STAFF_TASK", task.id, {"title": task.title, "category": task.category,
                                                               "assigned_to": person.id, "due_date": payload.due_date})
    notify(db, task, admin)
    db.commit()
    return out(task, names(db, [task.assigned_to, task.created_by]), admin, roles_of(db, [task.assigned_to]))


@router.put("/{task_id}")
def edit_task(task_id: int, payload: TaskInput, version: int = Query(ge=1), db: Session = Depends(get_db),
              admin: User = Depends(managers)):
    task = task_for(db, admin, task_id, lock=True)
    if task.version != version:
        raise HTTPException(status_code=409, detail="Someone else changed this task. Reload and try again.")
    if task.status in ("DONE", "CANCELLED"):
        raise HTTPException(status_code=409, detail="Reopen the task before editing it.")
    if task.source == "SYSTEM":
        raise HTTPException(status_code=409, detail="System tasks follow the issue they track and are not edited by hand.")
    if not can_edit(admin, task, roles_of(db, [task.assigned_to])):
        raise HTTPException(status_code=403, detail="Only an Admin can change a task assigned to a Kitchen Manager.")
    person = assignee(db, admin, payload.assigned_to)
    reassigned = task.assigned_to != person.id
    fields = ("title", "description", "category", "priority", "assigned_to", "due_date")
    before = {f: getattr(task, f) for f in fields}
    task.title, task.description, task.category = payload.title, payload.description, payload.category
    task.priority, task.assigned_to, task.due_date = payload.priority, person.id, payload.due_date
    changes = {f: {"from": before[f], "to": getattr(task, f)} for f in fields if before[f] != getattr(task, f)}
    if changes:
        task.version += 1
        task.updated_at = datetime.now(timezone.utc)
        record_audit(db, admin, "UPDATE", "STAFF_TASK", task.id, {"changes": changes})
    if reassigned:
        task.acknowledged_at = None                                  # the new assignee has not seen it yet
        notify(db, task, admin, reassigned=True)
    db.commit()
    return out(task, names(db, [task.assigned_to, task.created_by]), admin, roles_of(db, [task.assigned_to]))


@router.post("/{task_id}/status")
def change_status(task_id: int, payload: StatusInput, db: Session = Depends(get_db), user: User = Depends(reader)):
    task = task_for(db, user, task_id, lock=True)
    if task.version != payload.version:
        raise HTTPException(status_code=409, detail="Someone else changed this task. Reload and try again.")
    move = (task.status, payload.status)
    if task.status == payload.status:
        raise HTTPException(status_code=409, detail=f"The task is already {task.status.replace('_', ' ').lower()}.")
    if task.source == "SYSTEM":
        # Pending -> In progress -> Completed; completed only once the issue is gone.
        if user.role not in MANAGERS:
            raise HTTPException(status_code=403, detail="System tasks are handled by Admins and Kitchen Managers.")
        if payload.status == "CANCELLED" or (payload.status == "OPEN" and task.status != "IN_PROGRESS"):
            raise HTTPException(status_code=409, detail=(
                "System tasks close when their issue is fixed; they cannot be cancelled or reopened."))
        if payload.status == "DONE" and operations.issue_still_present(db, task):
            raise HTTPException(status_code=409, detail=(
                "The issue is still detected, so the task stays open. Fix it first (for example receive the stock "
                "or record the waste); the task then completes automatically."))
    elif user.role == UserRole.ADMIN:
        pass                                                         # any move, including cancel and reopen
    elif user.role == UserRole.KITCHEN_MANAGER:
        # A Kitchen Manager does not cancel or reopen what an Admin gave them.
        assigned_by_admin = task.assigned_to == user.id and roles_of(db, [task.created_by]).get(task.created_by) == UserRole.ADMIN
        if assigned_by_admin and payload.status == "CANCELLED":
            raise HTTPException(status_code=403, detail="Only an Admin can cancel a task an Admin assigned to you.")
    elif user.role == UserRole.STAFF and user_has_permission(db, user, "task.update"):
        if move not in STAFF_MOVES:
            raise HTTPException(status_code=403, detail="Staff can start, finish or restart their own tasks only.")
    else:
        raise HTTPException(status_code=403, detail="You cannot change this task's status.")
    task.status = payload.status
    if task.assigned_to == user.id and task.acknowledged_at is None and payload.status in ("IN_PROGRESS", "DONE"):
        task.acknowledged_at = datetime.now(timezone.utc)             # starting or finishing it acknowledges it
    task.completed_at = datetime.now(timezone.utc) if payload.status == "DONE" else None
    if payload.status == "DONE":
        task.resolution = "SYSTEM_VERIFIED" if task.source == "SYSTEM" else "MANUAL"
    elif payload.status in ("OPEN", "IN_PROGRESS"):
        task.resolution = None
    if payload.note is not None and payload.note.strip():
        task.staff_note = payload.note.strip()
    task.version += 1
    task.updated_at = datetime.now(timezone.utc)
    record_audit(db, user, "STATUS", "STAFF_TASK", task.id, {"from": move[0], "to": move[1],
                                                             "note": task.staff_note if payload.note else None})
    db.commit()
    return out(task, names(db, [task.assigned_to, task.created_by]), user, roles_of(db, [task.assigned_to]))


@router.post("/{task_id}/acknowledge")
def acknowledge_task(task_id: int, db: Session = Depends(get_db), user: User = Depends(reader)):
    """The assignee confirms they have seen the task. Needs no grant."""
    task = db.query(StaffTask).filter(StaffTask.id == task_id, StaffTask.campus_id == user.campus_id,
                                      StaffTask.assigned_to == user.id).with_for_update().first()
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    if task.acknowledged_at is not None:
        raise HTTPException(status_code=409, detail="You have already acknowledged this task.")
    if task.status not in ("OPEN", "IN_PROGRESS"):
        raise HTTPException(status_code=409, detail="Only open tasks can be acknowledged.")
    task.acknowledged_at = datetime.now(timezone.utc)
    record_audit(db, user, "ACKNOWLEDGE", "STAFF_TASK", task.id, {"title": task.title})
    db.commit()
    return out(task, names(db, [task.assigned_to, task.created_by]), user, roles_of(db, [task.assigned_to]))


# ------------------------------------------------------------
# Own task notifications (3 Dec 2026): every campus user sees the
# notifications about tasks assigned to them, without notification.read.
# ------------------------------------------------------------

@router.get("/notifications")
def my_task_notifications(limit: int = Query(default=10, ge=1, le=50), db: Session = Depends(get_db),
                          user: User = Depends(reader)):
    base = own_task_notes(db, user)
    unread = base.filter(Notification.read_at.is_(None)).count()
    rows = base.order_by(Notification.created_at.desc(), Notification.id.desc()).limit(limit).all()
    return {"unread": unread, "items": [{"id": n.id, "title": n.title, "body": n.body, "link": n.link,
                                         "created_at": utc_iso(n.created_at), "read": n.read_at is not None}
                                        for n in rows]}


@router.post("/notifications/read-all")
def read_my_task_notifications(db: Session = Depends(get_db), user: User = Depends(reader)):
    count = own_task_notes(db, user).filter(Notification.read_at.is_(None)).update(
        {Notification.read_at: datetime.now(timezone.utc)}, synchronize_session=False)
    db.commit()
    return {"marked": count}


@router.post("/notifications/{notification_id}/read")
def read_my_task_notification(notification_id: int, db: Session = Depends(get_db), user: User = Depends(reader)):
    note = own_task_notes(db, user).filter(Notification.id == notification_id).first()
    if not note:
        raise HTTPException(status_code=404, detail="Notification not found")
    note.read_at = note.read_at or datetime.now(timezone.utc)
    db.commit()
    return {"id": note.id, "read": True}


# ------------------------------------------------------------
# System-generated tasks: check now (M8)
# ------------------------------------------------------------

@router.post("/check")
def check_system_tasks(db: Session = Depends(get_db), user: User = Depends(managers)):
    """Rechecks every operational issue of the campus now."""
    if not settings.SYSTEM_TASKS_ENABLED:
        raise HTTPException(status_code=409, detail="System tasks are switched off on this server.")
    result = refresh_system_tasks(db, user.campus_id, force=True)
    if result is None:
        raise HTTPException(status_code=409, detail="A check is already running. Try again in a moment.")
    return result


# ------------------------------------------------------------
# Comments and attachments (M8): ADMIN and KITCHEN_MANAGER on any task of
# the campus; anyone else on the tasks assigned to them.
# ------------------------------------------------------------

MAX_ATTACHMENT_BYTES = 10 * 1024 * 1024
MAX_ATTACHMENTS = 10


class CommentInput(BaseModel):
    body: str = Field(min_length=1, max_length=2000)

    @field_validator("body")
    @classmethod
    def clean_body(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Write a comment.")
        return v


def comment_out(c: TaskComment, people: dict[int, str]) -> dict:
    return {"id": c.id, "body": c.body, "user_id": c.user_id, "user_name": people.get(c.user_id),
            "created_at": utc_iso(c.created_at)}


def attachment_out(a: TaskAttachment, people: dict[int, str]) -> dict:
    return {"id": a.id, "file_name": a.original_filename, "content_type": a.content_type, "size_bytes": a.size_bytes,
            "uploaded_by": people.get(a.uploaded_by), "uploaded_at": utc_iso(a.uploaded_at)}


@router.get("/{task_id}/activity")
def task_activity(task_id: int, db: Session = Depends(get_db), user: User = Depends(reader)):
    task = task_for(db, user, task_id)
    comments = db.query(TaskComment).filter(TaskComment.task_id == task.id).order_by(TaskComment.id).all()
    files = db.query(TaskAttachment).filter(TaskAttachment.task_id == task.id).order_by(TaskAttachment.id).all()
    people = names(db, [c.user_id for c in comments] + [f.uploaded_by for f in files])
    return {"comments": [comment_out(c, people) for c in comments],
            "attachments": [attachment_out(f, people) for f in files],
            "max_attachments": MAX_ATTACHMENTS, "max_bytes": MAX_ATTACHMENT_BYTES}


@router.post("/{task_id}/comments", status_code=201)
def add_comment(task_id: int, payload: CommentInput, db: Session = Depends(get_db), user: User = Depends(reader)):
    task = task_for(db, user, task_id)
    comment = TaskComment(campus_id=task.campus_id, task_id=task.id, user_id=user.id, body=payload.body,
                          created_at=datetime.now(timezone.utc))
    db.add(comment)
    db.flush()
    record_audit(db, user, "COMMENT", "STAFF_TASK", task.id, {"comment_id": comment.id})
    db.commit()
    return comment_out(comment, names(db, [user.id]))


@router.post("/{task_id}/attachments", status_code=201)
def add_attachment(task_id: int, file: UploadFile = File(...), db: Session = Depends(get_db),
                   user: User = Depends(reader), storage: AttachmentStorage = Depends(get_attachment_storage)):
    from app.api.routes.purchase_attachments import ALLOWED_TYPES, clean_filename, detect_type
    import secrets

    task = task_for(db, user, task_id, lock=True)
    if db.query(func.count(TaskAttachment.id)).filter(TaskAttachment.task_id == task.id).scalar() >= MAX_ATTACHMENTS:
        raise HTTPException(status_code=409, detail=f"A task can have at most {MAX_ATTACHMENTS} attachments.")
    data = file.file.read(MAX_ATTACHMENT_BYTES + 1)
    if not data:
        raise HTTPException(status_code=422, detail="The file is empty.")
    if len(data) > MAX_ATTACHMENT_BYTES:
        raise HTTPException(status_code=413, detail="The file is larger than 10 MB.")
    content_type = detect_type(data)
    if content_type not in ALLOWED_TYPES:
        raise HTTPException(status_code=415, detail="Attach a PDF, JPEG, PNG or WebP file.")
    checksum = hashlib.sha256(data).hexdigest()
    if db.query(TaskAttachment.id).filter(TaskAttachment.task_id == task.id,
                                          TaskAttachment.checksum_sha256 == checksum).first():
        raise HTTPException(status_code=409, detail="This file is already attached to the task.")
    key = f"campus-{task.campus_id}/tasks/task-{task.id}-{secrets.token_hex(16)}.{ALLOWED_TYPES[content_type]}"
    storage.save(key, data)
    try:
        attachment = TaskAttachment(campus_id=task.campus_id, task_id=task.id, object_key=key,
                                    original_filename=clean_filename(file.filename) or f"attachment.{ALLOWED_TYPES[content_type]}",
                                    content_type=content_type, size_bytes=len(data), checksum_sha256=checksum,
                                    uploaded_by=user.id, uploaded_at=datetime.now(timezone.utc))
        db.add(attachment)
        db.flush()
        record_audit(db, user, "ATTACH", "STAFF_TASK", task.id, {"attachment_id": attachment.id,
                                                                 "file_name": attachment.original_filename,
                                                                 "size_bytes": len(data)})
        db.commit()
    except Exception:
        db.rollback()
        storage.delete(key)
        raise
    return attachment_out(attachment, names(db, [user.id]))


@router.get("/{task_id}/attachments/{attachment_id}/file")
def attachment_file(task_id: int, attachment_id: int, db: Session = Depends(get_db), user: User = Depends(reader),
                    storage: AttachmentStorage = Depends(get_attachment_storage)):
    task = task_for(db, user, task_id)
    attachment = db.query(TaskAttachment).filter(TaskAttachment.id == attachment_id,
                                                 TaskAttachment.task_id == task.id).first()
    if not attachment:
        raise HTTPException(status_code=404, detail="Attachment not found")
    safe = attachment.original_filename.replace('"', "")
    return Response(content=storage.read(attachment.object_key), media_type=attachment.content_type,
                    headers={"Content-Disposition": f'attachment; filename="{safe}"',
                             "X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store"})
