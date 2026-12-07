"""Admin-initiated refunds of Cashfree top-ups: full and partial refunds through Cashfree's Refunds API (mocked:
nothing ever reaches Cashfree), the wallet guard and non-refundable welcome credit, refund webhooks and syncing,
credit notes (GST-registered) and refund receipts (not registered) with their own number series, the refund email,
billing history, and that only platform super admins can refund."""
import io
import json
import re

import httpx
import pypdf
import pytest
from sqlalchemy import select, update

from app.core.config import settings
from app.core.database import SessionLocal
from app.models import User
from app.models.billing import WalletTransaction
from app.models.payment import Invoice, PaymentRefund
from app.providers import payments as pp
from app.services.billing import wallet as wl
from tests.conftest import mailbox
from tests.test_cashfree_flow import _post_webhook, cf  # noqa: F401  (fixture)
from tests.test_invoices import FakeResp
from tests.test_razorpay_flow import _age_sync, india, root, seller_details  # noqa: F401  (fixtures)


class FakeRefunds:
    """Cashfree's Refunds API in front of the fake checkout: records each refund request and answers with
    `next_status` (or `error` / a network failure)."""

    def __init__(self, cf_fake):
        self.cf = cf_fake
        self.requests: list[dict] = []
        self.refunds: dict[str, dict] = {}
        self.next_status = "SUCCESS"
        self.error: tuple[int, str] | None = None
        self.unreachable = False

    def post(self, url, json=None, headers=None, timeout=None, **kw):
        m = re.search(r"/pg/orders/([^/]+)/refunds$", url)
        if not m:
            return self.cf.post(url, json=json, headers=headers, timeout=timeout, **kw)
        self.requests.append({"url": url, "json": json, "headers": headers})
        if self.unreachable:
            raise httpx.ConnectTimeout("timed out")
        if self.error:
            return FakeResp(self.error[0], {"message": self.error[1]})
        row = {"cf_refund_id": f"cf{len(self.refunds) + 1}", "refund_id": json["refund_id"], "order_id": m.group(1),
               "refund_amount": json["refund_amount"], "refund_currency": "INR", "refund_note": json["refund_note"],
               "refund_status": self.next_status, "refund_arn": None, "entity": "refund"}
        self.refunds[json["refund_id"]] = row
        return FakeResp(200, row)

    def get(self, url, headers=None, timeout=None, **kw):
        m = re.search(r"/pg/orders/([^/]+)/refunds/([^/]+)$", url)
        if not m:
            return self.cf.get(url, headers=headers, timeout=timeout, **kw)
        row = self.refunds.get(m.group(2))
        return FakeResp(200, row) if row else FakeResp(404, {"message": "refund not found"})

    def settle(self, refund_ref: str, status: str = "SUCCESS", arn: str | None = "ARN12345"):
        self.refunds[refund_ref].update(refund_status=status, refund_arn=arn)


@pytest.fixture
def refunds_api(cf, monkeypatch):  # noqa: F811
    monkeypatch.setattr(settings, "CASHFREE_CHECKOUT", "orders")
    monkeypatch.setattr(settings, "PAYMENT_PROVIDERS", ["cashfree"])
    fake = FakeRefunds(cf)
    monkeypatch.setattr(pp.httpx, "post", fake.post)
    monkeypatch.setattr(pp.httpx, "get", fake.get)
    return fake


def _paid(a, cf_fake, amount: str = "1000") -> str:
    pid = a.post(f"{a.b}/checkout", json={"amount": amount, "phone": "9876543210"}).json()["id"]
    cf_fake.pay_order(pid, {"upi": {"upi_id": "rupa@ybl"}}, "upi")
    _age_sync(pid)
    assert a.post(f"{a.b}/payments/{pid}/confirm").json()["status"] == "paid"
    return pid


def _refund(root_api, pid: str, amount, reason: str = "Customer asked to close the account", **kw):
    return root_api.post(f"/admin/payments/{pid}/refunds", json={"amount": str(amount), "reason": reason, **kw})


def _balance(a) -> float:
    return a.get(a.b).json()["balance"]


def _post_entry(org_id: str, type_: str, amount: str, key: str, **kw) -> None:
    with SessionLocal() as db:
        w = wl.get_wallet(db, org_id)
        wl.post(db, w, type_, amount, description=f"{type_} for the test", idempotency_key=key, **kw)
        db.commit()


def test_full_refund_issues_a_credit_note_and_emails_it(refunds_api, india, root):  # noqa: F811
    a = india
    pid = _paid(a, refunds_api.cf)
    assert _balance(a) == 1000
    d = root.get(f"/admin/payments/{pid}").json()
    assert d["refund"]["can_refund"] and d["refund"]["remaining"] == 1180 and d["refund"]["refundable_balance"] == 1000

    r = _refund(root, pid, "1180.00")
    assert r.status_code == 200, r.text
    ref = r.json()["refund"]
    assert ref["status"] == "success" and ref["amount"] == 1180 and ref["wallet_amount"] == 1000
    assert ref["document"]["doc_type"] == "credit_note" and ref["document"]["label"] == "Credit note"
    # What Cashfree was asked: the order, the amount, our alphanumeric refund id, the note and the API version.
    [req] = refunds_api.requests
    assert req["url"] == f"https://sandbox.cashfree.com/pg/orders/{pid}/refunds"
    assert req["json"]["refund_amount"] == 1180.0 and req["json"]["refund_note"] == "Customer asked to close the account"
    assert re.fullmatch(r"[A-Za-z0-9]{3,40}", req["json"]["refund_id"]) and req["json"]["refund_speed"] == "STANDARD"
    h = req["headers"]
    assert h["x-api-version"] == "2026-01-01" and h["x-client-id"] == "cf_app" and h["x-client-secret"] == "cf_secret"
    assert h["x-idempotency-key"] == ref["id"]
    # The wallet credit is taken back; the GST is reversed by the credit note.
    assert _balance(a) == 0
    with SessionLocal() as db:
        cn = db.get(Invoice, ref["document"]["id"])
        assert re.fullmatch(r"SCN/\d\d-\d\d/000001", cn.number)
        assert (float(cn.total), float(cn.taxable_value), float(cn.cgst + cn.sgst + cn.igst)) == (1180, 1000, 180)
        assert cn.original_invoice_id and cn.payment_id is None
    m = [x for x in mailbox("accounts@chai.example") if x["subject"].startswith("Refund processed")]
    assert len(m) == 1 and cn.number in m[0]["subject"] and "Lead Orbit" in m[0]["html"]
    assert m[0]["attachments"][0]["content_type"] == "application/pdf"
    assert any(x["subject"].startswith("Refund processed") for x in mailbox("rupa@example.com"))
    # The customer's billing history shows the refund and the credit note.
    p = a.get(f"{a.b}/payments/{pid}").json()
    assert p["refunded_amount"] == 1180 and p["refunds"][0]["status"] == "success"
    assert "allow_negative" not in p["refunds"][0]
    lst = a.get(f"{a.b}/payments").json()["items"][0]
    assert lst["refunded_amount"] == 1180
    docs = a.get(f"{a.b}/invoices").json()["items"]
    assert {x["doc_type"] for x in docs} == {"invoice", "credit_note"}
    pdf = a.client.get(f"/api/v1{a.b}/invoices/{cn.id}.pdf", headers=a.headers)
    if pdf.status_code == 200:
        assert "CREDIT NOTE" in pypdf.PdfReader(io.BytesIO(pdf.content)).pages[0].extract_text()
    # The admin's views, and nothing left to refund.
    d = root.get(f"/admin/payments/{pid}").json()
    assert d["refunded_amount"] == 1180 and d["refunds"][0]["id"] == ref["id"] and not d["refund"]["can_refund"]
    assert root.get("/admin/payments").json()["items"][0]["refunded_amount"] == 1180
    assert _refund(root, pid, "1").json()["error"]["code"] == "INVALID_REFUND_AMOUNT"


def test_partial_refunds_sync_from_webhooks(refunds_api, india, root):  # noqa: F811
    a = india
    pid = _paid(a, refunds_api.cf)
    refunds_api.next_status = "PENDING"
    r1 = _refund(root, pid, "590", reason="Half the credit was not needed").json()["refund"]
    assert r1["status"] == "pending" and r1["wallet_amount"] == 500 and r1["document"] is None
    assert _balance(a) == 500  # taken back at once, so it can't be spent while Cashfree processes it
    # Cashfree's refund webhook: the API is asked, the credit note issued.
    refunds_api.settle(r1["refund_reference"])
    body = json.dumps({"type": "REFUND_STATUS_WEBHOOK", "event_time": "2026-12-06T10:00:00+05:30",
                       "data": {"refund": {"refund_id": r1["refund_reference"], "order_id": pid,
                                           "refund_status": "SUCCESS"}}}).encode()
    assert _post_webhook(body, ts="1733391000").status_code == 200
    with SessionLocal() as db:
        row = db.get(PaymentRefund, r1["id"])
        assert row.status == "success" and row.document_id and row.meta["refund_arn"] == "ARN12345"
        first = db.get(Invoice, row.document_id)
        assert re.fullmatch(r"SCN/\d\d-\d\d/000001", first.number) and float(first.total) == 590
    # A webhook body alone is never trusted: a forged status for an unknown refund changes nothing.
    fake = json.dumps({"type": "REFUND_STATUS_WEBHOOK", "data": {"refund": {"refund_id": "LORnope",
                                                                            "refund_status": "SUCCESS"}}}).encode()
    assert _post_webhook(fake, ts="1733391001").status_code == 200

    # The second (last) part takes back exactly what is left of the credit; Cashfree cancels it.
    r2 = _refund(root, pid, "590").json()["refund"]
    assert r2["wallet_amount"] == 500 and _balance(a) == 0
    refunds_api.settle(r2["refund_reference"], "CANCELLED", None)
    out = root.post(f"/admin/refunds/{r2['id']}/sync").json()
    assert (out["before"], out["status"]) == ("pending", "failed")
    assert _balance(a) == 500  # the credit is given back
    d = root.get(f"/admin/payments/{pid}").json()
    assert d["refunded_amount"] == 590 and d["refund"]["remaining"] == 590
    # Refunded again, this time it goes through: the credit note series continues.
    refunds_api.next_status = "SUCCESS"
    r3 = _refund(root, pid, "590").json()["refund"]
    assert r3["status"] == "success" and re.fullmatch(r"SCN/\d\d-\d\d/000002", r3["document"]["number"])
    assert _balance(a) == 0
    hist = a.get(f"{a.b}/payments/{pid}").json()
    assert hist["refunded_amount"] == 1180 and [x["status"] for x in hist["refunds"]] == ["success", "failed", "success"]
    txs = a.get(f"{a.b}/transactions").json()["items"]
    assert any("did not go through" in t["description"] for t in txs)


def test_wallet_guard_and_non_refundable_welcome_credit(refunds_api, india, root):  # noqa: F811
    a = india
    org_id = a.org["id"]
    _post_entry(org_id, "trial_credit", "500", "welcome", reference_type=wl.WELCOME_REF,
                meta={"refundable": False, "welcome": True})
    pid = _paid(a, refunds_api.cf)
    _post_entry(org_id, "usage", "-700", "usage-1", channel="email")
    assert _balance(a) == 800  # 500 welcome + 1000 paid - 700 used
    d = root.get(f"/admin/payments/{pid}").json()["refund"]
    assert d["refundable_balance"] == 300 and d["non_refundable_credit"] == 500
    # Welcome credit is never paid out: only 300 of paid credit is unused.
    r = _refund(root, pid, "1180")
    assert r.json()["error"]["code"] == "WALLET_BALANCE_TOO_LOW"
    assert r.json()["error"]["details"] == {"refundable_balance": 300.0, "wallet_amount": 1000.0}
    assert refunds_api.requests == [] and _balance(a) == 800
    # What the wallet can cover is refunded...
    assert _refund(root, pid, "354").json()["refund"]["wallet_amount"] == 300
    assert _balance(a) == 500
    assert _refund(root, pid, "1").json()["error"]["code"] == "WALLET_BALANCE_TOO_LOW"
    # ...and the rest only when the admin explicitly allows a negative balance.
    r = _refund(root, pid, "826", allow_negative_balance=True)
    assert r.status_code == 200, r.text
    assert r.json()["refund"]["wallet_amount"] == 700 and r.json()["refund"]["allow_negative"] is True
    assert _balance(a) == -200
    with SessionLocal() as db:
        assert db.scalar(select(WalletTransaction).where(WalletTransaction.idempotency_key == "welcome")) is not None


def test_cashfree_refusal_and_unknown_outcome(refunds_api, india, root):  # noqa: F811
    a = india
    pid = _paid(a, refunds_api.cf)
    refunds_api.error = (400, "refund amount exceeds the transaction amount")
    r = _refund(root, pid, "100")
    assert r.json()["error"]["code"] == "REFUND_PROVIDER_ERROR" and "exceeds" in r.json()["error"]["message"]
    assert _balance(a) == 1000
    with SessionLocal() as db:
        [row] = db.scalars(select(PaymentRefund)).all()
        assert row.status == "failed" and "exceeds" in row.failure_reason
    # No answer at all: the credit is held back until Cashfree says what happened.
    refunds_api.error, refunds_api.unreachable = None, True
    r = _refund(root, pid, "118")
    assert r.status_code == 200 and r.json()["refund"]["status"] == "pending"
    assert _balance(a) == 900
    refunds_api.unreachable = False  # Cashfree never got it: 404 when asked
    out = root.post(f"/admin/refunds/{r.json()['refund']['id']}/sync").json()
    assert out["status"] == "failed" and _balance(a) == 1000


def test_refund_receipt_when_not_gst_registered(refunds_api, api_factory, root, monkeypatch):  # noqa: F811
    monkeypatch.setattr(settings, "GST_REGISTERED", False)
    for k in ("SELLER_GSTIN", "SELLER_STATE_CODE", "SELLER_PAN"):
        monkeypatch.setattr(settings, k, None)
    a = api_factory().register("ravi@example.com", "Ravi Kumar")
    a.org = a.post("/organizations", json={"name": "Dosa Co", "country": "IN"}).json()
    a.b = f"/organizations/{a.org['id']}/billing"
    pid = _paid(a, refunds_api.cf)
    r1 = _refund(root, pid, "400").json()["refund"]
    r2 = _refund(root, pid, "100").json()["refund"]
    assert r1["wallet_amount"] == 400  # no GST: the refund is exactly the credit taken back
    assert r1["document"]["doc_type"] == "refund" and r1["document"]["label"] == "Refund receipt"
    assert re.fullmatch(r"SRF/\d\d-\d\d/000001", r1["document"]["number"])
    assert re.fullmatch(r"SRF/\d\d-\d\d/000002", r2["document"]["number"])
    with SessionLocal() as db:
        doc = db.get(Invoice, r1["document"]["id"])
        assert doc.tax_treatment == "no_gst" and float(doc.cgst + doc.sgst + doc.igst) == 0
        assert "gstin" not in doc.seller
        from app.services.billing import invoices

        text = pypdf.PdfReader(io.BytesIO(invoices.render_pdf(doc))).pages[0].extract_text()
        assert "REFUND RECEIPT" in text and "not a credit note" in text and "GSTIN" not in text
        assert invoices.pdf_filename(doc).startswith("refund-receipt-SRF-")
    mails = [m for m in mailbox("ravi@example.com") if m["subject"].startswith("Refund processed")]
    assert len(mails) == 2 and "Refund receipt" in mails[0]["subject"]
    assert _balance(a) == 500


def test_only_platform_super_admins_can_refund(refunds_api, india, root):  # noqa: F811
    a = india
    pid = _paid(a, refunds_api.cf)
    # The organization's own owner can't refund (admin endpoints are platform-only).
    assert _refund(a, pid, "100").status_code == 403
    # Platform support staff can't either: refunds move money.
    with SessionLocal() as db:
        db.execute(update(User).where(User.email == "rupa@example.com").values(platform_role="support"))
        db.commit()
    r = _refund(a, pid, "100")
    assert r.status_code == 403 and r.json()["error"]["code"] == "SUPER_ADMIN_REQUIRED"
    assert refunds_api.requests == []
    assert _refund(root, pid, "100", reason="x").status_code == 422  # a reason is required
    assert _refund(root, "nope", "100").status_code == 404
    # Pending payments, and payments of providers other than Cashfree, can't be refunded from here.
    p2 = a.post(f"{a.b}/checkout", json={"amount": "1000", "phone": "9876543210"}).json()["id"]
    assert _refund(root, p2, "100").json()["error"]["code"] == "REFUND_NOT_POSSIBLE"
    with SessionLocal() as db:
        from app.models.payment import Payment

        db.execute(update(Payment).where(Payment.id == pid).values(provider="razorpay"))
        db.commit()
    r = _refund(root, pid, "100").json()["error"]
    assert r["code"] == "REFUND_NOT_POSSIBLE" and "Razorpay" in r["message"]
