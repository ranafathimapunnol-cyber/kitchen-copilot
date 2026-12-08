"""Automation engine concurrency guards that only PostgreSQL can show:
row locks with SKIP LOCKED, the tick's advisory lock and the partial unique
index on unresolved alerts (kitchen_copilot_test_db)."""

from datetime import datetime, timezone

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.models.automation import EmailDelivery
from app.models.kitchen_ops import Alert, AlertRule
from app.services.automation import engine, mailer

from tests.conftest import TestingSessionLocal


def make_rule(db, setup_data):
    rule = AlertRule(campus_id=setup_data["campus"].id, name="Waste", condition_type="CUSTOM", data_source="WASTE",
                     conditions={"logic": "AND", "groups": [{"logic": "AND", "conditions": [
                         {"metric": "waste_percent", "operator": "gt", "value": "15"}]}]},
                     window_days=1, schedule_minutes=60, cooldown_minutes=0, actions=[], severity="HIGH",
                     is_enabled=True, created_by=setup_data["user"].id, send_email=False, notify_managers=False,
                     notify_in_app=False, recipient_user_ids=[], version=1)
    db.add(rule)
    db.commit()
    return rule


def test_a_rule_being_evaluated_is_skipped_not_waited_for(db, setup_data):
    rule = make_rule(db, setup_data)
    holder = TestingSessionLocal()
    try:
        holder.execute(text("SELECT id FROM alert_rules WHERE id = :i FOR UPDATE"), {"i": rule.id})
        assert engine.evaluate_rule(db, rule.id, "MANUAL") is None
    finally:
        holder.rollback()
        holder.close()
    assert engine.evaluate_rule(db, rule.id, "MANUAL")["status"] == "SUCCESS"


def test_only_one_tick_runs_at_a_time(db, setup_data):
    holder = TestingSessionLocal()
    try:
        holder.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": engine.TICK_LOCK})
        assert engine.tick(db) == {"skipped": True}
    finally:
        holder.rollback()
        holder.close()
    assert "rules" in engine.tick(db)


def test_an_email_being_sent_is_not_sent_again(db, setup_data, monkeypatch):
    sent = []
    monkeypatch.setattr(mailer, "send_email", lambda *a, **k: sent.append(a))
    delivery = EmailDelivery(campus_id=setup_data["campus"].id, recipient_email="km@test.com", subject="S",
                             template="TEST", text_body="T", idempotency_key="k1", status="PENDING", attempts=0,
                             max_attempts=3, created_at=datetime.now(timezone.utc))
    db.add(delivery)
    db.commit()
    holder = TestingSessionLocal()
    try:
        holder.execute(text("SELECT id FROM email_deliveries WHERE id = :i FOR UPDATE"), {"i": delivery.id})
        assert mailer.deliver(db, delivery.id) is None and sent == []
    finally:
        holder.rollback()
        holder.close()
    assert mailer.deliver(db, delivery.id) == "SENT" and len(sent) == 1
    assert mailer.deliver(db, delivery.id) is None and len(sent) == 1
    with pytest.raises(IntegrityError):               # the idempotency key is unique
        db.add(EmailDelivery(campus_id=setup_data["campus"].id, recipient_email="x@test.com", subject="S",
                             template="TEST", text_body="T", idempotency_key="k1", status="PENDING"))
        db.commit()
    db.rollback()


def test_one_unresolved_alert_per_subject_but_dismissed_does_not_block(db, setup_data):
    rule = make_rule(db, setup_data)

    def alert(status):
        return Alert(campus_id=rule.campus_id, rule_id=rule.id, subject_key="waste:campus", title="T", message="M",
                     severity="HIGH", status=status, context={})

    db.add(alert("DISMISSED"))
    db.add(alert("OPEN"))
    db.commit()
    db.add(alert("ACKNOWLEDGED"))
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()
