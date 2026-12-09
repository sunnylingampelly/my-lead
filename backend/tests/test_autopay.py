"""UPI AutoPay: a Cashfree on-demand mandate tops up the wallet for a Pro renewal the wallet cannot cover and when
the balance falls below a chosen level. Debits are confirmed only from Cashfree's API, carry GST and an invoice, and
never touch the real Cashfree (every HTTP call goes to a fake)."""
import json
from datetime import timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.core.database import SessionLocal
from app.models.billing import Subscription
from app.models.payment import Payment, PaymentMandate
from app.providers import payments as pp
from app.services.billing import autopay, plans
from app.utils.time import utcnow
from tests.test_cashfree_flow import _post_webhook, cf  # noqa: F401  (fixture)
from tests.test_invoices import FakeResp
from tests.test_razorpay_flow import _age_sync, india, seller_details  # noqa: F401  (fixtures)


class FakeMandates:
    def __init__(self):
        self.subs: dict[str, dict] = {}
        self.pays: dict[str, list] = {}
        self.charges: list[dict] = []
        self.cancelled: list[str] = []
        self.refuse_charge = False

    def post(self, url, json=None, headers=None, timeout=None, **kw):
        assert headers["x-client-secret"] == "cf_secret" and "sandbox.cashfree.com" in url
        path = url.split("/pg/", 1)[1]
        if path == "subscriptions":
            sid = json["subscription_id"]
            assert headers["x-idempotency-key"] == sid
            self.subs[sid] = {"subscription_id": sid, "cf_subscription_id": "cf_" + sid[:6],
                              "subscription_status": "INITIALIZED", "request": json}
            return FakeResp(200, {**self.subs[sid], "subscription_session_id": "sub_session_" + sid[:6]})
        if path == "subscriptions/pay":
            if self.refuse_charge:
                return FakeResp(400, {"message": "subscription is not active"})
            self.charges.append(json)
            self.pays.setdefault(json["subscription_id"], []).append(
                {"payment_id": json["payment_id"], "cf_payment_id": 880 + len(self.charges),
                 "payment_status": "INITIALIZED", "payment_amount": json["payment_amount"], "cf_order_id": "ord_1"})
            return FakeResp(200, {"cf_payment_id": 880 + len(self.charges), "payment_status": "INITIALIZED"})
        if path.endswith("/manage"):
            sid = path.split("/")[1]
            assert json == {"subscription_id": sid, "action": "CANCEL"}
            self.cancelled.append(sid)
            self.subs[sid]["subscription_status"] = "CANCELLED"
            return FakeResp(200, self.subs[sid])
        return FakeResp(404, {"message": "?"})

    def get(self, url, headers=None, timeout=None, **kw):
        path = url.split("/pg/", 1)[1]
        parts = path.split("/")
        if parts[0] == "subscriptions" and len(parts) == 3 and parts[2] == "payments":
            return FakeResp(200, self.pays.get(parts[1], []))
        if parts[0] == "subscriptions" and len(parts) == 2 and parts[1] in self.subs:
            s = self.subs[parts[1]]
            return FakeResp(200, {k: v for k, v in s.items() if k != "request"})
        return FakeResp(404, {"message": "not found"})

    def approve(self, sid: str):
        self.subs[sid]["subscription_status"] = "ACTIVE"
        self.subs[sid]["authorization_details"] = {"authorization_status": "ACTIVE", "payment_method": "rupa@okaxis"}

    def settle(self, sid: str, status: str = "SUCCESS", amount: float | None = None):
        for row in self.pays[sid]:
            row["payment_status"] = status
            if amount is not None:
                row["payment_amount"] = amount
            if status == "FAILED":
                row["failure_details"] = {"failure_reason": "insufficient funds"}


@pytest.fixture
def ap(cf, monkeypatch):  # noqa: F811
    fake = FakeMandates()
    monkeypatch.setattr(pp.httpx, "post", fake.post)
    monkeypatch.setattr(pp.httpx, "get", fake.get)
    return fake


def _setup(a, fake, **over) -> str:
    body = {"max_amount": "5000", "phone": "98765 43210", "auto_renew": True, "auto_recharge": True,
            "recharge_below": "200", "recharge_amount": "1000", **over}
    r = a.post(f"{a.b}/autopay", json=body)
    assert r.status_code == 200, r.text
    out = r.json()
    mid = out["mandate"]["id"]
    assert out["session_id"] == "sub_session_" + mid[:6] and out["mode"] == "sandbox"
    fake.approve(mid)
    assert a.post(f"{a.b}/autopay/{mid}/confirm").json()["status"] == "active"
    return mid


def _run(now=None) -> dict:
    with SessionLocal() as db:
        out = autopay.run(db, now)
        db.commit()
        return out


def test_setup_validation_mandate_request_and_approval(ap, india):  # noqa: F811
    a = india
    assert a.get(f"{a.b}/autopay").json()["available"] is True
    bad = {"max_amount": "50000", "phone": "9876543210", "auto_renew": True}
    assert a.post(f"{a.b}/autopay", json=bad).json()["error"]["code"] == "INVALID_AMOUNT"  # above the UPI limit
    r = a.post(f"{a.b}/autopay", json={"max_amount": "2000", "phone": "9876543210", "auto_recharge": True,
                                       "recharge_below": "100", "recharge_amount": "1900"})
    assert r.json()["error"]["details"]["field"] == "recharge_amount"  # 1900 + GST does not fit in 2000
    assert a.post(f"{a.b}/autopay", json={"max_amount": "2000", "auto_renew": True}).json()["error"]["code"] == \
        "PHONE_REQUIRED"
    mid = _setup(a, ap)
    sent = ap.subs[mid]["request"]
    assert sent["plan_details"]["plan_type"] == "ON_DEMAND" and sent["plan_details"]["plan_max_amount"] == 5000.0
    assert sent["authorization_details"] == {"authorization_amount": 1, "authorization_amount_refund": True,
                                             "payment_methods": ["upi"]}
    assert sent["customer_details"]["customer_phone"] == "9876543210"
    assert sent["subscription_meta"]["return_url"].endswith(f"/billing?autopay={mid}")
    o = a.get(f"{a.b}/autopay").json()
    assert o["mandate"]["status"] == "active" and o["mandate"]["upi_handle"] == "rupa@okaxis"
    # Only one at a time.
    assert a.post(f"{a.b}/autopay", json={"max_amount": "3000", "phone": "9876543210"}).json()["error"]["code"] == \
        "AUTOPAY_EXISTS"


def test_low_balance_recharge_is_credited_only_when_cashfree_confirms(ap, india):  # noqa: F811
    a = india
    mid = _setup(a, ap)
    assert _run()["recharge"] == 1  # balance 0 < 200
    assert len(ap.charges) == 1
    c = ap.charges[0]
    assert c["payment_type"] == "CHARGE" and c["payment_amount"] == 1180.0 and c["subscription_id"] == mid
    assert c["payment_schedule_date"].endswith("T10:00:00+05:30")  # next day: UPI pre-debit notice
    assert _run()["recharge"] == 0  # one debit at a time
    pid = ap.charges[0]["payment_id"]
    assert a.get(a.b).json()["balance"] == 0
    # A webhook body alone never credits: Cashfree's API still says INITIALIZED.
    body = json.dumps({"type": "SUBSCRIPTION_PAYMENT_SUCCESS", "data": {
        "subscription_id": mid, "payment_id": pid, "payment_status": "SUCCESS", "payment_amount": 1180}}).encode()
    assert _post_webhook(body).status_code == 200
    assert a.get(a.b).json()["balance"] == 0
    ap.settle(mid)
    assert _post_webhook(body, ts="1733390001").status_code == 200
    assert a.get(a.b).json()["balance"] == 1000
    with SessionLocal() as db:
        p = db.get(Payment, pid)
        assert p.status == "paid" and p.meta["invoice_number"] and p.meta["method_label"] == "UPI AutoPay"
    _age_sync(pid)
    with SessionLocal() as db:  # syncing again never credits twice
        from app.services.billing import payments

        payments.sync(db, db.get(Payment, pid), force=True)
        db.commit()
    assert a.get(a.b).json()["balance"] == 1000
    assert _run()["recharge"] == 0  # balance is above 200 now


def test_failed_debit_waits_a_day_and_wrong_amount_never_credits(ap, india):  # noqa: F811
    a = india
    mid = _setup(a, ap)
    _run()
    ap.settle(mid, "FAILED")
    pid = ap.charges[0]["payment_id"]
    assert a.get(f"{a.b}/payments/{pid}").json()["status"] == "pending"
    with SessionLocal() as db:
        from app.services.billing import payments

        assert payments.sync(db, db.get(Payment, pid), force=True) == "failed"
        db.commit()
    assert _run()["skipped"] == 1 and len(ap.charges) == 1
    assert _run(utcnow() + timedelta(hours=25))["recharge"] == 1
    ap.pays[mid] = [r for r in ap.pays[mid] if r["payment_id"] == ap.charges[1]["payment_id"]]
    ap.settle(mid, amount=118.0)
    with SessionLocal() as db:
        from app.services.billing import payments

        assert payments.sync(db, db.get(Payment, ap.charges[1]["payment_id"]), force=True) == "failed"
        db.commit()
    assert a.get(a.b).json()["balance"] == 0


def test_renewal_shortfall_is_topped_up_before_the_period_ends(ap, india):  # noqa: F811
    a = india
    _setup(a, ap, max_amount="10000", auto_recharge=False, recharge_below=None, recharge_amount=None)
    with SessionLocal() as db:
        sub = db.scalar(select(Subscription).where(Subscription.organization_id == a.org["id"]))
        if sub is None:
            sub = Subscription(organization_id=a.org["id"])
            db.add(sub)
        sub.plan, sub.status = plans.PRO, "active"
        sub.current_period_start = utcnow() - timedelta(days=20)
        sub.current_period_end = utcnow() + timedelta(days=10)
        db.commit()
    assert _run() == {"renewal": 0, "recharge": 0, "skipped": 0}  # not due yet
    with SessionLocal() as db:
        sub = db.scalar(select(Subscription).where(Subscription.organization_id == a.org["id"]))
        sub.current_period_end = utcnow() + timedelta(days=2)
        period = sub.current_period_end
        db.commit()
    assert _run()["renewal"] == 1
    price = Decimal(str(plans.plan_price(plans.PRO, "INR")))
    with SessionLocal() as db:
        p = db.get(Payment, ap.charges[0]["payment_id"])
        assert Decimal(str(p.amount)) == max(price, Decimal("500")) and p.meta["purpose"] == "renewal"
        assert p.meta["renewal_for"] == period.isoformat()
    # A scheduled switch to Starter needs no renewal money.
    with SessionLocal() as db:
        db.get(Payment, ap.charges[0]["payment_id"]).status = "failed"
        sub = db.scalar(select(Subscription).where(Subscription.organization_id == a.org["id"]))
        sub.cancel_at_period_end = True
        db.commit()
    assert _run(utcnow() + timedelta(hours=25))["renewal"] == 0


def test_cancel_and_customer_revocation(ap, india):  # noqa: F811
    a = india
    mid = _setup(a, ap)
    assert a.delete(f"{a.b}/autopay").status_code == 204
    assert ap.cancelled == [mid] and a.get(f"{a.b}/autopay").json()["mandate"] is None
    assert _run()["recharge"] == 0
    mid2 = _setup(a, ap)
    ap.subs[mid2]["subscription_status"] = "CUSTOMER_CANCELLED"  # revoked in the UPI app
    body = json.dumps({"type": "SUBSCRIPTION_STATUS_CHANGED", "data": {
        "subscription_details": {"subscription_id": mid2, "subscription_status": "CUSTOMER_CANCELLED"}}}).encode()
    assert _post_webhook(body, ts="1733390005").status_code == 200
    with SessionLocal() as db:
        assert db.get(PaymentMandate, mid2).status == "cancelled"
    assert a.get(f"{a.b}/autopay").json()["mandate"] is None


def test_simulation_mode_and_non_inr_wallets_cannot_use_autopay(api_factory, monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "PAYMENTS_MODE", "simulation")
    a = api_factory().register("sam@example.com", "Sam")
    org = a.post("/organizations", json={"name": "Sam US", "country": "US"}).json()
    o = a.get(f"/organizations/{org['id']}/billing/autopay").json()
    assert o["available"] is False and "INR" in o["reason"]
    r = a.post(f"/organizations/{org['id']}/billing/autopay", json={"max_amount": "1000", "phone": "9876543210"})
    assert r.json()["error"]["code"] == "AUTOPAY_UNAVAILABLE"


def test_approval_page_runs_cashfree_subscription_checkout(ap, india):  # noqa: F811
    a = india
    r = a.post(f"{a.b}/autopay", json={"max_amount": "3000", "phone": "9876543210", "auto_renew": True}).json()
    mid = r["mandate"]["id"]
    assert r["checkout_url"].endswith(f"/api/v1/public/pay/cashfree-autopay/{mid}")
    page = a.client.get(f"/api/v1/public/pay/cashfree-autopay/{mid}")
    assert page.status_code == 200 and "subscriptionsCheckout" in page.text and "sub_session_" in page.text
    assert "nonce-" in page.headers["content-security-policy"]
    ap.approve(mid)
    a.post(f"{a.b}/autopay/{mid}/confirm")
    back = a.client.get(f"/api/v1/public/pay/cashfree-autopay/{mid}", follow_redirects=False)
    assert back.status_code == 303 and back.headers["location"].endswith(f"/billing?autopay={mid}")
    assert a.client.get("/api/v1/public/pay/cashfree-autopay/nope").status_code == 404


def test_without_gst_registration_debits_exactly_the_credit_and_issues_a_receipt(ap, api_factory, monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "GST_REGISTERED", False)
    for k in ("SELLER_GSTIN", "SELLER_STATE_CODE", "SELLER_PAN"):
        monkeypatch.setattr(settings, k, None)
    a = api_factory().register("ravi@example.com", "Ravi Kumar")
    a.org = a.post("/organizations", json={"name": "Dosa Co", "country": "IN"}).json()
    a.b = f"/organizations/{a.org['id']}/billing"  # no billing details: not needed without GST
    o = a.get(f"{a.b}/autopay").json()
    assert o["gst"] is False and o["pro_renewal_gross"] == float(plans.plan_price(plans.PRO, "INR"))
    # 1,900 fits a 2,000 limit when no GST is added.
    mid = _setup(a, ap, max_amount="2000", recharge_below="100", recharge_amount="1900")
    assert _run()["recharge"] == 1
    assert ap.charges[0]["payment_amount"] == 1900.0
    ap.settle(mid)
    with SessionLocal() as db:
        from app.services.billing import payments

        p = db.get(Payment, ap.charges[0]["payment_id"])
        payments.sync(db, p, force=True)
        db.commit()
        assert p.status == "paid" and float(p.tax_amount) == 0
    inv = a.get(f"{a.b}/invoices").json()["items"][0]
    assert (inv["tax"], inv["total"], inv["tax_treatment"]) == (0, 1900, "no_gst")
    assert a.get(a.b).json()["balance"] == 1900


def test_inactive_cashfree_profile_gets_a_clear_message_and_can_be_switched_off(ap, india, monkeypatch):  # noqa: F811
    """Cashfree answers "Profile is inactive" until it activates Subscriptions (UPI AutoPay) on the account."""
    from app.core.config import settings

    a = india

    def inactive(url, json=None, headers=None, timeout=None):
        return FakeResp(400, {"message": "Profile is inactive.", "code": "request_invalid"})

    monkeypatch.setattr(pp.httpx, "post", inactive)
    r = a.post(f"{a.b}/autopay", json={"max_amount": "2000", "phone": "9876543210", "auto_renew": True})
    assert r.status_code == 422 and r.json()["error"]["code"] == "AUTOPAY_UNAVAILABLE"
    assert "isn't available yet" in r.json()["error"]["message"]
    monkeypatch.setattr(settings, "AUTOPAY_ENABLED", False)
    s = a.get(f"{a.b}/autopay").json()
    assert s["available"] is False and "not set up" in s["reason"]
