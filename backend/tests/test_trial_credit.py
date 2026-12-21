"""Live-payments welcome credit (TRIAL_CREDIT_INR): once per organization, only the first organization a verified
user owns, granted at organization creation or at email verification (whichever comes last), converted for
USD/AED wallets, non-refundable, and simulation mode's trial credit unchanged. No payments are made."""
from datetime import timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.core.config import settings
from app.core.database import SessionLocal
from app.core.permissions import Role
from app.models import Organization, OrganizationMember, User
from app.models.billing import Wallet, WalletTransaction
from app.services.billing import wallet as wl
from app.utils.time import utcnow
from tests.conftest import Api, invite_and_join, token_from_last_email


@pytest.fixture
def live(monkeypatch):
    monkeypatch.setattr(settings, "PAYMENTS_MODE", "live")
    monkeypatch.setattr(settings, "TRIAL_CREDIT_INR", 100)
    assert settings.payments_live


def _entries(org_id: str) -> list[WalletTransaction]:
    with SessionLocal() as db:
        return list(db.scalars(select(WalletTransaction).where(WalletTransaction.organization_id == org_id)
                               .order_by(WalletTransaction.created_at)))


def _balance(org_id: str) -> Decimal:
    with SessionLocal() as db:
        w = db.scalar(select(Wallet).where(Wallet.organization_id == org_id))
        return wl.dec(w.balance) if w else Decimal("0")


def test_welcome_credit_once_for_the_first_owned_organization(live):
    a = Api().register("founder@example.com", "Fia Founder")
    first = a.post("/organizations", json={"name": "First Co", "country": "IN"}).json()
    tx = _entries(first["id"])
    assert len(tx) == 1
    t = tx[0]
    assert t.type == "trial_credit" and t.description.startswith("Welcome credit") and t.amount == Decimal("100")
    assert t.meta["refundable"] is False and t.reference_type == wl.WELCOME_REF and t.reference_id == a.user["id"]
    s = a.get(f"/organizations/{first['id']}/billing").json()
    assert s["test_mode"] is False and s["balance"] == 100 and s["currency"] == "INR"
    assert s["welcome_credit"]["amount"] == 100 and s["welcome_credit"]["currency"] == "INR"

    # A second organization by the same person gets nothing, and nothing is granted twice.
    second = a.post("/organizations", json={"name": "Second Co", "country": "IN"}).json()
    assert _entries(second["id"]) == [] and _balance(second["id"]) == 0
    assert a.get(f"/organizations/{second['id']}/billing").json()["welcome_credit"] is None
    with SessionLocal() as db:
        assert wl.grant_welcome_credit(db, db.get(User, a.user["id"])) is None
        db.commit()
    assert len(_entries(first["id"])) == 1

    # Deleting the credited organization and starting again does not earn it again.
    with SessionLocal() as db:
        db.get(Organization, first["id"]).deleted_at = utcnow()
        db.commit()
    third = a.post("/organizations", json={"name": "Third Co", "country": "IN"}).json()
    assert _entries(third["id"]) == []

    # Teammates who join (and verify through the invitation) get nothing for the organization they joined.
    a.org = second
    invite_and_join(a, "mate@example.com", "admin")
    assert len([x for x in _entries(second["id"]) if x.type == "trial_credit"]) == 0


def test_granted_at_verification_when_the_organization_came_first(live):
    a = Api().register("late@example.com", "Lee Late", verify=False)
    assert a.post("/organizations", json={"name": "Blocked"}).status_code == 403  # the API requires verification
    with SessionLocal() as db:  # an organization that exists before the address is verified
        org = Organization(name="Early Co", slug="early-co", country="IN", created_by_id=a.user["id"])
        db.add(org)
        db.flush()
        db.add(OrganizationMember(organization_id=org.id, user_id=a.user["id"], role_key=Role.OWNER.value))
        db.commit()
        org_id = org.id
    assert _entries(org_id) == []
    token = token_from_last_email("late@example.com", "/verify-email")
    assert a.post("/auth/verify-email", json={"token": token}).status_code == 200
    tx = _entries(org_id)
    assert len(tx) == 1 and tx[0].description.startswith("Welcome credit") and tx[0].amount == Decimal("100")


def test_only_the_first_owned_organization_and_other_currencies(live):
    a = Api().register("multi@example.com", "Mo Multi", verify=False)
    now = utcnow()
    ids = []
    with SessionLocal() as db:
        for i, country in enumerate(("US", "IN")):  # the US one was created first
            org = Organization(name=f"Org {i}", slug=f"org-{i}-multi", country=country, created_by_id=a.user["id"])
            db.add(org)
            db.flush()
            db.add(OrganizationMember(organization_id=org.id, user_id=a.user["id"], role_key=Role.OWNER.value,
                                      created_at=now - timedelta(days=2 - i)))
            ids.append(org.id)
        db.commit()
    a.post("/auth/verify-email", json={"token": token_from_last_email("multi@example.com", "/verify-email")})
    usd = _entries(ids[0])
    assert len(usd) == 1 and _entries(ids[1]) == []
    assert usd[0].amount == (Decimal("100") / Decimal("83")).quantize(Decimal("0.01"))  # INR 100 in USD = 1.20
    assert wl.welcome_amount("AED") == Decimal("4.42")  # via USD: 100 / 83 x 3.6725
    assert wl.welcome_amount("INR") == Decimal("100.00")


def test_switched_off_and_simulation_unchanged(monkeypatch):
    # Simulation mode: the usual trial credit, no welcome credit.
    a = Api().register("sim@example.com", "Sam Sim")
    org = a.post("/organizations", json={"name": "Sim Co", "country": "IN"}).json()
    s = a.get(f"/organizations/{org['id']}/billing").json()
    assert s["test_mode"] and s["balance"] == settings.TRIAL_CREDIT["INR"] and s["welcome_credit"] is None
    assert [t.idempotency_key for t in _entries(org["id"])] == ["trial"]
    # Live with TRIAL_CREDIT_INR=0: nothing at all.
    monkeypatch.setattr(settings, "PAYMENTS_MODE", "live")
    monkeypatch.setattr(settings, "TRIAL_CREDIT_INR", 0)
    b = Api().register("zero@example.com", "Zed Zero")
    org = b.post("/organizations", json={"name": "Zero Co", "country": "IN"}).json()
    assert b.get(f"/organizations/{org['id']}/billing").json()["balance"] == 0
    assert _entries(org["id"]) == []


def test_public_pricing_shows_the_welcome_credit_only_when_live(monkeypatch):
    """The site's promotion banner reads this: the live amount in each currency, nothing in simulation or when off."""
    c = Api().client
    assert c.get("/api/v1/public/pricing?currency=INR").json()["welcome_credit"] is None  # simulation
    monkeypatch.setattr(settings, "PAYMENTS_MODE", "live")
    monkeypatch.setattr(settings, "TRIAL_CREDIT_INR", 100)
    assert c.get("/api/v1/public/pricing?currency=INR").json()["welcome_credit"] == 100
    usd = c.get("/api/v1/public/pricing?currency=USD").json()["welcome_credit"]
    assert usd == float(wl.welcome_amount("USD")) and 0 < usd < 2
    monkeypatch.setattr(settings, "TRIAL_CREDIT_INR", 0)
    assert c.get("/api/v1/public/pricing?currency=INR").json()["welcome_credit"] is None
