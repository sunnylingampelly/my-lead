"""Billing a client (docs/AGENCY_MODEL.md 4): the month's usage at cost plus the agency's markup, and its retainer,
become a quote in the agency's own workspace."""
from decimal import Decimal

import pytest

from app.core.config import settings
from app.core.database import SessionLocal
from app.services.billing import wallet as wl
from app.utils.time import utcnow
from tests.test_agency import add_client, make_agency

pytestmark = pytest.mark.real_plans


@pytest.fixture(autouse=True)
def _agency_on(monkeypatch):
    monkeypatch.setattr(settings, "AGENCY_ENABLED", True)


def test_bill_a_client(owner):
    org = owner.org["id"]
    make_agency(org)
    alpha = add_client(owner, "Alpha", client_company="Alpha Pvt Ltd")
    base = f"/organizations/{org}/agency/clients/{alpha['id']}"
    month = f"{utcnow():%Y-%m}"
    assert owner.post(f"{base}/bill", json={"month": month}).json()["error"]["code"] == "NO_CLIENT_EMAIL"
    r = owner.patch(base, json={"client_contact_email": "boss@alpha.example", "markup_pct": 50,
                                "retainer_amount": 5000})
    assert r.status_code == 200, r.text
    assert r.json()["markup_pct"] == 50 and r.json()["retainer_amount"] == 5000
    assert owner.patch(base, json={"markup_pct": -1}).status_code == 422

    with SessionLocal() as db:
        w = wl.get_wallet(db, org)
        wl.post(db, w, "adjustment", Decimal("500"), description="Test", idempotency_key="adj")
        wl.post(db, w, "usage", Decimal("-100"), description="Emails", idempotency_key="u1",
                application_id=alpha["id"], channel="email")
        wl.post(db, w, "usage", Decimal("-10.50"), description="AI", idempotency_key="u2",
                application_id=alpha["id"], channel="ai")
        db.commit()

    r = owner.post(f"{base}/bill", json={"month": month})
    assert r.status_code == 201, r.text
    out = r.json()
    assert out["application_id"] == owner.app["id"]  # the agency's own workspace
    q = out["quote"]
    items = {i["name"]: i["unit_price"] for i in q["items"]}
    assert items == {f"Email usage, {month}": 150.0, f"AI replies and agents usage, {month}": 15.75,
                     f"Monthly retainer, {month}": 5000.0}
    assert q["status"] == "draft" and q["title"] == f"Alpha Pvt Ltd: services for {month}"
    # The client is a contact in the agency's own workspace, once.
    owner.post(f"{base}/bill", json={"month": month})
    found = owner.get(f"/apps/{owner.app['id']}/contacts", params={"search": "boss@alpha.example"}).json()["items"]
    assert len(found) == 1
    assert owner.post(f"{base}/bill", json={"month": "2001-01"}).status_code == 201  # retainer only
    assert owner.post(f"{base}/bill", json={"month": "May"}).status_code == 422
