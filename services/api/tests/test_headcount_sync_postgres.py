"""Headcount sync on PostgreSQL (5 Dec 2026): several people opening the
Headcount page at the same moment save each session exactly once."""

import httpx

from app.core.clock import campus_today
from app.models.meals import MealRecord
from app.models.platform import CampusIntegration, ErpHeadcountImport
from app.services import erp_headcount as erp

from tests.test_concurrency_postgres import pg_world  # noqa: F401 (fixture)
from tests.test_stock_ledger_postgres import engine_factory, parallel_clients, race  # noqa: F401 (fixtures)


def test_simultaneous_syncs_save_each_session_once(db, pg_world, parallel_clients, monkeypatch):  # noqa: F811
    w = pg_world
    db.add(CampusIntegration(campus_id=w["campus_id"], kind=erp.KIND, is_enabled=True,
                             base_url="http://host.docker.internal:5050", timeout_seconds=5, max_retries=0))
    db.commit()
    day = campus_today().isoformat()
    answer = {"campus": "TEST", "data": [{"date": day, "meal_session": s, "headcount": 400 + i}
                                         for i, s in enumerate(("Breakfast", "Lunch", "Snacks", "Dinner"))]}
    real = erp.fetch_headcounts

    def fetch(transport, date_from, date_to):
        transport.client_factory = lambda **kw: httpx.Client(
            transport=httpx.MockTransport(lambda request: httpx.Response(200, json=answer)), **kw)
        return real(transport, date_from, date_to)

    monkeypatch.setattr(erp, "fetch_headcounts", fetch)

    statuses = race(parallel_clients, [lambda c: c.post("/api/headcount-sync")] * 4)

    assert statuses == [200, 200, 200, 200], statuses
    db.expire_all()
    rows = db.query(MealRecord).filter_by(campus_id=w["campus_id"]).all()
    assert sorted(r.expected_students for r in rows) == [400, 401, 402, 403]
    assert db.query(ErpHeadcountImport).filter_by(campus_id=w["campus_id"]).count() == 4
