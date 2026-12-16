"""Custom roles (Pro) and the sales rep role on Starter: creating roles from the grantable permissions only, giving
one to a member (their permissions follow it in every application they can open, and the app shows them), an
own-records role limiting visibility like sales reps, deleting a role (members fall back to the base role), and the
plan rules (custom roles need Pro; sales reps are on every plan)."""
import pytest

from app.core.database import SessionLocal
from app.models import OrganizationMember
from tests.conftest import invite_and_join, make_pro


@pytest.fixture
def org(owner):
    a = owner
    a.o = f"/organizations/{a.org['id']}"
    a.app_id = a.app["id"]
    return a


def _member_id(a, email: str) -> str:
    items = a.get(f"{a.o}/members").json()["items"]
    return next(m["id"] for m in items if m["user"]["email"] == email)


def _app_perms(api, app_id: str) -> set[str]:
    r = api.get(f"/applications/{app_id}")
    assert r.status_code == 200, r.text
    return set(r.json()["permissions"])


def test_custom_role_permissions_follow_the_member(org):
    a = org
    cat = a.get(f"{a.o}/custom-roles").json()
    keys = {p["key"] for g in cat["catalog"] for p in g["permissions"]}
    assert "crm.write" in keys and "members.invite" not in keys and "billing.manage" not in keys
    covers = {p["key"]: p["covers"] for g in cat["catalog"] for p in g["permissions"]}
    # Each module's "view" permission names the screens it opens.
    assert "WhatsApp inbox" in covers["whatsapp.read"] and "AI receptionist" in covers["voice.read"]
    assert "Facebook & Instagram lead ads" in covers["lead_sources.read"]
    assert "Quotes & payment links" in covers["quotes.read"] and "Lead Orbit Meet" in covers["bookings.read"]
    bad = a.post(f"{a.o}/custom-roles", json={"name": "Sneaky", "permissions": ["crm.read", "members.invite"]})
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "INVALID_PERMISSION"
    assert a.post(f"{a.o}/custom-roles", json={"name": "Viewer", "permissions": ["crm.read"]}).status_code == 409

    r = a.post(f"{a.o}/custom-roles", json={"name": "Telecaller lead", "permissions": ["crm.write", "forms.read"]})
    assert r.status_code == 201, r.text
    role = r.json()
    assert set(role["permissions"]) == {"crm.read", "crm.write", "forms.read"}  # writing implies reading
    # Roles saved before the module split get the module permissions on top (app.core.permissions.MODULE_SPLIT);
    # a new role gets exactly what was ticked.

    m = invite_and_join(a, "tara@example.com", "viewer", [a.app_id])
    assert "crm.write" not in _app_perms(m, a.app_id)
    mid = _member_id(a, "tara@example.com")
    r = a.patch(f"{a.o}/members/{mid}", json={"custom_role_id": role["id"]})
    assert r.status_code == 200, r.text
    assert r.json()["role_label"] == "Telecaller lead" and r.json()["custom_role"]["id"] == role["id"]
    perms = _app_perms(m, a.app_id)
    assert {"crm.write", "forms.read", "app.read"} <= perms and "campaigns.read" not in perms
    # They can work deals now, and still can't open campaigns.
    deal = m.post(f"/apps/{a.app_id}/crm/deals", json={"title": "Clinic upgrade"})
    assert deal.status_code == 201, deal.text
    assert m.get(f"/apps/{a.app_id}/email/campaigns").status_code == 403
    assert a.get(f"{a.o}/custom-roles").json()["items"][0]["members"] == 1

    # Editing the role changes what they can do at once.
    a.patch(f"{a.o}/custom-roles/{role['id']}", json={"permissions": ["crm.read", "campaigns.read"]})
    perms = _app_perms(m, a.app_id)
    assert "campaigns.read" in perms and "crm.write" not in perms

    # Deleting it puts them back on their base role.
    assert a.delete(f"{a.o}/custom-roles/{role['id']}").status_code == 204
    assert "campaigns.read" in _app_perms(m, a.app_id)  # viewers read campaigns
    assert "crm.write" not in _app_perms(m, a.app_id)
    with SessionLocal() as db:
        om = db.get(OrganizationMember, mid)
        assert om.custom_role_id is None and om.role_key == "viewer"


def test_own_records_role_sees_only_its_own_contacts(org):
    a = org
    role = a.post(f"{a.o}/custom-roles", json={"name": "Field rep", "permissions": ["audience.write", "crm.write"],
                                               "own_records": True}).json()
    a.post(f"/apps/{a.app_id}/contacts", json={"first_name": "Owner's", "email": "lead@example.com"})
    m = invite_and_join(a, "rep@example.com", "viewer", [a.app_id])
    a.patch(f"{a.o}/members/{_member_id(a, 'rep@example.com')}", json={"custom_role_id": role["id"]})
    with SessionLocal() as db:
        assert db.get(OrganizationMember, _member_id(a, "rep@example.com")).role_key == "sales_rep"
    assert m.get(f"/apps/{a.app_id}/contacts").json()["total"] == 0  # not theirs
    mine = m.post(f"/apps/{a.app_id}/contacts", json={"first_name": "Mine", "email": "mine@example.com"})
    assert mine.status_code == 201, mine.text
    assert m.get(f"/apps/{a.app_id}/contacts").json()["total"] == 1


def test_only_owners_and_admins_manage_roles(org):
    a = org
    mgr = invite_and_join(a, "mgr@example.com", "application_manager", [a.app_id])
    assert mgr.post(f"{a.o}/custom-roles", json={"name": "X", "permissions": ["crm.read"]}).status_code == 403


@pytest.mark.real_plans
def test_custom_roles_need_pro_and_sales_reps_are_on_starter(org):
    a = org
    r = a.post(f"{a.o}/custom-roles", json={"name": "Lead", "permissions": ["crm.read"]})
    assert r.status_code == 422 and r.json()["error"]["code"] == "PLAN_FEATURE"
    assert a.get(f"{a.o}/custom-roles").json()["available"] is False
    # Sales reps are on every plan now.
    invite_and_join(a, "rep2@example.com", "sales_rep", [a.app_id])
    make_pro(a.org["id"])
    role = a.post(f"{a.o}/custom-roles", json={"name": "Lead", "permissions": ["crm.write"]}).json()
    m = invite_and_join(a, "tara2@example.com", "viewer", [a.app_id])
    a.patch(f"{a.o}/members/{_member_id(a, 'tara2@example.com')}", json={"custom_role_id": role["id"]})
    assert "crm.write" in _app_perms(m, a.app_id)
    # Back on Starter: the custom role stops applying (base role) until Pro returns.
    with SessionLocal() as db:
        from app.services.billing import subscriptions

        subscriptions.get(db, a.org["id"]).plan = "starter"
        db.commit()
    assert "crm.write" not in _app_perms(m, a.app_id)


def test_module_permissions_are_separate(org):
    """Each module has its own permissions: a role for AI calls and bookings can't open quotes, lead sources,
    Prospect finder or email campaigns, and the built-in roles keep everything they had."""
    from app.core.permissions import ROLE_PERMISSIONS, Perm, Role

    a = org
    cat = a.get(f"{a.o}/custom-roles").json()["catalog"]
    groups = {g["group"] for g in cat}
    assert {"WhatsApp", "AI calls", "Bookings and meetings", "Lead sources", "Quotes and payments",
            "Prospect finder", "Cold outreach", "Messenger and Instagram"} <= groups
    implies = {p["key"]: p["implies"] for g in cat for p in g["permissions"]}
    assert implies["outreach.launch"] == ["outreach.read", "outreach.write"]
    assert "crm.read" in implies["quotes.write"]  # quotes live on deals

    r = a.post(f"{a.o}/custom-roles", json={"name": "Call desk", "permissions": ["voice.launch", "bookings.write"]})
    assert r.status_code == 201, r.text
    assert set(r.json()["permissions"]) == {"voice.read", "voice.launch", "bookings.read", "bookings.write"}
    m = invite_and_join(a, "cd@example.com", "viewer", [a.app_id])
    a.patch(f"{a.o}/members/{_member_id(a, 'cd@example.com')}", json={"custom_role_id": r.json()["id"]})
    base = f"/apps/{a.app_id}"
    assert m.get(f"{base}/voice/campaigns").status_code == 200
    assert m.get(f"{base}/bookings/pages").status_code == 200
    assert m.get(f"{base}/email/campaigns").status_code == 403
    assert m.get(f"{base}/lead-sources").status_code == 403
    assert m.get(f"{base}/prospects/searches").status_code == 403
    assert m.get(f"{base}/chat/inbox/items").status_code == 403

    # Built-in roles keep what the shared permissions gave them.
    rep = ROLE_PERMISSIONS[Role.SALES_REP]
    assert {Perm.WHATSAPP_REPLY, Perm.SOCIAL_REPLY, Perm.QUOTES_WRITE} <= rep and Perm.VOICE_READ not in rep
    viewer = ROLE_PERMISSIONS[Role.VIEWER]
    assert {Perm.VOICE_READ, Perm.BOOKINGS_READ, Perm.WHATSAPP_READ} <= viewer and Perm.VOICE_WRITE not in viewer


def test_social_only_role_sees_only_social_in_the_inbox(org, monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "SOCIAL_DMS_ENABLED", True)
    a = org
    r = a.post(f"{a.o}/custom-roles", json={"name": "Social desk", "permissions": ["social.reply"]})
    m = invite_and_join(a, "sd@example.com", "viewer", [a.app_id])
    a.patch(f"{a.o}/members/{_member_id(a, 'sd@example.com')}", json={"custom_role_id": r.json()["id"]})
    base = f"/apps/{a.app_id}/chat/inbox/items"
    res = m.get(base)
    assert res.status_code == 200, res.text
    assert set(res.json()["channel_counts"]) == {"social"}
    assert m.get(base, params={"channel": "chat"}).status_code == 403
    assert m.get(base, params={"channel": "social"}).status_code == 200
