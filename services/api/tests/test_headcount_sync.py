"""Automatic headcount from the campus headcount API (5 Dec 2026): today's
four sessions are fetched, saved as the expected students of each session's
meal record, never duplicated, and never written over a person's data."""

from datetime import datetime, timedelta, timezone

import httpx
import pytest

from app.core.clock import campus_today
from app.models import AuditLog
from app.models.meals import MealRecord
from app.models.platform import CampusIntegration, ErpHeadcountImport, ErpSyncRun
from app.services import erp_headcount as erp

from tests.test_operational_authority import act_as, client, db, world  # noqa: F401
from tests.test_simple_ops import ok

H = "/api/headcount-sync"
COUNTS = {"Breakfast": 431, "Lunch": 452, "Snacks": 409, "Dinner": 437}


def payload(day=None, counts=None, extra=()):
    day = (day or campus_today()).isoformat()
    data = [{"date": day, "meal_session": s, "headcount": c} for s, c in (counts or COUNTS).items()]
    return {"campus": "ZAITOON-PAYYANUR", "normal_daily_headcount": 450, "data": data + list(extra)}


@pytest.fixture
def api(monkeypatch):
    """The headcount API, served through httpx's mock transport (the real
    Transport, URL, parameters and headers are used)."""
    state = {"answer": payload(), "status": 200, "calls": []}

    def handler(request):
        state["calls"].append(request)
        if state["status"] != 200:
            return httpx.Response(state["status"])
        return httpx.Response(200, json=state["answer"])

    real = erp.fetch_headcounts

    def fetch(transport, date_from, date_to):
        transport.client_factory = lambda **kw: httpx.Client(transport=httpx.MockTransport(handler), **kw)
        transport.sleep = lambda s: None
        return real(transport, date_from, date_to)

    monkeypatch.setattr(erp, "fetch_headcounts", fetch)
    return state


def connect(db, campus_id, enabled=True):
    row = CampusIntegration(campus_id=campus_id, kind=erp.KIND, is_enabled=enabled,
                            base_url="http://host.docker.internal:5050", timeout_seconds=5, max_retries=1)
    db.add(row)
    db.commit()
    return row


def age_last_sync(db, campus_id, seconds=120):
    row = db.query(CampusIntegration).filter_by(campus_id=campus_id).one()
    row.last_sync_at = datetime.now(timezone.utc) - timedelta(seconds=seconds)
    db.commit()


def records(db, campus_id):
    db.expire_all()
    return {r.meal_session_id: r for r in db.query(MealRecord).filter_by(campus_id=campus_id)
            .filter(MealRecord.status != "CANCELLED")}


def by_label(body):
    return {s["label"]: s for s in body["sessions"]}


def test_not_configured_fetches_nothing_and_says_so(client, db, world, api):
    a = world.a
    act_as(client, a.manager)
    body = ok(client.post(H))
    assert body["synced"] is False and body["skipped_reason"] == "not_configured"
    assert body["integration"]["state"] == "NOT_CONFIGURED" and api["calls"] == []
    assert [s["label"] for s in body["sessions"]] == ["Breakfast", "Lunch", "Snacks", "Dinner"]
    assert all(s["record_id"] is None for s in body["sessions"])
    assert body["campus"]["id"] == a.campus.id and db.query(ErpSyncRun).count() == 0


def test_sync_saves_each_session_once_with_date_campus_and_source(client, db, world, api):
    a = world.a
    connect(db, a.campus.id)
    act_as(client, a.manager)
    body = ok(client.post(H))
    assert body["synced"] is True and len(api["calls"]) == 1
    call = api["calls"][0]
    assert str(call.url).startswith("http://host.docker.internal:5050/api/headcount") and call.url.params["days"] == "1"
    assert "authorization" not in {k.lower() for k in call.headers}           # no token configured: none sent
    sessions = by_label(body)
    assert {k: v["expected_students"] for k, v in sessions.items()} == COUNTS
    assert all(s["source"] == "API" and s["status"] == "OPEN" and s["meal_date"] == campus_today().isoformat()
               for s in sessions.values())
    assert body["campus"]["name"] == a.campus.name
    assert body["last_run"]["status"] == "SUCCEEDED" and body["last_run"]["applied"] == 4
    assert "ZAITOON-PAYYANUR" in body["last_run"]["note"]
    assert body["integration"]["last_sync_at"] and body["integration"]["last_sync_status"] == "SUCCEEDED"
    saved = records(db, a.campus.id)
    assert len(saved) == 4 and all(r.expected_staff == 0 and r.actual_students is None for r in saved.values())
    assert db.query(ErpHeadcountImport).filter_by(campus_id=a.campus.id).count() == 4
    created = db.query(AuditLog).filter_by(campus_id=a.campus.id, entity_type="MEAL_RECORD", action="CREATE").all()
    assert len(created) == 4 and all(c.details["source"] == "ERP_HEADCOUNT" for c in created)


def test_repeated_syncs_never_duplicate_and_are_throttled(client, db, world, api):
    a = world.a
    connect(db, a.campus.id)
    act_as(client, a.manager)
    ok(client.post(H))
    again = ok(client.post(H))                                           # within a minute: nothing fetched
    assert again["synced"] is False and again["skipped_reason"] == "recent" and len(api["calls"]) == 1
    age_last_sync(db, a.campus.id)
    act_as(client, a.admin)
    third = ok(client.post(H))
    assert third["synced"] is True and len(api["calls"]) == 2 and third["last_run"]["applied"] == 0
    assert len(records(db, a.campus.id)) == 4
    assert db.query(ErpHeadcountImport).filter_by(campus_id=a.campus.id).count() == 4
    # A page simply reading the status never fetches.
    assert ok(client.get(H))["sessions"][0]["expected_students"] == COUNTS["Breakfast"] and len(api["calls"]) == 2


def test_an_untouched_imported_count_follows_the_api(client, db, world, api):
    a = world.a
    connect(db, a.campus.id)
    act_as(client, a.manager)
    ok(client.post(H))
    age_last_sync(db, a.campus.id)
    api["answer"] = payload(counts={**COUNTS, "Lunch": 470})
    body = ok(client.post(H))
    assert by_label(body)["Lunch"]["expected_students"] == 470 and by_label(body)["Lunch"]["source"] == "API"
    assert body["last_run"]["applied"] == 1
    update = db.query(AuditLog).filter_by(campus_id=a.campus.id, entity_type="MEAL_RECORD", action="UPDATE").one()
    assert update.details["expected_students"] == {"before": 452, "after": 470}


def test_a_persons_data_is_never_overwritten(client, db, world, api):
    a = world.a
    act_as(client, a.manager)
    # Lunch entered by hand before the API was connected.
    ok(client.post("/api/meal-records", json={"meal_date": campus_today().isoformat(), "meal_session": "LUNCH",
                                              "expected_students": 300, "expected_staff": 10, "expected_guests": 0}), 201)
    connect(db, a.campus.id)
    body = ok(client.post(H))
    assert by_label(body)["Lunch"]["expected_students"] == 300 and by_label(body)["Lunch"]["source"] == "MANUAL"
    assert body["last_run"]["applied"] == 3 and "1 kept as entered by a person" in body["last_run"]["note"]

    saved = {r.meal_session_id: r for r in records(db, a.campus.id).values()}
    labels = {s["label"]: s["record_id"] for s in body["sessions"]}
    breakfast, snacks, dinner = (db.get(MealRecord, labels[k]) for k in ("Breakfast", "Snacks", "Dinner"))
    breakfast.expected_students = 400                                    # corrected by a person
    snacks.actual_students, snacks.actual_staff, snacks.actual_guests = 395, 5, 0   # counted
    dinner.status, dinner.cancelled_at, dinner.cancellation_reason = "CANCELLED", datetime.now(timezone.utc), "No dinner"
    dinner.cancelled_by = a.manager.id
    db.commit()
    assert len(saved) == 4

    age_last_sync(db, a.campus.id)
    api["answer"] = payload(counts={k: v + 11 for k, v in COUNTS.items()})
    after = by_label(ok(client.post(H)))
    assert after["Breakfast"]["expected_students"] == 400 and after["Breakfast"]["source"] == "EDITED"
    assert after["Lunch"]["expected_students"] == 300 and after["Lunch"]["source"] == "MANUAL"
    assert after["Snacks"]["expected_students"] == COUNTS["Snacks"] and after["Snacks"]["actual_total"] == 400
    assert after["Dinner"]["record_id"] is None                          # the cancelled meal is not re-created
    assert db.query(MealRecord).filter_by(campus_id=a.campus.id).count() == 4


def test_invalid_records_are_skipped_and_failures_change_nothing(client, db, world, api, monkeypatch):
    a = world.a
    connect(db, a.campus.id)
    act_as(client, a.manager)
    api["answer"] = payload(counts={"Breakfast": 431}, extra=[
        {"date": campus_today().isoformat(), "meal_session": "Supper", "headcount": 10},
        {"date": "not-a-date", "meal_session": "Lunch", "headcount": 10},
        {"date": campus_today().isoformat(), "meal_session": "Lunch", "headcount": -5},
        {"date": campus_today().isoformat(), "meal_session": "Dinner", "headcount": "many"},
        {"date": (campus_today() - timedelta(days=3)).isoformat(), "meal_session": "Lunch", "headcount": 400}])
    body = ok(client.post(H))
    assert body["last_run"]["applied"] == 1 and "4 invalid record(s) skipped" in body["last_run"]["note"]
    assert len(records(db, a.campus.id)) == 1                            # only today's Breakfast; other days ignored

    monkeypatch.setattr(erp.settings, "ERP_HEADCOUNT_API_TOKEN", "secret-headcount-token")
    for answer, status, message in (({"oops": 1}, 200, "unexpected format"), (payload(), 500, "HTTP 500"),
                                    (payload(), 401, "refused")):
        age_last_sync(db, a.campus.id)
        api["answer"], api["status"] = answer, status
        failed = ok(client.post(H))
        assert failed["last_run"]["status"] == "FAILED" and message in failed["last_run"]["error"]
        assert failed["integration"]["last_sync_status"] == "FAILED"
        assert "secret-headcount-token" not in str(failed)
    assert api["calls"][-1].headers["authorization"] == "Bearer secret-headcount-token"
    assert len(records(db, a.campus.id)) == 1


def test_campus_isolation_and_roles(client, db, world, api):
    a, b = world.a, world.b
    connect(db, a.campus.id)
    act_as(client, a.manager)
    ok(client.post(H))
    act_as(client, b.admin)
    other = ok(client.post(H))
    assert other["campus"]["id"] == b.campus.id and other["skipped_reason"] == "not_configured"
    assert all(s["record_id"] is None for s in other["sessions"]) and records(db, b.campus.id) == {}
    assert db.query(ErpHeadcountImport).filter_by(campus_id=b.campus.id).count() == 0
    act_as(client, a.staff)
    assert client.get(H).status_code == 403 and client.post(H).status_code == 403
    assert len(records(db, a.campus.id)) == 4


def test_disabled_integration_fetches_nothing(client, db, world, api):
    a = world.a
    connect(db, a.campus.id, enabled=False)
    act_as(client, a.admin)
    body = ok(client.post(H))
    assert body["integration"]["state"] == "DISABLED" and body["synced"] is False and api["calls"] == []


def test_validate_maps_sessions_and_dates():
    today = campus_today()
    batch = erp.validate(payload(extra=[{"date": today.isoformat(), "meal_session": "snack", "headcount": 1}]), today, today)
    assert [(r.session, r.count) for r in batch.records][:4] == [("BREAKFAST", 431), ("LUNCH", 452), ("SNACKS", 409), ("DINNER", 437)]
    assert batch.records[0].external_key == f"{today.isoformat()}|BREAKFAST" and batch.campus_label == "ZAITOON-PAYYANUR"
    with pytest.raises(erp.TransportError):
        erp.validate([1, 2], today, today)


def test_admin_erp_page_reports_this_campus_connection(client, db, world, api):
    a, b = world.a, world.b
    act_as(client, a.admin)
    assert ok(client.get("/api/operations/admin/erp"))["connected"] is False
    connect(db, a.campus.id)
    act_as(client, a.manager)
    ok(client.post(H))
    act_as(client, a.admin)
    status = ok(client.get("/api/operations/admin/erp"))
    assert status["connected"] is True and status["provider"] == "HEADCOUNT_API" and status["last_sync_status"] == "SUCCEEDED"
    assert "host.docker.internal" not in str(status)                     # the URL is the Super Admin's, not shown here
    act_as(client, b.admin)
    assert ok(client.get("/api/operations/admin/erp"))["connected"] is False
