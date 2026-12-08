"""The guarded migrations refuse to run without their exact authorization.

The API container runs "alembic upgrade head" at startup. These guards
prevent unauthorized migrations from being applied to databases with
existing records. All guarded migrations (M1-M12) are tested here.

The CI workflow authorizes them only for its fresh, empty service database
(scripts/ci_migrate.sh).
"""

import importlib.util
from pathlib import Path

import pytest

VERSIONS = Path(__file__).resolve().parents[1] / "migrations" / "versions"
GUARDED = {
    "d5e8f0b2a314": ("d5e8f0b2a314_platform_super_admin.py", "KC_AUTHORIZE_M1"),
    "e2b7c4d9a5f1": ("e2b7c4d9a5f1_campus_logo_and_photo.py", "KC_AUTHORIZE_MIGRATION"),
    "a7d3e9b1c4f2": ("a7d3e9b1c4f2_one_admin_tasks_permissions.py", "KC_AUTHORIZE_MIGRATION"),
    "c3e8a5f1b7d9": ("c3e8a5f1b7d9_simplified_operations.py", "KC_AUTHORIZE_MIGRATION"),
    "d9f1b3a7c5e2": ("d9f1b3a7c5e2_kitchen_operations.py", "KC_AUTHORIZE_MIGRATION"),
    "f6b2d8e4a1c9": ("f6b2d8e4a1c9_alert_notification_permissions.py", "KC_AUTHORIZE_MIGRATION"),
    "a1f5c7e3b9d2": ("a1f5c7e3b9d2_meals_tasks_remove_feedback.py", "KC_AUTHORIZE_MIGRATION"),
    "b2c6d8f0a4e1": ("b2c6d8f0a4e1_task_sources_comments_attachments.py", "KC_AUTHORIZE_MIGRATION"),
    "c8d4f2a6e1b3": ("c8d4f2a6e1b3_inventory_workspace_fields.py", "KC_AUTHORIZE_MIGRATION"),
    "d4a7e1c9b2f5": ("d4a7e1c9b2f5_automation_engine.py", "KC_AUTHORIZE_MIGRATION"),
    "e5f7a9c1b3d6": ("e5f7a9c1b3d6_alert_rule_other_source.py", "KC_AUTHORIZE_MIGRATION"),
    "b8e2d4f6a1c3": ("b8e2d4f6a1c3_organisation_branding.py", "KC_AUTHORIZE_MIGRATION"),
}


def load(revision):
    filename, _var = GUARDED[revision]
    spec = importlib.util.spec_from_file_location(f"migration_{revision}", VERSIONS / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("revision", GUARDED)
def test_guard_names_the_expected_variable(revision):
    module = load(revision)
    assert module.revision == revision
    assert module.AUTHORIZATION_ENV == GUARDED[revision][1]


@pytest.mark.parametrize("revision", GUARDED)
@pytest.mark.parametrize("value", [None, "", "yes", "true", "1", "wrong-revision"])
def test_guard_refuses_missing_or_wrong_authorization(revision, value, monkeypatch):
    module = load(revision)
    monkeypatch.delenv("KC_AUTHORIZE_M1", raising=False)
    monkeypatch.delenv("KC_AUTHORIZE_MIGRATION", raising=False)
    if value is not None:
        monkeypatch.setenv(module.AUTHORIZATION_ENV, value)
    with pytest.raises(RuntimeError, match="is not authorized"):
        module.upgrade()


def test_m2_and_m3_do_not_accept_each_others_authorization(monkeypatch):
    m2, m3 = load("e2b7c4d9a5f1"), load("a7d3e9b1c4f2")
    monkeypatch.setenv("KC_AUTHORIZE_MIGRATION", "a7d3e9b1c4f2")
    with pytest.raises(RuntimeError, match="is not authorized"):
        m2.upgrade()
    monkeypatch.setenv("KC_AUTHORIZE_MIGRATION", "e2b7c4d9a5f1")
    with pytest.raises(RuntimeError, match="is not authorized"):
        m3.upgrade()


def test_m1_is_not_authorized_by_the_shared_variable(monkeypatch):
    m1 = load("d5e8f0b2a314")
    monkeypatch.delenv("KC_AUTHORIZE_M1", raising=False)
    monkeypatch.setenv("KC_AUTHORIZE_MIGRATION", "d5e8f0b2a314")
    with pytest.raises(RuntimeError, match="is not authorized"):
        m1.upgrade()
