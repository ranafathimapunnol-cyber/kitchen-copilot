"""Email deliveries: one row per recipient, sent at most once per attempt.

    PENDING  ─deliver─▶ SENDING ─accepted─▶ SENT
                           │
                           ├─ temporary failure, attempts left ─▶ PENDING (next_attempt_at, exponential backoff)
                           └─ permanent failure / no attempts left ─▶ FAILED (safe reason)

SENT means the SMTP server accepted the message. The row is committed as
SENDING before the server is contacted, so a crash in the middle never
leads to a blind resend: a delivery left SENDING beyond
AUTOMATION_STALE_SECONDS becomes FAILED with "may or may not have been
sent", and only a person's manual retry sends it again.
"""

from __future__ import annotations

import csv
import io
import logging
from datetime import date, datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.email import EmailDeliveryError, send_email
from app.models.automation import EmailDelivery

logger = logging.getLogger(__name__)
MAX_BACKOFF_SECONDS = 6 * 3600


def _now() -> datetime:
    return datetime.now(timezone.utc)


def aware(moment: datetime | None) -> datetime | None:
    return moment.replace(tzinfo=timezone.utc) if moment and moment.tzinfo is None else moment


def backoff_seconds(attempts: int) -> int:
    """60, 120, 240, ... seconds after the 1st, 2nd, 3rd failed attempt."""
    return min(settings.EMAIL_RETRY_BASE_SECONDS * 2 ** max(attempts - 1, 0), MAX_BACKOFF_SECONDS)


def _lock(db: Session, delivery_id: int) -> EmailDelivery | None:
    query = db.query(EmailDelivery).filter(EmailDelivery.id == delivery_id)
    if db.get_bind().dialect.name == "postgresql":
        query = query.with_for_update(skip_locked=True)
    return query.populate_existing().one_or_none()


def report_attachment(db: Session, spec: dict) -> tuple[str, str, bytes]:
    """Builds a report attachment as the rule's owner: the report's own
    permission check applies, so an email can never carry a report its
    rule's owner may not see."""
    from app.models.user import User
    from app.services import tabular_exports, tabular_reports

    user = db.get(User, spec["user_id"])
    if user is None or not user.is_active:
        raise ValueError("The rule's owner is no longer active.")
    params = tabular_reports.Params(date_from=date.fromisoformat(spec["date_from"]),
                                    date_to=date.fromisoformat(spec["date_to"]))
    report = tabular_reports.build(db, user, spec["report"], params)
    if spec.get("format") == "PDF":
        return (tabular_exports.export_filename(report, "pdf"), "application/pdf",
                tabular_exports.render_pdf(report, "Kitchen Copilot automation"))
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow([c["label"] for c in report["columns"]])
    for row in report["rows"]:
        writer.writerow([tabular_exports.cell_text(c, row) for c in report["columns"]])
    return tabular_exports.export_filename(report, "csv"), "text/csv", out.getvalue().encode("utf-8")


def deliver(db: Session, delivery_id: int) -> str | None:
    """Attempts one due PENDING delivery. Returns the resulting status, or
    None when there was nothing to do (already handled, not yet due, or
    being sent by another worker)."""
    delivery = _lock(db, delivery_id)
    now = _now()
    if delivery is None or delivery.status != "PENDING" or (delivery.next_attempt_at and aware(delivery.next_attempt_at) > now):
        db.commit()
        return None
    delivery.status, delivery.sending_started_at = "SENDING", now
    delivery.attempts += 1
    db.commit()

    retryable, error = True, None
    try:
        attachments = []
        if delivery.attachment:
            try:
                attachments.append(report_attachment(db, delivery.attachment))
            except Exception as exc:  # noqa: BLE001 - the report is part of the message; do not send without it
                logger.warning("Attachment for email delivery %s could not be built: %s", delivery.id,
                               type(exc).__name__)
                raise EmailDeliveryError("The report attachment could not be generated.") from None
        send_email(delivery.recipient_email, delivery.subject, delivery.text_body, delivery.html_body, attachments)
    except EmailDeliveryError as exc:
        retryable, error = getattr(exc, "retryable", True), str(exc)[:300]
    except Exception:  # noqa: BLE001 - never leave the row SENDING; no raw detail stored
        logger.exception("Unexpected error sending email delivery %s", delivery.id)
        error = "Unexpected error while sending; see the server log."

    delivery = db.query(EmailDelivery).filter(EmailDelivery.id == delivery_id).with_for_update().populate_existing().one()
    if error is None:
        delivery.status, delivery.sent_at, delivery.last_error, delivery.next_attempt_at = "SENT", _now(), None, None
    elif retryable and delivery.attempts < delivery.max_attempts:
        delivery.status, delivery.last_error = "PENDING", error
        delivery.next_attempt_at = _now() + timedelta(seconds=backoff_seconds(delivery.attempts))
    else:
        delivery.status, delivery.last_error, delivery.next_attempt_at = "FAILED", error, None
    status = delivery.status
    db.commit()                 # a retry is picked up by the tick once next_attempt_at is due
    return status


def retry(db: Session, delivery: EmailDelivery, user_id: int) -> EmailDelivery:
    """A person's retry of a FAILED delivery: one more attempt, now."""
    from app.models.audit_log import AuditLog

    delivery.status, delivery.next_attempt_at = "PENDING", _now()
    delivery.max_attempts = max(delivery.max_attempts, delivery.attempts + 1)
    db.add(AuditLog(campus_id=delivery.campus_id, user_id=user_id, action="RETRY", entity_type="EMAIL_DELIVERY",
                    entity_id=delivery.id, details={"attempts": delivery.attempts,
                                                    "previous_error": delivery.last_error}))
    db.commit()
    return delivery


def fail_stale(db: Session, now: datetime) -> int:
    """SENDING for too long: the worker stopped while talking to the mail
    server. Whether the server accepted the message is unknown, so it is
    never resent automatically."""
    cutoff = now - timedelta(seconds=settings.AUTOMATION_STALE_SECONDS)
    stale = db.query(EmailDelivery).filter(EmailDelivery.status == "SENDING",
                                           EmailDelivery.sending_started_at < cutoff).with_for_update(skip_locked=True)
    count = 0
    for delivery in stale:
        delivery.status, delivery.next_attempt_at = "FAILED", None
        delivery.last_error = "Sending was interrupted; the message may or may not have been sent. Retry if needed."
        count += 1
    return count
