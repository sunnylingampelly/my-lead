"""Razorpay end to end: checkout link, confirmation by asking Razorpay when the customer returns (no webhook
needed), payment method on the receipt, one credit and one invoice however often it is confirmed, the receipt
email (billing email and the payer), reconciliation of abandoned tabs, and the super admin's transactions."""
import csv
import io
from datetime import timedelta

import pytest
from sqlalchemy import update

from app.cli import main as cli
from app.core.config import settings
from app.core.database import SessionLocal
from app.models.payment import Payment
from app.providers import payments as pp
from app.services.billing import payments
from app.utils.time import utcnow
from tests.conftest import Api, mailbox
from tests.test_invoices import PROFILE, FakeResp


class FakeRazorpay:
    """Payment links created and their state, answered like Razorpay's API."""

    def __init__(self):
        self.links: dict[str, dict] = {}
        self.payments: dict[str, dict] = {}
        self.gets = 0

    def post(self, url, json=None, auth=None, timeout=None, **kw):
        lid = f"plink_{len(self.links) + 1}"
        self.links[lid] = {"id": lid, "status": "created", "amount": json["amount"], "amount_paid": 0,
                           "currency": json["currency"], "payments": [], "notes": json["notes"]}
        return FakeResp(200, {"id": lid, "short_url": f"https://rzp.io/i/{lid}"})

    def get(self, url, auth=None, timeout=None, **kw):
        self.gets += 1
        kind, _, rid = url.rpartition("/v1/")[2].partition("/")
        store = self.links if kind == "payment_links" else self.payments
        return FakeResp(200, store[rid]) if rid in store else FakeResp(404, {"error": {"description": "not found"}})

    def pay(self, lid: str, method: dict, amount: int | None = None):
        link = self.links[lid]
        pid = f"pay_{lid}"
        link.update(status="paid", amount_paid=amount or link["amount"],
                    payments=[{"payment_id": pid, "amount": amount or link["amount"], "status": "captured"}])
        self.payments[pid] = {"id": pid, "amount": amount or link["amount"], "currency": link["currency"],
                              "status": "captured", "fee": 2360, "tax": 360, "email": "rupa@example.com", **method}
        return pid


def _age_sync(payment_id: str) -> None:
    """Pretend the last provider lookup was a while ago (lookups are throttled per payment)."""
    with SessionLocal() as db:
        p = db.get(Payment, payment_id)
        p.meta = {**p.meta, "synced_at": (utcnow() - timedelta(minutes=1)).isoformat()}
        db.commit()


@pytest.fixture
def rzp(monkeypatch, seller_details):
    monkeypatch.setattr(settings, "COMMUNICATION_MODE", "simulation")
    monkeypatch.setattr(settings, "PAYMENTS_MODE", "live")  # real payments while calls etc. stay simulated
    for k, v in (("RAZORPAY_KEY_ID", "rzp_test"), ("RAZORPAY_KEY_SECRET", "secret"), ("RAZORPAY_WEBHOOK_SECRET", "")):
        monkeypatch.setattr(settings, k, v)
    fake = FakeRazorpay()
    monkeypatch.setattr(pp.httpx, "post", fake.post)
    monkeypatch.setattr(pp.httpx, "get", fake.get)
    return fake


@pytest.fixture
def seller_details(monkeypatch):
    for k, v in (("SELLER_LEGAL_NAME", "Lead Orbit Technologies Pvt Ltd"), ("SELLER_GSTIN", "29AAPFU0939F1ZR"),
                 ("SELLER_STATE_CODE", "29"), ("SELLER_ADDRESS", "1 MG Road, Bengaluru"), ("SELLER_PAN", "AAPFU0939F")):
        monkeypatch.setattr(settings, k, v)


@pytest.fixture
def india(api_factory):
    a = api_factory().register("rupa@example.com", "Rupa Rao")
    a.org = a.post("/organizations", json={"name": "Chai India", "country": "IN"}).json()
    a.b = f"/organizations/{a.org['id']}/billing"
    assert a.put(f"{a.b}/profile", json=PROFILE).status_code == 200
    return a


@pytest.fixture
def root(api_factory):
    a = api_factory().register("root@example.com", "Platform Root")
    assert cli(["grant-admin", "root@example.com"]) == 0
    return a


def test_options_offer_razorpay_and_stripe_coming_soon(rzp, india):
    o = india.get(f"{india.b}/payments/options").json()
    assert o["provider"] == "razorpay" and o["coming_soon"] == ["stripe"] and "upi" in o["methods"]
    assert india.get(india.b).json()["test_mode"] is False  # PAYMENTS_MODE=live: no free test credit
    r = india.post(f"{india.b}/test-credit", json={"amount": "5", "idempotency_key": "abcdefgh1"})
    assert r.json()["error"]["code"] == "LIVE_MODE"


def test_return_from_razorpay_credits_once_and_emails_the_receipt(rzp, india):
    a = india
    r = a.post(f"{a.b}/checkout", json={"amount": "1000"})
    assert r.status_code == 200, r.text
    pid, lid = r.json()["id"], "plink_1"
    assert rzp.links[lid]["amount"] == 118000  # 1000 + 18% GST, in paise
    # Back before paying (or the bank is slow): still pending, nothing credited.
    assert a.post(f"{a.b}/payments/{pid}/confirm").json()["status"] == "pending"
    rzp.pay(lid, {"method": "upi", "vpa": "rupa@okicici"})
    with SessionLocal() as db:  # pretend the last check was a while ago
        p = db.get(Payment, pid)
        p.meta = {**p.meta, "synced_at": (utcnow() - timedelta(minutes=1)).isoformat()}
        db.commit()
    sig = pp.hmac.new(b"secret", f"{lid}|{pid}|paid|pay_{lid}".encode(), pp.hashlib.sha256).hexdigest()
    out = a.post(f"{a.b}/payments/{pid}/confirm", json={
        "razorpay_payment_id": f"pay_{lid}", "razorpay_payment_link_id": lid,
        "razorpay_payment_link_reference_id": pid, "razorpay_payment_link_status": "paid",
        "razorpay_signature": sig}).json()
    assert out["status"] == "paid" and out["invoice_number"] and out["method_label"] == "UPI"
    assert out["method_detail"] == "rupa@okicici" and out["provider_payment_id"] == f"pay_{lid}"
    assert a.get(a.b).json()["balance"] == 1000
    # Confirming again, or a late webhook, changes nothing.
    a.post(f"{a.b}/payments/{pid}/confirm")
    with SessionLocal() as db:
        assert payments.mark_paid(db, pid, "razorpay", lid, 118000, "INR", f"pay_{lid}") == "already_paid"
    assert a.get(a.b).json()["balance"] == 1000 and a.get(f"{a.b}/invoices").json()["total"] == 1
    txs = a.get(f"{a.b}/transactions").json()["items"]
    assert any(t["description"] == "Wallet top-up via Razorpay (UPI)" for t in txs)
    # The receipt goes to the billing email and to the person who paid, with the PDF.
    for to in ("accounts@chai.example", "rupa@example.com"):
        mails = [m for m in mailbox(to) if m["subject"].startswith("Payment received")]
        assert len(mails) == 1, to
        m = mails[0]
        assert m["subject"] == f"Payment received: ₹1,180.00 · Invoice {out['invoice_number']}"
        assert m["attachments"][0]["content_type"] == "application/pdf"
        for needle in ("Payment successful", "₹1,000.00", "IGST @ 18%", "rupa@okicici", f"pay_{lid}",
                       "Wallet balance now", "input tax credit"):
            assert needle in m["html"], needle
        assert "Total paid: ₹1,180.00" in m["text"]


def test_amount_mismatch_and_expired_links_never_credit(rzp, india):
    a = india
    p1 = a.post(f"{a.b}/checkout", json={"amount": "1000"}).json()["id"]
    rzp.pay("plink_1", {"method": "card", "card": {"network": "Visa", "last4": "1111", "type": "credit"}}, amount=100)
    assert a.post(f"{a.b}/payments/{p1}/confirm").json()["status"] == "failed"
    p2 = a.post(f"{a.b}/checkout", json={"amount": "500"}).json()["id"]
    rzp.links["plink_2"]["status"] = "expired"
    assert a.post(f"{a.b}/payments/{p2}/confirm").json()["status"] == "expired"
    assert a.get(a.b).json()["balance"] == 0 and a.get(f"{a.b}/invoices").json()["total"] == 0
    # Another organization cannot confirm or read it.
    other = Api().register("x@example.com")
    org2 = other.create_org("Other")
    assert other.post(f"/organizations/{org2['id']}/billing/payments/{p1}/confirm").status_code == 404


def test_reconcile_credits_payments_whose_customer_never_came_back(rzp, india):
    a = india
    pid = a.post(f"{a.b}/checkout", json={"amount": "2000"}).json()["id"]
    rzp.pay("plink_1", {"method": "netbanking", "bank": "HDFC"})
    from app.tasks.payments import reconcile_pending_payments

    assert reconcile_pending_payments() == {}  # too new: the customer may still come back
    with SessionLocal() as db:
        db.execute(update(Payment).where(Payment.id == pid).values(created_at=utcnow() - timedelta(minutes=10)))
        db.commit()
    assert reconcile_pending_payments() == {"paid": 1}
    p = a.get(f"{a.b}/payments/{pid}").json()
    assert p["status"] == "paid" and p["method_label"] == "Net banking" and p["method_detail"] == "HDFC"
    assert a.get(a.b).json()["balance"] == 2000


def test_super_admin_transactions(rzp, india, root, api_factory):
    a = india
    paid = a.post(f"{a.b}/checkout", json={"amount": "1000"}).json()["id"]
    rzp.pay("plink_1", {"method": "card", "card": {"network": "Visa", "last4": "4242", "type": "debit"}})
    a.post(f"{a.b}/payments/{paid}/confirm")
    pending = a.post(f"{a.b}/checkout", json={"amount": "750"}).json()["id"]
    # Only super admins see money; support staff and customers do not.
    helper = api_factory().register("helper@example.com", "Help Desk")
    root.post("/admin/staff", json={"email": "helper@example.com", "role": "support"})
    assert helper.get("/admin/payments").status_code == 403
    assert a.get("/admin/payments/summary").status_code == 403

    s = root.get("/admin/payments/summary").json()
    assert s["all_time"]["INR"] == {"count": 1, "collected": 1180.0, "credited": 1000.0, "tax": 180.0}
    assert s["counts"]["paid"] == 1 and s["counts"]["pending"] == 1 and s["success_rate"] == 50.0
    assert s["paying_organizations"] == 1 and sum(d["amount"] for d in s["daily"]["INR"]) == 1180.0

    lst = root.get("/admin/payments").json()
    assert lst["total"] == 2 and {i["status"] for i in lst["items"]} == {"paid", "pending"}
    row = next(i for i in lst["items"] if i["id"] == paid)
    assert row["organization"] == "Chai India" and row["paid_by"]["email"] == "rupa@example.com"
    assert row["method_detail"] == "Visa debit •••• 4242" and row["razorpay_fee"] == 23.6
    assert root.get("/admin/payments?status=pending").json()["total"] == 1
    assert root.get("/admin/payments?search=chai").json()["total"] == 2
    assert root.get(f"/admin/payments?search={row['invoice_number']}").json()["total"] == 1
    assert root.get("/admin/payments?search=pay_plink_1").json()["total"] == 1
    assert root.get("/admin/payments?currency=USD").json()["total"] == 0
    assert root.get("/admin/payments?from=2001-01-01&to=2001-01-31").json()["total"] == 0
    assert root.get("/admin/payments?from=yesterday").status_code == 422

    d = root.get(f"/admin/payments/{paid}").json()
    assert d["invoice"]["number"] == row["invoice_number"] and d["wallet_credit"]["amount"] == 1000
    assert d["buyer"]["gstin"] == PROFILE["gstin"] and d["tax"]["treatment"] == "inter_state"
    pdf = root.client.get(f"/api/v1/admin/invoices/{d['invoice']['id']}.pdf", headers=root.headers)
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")

    before = len(mailbox("accounts@chai.example"))
    r = root.post(f"/admin/payments/{paid}/resend-invoice")
    assert r.status_code == 200 and r.json()["to"] == "accounts@chai.example"
    assert len(mailbox("accounts@chai.example")) == before + 1

    rzp.pay("plink_2", {"method": "wallet", "wallet": "paytm"})
    r = root.post(f"/admin/payments/{pending}/sync").json()
    assert (r["before"], r["status"]) == ("pending", "paid") and r["payment"]["method_detail"] == "Paytm"
    assert a.get(a.b).json()["balance"] == 1750

    rows = list(csv.reader(io.StringIO(root.client.get("/api/v1/admin/payments/export.csv",
                                                       headers=root.headers).text)))
    assert rows[0][:3] == ["created_at", "paid_at", "status"] and len(rows) == 3
    assert {r[2] for r in rows[1:]} == {"paid"}
