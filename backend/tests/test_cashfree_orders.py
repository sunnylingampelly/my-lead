"""Cashfree standard checkout (Orders API, the default): the order, our page that runs Cashfree's checkout script,
confirmation from the order's payments, signed order webhooks, and links still synced the old way."""
import json

import pytest

from app.core.config import settings
from tests.conftest import Api, mailbox
from tests.test_cashfree_flow import _post_webhook, cf  # noqa: F401  (fixture)
from tests.test_razorpay_flow import _age_sync, india, seller_details  # noqa: F401  (fixtures)


@pytest.fixture
def orders(cf, monkeypatch):  # noqa: F811
    monkeypatch.setattr(settings, "CASHFREE_CHECKOUT", "orders")
    monkeypatch.setattr(settings, "PAYMENT_PROVIDERS", ["cashfree"])
    return cf


def test_order_checkout_page_and_confirmation(orders, india):  # noqa: F811
    a = india
    r = a.post(f"{a.b}/checkout", json={"amount": "1000", "phone": "+91 98765 43210"})
    assert r.status_code == 200, r.text
    pid = r.json()["id"]
    assert r.json()["checkout_url"] == f"https://lead.example.com/api/v1/public/pay/cashfree/{pid}"
    sent = orders.created_orders[0]
    assert sent["order_id"] == pid and sent["order_amount"] == 1180.0 and sent["order_currency"] == "INR"
    assert sent["customer_details"]["customer_phone"] == "9876543210" and sent["customer_details"]["customer_id"]
    assert sent["order_meta"]["return_url"].endswith(f"/billing?payment={pid}")
    assert sent["order_meta"]["notify_url"] == "https://lead.example.com/api/v1/webhooks/payments/cashfree"
    import re

    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", sent["order_expiry_time"]), sent["order_expiry_time"]
    assert orders.created == []  # no payment link
    # The page runs Cashfree's script with the session; the session never appears in the customer's API.
    page = Api().client.get(f"/api/v1/public/pay/cashfree/{pid}")
    assert page.status_code == 200 and "sdk.cashfree.com/js/v3/cashfree.js" in page.text
    assert f"session_{pid[:8]}" in page.text and "sandbox" in page.text
    assert "nonce-" in page.headers["content-security-policy"] and page.headers["cache-control"] == "no-store"
    assert "cf_session" not in json.dumps(a.get(f"{a.b}/payments/{pid}").json())
    assert Api().client.get("/api/v1/public/pay/cashfree/nope").status_code == 404
    # Not paid yet, then paid: credited once, receipt emailed.
    assert a.post(f"{a.b}/payments/{pid}/confirm").json()["status"] == "pending"
    orders.pay_order(pid, {"upi": {"upi_id": "rupa@ybl"}}, "upi")
    _age_sync(pid)
    out = a.post(f"{a.b}/payments/{pid}/confirm").json()
    assert out["status"] == "paid" and out["method_label"] == "UPI" and out["provider_payment_id"] == "7001"
    assert a.get(a.b).json()["balance"] == 1000
    assert any(m["subject"].startswith("Payment received") for m in mailbox("accounts@chai.example"))
    # Back on the page after paying: straight to Billing.
    again = Api().client.get(f"/api/v1/public/pay/cashfree/{pid}", follow_redirects=False)
    assert again.status_code == 303 and again.headers["location"].endswith(f"/billing?payment={pid}")


def test_order_webhook_expiry_and_wrong_amount(orders, india):  # noqa: F811
    a = india
    p1 = a.post(f"{a.b}/checkout", json={"amount": "1000", "phone": "9876543210"}).json()["id"]
    orders.pay_order(p1, {"netbanking": {"netbanking_bank_name": "HDFC Bank"}}, "net_banking")
    body = json.dumps({"type": "PAYMENT_SUCCESS_WEBHOOK", "data": {"order": {"order_id": p1, "order_amount": 1180},
                                                                   "payment": {"payment_status": "SUCCESS"}}}).encode()
    assert _post_webhook(body, ts="1733390100").status_code == 200
    assert a.get(f"{a.b}/payments/{p1}").json()["method_detail"] == "HDFC Bank"
    p2 = a.post(f"{a.b}/checkout", json={"amount": "500", "phone": "9876543210"}).json()["id"]
    orders.order_rows[p2]["order_status"] = "EXPIRED"
    assert a.post(f"{a.b}/payments/{p2}/confirm").json()["status"] == "expired"
    p3 = a.post(f"{a.b}/checkout", json={"amount": "500", "phone": "9876543210"}).json()["id"]
    orders.pay_order(p3, {"upi": {"upi_id": "x@ybl"}}, "upi", amount=1.0)
    assert a.post(f"{a.b}/payments/{p3}/confirm").json()["status"] == "failed"
    assert a.get(a.b).json()["balance"] == 1000


def test_order_creation_error_is_shown_and_links_still_sync(orders, india, monkeypatch):  # noqa: F811
    a = india
    orders.orders_error = "order_creation_api is not enabled"
    r = a.post(f"{a.b}/checkout", json={"amount": "1000", "phone": "9876543210"})
    assert r.json()["error"]["code"] == "PAYMENT_PROVIDER_ERROR" and "not enabled" in r.json()["error"]["message"]
    # A link payment made before switching to orders is still confirmed through the links API.
    monkeypatch.setattr(settings, "CASHFREE_CHECKOUT", "links")
    lid = a.post(f"{a.b}/checkout", json={"amount": "1000", "phone": "9876543210"}).json()["id"]
    monkeypatch.setattr(settings, "CASHFREE_CHECKOUT", "orders")
    orders.pay(lid, {"upi": {"upi_id": "rupa@ybl"}}, "upi")
    assert a.post(f"{a.b}/payments/{lid}/confirm").json()["status"] == "paid"
