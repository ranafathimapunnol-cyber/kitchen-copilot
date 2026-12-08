"""Additional email recipients on an EMAIL action (owner request 6 Dec 2026).

Addresses typed on the rule receive the alert email beside selected users
and roles; they need no account and get no permissions. SMTP is mocked by
the `outbox` fixture: nothing is sent anywhere.
"""

import pytest

from app.models.automation import AlertRuleVersion, EmailDelivery
from app.models.user import User
from app.services.automation import actions as action_service

from tests.test_automation import AU, activate, kitchen_day, outbox, waste_rule  # noqa: F401
from tests.test_operational_authority import act_as, client, db, grant, world  # noqa: F401
from tests.test_simple_ops import ok


def email_rule(a, recipients=None, emails=None, **over):
    action = {"type": "EMAIL", "recipients": recipients if recipients is not None else {}}
    if emails is not None:
        action["emails"] = emails
    return waste_rule(a, actions=[action], **over)


def email_action(rule):
    return next(x for x in rule["actions"] if x["type"] == "EMAIL")


# ============================================================ validation (pure)

def test_addresses_are_trimmed_lowercased_and_checked():
    assert action_service.validate_emails(" Manager@Example.com , supervisor@example.com,") == \
        ["manager@example.com", "supervisor@example.com"]
    assert action_service.validate_emails(["a@x.io"]) == ["a@x.io"]
    assert action_service.validate_emails(None) == [] == action_service.validate_emails([])
    for bad in ("x", "a@b", "a b@x.com", "a@@x.com", "a..b@x.com", ".a@x.com", "<a@x.com>", "a@x.com\nBcc: b@y.com"):
        with pytest.raises(action_service.ActionConfigError, match="not a valid email"):
            action_service.validate_emails([bad])
    with pytest.raises(action_service.ActionConfigError, match="more than once"):
        action_service.validate_emails(["Chef@x.com", "chef@X.com"])
    with pytest.raises(action_service.ActionConfigError, match="at most"):
        action_service.validate_emails([f"p{n}@x.com" for n in range(action_service.MAX_EXTRA_EMAILS + 1)])
    with pytest.raises(action_service.ActionConfigError):
        action_service.validate_emails([42])


# ============================================================ saving, editing, history

def test_create_with_one_or_several_addresses_and_edit_or_remove_them(client, db, world, outbox):
    a = world.a
    act_as(client, a.manager)
    one = ok(client.post(f"{AU}/rules", json=email_rule(a, emails=["Owner@Example.com"])), 201)
    assert email_action(one)["emails"] == ["owner@example.com"] and email_action(one)["recipients"] == \
        {"users": [], "roles": []}
    several = ok(client.post(f"{AU}/rules", json=email_rule(
        a, {"roles": ["KITCHEN_MANAGER"]}, "manager@example.com, supervisor@example.com")), 201)
    assert email_action(several)["emails"] == ["manager@example.com", "supervisor@example.com"]
    assert ok(client.get(f"{AU}/rules/{several['id']}"))["actions"][0]["emails"] == \
        ["manager@example.com", "supervisor@example.com"]

    # Edit: replace the list, then remove every address.
    edited = ok(client.put(f"{AU}/rules/{several['id']}", json=email_rule(
        a, {"roles": ["KITCHEN_MANAGER"]}, ["supervisor@example.com", "auditor@example.com"])))
    assert email_action(edited)["emails"] == ["supervisor@example.com", "auditor@example.com"]
    cleared = ok(client.put(f"{AU}/rules/{several['id']}", json=email_rule(a, {"roles": ["KITCHEN_MANAGER"]}, [])))
    assert "emails" not in email_action(cleared) and cleared["version"] == 3

    # Version history keeps each list.
    snaps = {v.version: v.snapshot for v in db.query(AlertRuleVersion).filter(AlertRuleVersion.rule_id == several["id"])}
    assert [x.get("emails") for x in (snaps[1]["actions"][0], snaps[2]["actions"][0], snaps[3]["actions"][0])] == \
        [["manager@example.com", "supervisor@example.com"], ["supervisor@example.com", "auditor@example.com"], None]

    # Nothing is created as a user and nobody is emailed by saving.
    assert db.query(User).filter(User.email.like("%@example.com")).count() == 0
    assert outbox.sent == [] and db.query(EmailDelivery).count() == 0
    assert one["is_enabled"] is False and several["is_enabled"] is False


def test_invalid_duplicate_or_missing_addresses_are_refused(client, db, world, outbox):
    a = world.a
    act_as(client, a.manager)
    bad = client.post(f"{AU}/rules", json=email_rule(a, emails=["not-an-email"]))
    assert bad.status_code == 422 and "not a valid email" in bad.json()["detail"]
    dup = client.post(f"{AU}/rules", json=email_rule(a, emails=["A@x.com", "a@X.com"]))
    assert dup.status_code == 422 and "more than once" in dup.json()["detail"]
    empty = client.post(f"{AU}/rules", json=email_rule(a, emails=[]))
    assert empty.status_code == 422 and "email address" in empty.json()["detail"]
    # Addresses belong to email actions only; in-app recipients are unchanged.
    in_app = client.post(f"{AU}/rules", json=waste_rule(a, actions=[{"type": "IN_APP", "recipients": {},
                                                                       "emails": ["x@y.com"]}]))
    assert in_app.status_code == 422


def test_duplicate_keeps_addresses_and_starts_inactive(client, db, world, outbox):
    a = world.a
    act_as(client, a.manager)
    rule = ok(client.post(f"{AU}/rules", json=email_rule(a, {"roles": ["KITCHEN_MANAGER"]}, ["chef@example.com"])), 201)
    copy = ok(client.post(f"{AU}/rules/{rule['id']}/duplicate"), 201)
    assert copy["is_enabled"] is False and email_action(copy)["emails"] == ["chef@example.com"]
    assert outbox.sent == []


def test_rules_without_addresses_behave_as_before(client, db, world, outbox):
    a = world.a
    act_as(client, a.manager)
    rule = ok(client.post(f"{AU}/rules", json=email_rule(a, {"roles": ["KITCHEN_MANAGER"]})), 201)
    assert "emails" not in email_action(rule)
    preview = ok(client.post(f"{AU}/rules/{rule['id']}/preview"))
    assert preview["actions"][0]["emails"] == []
    assert action_service.recovery_config(db.get(action_service.AlertRule, rule["id"])) == \
        {"recipients": {"users": [], "roles": ["KITCHEN_MANAGER"]}, "channels": ["EMAIL"]}


def test_other_campuses_cannot_see_or_change_the_addresses(client, db, world, outbox):
    a, b = world.a, world.b
    act_as(client, a.manager)
    rule = ok(client.post(f"{AU}/rules", json=email_rule(a, emails=["chef@example.com"])), 201)
    act_as(client, b.admin)
    assert client.get(f"{AU}/rules/{rule['id']}").status_code == 404
    assert "chef@example.com" not in str(ok(client.get(f"{AU}/rules")))
    assert client.put(f"{AU}/rules/{rule['id']}", json=email_rule(b, emails=["x@example.com"])).status_code == 404
    assert client.post(f"{AU}/rules/{rule['id']}/duplicate").status_code == 404
    # Staff without rule permission cannot add addresses either.
    act_as(client, a.staff)
    assert client.post(f"{AU}/rules", json=email_rule(a, emails=["x@example.com"])).status_code == 403


# ============================================================ delivery payloads (SMTP mocked)

def test_users_kitchen_managers_and_addresses_are_combined_without_duplicates(client, db, world, outbox):
    """Payload generation only: the outbox fixture replaces SMTP."""
    a = world.a
    act_as(client, a.manager)
    kitchen_day(client, a)
    manager_email = a.manager.email
    body = email_rule(a, {"users": [a.admin.id], "roles": ["KITCHEN_MANAGER"]},
                      ["outside@example.com", manager_email.upper()])      # the KM's own address, other case
    rule = ok(client.post(f"{AU}/rules", json=body), 201)
    preview = ok(client.post(f"{AU}/rules/{rule['id']}/preview"))
    assert {r["id"] for r in preview["actions"][0]["recipients"]} == {a.admin.id, a.manager.id}
    assert preview["actions"][0]["emails"] == ["outside@example.com"]
    assert outbox.sent == [] and db.query(EmailDelivery).count() == 0          # preview queues nothing

    activate(client, rule["id"])
    deliveries = db.query(EmailDelivery).order_by(EmailDelivery.id).all()
    assert sorted(d.recipient_email for d in deliveries) == sorted([a.admin.email, manager_email, "outside@example.com"])
    external = next(d for d in deliveries if d.recipient_email == "outside@example.com")
    assert external.recipient_user_id is None and external.campus_id == a.manager.campus_id
    assert external.subject == "[HIGH] Food Waste Alert – Campus A" and "outside@example.com" in external.text_body
    assert len({d.idempotency_key for d in deliveries}) == 3
    assert sorted(m["to"] for m in outbox.sent) == sorted(d.recipient_email for d in deliveries)
    # The address got no account.
    assert db.query(User).filter(User.email == "outside@example.com").count() == 0


def test_addresses_alone_are_enough_and_hear_the_recovery(client, db, world, outbox):
    a = world.a
    act_as(client, a.manager)
    kitchen_day(client, a)
    rule = ok(client.post(f"{AU}/rules", json=email_rule(a, emails=["outside@example.com"], notify_recovery=True)), 201)
    activate(client, rule["id"])
    assert [m["to"] for m in outbox.sent] == ["outside@example.com"]
    config = action_service.recovery_config(db.get(action_service.AlertRule, rule["id"]))
    assert config["emails"] == ["outside@example.com"] and config["channels"] == ["EMAIL"]
