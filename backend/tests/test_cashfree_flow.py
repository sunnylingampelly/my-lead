"""Cashfree payment links next to Razorpay: choosing a provider, the mobile number Cashfree needs, confirmation by
asking Cashfree's API (also when the link says EXPIRED after a payment), signed webhooks (JSON and form data),
the receipt naming Cashfree, and the admin's view."""
import json
from urllib.parse import urlencode

import pytest

from app.core.config import settings
from app.providers import payments as pp
from tests.conftest import Api, mailbox
from tests.test_invoices import FakeResp
from tests.test_razorpay_flow import india, root, seller_details  # noqa: F401  (fixtures)


class FakeCashfree:
    def __init__(self):
        self.links: dict[str, dict] = {}
        self.orders: dict[str, list] = {}
        self.payments: dict[str, list] = {}
        self.created: list[dict] = []
        self.created_orders: list[dict] = []
        self.order_rows: dict[str, dict] = {}
        self.orders_error: str | None = None

    def post(self, url, json=None, headers=None, timeout=None, **kw):
        if "razorpay.com" in url:
            return FakeResp(200, {"id": "plink_r1", "short_url": "https://rzp.io/i/r1"})
        if url.endswith("/pg/orders"):  # standard checkout (Orders API)
            if self.orders_error:
                return FakeResp(400, {"message": self.orders_error})
            self.created_orders.append(json)
            oid = json["order_id"]
            self.order_rows[oid] = {"order_id": oid, "order_status": "ACTIVE", "order_amount": json["order_amount"],
                                    "order_currency": json["order_currency"]}
            return FakeResp(200, {**self.order_rows[oid], "payment_session_id": f"session_{oid[:8]}"})
        assert headers["x-api-version"] == "2026-01-01" and headers["x-client-secret"] == "cf_secret"
        self.created.append(json)
        lid = json["link_id"]
        self.links[lid] = {"link_id": lid, "cf_link_id": 99, "link_status": "ACTIVE", "link_amount": json["link_amount"],
                           "link_amount_paid": 0, "link_currency": json["link_currency"],
                           "link_url": f"https://payments.cashfree.com/links/{lid[:8]}"}
        return FakeResp(200, self.links[lid])

    def get(self, url, headers=None, timeout=None, **kw):
        path = url.split("/pg/", 1)[1]
        if path.startswith("links/") and path.endswith("/orders?status=ALL"):
            return FakeResp(200, self.orders.get(path.split("/")[1], []))
        if path.startswith("links/"):
            lid = path.split("/")[1]
            return FakeResp(200, self.links[lid]) if lid in self.links else FakeResp(404, {"message": "link not found"})
        if path.startswith("orders/") and path.endswith("/payments"):
            return FakeResp(200, self.payments.get(path.split("/")[1], []))
        if path.startswith("orders/"):
            oid = path.split("/")[1]
            return FakeResp(200, self.order_rows[oid]) if oid in self.order_rows else FakeResp(404, {"message": "no"})
        return FakeResp(404, {"message": "?"})

    def pay_order(self, oid: str, method: dict, group: str, status: str = "PAID", amount: float | None = None):
        row = self.order_rows[oid]
        amt = amount if amount is not None else row["order_amount"]
        row["order_status"] = status
        self.payments[oid] = [{"cf_payment_id": 7001, "payment_status": "SUCCESS", "payment_amount": amt,
                               "payment_currency": "INR", "payment_group": group, "payment_method": method}]

    def pay(self, lid: str, method: dict, group: str, link_status: str = "PAID", amount: float | None = None):
        link = self.links[lid]
        amt = amount if amount is not None else link["link_amount"]
        link.update(link_status=link_status, link_amount_paid=amt)
        oid = f"CFPLink_{lid[:6]}"
        self.orders[lid] = [{"order_id": oid, "order_status": "PAID", "order_amount": amt}]
        self.payments[oid] = [{"cf_payment_id": 5114915, "payment_status": "SUCCESS", "payment_amount": amt,
                               "payment_currency": "INR", "payment_group": group, "payment_method": method}]


@pytest.fixture
def cf(monkeypatch, seller_details):  # noqa: F811
    monkeypatch.setattr(settings, "PAYMENTS_MODE", "live")
    for k, v in (("CASHFREE_CLIENT_ID", "cf_app"), ("CASHFREE_CLIENT_SECRET", "cf_secret"), ("CASHFREE_ENV", "sandbox"),
                 ("RAZORPAY_KEY_ID", "rzp_test"), ("RAZORPAY_KEY_SECRET", "secret"),
                 ("BACKEND_PUBLIC_URL", "https://lead.example.com"), ("CASHFREE_CHECKOUT", "links")):
        monkeypatch.setattr(settings, k, v)
    fake = FakeCashfree()
    monkeypatch.setattr(pp.httpx, "post", fake.post)
    monkeypatch.setattr(pp.httpx, "get", fake.get)
    return fake


def test_both_providers_offered_and_cashfree_needs_a_mobile(cf, india):  # noqa: F811
    a = india
    o = a.get(f"{a.b}/payments/options").json()
    assert o["providers"] == ["razorpay", "cashfree"] and o["coming_soon"] == ["stripe"]
    r = a.post(f"{a.b}/checkout", json={"amount": "1000", "provider": "stripe"})
    assert r.json()["error"]["code"] == "PROVIDER_COMING_SOON"
    r = a.post(f"{a.b}/checkout", json={"amount": "1000", "provider": "cashfree"})
    assert r.json()["error"]["code"] == "PHONE_REQUIRED"
    assert a.post(f"{a.b}/checkout", json={"amount": "1000", "provider": "cashfree", "phone": "12345"}).status_code == 422
    r = a.post(f"{a.b}/checkout", json={"amount": "1000", "provider": "cashfree", "phone": "+91 98765 43210"})
    assert r.status_code == 200, r.text
    assert r.json()["checkout_url"].startswith("https://payments.cashfree.com/links/")
    sent = cf.created[0]
    assert sent["link_id"] == r.json()["id"] and sent["link_amount"] == 1180.0 and sent["link_currency"] == "INR"
    assert sent["customer_details"] == {"customer_phone": "9876543210", "customer_email": "rupa@example.com",
                                        "customer_name": "Rupa Rao"}
    assert sent["link_meta"]["return_url"].endswith(f"/billing?payment={r.json()['id']}")
    assert sent["link_meta"]["notify_url"] == "https://lead.example.com/api/v1/webhooks/payments/cashfree"
    assert sent["link_notify"] == {"send_sms": False, "send_email": False}


def test_cashfree_return_credits_once_even_when_the_link_says_expired(cf, india):  # noqa: F811
    a = india
    pid = a.post(f"{a.b}/checkout", json={"amount": "1000", "provider": "cashfree", "phone": "9876543210"}).json()["id"]
    assert a.post(f"{a.b}/payments/{pid}/confirm").json()["status"] == "pending"
    cf.pay(pid, {"upi": {"channel": "collect", "upi_id": "rupa@ybl"}}, "upi", link_status="EXPIRED")
    from tests.test_razorpay_flow import _age_sync

    _age_sync(pid)
    out = a.post(f"{a.b}/payments/{pid}/confirm").json()
    assert out["status"] == "paid" and out["method_label"] == "UPI" and out["method_detail"] == "rupa@ybl"
    assert out["provider_payment_id"] == "5114915" and out["invoice_number"]
    assert a.get(a.b).json()["balance"] == 1000
    _age_sync(pid)
    a.post(f"{a.b}/payments/{pid}/confirm")
    assert a.get(a.b).json()["balance"] == 1000 and a.get(f"{a.b}/invoices").json()["total"] == 1
    m = [x for x in mailbox("accounts@chai.example") if x["subject"].startswith("Payment received")][0]
    assert "Cashfree payment ID" in m["html"] and "5114915" in m["html"] and "rupa@ybl" in m["html"]
    txs = a.get(f"{a.b}/transactions").json()["items"]
    assert any(t["description"] == "Wallet top-up via Cashfree (UPI)" for t in txs)


def test_cashfree_wrong_amount_and_cancelled_links_never_credit(cf, india):  # noqa: F811
    a = india
    p1 = a.post(f"{a.b}/checkout", json={"amount": "1000", "provider": "cashfree", "phone": "9876543210"}).json()["id"]
    cf.pay(p1, {"card": {"card_number": "XXXXXXXXXXXX4738", "card_network": "visa", "card_type": "credit_card"}},
           "credit_card", amount=118.0)
    assert a.post(f"{a.b}/payments/{p1}/confirm").json()["status"] == "failed"
    p2 = a.post(f"{a.b}/checkout", json={"amount": "500", "provider": "cashfree", "phone": "9876543210"}).json()["id"]
    cf.links[p2]["link_status"] = "CANCELLED"
    assert a.post(f"{a.b}/payments/{p2}/confirm").json()["status"] == "failed"
    assert a.get(a.b).json()["balance"] == 0


def _post_webhook(body: bytes, ts: str = "1733390000", content_type: str = "application/json", sig: str | None = None):
    return Api().client.post("/api/v1/webhooks/payments/cashfree", content=body, headers={
        "content-type": content_type, "x-webhook-timestamp": ts,
        "x-webhook-signature": sig or pp.cashfree_signature("cf_secret", ts, body)})


def test_signed_cashfree_webhooks_json_and_form(cf, india):  # noqa: F811
    a = india
    p1 = a.post(f"{a.b}/checkout", json={"amount": "1000", "provider": "cashfree", "phone": "9876543210"}).json()["id"]
    cf.pay(p1, {"netbanking": {"netbanking_bank_name": "ICICI Bank"}}, "net_banking")
    body = json.dumps({"type": "PAYMENT_LINK_EVENT", "version": 1, "event_time": "2026-12-05T10:00:00+05:30",
                       "data": {"link_id": p1, "link_status": "PAID", "link_amount_paid": "1180.00"}}).encode()
    assert _post_webhook(body, sig="forged==").status_code == 401
    assert _post_webhook(body).status_code == 200
    p = a.get(f"{a.b}/payments/{p1}").json()
    assert p["status"] == "paid" and p["method_label"] == "Net banking" and p["method_detail"] == "ICICI Bank"
    # Link webhooks may come as form data; the same signature rule applies to the raw bytes.
    p2 = a.post(f"{a.b}/checkout", json={"amount": "500", "provider": "cashfree", "phone": "9876543210"}).json()["id"]
    cf.pay(p2, {"app": {"provider": "phonepe"}}, "wallet")
    form = urlencode({"link_id": p2, "link_status": "PAID", "link_amount_paid": "590.00"}).encode()
    assert _post_webhook(form, ts="1733390001", content_type="application/x-www-form-urlencoded").status_code == 200
    assert a.get(f"{a.b}/payments/{p2}").json()["method_detail"] == "Phonepe"
    assert a.get(a.b).json()["balance"] == 1500


def test_admin_sees_and_syncs_cashfree_payments(cf, india, root):  # noqa: F811
    a = india
    pid = a.post(f"{a.b}/checkout", json={"amount": "2000", "provider": "cashfree", "phone": "9876543210"}).json()["id"]
    a.post(f"{a.b}/checkout", json={"amount": "1000"})  # Razorpay (the default)
    lst = root.get("/admin/payments?provider=cashfree").json()
    assert lst["total"] == 1 and lst["items"][0]["provider_name"] == "Cashfree"
    assert root.get("/admin/payments?provider=razorpay").json()["total"] == 1
    cf.pay(pid, {"upi": {"upi_id": "rupa@ybl"}}, "upi")
    r = root.post(f"/admin/payments/{pid}/sync").json()
    assert (r["before"], r["status"], r["provider"]) == ("pending", "paid", "Cashfree")
    assert root.get("/admin/settings").json()["providers"]["payments"]["cashfree"] is True


def test_only_cashfree_is_offered_by_default(cf, india, monkeypatch):  # noqa: F811
    from app.core.config import Settings

    assert Settings.model_fields["PAYMENT_PROVIDERS"].default == ["cashfree"]
    monkeypatch.setattr(settings, "PAYMENT_PROVIDERS", ["cashfree"])  # Razorpay keys are set, but it is switched off
    o = india.get(f"{india.b}/payments/options").json()
    assert (o["provider"], o["providers"]) == ("cashfree", ["cashfree"])
    r = india.post(f"{india.b}/checkout", json={"amount": "1000", "provider": "razorpay"})
    assert r.json()["error"]["code"] == "PROVIDER_NOT_AVAILABLE"
    r = india.post(f"{india.b}/checkout", json={"amount": "1000", "phone": "9876543210"})  # no choice sent: Cashfree
    assert r.status_code == 200 and r.json()["checkout_url"].startswith("https://payments.cashfree.com/")
