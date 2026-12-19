"""Moving a workspace between an agency and its client (docs/AGENCY_MODEL.md 6.5): handing a client over to their
own account, and a business inviting an agency to run one of its workspaces. Nothing of the workspace may be left
behind in the old organization, except its money and history."""
import re
from datetime import timedelta
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from app.core.config import settings
from app.core.database import SessionLocal
from app.models import Application, AuditLog, OrganizationMember
from app.models.billing import WalletHold, WalletTransaction
from app.services.agency import transfers
from app.services.billing import wallet as wl
from app.utils.time import utcnow
from tests.conftest import Api, invite_and_join, mailbox, token_from_last_email
from tests.test_agency import add_client, make_agency

pytestmark = pytest.mark.real_plans


@pytest.fixture(autouse=True)
def _agency_on(monkeypatch):
    monkeypatch.setattr(settings, "AGENCY_ENABLED", True)


def transfer_token(email: str) -> str:
    mails = mailbox(email)
    assert mails, f"no email to {email}"
    m = re.search(r"/transfer/([A-Za-z0-9_\-]+)", mails[-1]["text"])
    assert m, mails[-1]["text"]
    return m.group(1)


def left_behind(application_id: str, organization_id: str) -> dict[str, int]:
    """Rows of the workspace still in the old organization, per table (money and history may stay)."""
    out = {}
    with SessionLocal() as db:
        for t in transfers.scoped_tables():
            if t.name in transfers.STAY:
                continue
            n = db.scalar(select(func.count()).select_from(t).where(t.c.application_id == application_id,
                                                                     t.c.organization_id == organization_id))
            if n:
                out[t.name] = n
    return out


def test_every_workspace_table_is_accounted_for():
    """A new module's table moves automatically; one that must not move has to be listed on purpose."""
    names = {t.name for t in transfers.scoped_tables()}
    assert {"contacts", "crm_deals", "lead_forms", "chat_conversations", "workflows", "bookings"} <= names
    assert transfers.STAY <= names and transfers.DROP <= names
    assert not transfers.STAY & transfers.DROP


def test_hand_a_client_over(owner):
    org = owner.org["id"]
    make_agency(org)
    alpha = add_client(owner, "Alpha", client_contact_email="boss@alpha.example", invite=True)
    boss = Api().register("boss@alpha.example", "Boss",
                          invitation_token=token_from_last_email("boss@alpha.example", "/invite"))
    analyst = invite_and_join(owner, "analyst@example.com", "analyst", [alpha["id"]])
    r = owner.post(f"/apps/{alpha['id']}/contacts", json={"email": "lead@x.example", "first_name": "Lead"})
    assert r.status_code == 201, r.text
    with SessionLocal() as db:
        w = wl.get_wallet(db, org)
        wl.post(db, w, "adjustment", Decimal("5"), description="Test", idempotency_key="t-adj")
        wl.post(db, w, "usage", Decimal("-1"), description="Test usage", idempotency_key="t-usage",
                application_id=alpha["id"])
        db.commit()

    url = f"/organizations/{org}/agency/clients/{alpha['id']}/handover"
    assert owner.get(url).json()["transfer"] is None
    r = owner.post(url, json={"email": "Boss@Alpha.example"})
    assert r.status_code == 201, r.text
    assert owner.get(url).json()["transfer"]["email"] == "boss@alpha.example"
    token = transfer_token("boss@alpha.example")

    # Only the person it was sent to can open it.
    assert analyst.get(f"/transfers/{token}").json()["error"]["code"] == "TRANSFER_WRONG_ACCOUNT"
    pv = boss.get(f"/transfers/{token}").json()
    assert pv["direction"] == "out" and pv["application_name"] == "Alpha" and pv["counts"]["contacts"] == 1
    assert pv["can_create_organization"] is True and pv["targets"] == []

    r = boss.post(f"/transfers/{token}/accept", json={"new_organization_name": "Alpha Pvt Ltd"})
    assert r.status_code == 200, r.text
    new_org = r.json()["organization_id"]
    assert new_org != org

    assert left_behind(alpha["id"], org) == {}
    with SessionLocal() as db:
        app = db.get(Application, alpha["id"])
        assert app.organization_id == new_org and app.kind == "own" and app.client_contact_email is None
        # The client login had only this workspace, so it left the agency; the boss owns the new organization.
        assert db.scalar(select(OrganizationMember.role_key).where(
            OrganizationMember.organization_id == org,
            OrganizationMember.user_id == boss.user["id"])) is None
        assert db.scalar(select(OrganizationMember.role_key).where(
            OrganizationMember.organization_id == new_org,
            OrganizationMember.user_id == boss.user["id"])) == "owner"
        # The agency's money history stays with the agency.
        assert db.scalar(select(func.count(WalletTransaction.id)).where(
            WalletTransaction.application_id == alpha["id"], WalletTransaction.organization_id == new_org)) == 0
        actions = {(a.organization_id, a.action) for a in db.scalars(select(AuditLog).where(
            AuditLog.application_id == alpha["id"], AuditLog.action.like("agency.transfer%")))}
        assert (org, "agency.transfer_out_done") in actions and (new_org, "agency.transfer_out_done") in actions

    # The client has everything; the agency and its staff have nothing.
    contacts = boss.get(f"/apps/{alpha['id']}/contacts").json()
    assert [c["email"] for c in contacts["items"]] == ["lead@x.example"]
    assert owner.get(f"/apps/{alpha['id']}/contacts").status_code in (403, 404)
    assert analyst.get(f"/apps/{alpha['id']}/contacts").status_code in (403, 404)
    assert alpha["id"] not in {c["id"] for c in owner.get(f"/organizations/{org}/agency/clients").json()["clients"]}
    # The link works once.
    assert boss.post(f"/transfers/{token}/accept", json={}).json()["error"]["code"] == "TRANSFER_INVALID"


def test_hand_over_rules(owner):
    org = owner.org["id"]
    make_agency(org)
    alpha = add_client(owner, "Alpha")
    url = f"/organizations/{org}/agency/clients/{alpha['id']}/handover"
    # Only a client workspace, and only someone who manages clients.
    r = owner.post(f"/organizations/{org}/agency/clients/{owner.app['id']}/handover", json={"email": "a@b.example"})
    assert r.json()["error"]["code"] == "NOT_A_CLIENT"
    analyst = invite_and_join(owner, "analyst@example.com", "analyst", [alpha["id"]])
    assert analyst.post(url, json={"email": "a@b.example"}).status_code == 403

    owner.post(url, json={"email": "boss@alpha.example"})
    first = transfer_token("boss@alpha.example")
    owner.post(url, json={"email": "boss@alpha.example"})  # a new link replaces the old one
    token = transfer_token("boss@alpha.example")
    assert token != first
    boss = Api().register("boss@alpha.example", "Boss")
    assert boss.get(f"/transfers/{first}").json()["error"]["code"] == "TRANSFER_INVALID"

    # Money held for a running campaign keeps the workspace where it is until the campaign is done.
    with SessionLocal() as db:
        wallet = wl.get_wallet(db, org)
        hold = WalletHold(wallet_id=wallet.id, application_id=alpha["id"], reference_type="email_campaign",
                          reference_id="x", description="test", amount=1, status="open")
        db.add(hold)
        db.commit()
        hold_id = hold.id
    assert boss.post(f"/transfers/{token}/accept", json={}).json()["error"]["code"] == "TRANSFER_BUSY"
    with SessionLocal() as db:
        db.get(WalletHold, hold_id).status = "released"
        db.commit()

    # Cancelled: the link stops working.
    assert owner.delete(url).status_code == 204
    assert boss.get(f"/transfers/{token}").json()["error"]["code"] == "TRANSFER_INVALID"

    # Expired links don't work either.
    owner.post(url, json={"email": "boss@alpha.example"})
    token = transfer_token("boss@alpha.example")
    with SessionLocal() as db:
        from app.models.agency import ClientTransfer

        t = db.scalar(select(ClientTransfer).where(ClientTransfer.status == "pending"))
        t.expires_at = utcnow() - timedelta(minutes=1)
        db.commit()
    assert boss.get(f"/transfers/{token}").json()["error"]["code"] == "TRANSFER_INVALID"


def test_a_business_joins_an_agency(owner):
    agency = owner.org["id"]
    make_agency(agency)
    biz = Api().register("shop@example.com", "Shop Owner")
    biz.org = biz.create_org("Shop Co")
    biz.app = biz.create_app(biz.org["id"], "Shop")
    r = biz.post(f"/apps/{biz.app['id']}/contacts", json={"email": "buyer@x.example", "first_name": "Buyer"})
    assert r.status_code == 201, r.text

    url = f"/organizations/{biz.org['id']}/applications/{biz.app['id']}/agency-invite"
    r = biz.post(url, json={"email": "owner@example.com"})
    assert r.status_code == 201, r.text
    token = transfer_token("owner@example.com")
    pv = owner.get(f"/transfers/{token}").json()
    assert pv["direction"] == "in" and pv["targets"] == [{"id": agency, "name": "Acme Corp"}]
    assert pv["can_create_organization"] is False
    # Only into an organization on the Agency plan that the person runs.
    assert owner.post(f"/transfers/{token}/accept", json={}).json()["error"]["code"] == "TRANSFER_TARGET"
    r = owner.post(f"/transfers/{token}/accept", json={"organization_id": agency})
    assert r.status_code == 200, r.text

    assert left_behind(biz.app["id"], biz.org["id"]) == {}
    clients = owner.get(f"/organizations/{agency}/agency/clients").json()["clients"]
    assert biz.app["id"] in {c["id"] for c in clients}
    with SessionLocal() as db:
        app = db.get(Application, biz.app["id"])
        assert app.organization_id == agency and app.kind == "client" and app.client_company == "Shop Co"
        assert db.scalar(select(OrganizationMember.role_key).where(
            OrganizationMember.organization_id == agency, OrganizationMember.user_id == biz.user["id"])) == "client"
    # The business's owner keeps a client login: their leads, nothing of the agency's.
    assert [c["email"] for c in biz.get(f"/apps/{biz.app['id']}/contacts").json()["items"]] == ["buyer@x.example"]
    assert biz.get(f"/apps/{owner.app['id']}/contacts").status_code in (403, 404)
