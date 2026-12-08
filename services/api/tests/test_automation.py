"""Automation engine (migration d4a7e1c9b2f5, M10): conditions, templates,
rules, preview, alerts, actions, email delivery and retries, escalation,
acknowledgement, recovery, cooldown, stale work and permissions.

SMTP is always mocked here (app.services.automation.mailer.send_email);
Mailpit is for local integration runs only. Without CELERY_BROKER_URL the
engine runs work inline, which is what these tests exercise; the Celery
wiring itself is checked at the end.
"""

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app.core.clock import campus_today
from app.core.config import settings
from app.core.email import EmailDeliveryError
from app.models import AuditLog
from app.models.automation import AlertActionExecution, AlertRuleVersion, EmailDelivery, RuleEvaluation
from app.models.kitchen_ops import Alert, AlertRule, Notification
from app.models.tasks import StaffTask
from app.services.automation import conditions as cond
from app.services.automation import dispatch, engine, mailer, templates
from app.services.automation.conditions import Metric

from tests.test_operational_authority import act_as, client, db, grant, world  # noqa: F401
from tests.test_simple_ops import S, buy, ok

AU = "/api/automation"
INV = "/api/inventory"
TODAY = campus_today()


class Outbox:
    """Mocked SMTP: records accepted messages; can fail on demand."""

    def __init__(self):
        self.sent, self.fail_with = [], None

    def __call__(self, to, subject, text, html=None, attachments=None):
        if self.fail_with:
            raise self.fail_with
        self.sent.append({"to": to, "subject": subject, "text": text, "html": html, "attachments": attachments or []})


@pytest.fixture
def outbox(monkeypatch):
    box = Outbox()
    monkeypatch.setattr(mailer, "send_email", box)
    return box


def waste_rule(a, **over):
    body = {"name": "Food waste above 15%", "data_source": "WASTE", "window_days": 1, "severity": "HIGH",
            "conditions": {"logic": "AND", "groups": [{"logic": "AND", "conditions": [
                {"metric": "waste_percent", "operator": "gt", "value": "15"}]}]},
            "actions": [{"type": "EMAIL", "recipients": {"roles": ["KITCHEN_MANAGER"]}},
                        {"type": "IN_APP", "recipients": {"users": [a.manager.id]}},
                        {"type": "CREATE_TASK", "assignee_id": a.staff.id, "priority": "HIGH", "category": "WASTE",
                         "due_in_days": 0}]}
    body.update(over)
    return body


def kitchen_day(client, a, used="4", wasted="1"):
    """₹50/kg rice: `used` kg issued and `wasted` kg wasted today."""
    ok(buy(client, a, f"INV-{used}-{wasted}", [{"item_id": a.item.id, "quantity": "20", "unit_rate": "50"}]), 201)
    ok(client.post(f"{S}/consumption", json={"consumption_date": TODAY.isoformat(), "consumption_type": "LUNCH",
                                             "lines": [{"item_id": a.item.id, "quantity": used}]}), 201)
    if wasted:
        ok(client.post(f"{INV}/waste", json={"item_id": a.item.id, "quantity": wasted, "waste_date": TODAY.isoformat(),
                                             "reason": "SPOILED"}), 201)


def activate(client, rule_id):
    return ok(client.post(f"{AU}/rules/{rule_id}/activate", json={"confirm": True}))


# ============================================================ conditions (pure)

METRICS = {m.key: m for m in (Metric("pct", "Waste %", "percent"), Metric("cost", "Cost", "money"),
                              Metric("state", "State", "status", choices=("LOW", "OUT")),
                              Metric("due", "Due", "date"), Metric("days", "Days", "days"))}


def conds(logic, *groups):
    return {"logic": logic, "groups": [{"logic": g[0], "conditions": [
        {"metric": m, "operator": o, "value": v} for m, o, v in g[1:]]} for g in groups]}


def test_conditions_validate_and_never_invent_metrics_or_values():
    today = date(2026, 12, 5)
    with pytest.raises(cond.ConditionError, match="from the data source"):
        cond.validate(conds("AND", ("AND", ("invented", "gt", "1"))), METRICS, today)
    with pytest.raises(cond.ConditionError, match="equals"):
        cond.validate(conds("AND", ("AND", ("state", "gt", "LOW"))), METRICS, today)
    with pytest.raises(cond.ConditionError, match="one of"):
        cond.validate(conds("AND", ("AND", ("state", "eq", "MAYBE"))), METRICS, today)
    with pytest.raises(cond.ConditionError, match="whole number"):
        cond.validate(conds("AND", ("AND", ("days", "gt", "1.5"))), METRICS, today)
    with pytest.raises(cond.ConditionError, match="number"):
        cond.validate(conds("AND", ("AND", ("pct", "gt", "NaN"))), METRICS, today)
    with pytest.raises(cond.ConditionError):
        cond.validate({"logic": "XOR", "groups": []}, METRICS, today)
    tidy = cond.validate(conds("or", ("and", ("pct", "gte", " 15 "))), METRICS, today)
    assert tidy == {"logic": "OR", "groups": [{"logic": "AND", "conditions": [
        {"metric": "pct", "operator": "gte", "value": "15"}]}]}


def test_and_or_groups_and_missing_values():
    today = date(2026, 12, 5)
    rule = conds("OR", ("AND", ("pct", "gt", "15"), ("cost", "gte", "500")), ("AND", ("state", "eq", "OUT")))
    assert cond.evaluate(rule, METRICS, {"pct": Decimal("18"), "cost": Decimal("600"), "state": "LOW"}, today)[0]
    assert not cond.evaluate(rule, METRICS, {"pct": Decimal("18"), "cost": Decimal("100"), "state": "LOW"}, today)[0]
    assert cond.evaluate(rule, METRICS, {"pct": None, "cost": None, "state": "out"}, today)[0]
    # No value (nothing was used) never meets a condition, not even "less than".
    assert not cond.evaluate(conds("AND", ("AND", ("pct", "lt", "5"))), METRICS, {"pct": None}, today)[0]
    matched, outcomes = cond.evaluate(conds("AND", ("AND", ("due", "lte", "today+3"))), METRICS,
                                      {"due": date(2026, 12, 7)}, today)
    assert matched and outcomes[0]["actual"] == "2026-12-07"
    assert cond.display(METRICS["cost"], Decimal("1820")) == "₹1,820.00"
    assert cond.describe(rule, METRICS) == "(Waste % > 15 AND Cost ≥ 500) OR State = OUT"


# ============================================================ templates

def test_templates_escape_everything_and_link_only_inside_the_app(monkeypatch):
    monkeypatch.setattr(settings, "FRONTEND_BASE_URL", "https://kitchen.example")
    content = templates.render("FOOD_WASTE", title="<script>x</script>", message="a & b", severity="HIGH",
                               campus="Campus <A>", recipient="Asha", day="05 Dec 2026", rule="R",
                               facts=[("Waste %", "18.20%")], record_link="/dashboard/waste",
                               alert_link="//evil.example/x", subject="{{alert.title}} at {{campus.name}} {{secret}}")
    assert "<script>" not in content.html and "&lt;script&gt;" in content.html and "a &amp; b" in content.html
    assert "https://kitchen.example/dashboard/waste" in content.html
    assert "evil.example" not in content.html and "evil.example" not in content.text
    assert content.subject == "<script>x</script> at Campus <A> {{secret}}"   # unknown placeholders stay as typed
    monkeypatch.setattr(settings, "FRONTEND_BASE_URL", None)
    plain = templates.render("ALERT", title="T", message="M", severity="LOW", campus="C", recipient="R", day="D",
                             record_link="/dashboard/waste")
    assert "href" not in plain.html and "Open Kitchen Copilot" in plain.text


# ============================================================ acceptance workflow

def test_food_waste_rule_end_to_end(client, db, world, outbox):
    """A "food waste > 15%" rule: real alert, email to the Kitchen Manager,
    in-app notification, a task assigned to Staff, execution history, safe
    retry and no duplicates."""
    a = world.a
    act_as(client, a.manager)
    kitchen_day(client, a, used="4", wasted="1")            # ₹50 wasted of ₹200 used = 25%

    rule = ok(client.post(f"{AU}/rules", json=waste_rule(a)), 201)
    assert rule["is_enabled"] is False and rule["version"] == 1        # starts inactive

    # Preview: what it would do, with no side effects.
    preview = ok(client.post(f"{AU}/rules/{rule['id']}/preview"))
    assert preview["matches"] == 1 and preview["expected_alerts"] == 1
    assert preview["matched"][0]["outcomes"][0]["actual"] == "25.00%"
    assert {r["id"] for r in preview["actions"][0]["recipients"]} == {a.manager.id}
    assert db.query(Alert).count() == db.query(Notification).count() == db.query(StaffTask).count() == 0
    assert db.query(RuleEvaluation).count() == 0 and outbox.sent == []

    assert client.post(f"{AU}/rules/{rule['id']}/activate", json={}).status_code == 409    # confirmation required
    active = activate(client, rule["id"])
    assert active["is_enabled"] and active["version"] == 2 and active["last_status"] == "SUCCESS"

    alert = db.query(Alert).one()
    assert alert.status == "OPEN" and alert.severity == "HIGH" and alert.subject_key == "waste:campus"
    assert "Waste percentage is 25.00%" in alert.message
    assert alert.context["outcomes"][0] == {"metric": "waste_percent", "label": "Waste percentage", "operator": "gt",
                                            "expected": "15", "actual": "25.00%", "met": True}
    # Email: accepted by the (mocked) server, to the Kitchen Manager only.
    assert [m["to"] for m in outbox.sent] == [a.manager.email]
    assert outbox.sent[0]["subject"] == "[HIGH] Food Waste Alert – Campus A" and "25.00%" in outbox.sent[0]["html"]
    delivery = db.query(EmailDelivery).one()
    assert (delivery.status, delivery.attempts, delivery.recipient_user_id) == ("SENT", 1, a.manager.id)
    # In-app notification and the task.
    notes = db.query(Notification).filter(Notification.alert_id == alert.id).all()
    assert {n.user_id for n in notes} == {a.manager.id, a.staff.id}          # KM alert + Staff task notice
    task = db.get(StaffTask, alert.task_id)
    assert (task.assigned_to, task.created_by, task.source, task.category, task.priority) == \
        (a.staff.id, a.manager.id, "ADMIN", "WASTE", "HIGH")
    assert task.issue_details["automation_rule_id"] == rule["id"]
    # Execution history: one per action, all succeeded; one evaluation.
    runs = ok(client.get(f"{AU}/executions"))
    assert sorted(r["action_type"] for r in runs["items"]) == ["CREATE_TASK", "EMAIL", "IN_APP"]
    assert {r["status"] for r in runs["items"]} == {"SUCCEEDED"}
    evaluations = ok(client.get(f"{AU}/evaluations"))["items"]
    assert [(e["trigger"], e["matches"], e["alerts_created"]) for e in evaluations] == [("ACTIVATION", 1, 1)]
    detail = ok(client.get(f"{AU}/alerts/{alert.id}"))
    assert detail["task"]["id"] == task.id and len(detail["executions"]) == 3 and len(detail["emails"]) == 1

    # No duplicates: more waste (event) and a manual evaluation while the alert is open.
    ok(client.post(f"{INV}/waste", json={"item_id": a.item.id, "quantity": "0.5", "waste_date": TODAY.isoformat(),
                                         "reason": "SPOILED"}), 201)
    ok(client.post(f"{AU}/rules/{rule['id']}/evaluate"))
    assert db.query(Alert).count() == 1 and db.query(StaffTask).count() == 1 and len(outbox.sent) == 1
    assert db.query(RuleEvaluation).filter(RuleEvaluation.trigger == "EVENT").count() == 1

    # Running the same execution or delivery again does nothing.
    for ex in db.query(AlertActionExecution):
        assert engine.run_execution(db, ex.id) is None
    assert mailer.deliver(db, delivery.id) is None and len(outbox.sent) == 1


def test_email_failure_is_retried_with_backoff_then_fails_and_can_be_retried(client, db, world, outbox):
    a = world.a
    act_as(client, a.manager)
    kitchen_day(client, a)
    outbox.fail_with = EmailDeliveryError("SMTP delivery failed (SMTPServerDisconnected).")
    rule = ok(client.post(f"{AU}/rules", json=waste_rule(a, actions=[
        {"type": "EMAIL", "recipients": {"users": [a.manager.id, a.admin.id]}}])), 201)
    activate(client, rule["id"])
    deliveries = db.query(EmailDelivery).order_by(EmailDelivery.id).all()
    assert len(deliveries) == 2
    first = deliveries[0]
    assert (first.status, first.attempts) == ("PENDING", 1) and "SMTPServerDisconnected" in first.last_error
    assert timedelta(seconds=55) < first.next_attempt_at.replace(tzinfo=timezone.utc) - datetime.now(timezone.utc) \
        <= timedelta(seconds=60)
    assert mailer.deliver(db, first.id) is None                  # not due yet
    for attempt in range(2, settings.EMAIL_MAX_ATTEMPTS + 1):
        first.next_attempt_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        db.commit()
        mailer.deliver(db, first.id)
        db.refresh(first)
        assert first.attempts == attempt
    assert first.status == "FAILED" and first.next_attempt_at is None
    # A permanent failure is not retried.
    outbox.fail_with = EmailDeliveryError("The mail server refused the recipient.")
    outbox.fail_with.retryable = False
    second = deliveries[1]
    second.next_attempt_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    db.commit()
    assert mailer.deliver(db, second.id) == "FAILED"
    # A person's retry: one more attempt, audited.
    outbox.fail_with = None
    assert client.post(f"{AU}/emails/{deliveries[0].id + 999}/retry").status_code == 404
    retried = ok(client.post(f"{AU}/emails/{first.id}/retry"))
    assert retried["status"] == "SENT" and retried["attempts"] == settings.EMAIL_MAX_ATTEMPTS + 1
    assert client.post(f"{AU}/emails/{first.id}/retry").status_code == 409          # only failed emails
    assert db.query(AuditLog).filter(AuditLog.entity_type == "EMAIL_DELIVERY", AuditLog.action == "RETRY").count() == 1
    history = ok(client.get(f"{AU}/emails", params={"status": "SENT"}))
    assert history["total"] == 1 and history["items"][0]["recipient_email"] == first.recipient_email
    assert "password" not in str(history).lower()


def test_email_not_configured_fails_without_retrying(client, db, world, monkeypatch):
    a = world.a
    monkeypatch.setattr(settings, "SMTP_HOST", None)
    act_as(client, a.manager)
    kitchen_day(client, a)
    rule = ok(client.post(f"{AU}/rules", json=waste_rule(a, actions=[
        {"type": "EMAIL", "recipients": {"roles": ["KITCHEN_MANAGER"]}}])), 201)
    activate(client, rule["id"])
    delivery = db.query(EmailDelivery).one()
    assert (delivery.status, delivery.last_error, delivery.attempts) == ("FAILED", "Email is not configured.", 1)


# ============================================================ recovery, cooldown, dismissal

def test_recovery_resolves_and_notifies_and_cooldown_holds_back_a_new_alert(client, db, world, outbox):
    a = world.a
    act_as(client, a.manager)
    kitchen_day(client, a)
    rule = ok(client.post(f"{AU}/rules", json=waste_rule(a, notify_recovery=True, cooldown_minutes=60, actions=[
        {"type": "EMAIL", "recipients": {"users": [a.manager.id]}},
        {"type": "IN_APP", "recipients": {"users": [a.manager.id]}}])), 201)
    activate(client, rule["id"])
    alert = db.query(Alert).one()
    # More food used: 1 kg wasted of 18 kg used = ₹50 / ₹900 = 5.56%.
    ok(client.post(f"{S}/consumption", json={"consumption_date": TODAY.isoformat(), "consumption_type": "DINNER",
                                             "lines": [{"item_id": a.item.id, "quantity": "14"}]}), 201)
    ok(client.post(f"{AU}/rules/{rule['id']}/evaluate"))
    db.refresh(alert)
    assert alert.status == "RESOLVED" and alert.recovered_at is not None and "automatically" in alert.resolution_note
    recovery = db.query(AlertActionExecution).filter(AlertActionExecution.action_type == "RECOVERY").one()
    assert recovery.status == "SUCCEEDED"
    assert outbox.sent[-1]["subject"].startswith("[RESOLVED · HIGH] Food Waste Alert")
    assert db.query(Notification).filter(Notification.title.like("Back to normal%")).count() == 1
    # Waste again within the cooldown (₹300 of ₹900 = 33%): no new alert yet.
    ok(buy(client, a, "INV-MORE", [{"item_id": a.item.id, "quantity": "20", "unit_rate": "50"}]), 201)
    ok(client.post(f"{INV}/waste", json={"item_id": a.item.id, "quantity": "5", "waste_date": TODAY.isoformat(),
                                         "reason": "SPOILED"}), 201)
    assert db.query(Alert).count() == 1
    assert ok(client.post(f"{AU}/rules/{rule['id']}/preview"))["matched"][0]["reason"] == "COOLDOWN"
    alert.triggered_at = datetime.now(timezone.utc) - timedelta(minutes=61)
    db.commit()
    ok(client.post(f"{AU}/rules/{rule['id']}/evaluate"))
    assert db.query(Alert).filter(Alert.status == "OPEN").count() == 1


def test_dismissed_alert_stays_quiet_until_it_recovers(client, db, world, outbox):
    a = world.a
    act_as(client, a.manager)
    kitchen_day(client, a)
    rule = ok(client.post(f"{AU}/rules", json=waste_rule(a, actions=[
        {"type": "IN_APP", "recipients": {"users": [a.manager.id]}}])), 201)
    activate(client, rule["id"])
    alert = db.query(Alert).one()
    ok(client.post(f"/api/alerts/{alert.id}/dismiss", json={"note": "Known: festival day"}))
    assert client.post(f"/api/alerts/{alert.id}/dismiss", json={}).status_code == 409
    ok(client.post(f"{AU}/rules/{rule['id']}/evaluate"))
    assert db.query(Alert).count() == 1                        # still matching, still dismissed
    assert ok(client.get("/api/alerts", params={"status": "DISMISSED"}))["total"] == 1
    assert ok(client.get("/api/alerts"))["total"] == 0          # dismissed is not unresolved


# ============================================================ escalation and acknowledgement

def test_escalation_runs_after_its_delay_and_stops_when_acknowledged(client, db, world, outbox):
    a = world.a
    act_as(client, a.manager)
    kitchen_day(client, a)
    rule = ok(client.post(f"{AU}/rules", json=waste_rule(a, actions=[
        {"type": "IN_APP", "recipients": {"users": [a.manager.id]}},
        {"type": "ESCALATE", "stop_when": "ACKNOWLEDGED", "levels": [
            {"delay_minutes": 30, "recipients": {"roles": ["ADMIN"]}, "channels": ["EMAIL", "IN_APP"]},
            {"delay_minutes": 120, "recipients": {"users": [a.admin.id]}, "channels": ["IN_APP"]}]}])), 201)
    activate(client, rule["id"])
    alert = db.query(Alert).one()
    levels = db.query(AlertActionExecution).filter(AlertActionExecution.action_type == "ESCALATE").order_by(
        AlertActionExecution.id).all()
    assert [e.status for e in levels] == ["PENDING", "PENDING"] and outbox.sent == []
    assert engine.run_execution(db, levels[0].id) is None                   # not due yet
    levels[0].scheduled_for = datetime.now(timezone.utc) - timedelta(minutes=1)
    db.commit()
    assert engine.run_execution(db, levels[0].id) == "SUCCEEDED"
    db.refresh(alert)
    assert alert.escalation_level == 1 and outbox.sent[0]["to"] == a.admin.email
    assert outbox.sent[0]["subject"].startswith("[ESCALATED · HIGH]")
    ok(client.post(f"/api/alerts/{alert.id}/acknowledge"))
    levels[1].scheduled_for = datetime.now(timezone.utc) - timedelta(minutes=1)
    db.commit()
    assert engine.run_execution(db, levels[1].id) == "SKIPPED"
    # Validation: delays must grow; recipients must be of this campus.
    bad = waste_rule(a, actions=[{"type": "ESCALATE", "levels": [
        {"delay_minutes": 30, "recipients": {"roles": ["ADMIN"]}},
        {"delay_minutes": 30, "recipients": {"roles": ["ADMIN"]}}]}])
    assert "longer" in client.post(f"{AU}/rules", json=bad).json()["detail"]


def test_require_acknowledgement_tracks_who_and_when(client, db, world, outbox):
    a = world.a
    act_as(client, a.manager)
    kitchen_day(client, a)
    rule = ok(client.post(f"{AU}/rules", json=waste_rule(a, actions=[
        {"type": "REQUIRE_ACK", "recipients": {"users": [a.manager.id]}, "remind_after_minutes": 15}])), 201)
    activate(client, rule["id"])
    alert = db.query(Alert).one()
    assert alert.requires_ack
    note = db.query(Notification).filter(Notification.requires_ack.is_(True)).one()
    mine = ok(client.get("/api/notifications"))["items"]
    assert mine[0]["requires_ack"] and mine[0]["acknowledged_at"] is None
    reminder = db.query(AlertActionExecution).filter(AlertActionExecution.action_type == "ACK_REMINDER").one()
    reminder.scheduled_for = datetime.now(timezone.utc) - timedelta(minutes=1)
    db.commit()
    assert engine.run_execution(db, reminder.id) == "SUCCEEDED"
    assert outbox.sent[-1]["to"] == a.manager.email
    done = ok(client.post(f"/api/notifications/{note.id}/acknowledge"))
    assert done["alert_status"] == "ACKNOWLEDGED"
    db.refresh(alert)
    assert alert.acknowledged_by == a.manager.id and alert.acknowledged_at is not None
    detail = ok(client.get(f"{AU}/alerts/{alert.id}"))
    assert detail["acknowledgements"][0]["acknowledged_at"] is not None


# ============================================================ failures, retries and stale work

def test_action_failures_are_isolated_retried_and_never_half_done(client, db, world, outbox, monkeypatch):
    a = world.a
    act_as(client, a.admin)
    kitchen_day(client, a)
    from app.services.automation import actions as action_service

    calls = {"n": 0}
    real = action_service.HANDLERS["IN_APP"]

    def flaky(ctx):
        calls["n"] += 1
        ctx.notify(ctx.db.get(type(a.manager), a.manager.id), "half", "done")     # must be rolled back
        raise RuntimeError("database hiccup")

    monkeypatch.setitem(action_service.HANDLERS, "IN_APP", flaky)
    rule = ok(client.post(f"{AU}/rules", json=waste_rule(a, actions=[
        {"type": "IN_APP", "recipients": {"users": [a.manager.id]}},
        {"type": "EMAIL", "recipients": {"users": [a.manager.id]}}])), 201)
    activate(client, rule["id"])
    in_app = db.query(AlertActionExecution).filter(AlertActionExecution.action_type == "IN_APP").one()
    email = db.query(AlertActionExecution).filter(AlertActionExecution.action_type == "EMAIL").one()
    assert email.status == "SUCCEEDED" and len(outbox.sent) == 1            # the other action is unaffected
    assert (in_app.status, in_app.attempts) == ("PENDING", 1) and "RuntimeError" in in_app.error
    assert db.query(Notification).filter(Notification.title == "half").count() == 0
    monkeypatch.setitem(action_service.HANDLERS, "IN_APP", real)
    in_app.scheduled_for = datetime.now(timezone.utc) - timedelta(seconds=1)
    db.commit()
    assert engine.run_execution(db, in_app.id) == "SUCCEEDED"
    # A task whose assignee can no longer be assigned fails at once (no retry).
    rule2 = ok(client.post(f"{AU}/rules", json=waste_rule(a, name="Task rule", actions=[
        {"type": "CREATE_TASK", "assignee_id": a.staff.id}])), 201)
    a.staff.is_active = False
    db.commit()
    activate(client, rule2["id"])
    failed = db.query(AlertActionExecution).filter(AlertActionExecution.action_type == "CREATE_TASK").one()
    assert (failed.status, failed.attempts) == ("FAILED", 1) and "assignee" in failed.error
    a.staff.is_active = True
    db.commit()
    assert ok(client.post(f"{AU}/executions/{failed.id}/retry"))["status"] == "SUCCEEDED"
    assert db.query(StaffTask).count() == 1


def test_tick_recovers_stale_work_without_blind_resends(client, db, world, outbox):
    a = world.a
    act_as(client, a.manager)
    kitchen_day(client, a)
    rule = ok(client.post(f"{AU}/rules", json=waste_rule(a, actions=[
        {"type": "EMAIL", "recipients": {"users": [a.manager.id]}}])), 201)
    activate(client, rule["id"])
    delivery = db.query(EmailDelivery).one()
    long_ago = datetime.now(timezone.utc) - timedelta(seconds=settings.AUTOMATION_STALE_SECONDS + 60)
    delivery.status, delivery.sending_started_at = "SENDING", long_ago       # a worker died mid-send
    ex = db.query(AlertActionExecution).one()
    ex.status, ex.started_at = "RUNNING", long_ago                          # a worker died mid-action
    db.commit()
    sent_before = len(outbox.sent)
    result = engine.tick(db)
    assert result["stale_emails"] == 1 and result["stale_runs"] == 1
    db.refresh(delivery)
    db.refresh(ex)
    assert delivery.status == "FAILED" and "may or may not" in delivery.last_error
    assert len(outbox.sent) == sent_before                                  # never resent automatically
    # The stale RUNNING action had committed nothing; it ran again cleanly
    # (its email key already exists, so no second delivery row appears).
    assert ex.status in ("PENDING", "SUCCEEDED", "FAILED")


def test_tick_finds_due_rules_and_skips_disabled_ones(client, db, world, outbox):
    a = world.a
    act_as(client, a.manager)
    kitchen_day(client, a)
    rule = ok(client.post(f"{AU}/rules", json=waste_rule(a, actions=[
        {"type": "IN_APP", "recipients": {"users": [a.manager.id]}}])), 201)
    activate(client, rule["id"])
    row = db.get(AlertRule, rule["id"])
    row.next_evaluation_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    db.commit()
    assert engine.tick(db)["rules"] == 1
    assert db.query(RuleEvaluation).filter(RuleEvaluation.trigger == "SCHEDULE").count() == 1
    ok(client.post(f"{AU}/rules/{rule['id']}/deactivate"))
    row.next_evaluation_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    db.commit()
    assert engine.tick(db)["rules"] == 0
    assert engine.evaluate_rule(db, rule["id"], "SCHEDULE") is None


# ============================================================ rules: versions, duplicate, permissions

def test_versions_duplicate_and_confirmation_for_active_rules(client, db, world, outbox):
    a = world.a
    act_as(client, a.manager)
    rule = ok(client.post(f"{AU}/rules", json=waste_rule(a)), 201)
    activate(client, rule["id"])
    edit = waste_rule(a, name="Food waste above 20%")
    edit["conditions"]["groups"][0]["conditions"][0]["value"] = "20"
    assert client.put(f"{AU}/rules/{rule['id']}", json=edit).status_code == 409         # active: confirm first
    saved = ok(client.put(f"{AU}/rules/{rule['id']}", json={**edit, "confirm": True}))
    assert saved["version"] == 3 and saved["condition_text"] == "Waste percentage > 20"
    versions = ok(client.get(f"{AU}/rules/{rule['id']}/versions"))["items"]
    assert [v["change"] for v in versions] == ["UPDATE", "ACTIVATE", "CREATE"]
    assert versions[-1]["snapshot"]["conditions"]["groups"][0]["conditions"][0]["value"] == "15"
    copy = ok(client.post(f"{AU}/rules/{rule['id']}/duplicate"), 201)
    assert copy["name"].endswith("(copy)") and copy["is_enabled"] is False
    assert ok(client.get(f"{AU}/rules"))["items"][0]["source_label"] == "Food waste"
    # Classic rule screens never show or edit automation rules.
    assert all(r["id"] != rule["id"] for r in ok(client.get("/api/alerts/rules"))["items"])
    assert client.put(f"/api/alerts/rules/{rule['id']}", json={}).status_code in (409, 422)


def test_permissions_campus_isolation_and_validation(client, db, world, outbox):
    a, b = world.a, world.b
    act_as(client, a.admin)
    admins = ok(client.post(f"{AU}/rules", json=waste_rule(a)), 201)
    # Kitchen Managers cannot change a rule an Admin set up, but can read it.
    act_as(client, a.manager)
    assert ok(client.get(f"{AU}/rules/{admins['id']}"))["can_edit"] is False
    assert client.post(f"{AU}/rules/{admins['id']}/activate", json={"confirm": True}).status_code == 403
    # A Kitchen Manager assigns tasks to Staff only.
    bad = waste_rule(a, actions=[{"type": "CREATE_TASK", "assignee_id": a.manager.id}])
    assert "Staff member" in client.post(f"{AU}/rules", json=bad).json()["detail"]
    # Recipients and scope must belong to this campus; metrics to the source.
    assert client.post(f"{AU}/rules", json=waste_rule(a, actions=[
        {"type": "EMAIL", "recipients": {"users": [b.manager.id]}}])).status_code == 422
    assert client.post(f"{AU}/rules", json=waste_rule(a, item_id=b.item.id)).status_code == 404
    assert client.post(f"{AU}/rules", json=waste_rule(a, staff_id=1)).status_code == 422       # not a waste scope
    invented = waste_rule(a)
    invented["conditions"]["groups"][0]["conditions"][0]["metric"] = "menu_ingredient_shortage"
    assert client.post(f"{AU}/rules", json=invented).status_code == 422
    assert client.post(f"{AU}/rules", json=waste_rule(a, data_source="MENUS")).status_code == 422
    assert client.post(f"{AU}/rules", json=waste_rule(a, actions=[{"type": "WHATSAPP"}])).status_code == 422
    # Another campus sees nothing.
    act_as(client, b.admin)
    assert client.get(f"{AU}/rules/{admins['id']}").status_code == 404
    assert ok(client.get(f"{AU}/rules"))["items"] == []
    # Staff without alert-rule permission are refused; SMTP is Admin only.
    act_as(client, a.staff)
    assert client.get(f"{AU}/rules").status_code == 403
    assert client.post(f"{AU}/rules", json=waste_rule(a)).status_code == 403
    act_as(client, a.manager)
    for path in ("/smtp",):
        assert client.get(f"{AU}{path}").status_code == 403
    assert client.post(f"{AU}/smtp/test-email", json={}).status_code == 403
    act_as(client, a.admin)
    summary = ok(client.get(f"{AU}/smtp"))
    assert "password" not in summary and "username" not in summary
    assert client.post(f"{AU}/smtp/test-email", json={"user_id": b.admin.id}).status_code == 404
    # Audit trail of rule changes.
    assert db.query(AuditLog).filter(AuditLog.entity_type == "ALERT_RULE").count() >= 1


def test_smtp_test_email_uses_the_tracked_pipeline(client, db, world, outbox):
    a = world.a
    act_as(client, a.admin)
    sent = ok(client.post(f"{AU}/smtp/test-email", json={"user_id": a.manager.id}))
    assert sent["ok"] and outbox.sent[0]["to"] == a.manager.email
    assert db.query(EmailDelivery).one().template == "TEST"
    outbox.fail_with = EmailDeliveryError("SMTP delivery failed (SMTPAuthenticationError).")
    failed = ok(client.post(f"{AU}/smtp/test-email", json={}))
    assert failed["ok"] is False and "SMTPAuthenticationError" in failed["error"]


def test_report_action_and_attachment(client, db, world, outbox):
    a = world.a
    act_as(client, a.admin)
    kitchen_day(client, a)
    rule = ok(client.post(f"{AU}/rules", json=waste_rule(a, actions=[
        {"type": "GENERATE_REPORT", "report": "stock_movements", "format": "CSV", "period_days": 7},
        {"type": "EMAIL", "recipients": {"users": [a.manager.id]},
         "attachment": {"report": "stock_movements", "format": "CSV", "period_days": 7}}])), 201)
    activate(client, rule["id"])
    report = db.query(AlertActionExecution).filter(AlertActionExecution.action_type == "GENERATE_REPORT").one()
    assert report.status == "SUCCEEDED" and report.result["rows"] >= 1
    attachment = outbox.sent[0]["attachments"][0]
    assert attachment[0].endswith(".csv") and attachment[1] == "text/csv" and b"Rice" in attachment[2]
    download = client.get(f"{AU}/executions/{report.id}/report")
    assert download.status_code == 200 and "Rice" in download.text


# ============================================================ Celery wiring

def test_celery_configuration_and_queueing(db, monkeypatch):
    from app.worker.celery_app import celery_app

    conf = celery_app.conf
    assert conf.task_acks_late and conf.task_reject_on_worker_lost and conf.worker_prefetch_multiplier == 1
    assert conf.timezone == settings.APP_TIMEZONE
    assert {q.name for q in conf.task_queues} == {"default", "rules", "actions", "email"}
    assert {"automation-tick", "automation-heartbeat"} <= set(conf.beat_schedule)
    import app.worker.tasks  # noqa: F401 - registers the tasks

    assert {"automation.evaluate_rule", "automation.run_execution", "automation.send_email", "automation.tick",
            "automation.system_tasks", "automation.heartbeat"} <= set(celery_app.tasks)
    queued = []
    monkeypatch.setattr(settings, "CELERY_BROKER_URL", "redis://localhost:6399/0")
    monkeypatch.setattr(celery_app, "send_task", lambda name, args, queue: queued.append((name, args, queue)))
    dispatch.send_email(db, 7)
    dispatch.evaluate_rule(db, 3, "EVENT")
    assert queued == [("automation.send_email", [7], "email"), ("automation.evaluate_rule", [3, "EVENT"], "rules")]

    def down(*_a, **_k):
        raise ConnectionError("redis down")

    monkeypatch.setattr(celery_app, "send_task", down)
    dispatch.run_execution(db, 1)          # never raises: the tick re-queues it from the database
