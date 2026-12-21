"""GST_REGISTERED=false: while the business has no GST registration, a top-up is charged exactly the amount credited,
no GSTIN or billing details are needed, and the payment gets a receipt (own number series), not a tax invoice."""
import io
from datetime import UTC, datetime

import pypdf
import pytest

from app.core.config import settings
from app.services.billing import gst
from tests.conftest import Api, mailbox
from tests.test_cashfree_flow import cf  # noqa: F401  (fixture)
from tests.test_razorpay_flow import _age_sync, india, seller_details  # noqa: F401  (fixtures)


@pytest.fixture
def unregistered(cf, monkeypatch):  # noqa: F811
    monkeypatch.setattr(settings, "GST_REGISTERED", False)
    for k in ("SELLER_GSTIN", "SELLER_STATE_CODE", "SELLER_PAN"):
        monkeypatch.setattr(settings, k, None)
    monkeypatch.setattr(settings, "SELLER_LEGAL_NAME", "Lead Orbit")
    monkeypatch.setattr(settings, "PAYMENT_PROVIDERS", ["cashfree"])
    return cf


def test_top_up_without_gst_gets_a_receipt(unregistered, api_factory, monkeypatch):
    monkeypatch.setattr(settings, "SELLER_PAN", "ABCDE1234F")
    monkeypatch.setattr(settings, "SUPPORT_TICKETS_EMAIL", "support@leadorbit.si")
    a = api_factory().register("ravi@example.com", "Ravi Kumar")
    a.org = a.post("/organizations", json={"name": "Dosa Co", "country": "IN"}).json()
    b = f"/organizations/{a.org['id']}/billing"
    assert a.get(b).json()["gst"] is False
    q = a.get(f"{b}/quote?amount=1000").json()
    assert (q["gst"], q["tax"], q["total"], q["treatment"], q["profile_ready"]) == (False, 0, 1000, "no_gst", True)
    # No billing details and no platform GSTIN needed; Cashfree is asked for exactly the credit.
    r = a.post(f"{b}/checkout", json={"amount": "1000", "phone": "9876543210"})
    assert r.status_code == 200, r.text
    pid = r.json()["id"]
    assert unregistered.created[0]["link_amount"] == 1000.0
    unregistered.pay(pid, {"upi": {"upi_id": "ravi@ybl"}}, "upi")
    _age_sync(pid)
    out = a.post(f"{b}/payments/{pid}/confirm").json()
    assert out["status"] == "paid" and a.get(b).json()["balance"] == 1000
    inv = a.get(f"{b}/invoices").json()["items"][0]
    fy = gst.financial_year(datetime.now(UTC))
    assert inv["number"] == f"SCR/{fy[2:4]}-{fy[5:7]}/000001"
    assert (inv["tax"], inv["total"], inv["tax_treatment"]) == (0, 1000, "no_gst")
    pdf = a.client.get(f"/api/v1{b}/invoices/{inv['id']}.pdf", headers=a.headers)
    assert "receipt-SCR-" in pdf.headers["content-disposition"]
    text = pypdf.PdfReader(io.BytesIO(pdf.content)).pages[0].extract_text()
    for needle in ("PAYMENT RECEIPT", "INR 1,000.00", "not registered under GST", "not a tax invoice", "Dosa Co",
                   "Email: support@leadorbit.si"):
        assert needle in text, needle
    # Only the support address: no PAN and not the payer's email.
    for absent in ("TAX INVOICE", "GSTIN", "CGST", "IGST", "Place of supply", "ABCDE1234F", "PAN:", "ravi@example.com"):
        assert absent not in text, absent
    m = [x for x in mailbox("ravi@example.com") if x["subject"].startswith("Payment received")][0]
    assert "Receipt SCR/" in m["subject"] and "No GST was charged" in m["html"] and "tax invoice" not in m["html"]


def test_public_pricing_drops_gst_and_registered_mode_is_unchanged(cf, india, monkeypatch):  # noqa: F811
    assert Api().client.get("/api/v1/public/pricing?currency=INR").json()["gst_rate"] == 18
    q = india.get(f"{india.b}/quote?amount=1000").json()
    assert (q["gst"], q["tax"], q["total"]) == (True, 180, 1180)
    monkeypatch.setattr(settings, "GST_REGISTERED", False)
    assert Api().client.get("/api/v1/public/pricing?currency=INR").json()["gst_rate"] is None
    assert india.get(f"{india.b}/quote?amount=1000").json()["total"] == 1000

