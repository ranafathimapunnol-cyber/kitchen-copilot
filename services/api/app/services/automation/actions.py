"""What an automation rule does when it raises an alert.

Configured on the rule as a list; each entry is validated here when the
rule is saved, and copied onto every execution when an alert is raised, so
editing a rule later never changes what an earlier alert does.

    EMAIL            {"type", "recipients", "emails"?, "template"?, "subject"?, "intro"?,
                      "attachment"?: {"report", "format": PDF|CSV, "period_days"}}
    IN_APP           {"type", "recipients"}
    CREATE_TASK      {"type", "assignee_id", "priority"?, "category"?, "due_in_days"?, "title"?}
    ESCALATE         {"type", "stop_when": ACKNOWLEDGED|RESOLVED,
                      "levels": [{"delay_minutes", "recipients", "channels": [EMAIL, IN_APP]}]}
    REQUIRE_ACK      {"type", "recipients", "remind_after_minutes"?}
    GENERATE_REPORT  {"type", "report", "format": PDF|CSV, "period_days"}

Recipients: {"users": [user ids], "roles": [ADMIN, KITCHEN_MANAGER, STAFF]},
resolved when the action runs to the campus's active users. An EMAIL action
may also list "emails": addresses typed in by hand (no account needed). They
only ever receive the email; they are never users and get no permissions.

None of these approve, pay, receive or adjust anything: an alert can only
tell people and create a task for a person to act on.
"""

from __future__ import annotations

import hashlib
import re
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.core.clock import campus_today
from app.core.config import settings
from app.models.automation import AlertActionExecution, EmailDelivery
from app.models.campus import Campus
from app.models.kitchen_ops import Alert, AlertRule, Notification
from app.models.tasks import CATEGORIES, PRIORITIES, StaffTask
from app.models.user import User, UserRole
from app.services import alert_email
from app.services.automation import templates

ACTION_TYPES = ("EMAIL", "IN_APP", "CREATE_TASK", "ESCALATE", "REQUIRE_ACK", "GENERATE_REPORT")
ACTION_LABELS = {"EMAIL": "Send email", "IN_APP": "In-app notification", "CREATE_TASK": "Create and assign a task",
                 "ESCALATE": "Escalate if not handled", "REQUIRE_ACK": "Require acknowledgement",
                 "GENERATE_REPORT": "Generate a report", "ACK_REMINDER": "Acknowledgement reminder",
                 "RECOVERY": "Recovery notice"}
RECIPIENT_ROLES = {"ADMIN": UserRole.ADMIN, "KITCHEN_MANAGER": UserRole.KITCHEN_MANAGER, "STAFF": UserRole.STAFF}
MAX_ACTIONS = 8
MAX_LEVELS = 3
MAX_RECIPIENTS = 50
MAX_EXTRA_EMAILS = 20
# Deliberately plain: one @, no spaces or angle brackets, a dotted domain.
EMAIL_PATTERN = re.compile(r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
                           r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+$")
ALERT_LINK = "/dashboard/alerts/{id}"


class ActionConfigError(ValueError):
    """An action that cannot be saved; the message is shown to the user."""


class ActionFailed(Exception):
    """An action that failed when run. `retryable` False: trying again cannot help."""

    def __init__(self, message: str, retryable: bool = True):
        super().__init__(message)
        self.retryable = retryable


def _now() -> datetime:
    return datetime.now(timezone.utc)


# ============================================================
# VALIDATION (when a rule is saved)
# ============================================================

def _int(value, label: str, low: int, high: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise ActionConfigError(f"{label} must be a whole number.") from None
    if not low <= number <= high:
        raise ActionConfigError(f"{label} must be between {low} and {high}.")
    return number


def _text(value, label: str, limit: int) -> str | None:
    if value is None:
        return None
    text = " ".join(str(value).split())
    if len(text) > limit:
        raise ActionConfigError(f"{label} can be at most {limit} characters.")
    return text or None


def validate_emails(raw) -> list[str]:
    """Additional email addresses: a list or a comma-separated string.
    Trimmed and lower-cased; an invalid or repeated address is refused."""
    if raw in (None, "", []):
        return []
    if isinstance(raw, str):
        raw = raw.split(",")
    if not isinstance(raw, list):
        raise ActionConfigError("Additional email recipients must be a list of addresses.")
    out: list[str] = []
    for value in raw:
        if not isinstance(value, str):
            raise ActionConfigError("Additional email recipients must be a list of addresses.")
        address = value.strip().lower()
        if not address:
            continue
        if len(address) > 254 or not EMAIL_PATTERN.match(address) or ".." in address \
                or address.split("@")[0].strip(".") != address.split("@")[0]:
            raise ActionConfigError(f"“{value.strip()[:80]}” is not a valid email address.")
        if address in out:
            raise ActionConfigError(f"{address} is listed more than once.")
        out.append(address)
    if len(out) > MAX_EXTRA_EMAILS:
        raise ActionConfigError(f"Add at most {MAX_EXTRA_EMAILS} additional email addresses.")
    return out


def validate_recipients(db: Session, campus_id: int, raw, label: str, allow_empty: bool = False) -> dict:
    if raw is None and allow_empty:
        raw = {}
    if not isinstance(raw, dict):
        raise ActionConfigError(f"Choose who receives the {label}.")
    users = raw.get("users") or []
    roles = raw.get("roles") or []
    if not isinstance(users, list) or not isinstance(roles, list):
        raise ActionConfigError(f"Choose who receives the {label}.")
    try:
        user_ids = sorted({int(u) for u in users})
    except (TypeError, ValueError):
        raise ActionConfigError("A recipient is not a user of this campus.") from None
    role_names = sorted({str(r).upper() for r in roles})
    if any(r not in RECIPIENT_ROLES for r in role_names):
        raise ActionConfigError("Recipient roles are Admin, Kitchen Manager and Staff.")
    if not user_ids and not role_names and not allow_empty:
        raise ActionConfigError(f"Choose at least one person or role to receive the {label}.")
    if len(user_ids) > MAX_RECIPIENTS:
        raise ActionConfigError(f"Choose at most {MAX_RECIPIENTS} people.")
    if user_ids:
        found = {u for (u,) in db.query(User.id).filter(User.id.in_(user_ids), User.campus_id == campus_id,
                                                         User.is_active.is_(True))}
        if found != set(user_ids):
            raise ActionConfigError("Every recipient must be an active user of this campus.")
    return {"users": user_ids, "roles": role_names}


def validate_actions(db: Session, campus_id: int, actor: User, raw) -> list[dict]:
    from app.api.routes.tasks import assignable_roles
    from app.services import tabular_reports

    if not isinstance(raw, list) or not raw:
        raise ActionConfigError("Add at least one action.")
    if len(raw) > MAX_ACTIONS:
        raise ActionConfigError(f"Use at most {MAX_ACTIONS} actions.")
    out: list[dict] = []
    for entry in raw:
        if not isinstance(entry, dict) or entry.get("type") not in ACTION_TYPES:
            raise ActionConfigError("Choose an action type: " + ", ".join(ACTION_LABELS[t] for t in ACTION_TYPES) + ".")
        kind = entry["type"]
        if kind in ("CREATE_TASK", "REQUIRE_ACK", "ESCALATE") and any(a["type"] == kind for a in out):
            raise ActionConfigError(f"“{ACTION_LABELS[kind]}” can be added once per rule.")
        if kind == "EMAIL":
            emails = validate_emails(entry.get("emails"))
            recipients = validate_recipients(db, campus_id, entry.get("recipients"), "email", allow_empty=True)
            if not recipients["users"] and not recipients["roles"] and not emails:
                raise ActionConfigError("Choose at least one person, role or email address to receive the email.")
            action = {"type": kind, "recipients": recipients,
                      "template": entry.get("template") or None,
                      "subject": _text(entry.get("subject"), "The subject", 200),
                      "intro": _text(entry.get("intro"), "The opening line", 500)}
            if emails:          # only stored when used, so older rules read exactly as before
                action["emails"] = emails
            if action["template"] and action["template"] not in templates.TEMPLATES:
                raise ActionConfigError("Choose one of the listed email templates.")
            if entry.get("attachment"):
                action["attachment"] = _report_spec(db, actor, entry["attachment"], tabular_reports)
        elif kind == "IN_APP":
            action = {"type": kind, "recipients": validate_recipients(db, campus_id, entry.get("recipients"),
                                                                       "notification")}
        elif kind == "CREATE_TASK":
            assignee_id = entry.get("assignee_id")
            person = db.query(User).filter(User.id == assignee_id, User.campus_id == campus_id).first() \
                if isinstance(assignee_id, int) else None
            if person is None or not person.is_active or person.role not in assignable_roles(actor):
                who = "an active Staff member or Kitchen Manager" if actor.role == UserRole.ADMIN \
                    else "an active Staff member"
                raise ActionConfigError(f"Assign the task to {who} of this campus.")
            priority = str(entry.get("priority") or "NORMAL").upper()
            category = str(entry.get("category") or "GENERAL").upper()
            if priority not in PRIORITIES or category not in CATEGORIES:
                raise ActionConfigError("Choose a task priority and category from the lists.")
            action = {"type": kind, "assignee_id": person.id, "priority": priority, "category": category,
                      "due_in_days": _int(entry.get("due_in_days", 1), "Days until the task is due", 0, 30),
                      "title": _text(entry.get("title"), "The task title", 150)}
        elif kind == "ESCALATE":
            levels = entry.get("levels")
            if not isinstance(levels, list) or not levels or len(levels) > MAX_LEVELS:
                raise ActionConfigError(f"An escalation has 1 to {MAX_LEVELS} levels.")
            stop = str(entry.get("stop_when") or "ACKNOWLEDGED").upper()
            if stop not in ("ACKNOWLEDGED", "RESOLVED"):
                raise ActionConfigError("Escalation stops when the alert is acknowledged or resolved.")
            tidy, previous = [], 0
            for n, level in enumerate(levels, start=1):
                if not isinstance(level, dict):
                    raise ActionConfigError("An escalation level is malformed.")
                delay = _int(level.get("delay_minutes"), f"Level {n} delay (minutes)", 5, 10080)
                if delay <= previous:
                    raise ActionConfigError("Each escalation level must wait longer than the one before.")
                channels = sorted({str(c).upper() for c in (level.get("channels") or ["EMAIL", "IN_APP"])})
                if not channels or any(c not in ("EMAIL", "IN_APP") for c in channels):
                    raise ActionConfigError("Escalations are sent by email and/or in-app notification.")
                tidy.append({"level": n, "delay_minutes": delay, "channels": channels,
                             "recipients": validate_recipients(db, campus_id, level.get("recipients"),
                                                               f"level {n} escalation")})
                previous = delay
            action = {"type": kind, "stop_when": stop, "levels": tidy}
        elif kind == "REQUIRE_ACK":
            remind = entry.get("remind_after_minutes")
            action = {"type": kind, "recipients": validate_recipients(db, campus_id, entry.get("recipients"),
                                                                       "acknowledgement request"),
                      "remind_after_minutes": _int(remind, "Reminder delay (minutes)", 5, 10080)
                      if remind not in (None, "") else None}
        else:  # GENERATE_REPORT
            action = {"type": kind, **_report_spec(db, actor, entry, tabular_reports)}
        out.append(action)
    return out


def _report_spec(db: Session, actor: User, raw, tabular_reports) -> dict:
    if not isinstance(raw, dict):
        raise ActionConfigError("Choose a report.")
    report = tabular_reports.REPORTS.get(str(raw.get("report") or ""))
    if report is None:
        raise ActionConfigError("Choose one of the listed reports.")
    if not report.allowed(db, actor):
        raise ActionConfigError("You do not have permission to that report.")
    fmt = str(raw.get("format") or "PDF").upper()
    if fmt not in ("PDF", "CSV"):
        raise ActionConfigError("Reports are generated as PDF or CSV.")
    return {"report": report.key, "format": fmt,
            "period_days": _int(raw.get("period_days", 7), "Report period (days)", 1, 90)}


# ============================================================
# EXECUTION (when an alert is raised)
# ============================================================

def resolve_recipients(db: Session, campus_id: int, spec: dict | None) -> list[User]:
    spec = spec or {}
    roles = [RECIPIENT_ROLES[r] for r in spec.get("roles", []) if r in RECIPIENT_ROLES]
    people: dict[int, User] = {}
    if spec.get("users"):
        for user in db.query(User).filter(User.id.in_(spec["users"]), User.campus_id == campus_id,
                                          User.is_active.is_(True)):
            people[user.id] = user
    if roles:
        for user in db.query(User).filter(User.role.in_(roles), User.campus_id == campus_id, User.is_active.is_(True)):
            people[user.id] = user
    return [people[k] for k in sorted(people)]


class Context:
    """What every handler needs about the alert, loaded once."""

    def __init__(self, db: Session, ex: AlertActionExecution):
        self.db, self.ex = db, ex
        self.alert: Alert = db.get(Alert, ex.alert_id)
        self.rule: AlertRule = db.get(AlertRule, ex.rule_id)
        self.campus = db.query(Campus.name).filter(Campus.id == ex.campus_id).scalar() or "Campus"
        self.today = campus_today()
        self.actor_id = self.rule.updated_by or self.rule.created_by
        self.details = alert_email.details(db, self.alert, self.rule)
        self.alert_link = ALERT_LINK.format(id=self.alert.id)
        self.deliveries: list[int] = []

    def email(self, user: User, template: str, key: str, *, subject=None, intro=None, note=None,
              attachment: dict | None = None) -> bool:
        if not user.email:
            return False
        self._queue(user.email, user.full_name or user.email, user.id, f"{key}:u{user.id}", template,
                    subject=subject, intro=intro, note=note, attachment=attachment)
        return True

    def email_address(self, address: str, template: str, key: str, *, subject=None, intro=None, note=None,
                      attachment: dict | None = None) -> None:
        """An additional address typed on the rule: no user, no account."""
        digest = hashlib.sha256(address.encode()).hexdigest()[:24]
        self._queue(address, address, None, f"{key}:e{digest}", template,
                    subject=subject, intro=intro, note=note, attachment=attachment)

    def _queue(self, address: str, name: str, user_id: int | None, idempotency_key: str, template: str, *,
               subject=None, intro=None, note=None, attachment: dict | None = None) -> None:
        content = templates.render(
            template, title=self.alert.title, message=self.alert.message, severity=self.alert.severity,
            campus=self.campus, recipient=name, day=self.today.strftime("%d %b %Y"), alert_link=self.alert_link,
            subject=subject, intro=intro, note=note, **self.details)
        delivery = EmailDelivery(
            campus_id=self.ex.campus_id, alert_id=self.alert.id, rule_id=self.rule.id, execution_id=self.ex.id,
            recipient_user_id=user_id, recipient_email=address, subject=content.subject, template=template,
            text_body=content.text[:20000], html_body=content.html[:100000], attachment=attachment,
            idempotency_key=idempotency_key[:160], status="PENDING", attempts=0,
            max_attempts=settings.EMAIL_MAX_ATTEMPTS,
            created_by=self.actor_id, created_at=_now())
        self.db.add(delivery)
        self.db.flush()
        self.deliveries.append(delivery.id)

    def notify(self, user: User, title: str, body: str, requires_ack: bool = False) -> None:
        self.db.add(Notification(campus_id=self.ex.campus_id, user_id=user.id, alert_id=self.alert.id,
                                 title=title[:200], body=body[:2000], link=self.alert_link, requires_ack=requires_ack,
                                 created_at=_now()))


def _stopped(alert: Alert, stop_when: str) -> bool:
    if stop_when == "RESOLVED":
        return alert.status in ("RESOLVED", "DISMISSED")
    return alert.status in ("ACKNOWLEDGED", "RESOLVED", "DISMISSED")


def run_email(ctx: Context) -> tuple[str, dict]:
    cfg = ctx.ex.config
    template = cfg.get("template") or templates.SOURCE_TEMPLATES.get(ctx.rule.data_source or "", "ALERT")
    attachment = None
    if cfg.get("attachment"):
        spec = cfg["attachment"]
        attachment = {"report": spec["report"], "format": spec["format"], "user_id": ctx.actor_id,
                      "date_from": (ctx.today - timedelta(days=spec["period_days"] - 1)).isoformat(),
                      "date_to": ctx.today.isoformat()}
    people = resolve_recipients(ctx.db, ctx.ex.campus_id, cfg.get("recipients"))
    extra = external_addresses(people, cfg.get("emails"))
    if not people and not extra:
        raise ActionFailed("No active recipient matches this action.", retryable=False)
    queued = [u.id for u in people if ctx.email(u, template, f"x{ctx.ex.id}", subject=cfg.get("subject"),
                                                 intro=cfg.get("intro"), attachment=attachment)]
    for address in extra:
        ctx.email_address(address, template, f"x{ctx.ex.id}", subject=cfg.get("subject"), intro=cfg.get("intro"),
                          attachment=attachment)
    no_email = [u.id for u in people if u.id not in queued]
    return "SUCCEEDED", {"emails_queued": len(queued) + len(extra), "recipients": queued,
                         "external_recipients": extra, "without_email": no_email}


def external_addresses(people: list[User], emails: list[str] | None) -> list[str]:
    """The additional addresses not already reached through a selected user
    or role (compared without case), in the order they were entered."""
    taken = {(u.email or "").strip().lower() for u in people}
    out: list[str] = []
    for address in emails or []:
        if address.lower() not in taken and address.lower() not in out:
            out.append(address.lower())
    return out


def run_in_app(ctx: Context) -> tuple[str, dict]:
    people = resolve_recipients(ctx.db, ctx.ex.campus_id, ctx.ex.config.get("recipients"))
    if not people:
        raise ActionFailed("No active recipient matches this action.", retryable=False)
    for user in people:
        ctx.notify(user, ctx.alert.title, ctx.alert.message)
    return "SUCCEEDED", {"notified": [u.id for u in people]}


def run_create_task(ctx: Context) -> tuple[str, dict]:
    from app.api.routes.tasks import assignable_roles
    from app.models.audit_log import AuditLog

    db, alert, cfg = ctx.db, ctx.alert, ctx.ex.config
    if alert.task_id:
        return "SKIPPED", {"task_id": alert.task_id, "reason": "The alert already has a task."}
    # One open task per rule and subject: a re-raised alert reuses it.
    for task in db.query(StaffTask).filter(StaffTask.campus_id == alert.campus_id, StaffTask.source == "ADMIN",
                                           StaffTask.status.in_(["OPEN", "IN_PROGRESS"]),
                                           StaffTask.issue_details.isnot(None)):
        details = task.issue_details or {}
        if details.get("automation_rule_id") == alert.rule_id and details.get("subject_key") == alert.subject_key:
            alert.task_id = task.id
            return "SKIPPED", {"task_id": task.id, "reason": "An open task for this rule and record already exists."}
    actor = db.get(User, ctx.actor_id)
    person = db.get(User, cfg["assignee_id"])
    if actor is None or not actor.is_active:
        raise ActionFailed("The rule's owner is no longer active; edit the rule to choose a new owner.", False)
    if person is None or not person.is_active or person.campus_id != alert.campus_id \
            or person.role not in assignable_roles(actor):
        raise ActionFailed("The chosen assignee can no longer be assigned this task; edit the rule.", False)
    title = cfg.get("title") or alert.title
    stamp = _now()
    task = StaffTask(campus_id=alert.campus_id, title=title[:200], description=alert.message[:2000],
                     category=cfg["category"], priority=cfg["priority"], status="OPEN", assigned_to=person.id,
                     due_date=ctx.today + timedelta(days=cfg["due_in_days"]), created_by=actor.id, source="ADMIN",
                     issue_details={"automation_rule_id": alert.rule_id, "alert_id": alert.id,
                                    "subject_key": alert.subject_key, "link": ctx.alert_link,
                                    "reason": alert.message[:500]},
                     created_at=stamp, updated_at=stamp, version=1)
    db.add(task)
    db.flush()
    alert.task_id = task.id
    db.add(AuditLog(campus_id=alert.campus_id, user_id=actor.id, action="CREATE", entity_type="STAFF_TASK",
                    entity_id=task.id, details={"source": "AUTOMATION", "rule_id": alert.rule_id, "alert_id": alert.id,
                                                "assigned_to": person.id, "priority": task.priority}))
    db.add(Notification(campus_id=alert.campus_id, user_id=person.id, alert_id=alert.id, title="New task from an alert",
                        body=f"{task.title}. Due {task.due_date.strftime('%d %b %Y')}."[:2000],
                        link="/dashboard/tasks", created_at=stamp))
    return "SUCCEEDED", {"task_id": task.id, "assigned_to": person.id}


def run_escalate(ctx: Context) -> tuple[str, dict]:
    cfg = ctx.ex.config
    if _stopped(ctx.alert, cfg["stop_when"]):
        return "SKIPPED", {"reason": f"The alert is {ctx.alert.status.lower()}; escalation stopped."}
    people = resolve_recipients(ctx.db, ctx.ex.campus_id, cfg["recipients"])
    if not people:
        raise ActionFailed("No active recipient matches this escalation level.", retryable=False)
    note = (f"Escalation level {cfg['level']}: raised {cfg['delay_minutes']} minutes after the alert and still "
            f"not {cfg['stop_when'].lower()}.")
    for user in people:
        if "IN_APP" in cfg["channels"]:
            ctx.notify(user, f"Escalated: {ctx.alert.title}", f"{note} {ctx.alert.message}")
        if "EMAIL" in cfg["channels"]:
            ctx.email(user, "ESCALATION", f"x{ctx.ex.id}", note=note)
    ctx.alert.escalation_level = max(ctx.alert.escalation_level or 0, cfg["level"])
    return "SUCCEEDED", {"level": cfg["level"], "notified": [u.id for u in people]}


def run_require_ack(ctx: Context) -> tuple[str, dict]:
    people = resolve_recipients(ctx.db, ctx.ex.campus_id, ctx.ex.config.get("recipients"))
    if not people:
        raise ActionFailed("No active recipient matches this action.", retryable=False)
    ctx.alert.requires_ack = True
    for user in people:
        ctx.notify(user, f"Please acknowledge: {ctx.alert.title}", ctx.alert.message, requires_ack=True)
    return "SUCCEEDED", {"requested_from": [u.id for u in people]}


def run_ack_reminder(ctx: Context) -> tuple[str, dict]:
    if ctx.alert.status != "OPEN":
        return "SKIPPED", {"reason": f"The alert is {ctx.alert.status.lower()}."}
    waiting = [n.user_id for n in ctx.db.query(Notification).filter(
        Notification.alert_id == ctx.alert.id, Notification.requires_ack.is_(True),
        Notification.acknowledged_at.is_(None))]
    people = ctx.db.query(User).filter(User.id.in_(waiting or [0]), User.is_active.is_(True)).order_by(User.id).all()
    if not people:
        return "SKIPPED", {"reason": "Everyone asked has acknowledged."}
    for user in people:
        ctx.notify(user, f"Reminder: acknowledge {ctx.alert.title}", ctx.alert.message)
        ctx.email(user, "ACK_REMINDER", f"x{ctx.ex.id}")
    return "SUCCEEDED", {"reminded": [u.id for u in people]}


def run_report(ctx: Context) -> tuple[str, dict]:
    from fastapi import HTTPException

    from app.services import tabular_reports

    cfg = ctx.ex.config
    actor = ctx.db.get(User, ctx.actor_id)
    if actor is None or not actor.is_active:
        raise ActionFailed("The rule's owner is no longer active.", retryable=False)
    date_from = ctx.today - timedelta(days=cfg["period_days"] - 1)
    try:
        report = tabular_reports.build(ctx.db, actor, cfg["report"],
                                       tabular_reports.Params(date_from=date_from, date_to=ctx.today))
    except HTTPException as exc:
        raise ActionFailed(str(exc.detail)[:300], retryable=False) from None
    return "SUCCEEDED", {"report": cfg["report"], "title": report["title"], "format": cfg["format"],
                         "date_from": date_from.isoformat(), "date_to": ctx.today.isoformat(),
                         "user_id": actor.id, "rows": len(report["rows"])}


def run_recovery(ctx: Context) -> tuple[str, dict]:
    cfg = ctx.ex.config
    people = resolve_recipients(ctx.db, ctx.ex.campus_id, cfg.get("recipients"))
    extra = external_addresses(people, cfg.get("emails")) if "EMAIL" in cfg.get("channels", []) else []
    if not people and not extra:
        return "SKIPPED", {"reason": "No active recipient."}
    for user in people:
        if "IN_APP" in cfg.get("channels", []):
            ctx.notify(user, f"Back to normal: {ctx.alert.title}",
                       "The condition is no longer met; the alert was resolved automatically.")
        if "EMAIL" in cfg.get("channels", []):
            ctx.email(user, "RECOVERY", f"x{ctx.ex.id}")
    for address in extra:
        ctx.email_address(address, "RECOVERY", f"x{ctx.ex.id}")
    result = {"notified": [u.id for u in people]}
    if extra:
        result["external_recipients"] = extra
    return "SUCCEEDED", result


HANDLERS = {"EMAIL": run_email, "IN_APP": run_in_app, "CREATE_TASK": run_create_task, "ESCALATE": run_escalate,
            "REQUIRE_ACK": run_require_ack, "ACK_REMINDER": run_ack_reminder, "GENERATE_REPORT": run_report,
            "RECOVERY": run_recovery}


def plan(alert: Alert, rule: AlertRule, now: datetime) -> list[AlertActionExecution]:
    """The executions for a new alert: one per action, one per escalation
    level (scheduled after its delay) and the acknowledgement reminder."""
    out = []

    def add(index: int, kind: str, config: dict, suffix: str = "", when: datetime | None = None):
        out.append(AlertActionExecution(
            campus_id=alert.campus_id, alert_id=alert.id, rule_id=rule.id, rule_version=rule.version,
            action_index=index, action_type=kind, config=config, idempotency_key=f"a{alert.id}:{index}:{kind}{suffix}",
            status="PENDING", attempts=0, max_attempts=settings.ACTION_MAX_ATTEMPTS, scheduled_for=when or now,
            created_at=now))

    for index, action in enumerate(rule.actions or []):
        kind = action["type"]
        if kind == "ESCALATE":
            for level in action["levels"]:
                add(index, kind, {**level, "stop_when": action["stop_when"]}, f":{level['level']}",
                    now + timedelta(minutes=level["delay_minutes"]))
            continue
        add(index, kind, action)
        if kind == "REQUIRE_ACK" and action.get("remind_after_minutes"):
            add(index, "ACK_REMINDER", {"recipients": action["recipients"]}, "",
                now + timedelta(minutes=action["remind_after_minutes"]))
    return out


def recovery_config(rule: AlertRule) -> dict | None:
    """Who hears that an alert recovered: the people the rule's email and
    in-app actions reach, by the same channels."""
    users, roles, channels, emails = set(), set(), set(), []
    for action in rule.actions or []:
        if action["type"] in ("EMAIL", "IN_APP"):
            users |= set(action["recipients"]["users"])
            roles |= set(action["recipients"]["roles"])
            channels.add(action["type"])
            emails += [e for e in action.get("emails") or [] if e not in emails]
    if not channels:
        return None
    out = {"recipients": {"users": sorted(users), "roles": sorted(roles)}, "channels": sorted(channels)}
    if emails:
        out["emails"] = emails
    return out
