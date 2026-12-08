"""Organisations (7 Dec 2026): inviting Organisation Admins by a single-use,
expiring setup link (no email, no default password), managing them, and the
organisation logo and cover photo, with organisation isolation throughout."""

import pytest

from app.core.config import settings
from app.core.security import is_password_usable
from app.models import Organization, User
from app.models.platform import PlatformAuditLog
from app.models.user import UserRole
from app.services import campus_media

from tests.test_campus_media import files, image_bytes, storage_dir  # noqa: F401
from tests.test_operational_authority import PASSWORD_HASH, act_as, client, db, world  # noqa: F401
from tests.test_platform import P, PASSWORD, _org_with_owner, ok, platform_as, root  # noqa: F401

NEW_PASSWORD = "Test-Only-Password-123!"


def token_of(invite: dict) -> str:
    assert invite["path"].startswith("/set-password#token=")
    return invite["path"].split("#token=", 1)[1]


def set_password(client, token):
    client.cookies.clear()
    client.headers.update({settings.CSRF_HEADER_NAME: client.get("/api/auth/csrf").json()["csrf_token"]})
    return client.post("/api/auth/password/setup", json={"token": token, "new_password": NEW_PASSWORD,
                                                          "confirm_password": NEW_PASSWORD})


def org_login(client, email, portal="organisation", password=NEW_PASSWORD):
    client.cookies.clear()
    client.headers.update({settings.CSRF_HEADER_NAME: client.get("/api/auth/csrf").json()["csrf_token"]})
    return client.post(f"{P}/auth/login", json={"email": email, "password": password, "portal": portal})


def test_create_an_organisation_with_its_admin_and_the_admin_sets_their_own_password(client, db, world, root, sent_emails):
    platform_as(client, root)
    created = ok(client.post(f"{P}/organizations", json={
        "name": "Hill Schools", "code": "hill", "admin": {"full_name": "Asha Admin", "email": "ASHA@test.com"}}), 201)
    assert created["code"] == "HILL" and created["admin_count"] == 1 and created["campus_count"] == 0
    invite = created["invite"]
    assert invite["delivery"] == "link" and invite["expires_at"] and invite["admin"]["password_set"] is False
    admin = db.query(User).filter(User.email == "asha@test.com").one()
    assert (admin.role, admin.organization_id, admin.campus_id) == (UserRole.SUPER_ADMIN, created["id"], None)
    assert not is_password_usable(admin.password_hash)                   # no default password
    # The link and token are never written to the audit log.
    token = token_of(invite)
    assert sent_emails == []                                              # "link" delivery: no email at all
    assert all(token not in str(a.details) for a in db.query(PlatformAuditLog))
    assert db.query(PlatformAuditLog).filter(PlatformAuditLog.action == "INVITE_ORG_ADMIN").one().details["delivery"] == "link"

    done = set_password(client, token)
    assert done.status_code == 200 and done.json()["sign_in_path"] == "/organisation/login"
    assert set_password(client, token).status_code == 400                 # single use
    assert ok(org_login(client, "asha@test.com"))["organization_id"] == created["id"]
    listed = ok(client.get(f"{P}/organizations"))["items"]
    assert [o["id"] for o in listed] == [created["id"]]
    assert org_login(client, "asha@test.com", "platform").status_code == 403


def test_duplicates_and_role_changes_are_refused_and_nothing_half_saved(client, db, world, root):
    platform_as(client, root)
    for email in (world.a.admin.email, world.a.staff.email, "root@test.com"):
        response = client.post(f"{P}/organizations", json={"name": f"Org {email}", "code": f"O{abs(hash(email)) % 999}",
                                                            "admin": {"full_name": "Someone", "email": email}})
        assert response.status_code == 409 and "already belongs" in response.json()["detail"]
    assert db.query(Organization).count() == 0                            # the organisation was not kept either
    assert db.get(User, world.a.admin.id).role == UserRole.ADMIN           # no role was changed
    org = ok(client.post(f"{P}/organizations", json={"name": "Hill", "code": "HILL"}), 201)
    ok(client.post(f"{P}/organizations/{org['id']}/admins", json={"full_name": "First", "email": "first@test.com"}), 201)
    again = client.post(f"{P}/organizations/{org['id']}/admins", json={"full_name": "First", "email": "FIRST@test.com"})
    assert again.status_code == 409


def test_a_new_link_revokes_the_old_one_and_set_up_accounts_get_no_new_link(client, db, world, root):
    platform_as(client, root)
    org = ok(client.post(f"{P}/organizations", json={"name": "Hill", "code": "HILL"}), 201)
    first = ok(client.post(f"{P}/organizations/{org['id']}/admins", json={"full_name": "Asha", "email": "asha@test.com"}), 201)
    admin_id = first["admin"]["id"]
    second = ok(client.post(f"{P}/organizations/{org['id']}/admins/{admin_id}/invite"))
    assert set_password(client, token_of(first)).status_code == 400       # the earlier link stopped working
    assert set_password(client, token_of(second)).status_code == 200
    platform_as(client, root)
    assert client.post(f"{P}/organizations/{org['id']}/admins/{admin_id}/invite").status_code == 409


def test_deactivating_an_organisation_admin_signs_them_out(client, db, world, root):
    org, owner = _org_with_owner(db, world)
    platform_as(client, owner)
    assert client.get(f"{P}/auth/me").status_code == 200
    platform_as(client, root)
    rows = ok(client.get(f"{P}/organizations/{org.id}/admins"))["items"]
    assert [r["email"] for r in rows] == ["hill@test.com"] and rows[0]["password_set"] is True
    ok(client.post(f"{P}/organizations/{org.id}/admins/{owner.id}/deactivate"))
    assert ok(client.get(f"{P}/organizations"))["items"][0]["admin_count"] == 0
    platform_as(client, owner)
    assert client.get(f"{P}/auth/me").status_code == 401
    platform_as(client, root)
    ok(client.post(f"{P}/organizations/{org.id}/admins/{owner.id}/activate"))
    # Only accounts of this organisation are managed here.
    assert client.post(f"{P}/organizations/{org.id}/admins/{world.a.admin.id}/deactivate").status_code == 404


def test_organisation_admins_cannot_invite_manage_or_rebrand(client, db, world, root, storage_dir):
    org, owner = _org_with_owner(db, world)
    other = Organization(name="Valley", code="VAL")
    db.add(other)
    db.commit()
    platform_as(client, owner)
    assert client.post(f"{P}/organizations/{org.id}/admins", json={"full_name": "X Y", "email": "x@test.com"}).status_code == 403
    assert client.post(f"{P}/organizations/{org.id}/admins/{owner.id}/deactivate").status_code == 403
    assert client.post(f"{P}/organizations/{org.id}/admins/{owner.id}/invite").status_code == 403
    assert client.put(f"{P}/organizations/{org.id}/media/logo",
                      files={"file": ("l.png", image_bytes(), "image/png")}).status_code == 403
    assert client.get(f"{P}/organizations/{other.id}/admins").status_code == 404
    assert client.get(f"{P}/organizations/{other.id}/media/logo").status_code == 404
    assert files(storage_dir) == []


def test_organisation_logo_and_cover_are_reencoded_isolated_replaced_and_removed(client, db, world, root, storage_dir):
    org, owner = _org_with_owner(db, world)
    other_org, other_owner = _org_with_owner(db, world, code="VALE")
    platform_as(client, root)
    info = ok(client.put(f"{P}/organizations/{org.id}/media/logo",
                         files={"file": ("l.png", image_bytes(size=(1200, 900), exif_gps=False), "image/png")}))
    assert info["available"] and info["logo"] and info["photo"] is None
    ok(client.put(f"{P}/organizations/{org.id}/media/photo",
                  files={"file": ("c.jpg", image_bytes("JPEG", (2400, 1200), "RGB", exif_gps=True), "image/jpeg")}))
    served = client.get(f"{P}/organizations/{org.id}/media/photo")
    assert served.status_code == 200 and served.headers["content-type"] == "image/jpeg"
    assert b"SecretCamera" not in served.content                         # metadata removed
    from io import BytesIO

    from PIL import Image
    assert max(Image.open(BytesIO(served.content)).size) == 1600          # resized
    assert ok(client.get(f"{P}/organizations"))["items"][0]["media"]["logo"] == info["logo"]

    # Its Organisation Admin sees it; another organisation's admin does not.
    platform_as(client, owner)
    assert client.get(f"{P}/organizations/{org.id}/media/logo").status_code == 200
    platform_as(client, other_owner)
    assert client.get(f"{P}/organizations/{org.id}/media/logo").status_code == 404
    # A campus user gets nothing from the platform.
    client.cookies.clear()
    act_as(client, world.a.admin)
    assert client.get(f"{P}/organizations/{org.id}/media/logo").status_code == 401

    platform_as(client, root)
    bad = client.put(f"{P}/organizations/{org.id}/media/logo", files={"file": ("x.svg", b"<svg/>", "image/svg+xml")})
    assert bad.status_code == 422
    big = client.put(f"{P}/organizations/{org.id}/media/logo",
                     files={"file": ("x.jpg", b"\xff\xd8\xff" + b"\x00" * (5 * 1024 * 1024), "image/jpeg")})
    assert big.status_code == 422 and "5 MB" in big.json()["detail"]
    replaced = ok(client.put(f"{P}/organizations/{org.id}/media/logo", files={"file": ("l.png", image_bytes(), "image/png")}))
    assert replaced["logo"] != info["logo"] and len(files(storage_dir)) == 2   # old logo file removed
    ok(client.delete(f"{P}/organizations/{org.id}/media/logo"))
    ok(client.delete(f"{P}/organizations/{org.id}/media/photo"))
    assert files(storage_dir) == []
    assert client.delete(f"{P}/organizations/{org.id}/media/logo").status_code == 404
    assert other_org.id != org.id


def test_before_the_migration_organisations_still_work_without_images(client, db, world, root, monkeypatch):
    monkeypatch.setattr(campus_media, "org_media_ready", lambda db: False)
    platform_as(client, root)
    created = ok(client.post(f"{P}/organizations", json={"name": "Hill", "code": "HILL"}), 201)
    assert created["media"] == {"logo": None, "photo": None, "available": False}
    response = client.put(f"{P}/organizations/{created['id']}/media/logo", files={"file": ("l.png", image_bytes(), "image/png")})
    assert response.status_code == 503 and "b8e2d4f6a1c3" in response.json()["detail"]


def test_email_delivery_sends_the_link_instead_of_returning_it(client, db, world, root, monkeypatch):
    from app.core import email as email_transport

    sent = []
    monkeypatch.setattr(settings, "ORG_ADMIN_INVITE_DELIVERY", "email")  # still mocked: nothing leaves the test
    monkeypatch.setattr(settings, "FRONTEND_BASE_URL", "http://localhost:3000")
    monkeypatch.setattr(email_transport, "send_email", lambda to, subject, text, html: sent.append((to, text)))
    platform_as(client, root)
    org = ok(client.post(f"{P}/organizations", json={"name": "Hill", "code": "HILL"}), 201)
    invite = ok(client.post(f"{P}/organizations/{org['id']}/admins", json={"full_name": "Asha", "email": "asha@test.com"}), 201)
    assert invite["delivery"] == "email" and "path" not in invite and "link" not in invite
    assert len(sent) == 1 and sent[0][0] == "asha@test.com" and "/set-password#token=" in sent[0][1]


@pytest.fixture(autouse=True)
def sent_emails(monkeypatch):
    """No test here reaches a mail server: every email is captured. Only the
    existing "password set" confirmation is expected; an invitation in
    "link" delivery sends nothing."""
    from app.core import email as email_transport

    sent = []
    monkeypatch.setattr(email_transport, "send_email", lambda to, subject, *_a, **_k: sent.append((to, subject)))
    return sent
