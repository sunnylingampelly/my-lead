"""Billing: wallets, trial credit, holds at launch, usage settlement, idempotency, currency
conversion, blocked launches, test top-ups, CSV export and access control."""
from decimal import Decimal

import pytest
from sqlalchemy import func, select, update

from app.core.config import settings
from app.core.database import SessionLocal
from app.models import ApplicationSettings
from app.models.billing import Wallet, WalletHold, WalletTransaction
from app.services.billing import wallet as wl
from tests.conftest import Api, invite_and_join, token_from_last_email


@pytest.fixture
def india(api_factory):
    """An Indian organization (INR wallet) with an app, a verified sender and two consented contacts."""
    a = api_factory().register("rupa@example.com", "Rupa Owner")
    a.org = a.post("/organizations", json={"name": "Chai India", "country": "IN"}).json()
    a.app_id = a.post("/applications", json={"organization_id": a.org["id"], "name": "Chai", "default_country": "IN",
                                              "timezone": "Asia/Kolkata"}).json()["id"]
    a.base = f"/apps/{a.app_id}"
    a.b = f"/organizations/{a.org['id']}/billing"
    with SessionLocal() as db:
        db.execute(update(ApplicationSettings).where(ApplicationSettings.application_id == a.app_id)
                   .values(quiet_hours_start="00:00", quiet_hours_end="00:00"))
        db.commit()
    s = a.post(f"{a.base}/email/senders", json={"from_name": "Chai", "from_email": "hi@chai.example"})
    Api().post("/public/email-senders/verify", json={"token": token_from_last_email("hi@chai.example", "/verify-sender")})
    a.sender_id = s.json()["id"]
    for name in ("asha", "ravi"):
        a.post(f"{a.base}/contacts", json={"first_name": name.title(), "email": f"{name}@example.com",
                                           "phone": "+9198765" + ("43210" if name == "asha" else "12345"),
                                           "consent": {"email": True, "sms": True, "source": "Form"}})
    return a


def email_campaign(a) -> str:
    c = a.post(f"{a.base}/email/campaigns", json={"name": "Offer"}).json()
    r = a.patch(f"{a.base}/email/campaigns/{c['id']}", json={
        "sender_id": a.sender_id, "subject": "Hi", "editor": "html", "html": "<p>Hello</p>", "audience": {"all": True}})
    assert r.status_code == 200, r.text
    return c["id"]


def set_balance(org_id: str, amount: str) -> None:
    with SessionLocal() as db:
        w = wl.get_wallet(db, org_id)
        wl.post(db, w, "adjustment", Decimal(amount) - wl.dec(w.balance), description="Test adjustment",
                idempotency_key=f"adj:{amount}:{w.balance}")
        db.commit()


def test_trial_credit_currency_and_summary(india, owner):
    a = india
    s = a.get(a.b).json()
    assert s["currency"] == "INR" and s["balance"] == 1000 and s["available"] == 1000 and s["test_mode"]
    tx = a.get(f"{a.b}/transactions").json()
    assert tx["total"] == 1 and tx["items"][0]["type"] == "trial_credit"
    # Loading again does not add a second trial credit.
    assert a.get(a.b).json()["balance"] == 1000
    # An organization without a country gets a USD wallet.
    assert owner.get(f"/organizations/{owner.org['id']}/billing").json()["currency"] == "USD"
    p = {r["country"]: r for r in s["pricing"]}
    assert not any(k.startswith("sms") for k in p["IN"])  # SMS is not offered: no SMS prices
    # Voice campaigns are AI calls only: the AI per-minute rate is the voice price shown.
    assert "voice_minute" not in p["US"]
    assert p["US"]["voice_ai_minute"] == pytest.approx(settings.VOICE_AI_PRICING["US"]["per_minute"] * 83, rel=1e-3)
    assert p["IN"]["voice_ai_minute"] == settings.VOICE_AI_PRICING["IN"]["per_minute"] and p["IN"]["chat_reply"] == 1.0


def test_email_hold_settlement_idempotent_and_released(india):
    a = india
    cid = email_campaign(a)
    rd = a.get(f"{a.base}/email/campaigns/{cid}/readiness").json()
    assert {ch["key"]: ch["ok"] for ch in rd["checks"]}["wallet"] is True
    assert a.post(f"{a.base}/email/campaigns/{cid}/send").status_code == 200
    with SessionLocal() as db:
        h = db.scalar(select(WalletHold).where(WalletHold.reference_id == cid))
        assert h is not None and h.amount == Decimal("0.1000")  # 2 emails × ₹0.05
    assert wl.run_settlement() == {"entries": 1, "released": 0}
    assert wl.run_settlement() == {"entries": 0, "released": 0}  # nothing new to charge
    s = a.get(a.b).json()
    assert s["balance"] == pytest.approx(999.90) and s["held"] == 0
    assert s["month_usage"]["by_channel"] == {"email": pytest.approx(0.10)}
    with SessionLocal() as db:
        assert db.scalar(select(WalletHold.status).where(WalletHold.reference_id == cid)) == "released"
        usage = db.scalar(select(WalletTransaction).where(WalletTransaction.type == "usage"))
        assert usage.meta["units"] == 2 and usage.application_id == a.app_id
    app_view = a.get(f"{a.base}/billing").json()
    assert app_view["month_usage"]["total"] == pytest.approx(0.10)
    csv = a.client.get(f"/api/v1{a.b}/transactions.csv", headers=a.headers)
    assert csv.status_code == 200 and "usage,email,Email usage: Offer" in csv.text


def test_org_billing_filtered_to_one_application(india, owner):
    """The one Billing page can narrow usage to an application; balance stays organization-wide and an
    application from another organization never matches anything."""
    a = india
    cid = email_campaign(a)
    assert a.post(f"{a.base}/email/campaigns/{cid}/send").status_code == 200
    wl.run_settlement()
    second = a.post("/applications", json={"organization_id": a.org["id"], "name": "Chai Two", "default_country": "IN",
                                          "timezone": "Asia/Kolkata"}).json()["id"]
    whole = a.get(a.b).json()
    mine = a.get(a.b, params={"application_id": a.app_id}).json()
    other = a.get(a.b, params={"application_id": second}).json()
    assert mine["month_usage"]["total"] == pytest.approx(0.10) == whole["month_usage"]["total"]
    assert other["month_usage"]["total"] == 0 and other["daily_usage"][-1]["amount"] == 0
    assert mine["balance"] == other["balance"] == whole["balance"]
    assert a.get(f"{a.b}/transactions", params={"application_id": second}).json()["total"] == 0
    # Another organization's application id: nothing from this wallet, and nothing about the other org.
    foreign = owner.post("/applications", json={"organization_id": owner.org["id"], "name": "Elsewhere"}).json()["id"]
    leak = a.get(a.b, params={"application_id": foreign}).json()
    assert leak["month_usage"]["total"] == 0 and leak["currency"] == "INR"
    assert all(p["application_id"] != foreign for p in leak["per_application"])


def test_low_balance_blocks_launch_and_notifies(india):
    a = india
    cid = email_campaign(a)
    set_balance(a.org["id"], "0.05")
    rd = a.get(f"{a.base}/email/campaigns/{cid}/readiness").json()
    wallet = next(ch for ch in rd["checks"] if ch["key"] == "wallet")
    assert not wallet["ok"] and "Add credit" in wallet["detail"]
    r = a.post(f"{a.base}/email/campaigns/{cid}/send")
    assert r.status_code == 422 and r.json()["error"]["code"] == "CAMPAIGN_NOT_READY"
    notes = a.get("/notifications").json()
    assert any(n["type"] == "low_balance" for n in notes["items"])


def test_holds_prevent_overspending_across_campaigns(india):
    a = india
    with SessionLocal() as db:
        w = wl.get_wallet(db, a.org["id"])
        wl.place_hold(db, a.org["id"], a.app_id, "sms_campaign", "00000000-0000-0000-0000-000000000001", 999.95, "INR",
                      "Big campaign")
        db.commit()
        assert wl.available(db, db.get(Wallet, w.id)) == Decimal("0.0500")
        with pytest.raises(Exception, match="Not enough credit"):
            wl.place_hold(db, a.org["id"], a.app_id, "email_campaign", "00000000-0000-0000-0000-000000000002", 0.10,
                          "INR", "Second")


def test_currency_conversion_into_usd_wallet(owner):
    with SessionLocal() as db:
        w = wl.get_wallet(db, owner.org["id"])
        assert w.currency == "USD"
        assert wl.convert(Decimal("83"), "INR", "USD") == Decimal("1.0000")
        assert wl.convert(Decimal("1"), "USD", "INR") == Decimal("83.0000")
        db.commit()


def test_test_credit_rules_and_permissions(india, monkeypatch):
    a = india
    r = a.post(f"{a.b}/test-credit", json={"amount": "500", "idempotency_key": "topup-0001"})
    assert r.status_code == 200 and r.json() == {"added": True, "balance": 1500.0}
    # The same request retried does not credit twice.
    assert a.post(f"{a.b}/test-credit", json={"amount": "500", "idempotency_key": "topup-0001"}).json()["added"] is False
    assert a.post(f"{a.b}/test-credit", json={"amount": "999999", "idempotency_key": "topup-0002"}).status_code == 422
    a.put(f"{a.b}/threshold", json={"low_balance_threshold": "2000"})
    assert a.get(a.b).json()["low"] is True
    viewer = invite_and_join(a, "viewer@example.com", "viewer", [a.app_id])
    assert viewer.get(a.b).status_code == 403
    manager = invite_and_join(a, "mgr@example.com", "application_manager", [a.app_id])
    assert manager.get(f"{a.base}/billing").status_code == 200
    assert manager.post(f"{a.b}/test-credit", json={"amount": "5", "idempotency_key": "topup-0003"}).status_code in (403, 404)
    monkeypatch.setattr(settings, "COMMUNICATION_MODE", "live")
    r = a.post(f"{a.b}/test-credit", json={"amount": "5", "idempotency_key": "topup-0004"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "LIVE_MODE"
    with SessionLocal() as db:
        n = db.scalar(select(func.count()).select_from(WalletTransaction))
    assert n == 2  # trial credit + one test credit; the ledger is append-only
    other = Api().register("other@example.com", "Other")
    assert other.get(a.b).status_code in (403, 404)


# ------------------------------------------------------------------ analytics

def test_analytics_cross_channel_and_csv(india):
    from app.services.email import tokens

    a = india
    cid = email_campaign(a)
    a.post(f"{a.base}/email/campaigns/{cid}/send")
    with SessionLocal() as db:
        from app.models.email import EmailMessage

        mid = db.scalar(select(EmailMessage.id).where(EmailMessage.to_email == "asha@example.com"))
    Api().client.get(f"/api/v1/t/o/{tokens.make('o', mid)}.gif")
    wl.run_settlement()
    r = a.get(f"{a.base}/analytics")
    assert r.status_code == 200, r.text
    d = r.json()
    assert len(d["points"]) == 30 and d["timezone"] == "Asia/Kolkata" and d["currency"] == "INR"
    t = d["totals"]
    assert (t["email_sent"], t["email_delivered"], t["email_opened"]) == (2, 2, 1)
    assert t["spend"] == pytest.approx(0.10) and d["rates"]["email_open"] == 50.0
    assert d["points"][-1]["email_sent"] == 2  # today, in India time
    assert d["top_campaigns"][0]["name"] == "Offer" and d["top_campaigns"][0]["rate"] == 50.0
    csv = a.client.get(f"/api/v1{a.base}/analytics/export.csv", headers=a.headers)
    assert csv.status_code == 200 and csv.text.splitlines()[0].startswith("date,email_sent")
    assert any(line.startswith("total,2.0,2.0,1.0") for line in csv.text.splitlines())
    bad = a.get(f"{a.base}/analytics?start=2026-05-01&end=2026-01-01")
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "INVALID_RANGE"
    assert a.get(f"{a.base}/analytics?start=2024-01-01&end=2026-01-01").status_code == 422
    viewer = invite_and_join(a, "viewer2@example.com", "viewer", [a.app_id])
    assert viewer.get(f"{a.base}/analytics").status_code == 200


def test_forecast_shows_days_left_and_what_pro_would_save(india):
    from decimal import Decimal

    from app.services.billing import plans
    from app.services.billing import wallet as wl
    from tests.conftest import make_pro

    a = india
    f = a.get(a.b).json()["forecast"]
    assert f["days_left"] is None and f["pro_savings"] is None  # no usage yet
    with SessionLocal() as db:
        w = wl.get_wallet(db, a.org["id"])
        wl.post(db, w, "usage", Decimal("-300"), description="Email", idempotency_key="fc-1", channel="email")
        wl.post(db, w, "usage", Decimal("-300"), description="Calls", idempotency_key="fc-2", channel="voice")
        db.commit()
    f = a.get(a.b).json()["forecast"]
    # 600 spent in 30 days = 20 a day; 400 left (1000 trial - 600) lasts 20 days.
    assert f["usage_30d"] == 600 and f["daily_average"] == 20 and f["days_left"] == 20
    # Pro takes 20% off everything but calls: 300 x 20% = 60, far below the 4,999 fee.
    assert f["pro_savings"] == {"discount": 60, "pro_price": float(plans.plan_price(plans.PRO, "INR")),
                                "net": 60 - float(plans.plan_price(plans.PRO, "INR"))}
    make_pro(a.org["id"])
    assert a.get(a.b).json()["forecast"]["pro_savings"] is None  # already on Pro


def test_wallet_currency_follows_the_country_until_money_moves(owner):
    """Created as a US organization, then changed to India: the wallet becomes INR with the INR trial credit. Once
    the wallet has usage, the country can no longer move it to another currency."""
    from app.core.database import SessionLocal
    from app.services.billing import wallet

    o = f"/organizations/{owner.org['id']}"
    assert owner.patch(o, json={"country": "US"}).status_code == 200
    s = owner.get(f"{o}/billing").json()
    assert s["currency"] == "USD" and s["balance"] == settings.TRIAL_CREDIT["USD"]
    r = owner.patch(o, json={"country": "IN"})
    assert r.status_code == 200, r.text
    s = owner.get(f"{o}/billing").json()
    assert s["currency"] == "INR" and s["balance"] == settings.TRIAL_CREDIT["INR"]
    tx = owner.get(f"{o}/billing/transactions").json()
    assert tx["total"] == 1 and tx["items"][0]["amount"] == settings.TRIAL_CREDIT["INR"]

    with SessionLocal() as db:
        w = wallet.get_wallet(db, owner.org["id"])
        wallet.post(db, w, "usage", -5, description="Test usage", idempotency_key="test-usage")
        db.commit()
    r = owner.patch(o, json={"country": "US"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "WALLET_CURRENCY_LOCKED"
    assert owner.get(o).json()["country"] == "IN" and owner.get(f"{o}/billing").json()["currency"] == "INR"


def _notes(a, type_: str) -> list[dict]:
    return [n for n in a.get("/notifications").json()["items"] if n["type"] == type_]


def _debit(org_id: str, amount: str, key: str, days_ago: int = 0) -> None:
    from datetime import timedelta

    from app.utils.time import utcnow

    with SessionLocal() as db:
        w = wl.get_wallet(db, org_id)
        tx = wl.post(db, w, "usage", Decimal("-" + amount), description="Usage", idempotency_key=key, channel="email")
        if days_ago:
            tx.created_at = utcnow() - timedelta(days=days_ago)
        db.commit()


def test_low_balance_alert_counts_holds_and_mentions_autopay(india):
    from app.models import PaymentMandate

    a = india  # 1000 INR, alert level 500
    with SessionLocal() as db:
        w = wl.get_wallet(db, a.org["id"])
        db.add(WalletHold(wallet_id=w.id, application_id=a.app_id, reference_type="email_campaign",
                          reference_id="00000000-0000-0000-0000-0000000000a1", amount=450, description="Running",
                          status="open"))
        db.add(PaymentMandate(organization_id=a.org["id"], subscription_ref="sub-test-1", status="active",
                              max_amount=5000, auto_recharge=True, recharge_below=500, recharge_amount=2000))
        db.commit()
    _debit(a.org["id"], "100", "u1")  # balance 900 is above 500, but only 450 is available
    [note] = _notes(a, "low_balance")
    assert "INR 450.00 available" in note["body"] and "UPI AutoPay will add INR 2,000.00" in note["body"]
    assert a.get(a.b).json()["low"] is True
    _debit(a.org["id"], "10", "u2")
    assert len(_notes(a, "low_balance")) == 1  # at most once a day


def test_empty_wallet_alert_once_and_reset_by_credit(india):
    a = india
    _debit(a.org["id"], "1000", "e1")
    [note] = _notes(a, "wallet_empty")
    assert note["level"] == "error" and "paused" in note["body"] and "Add credit" in note["body"]
    assert _notes(a, "low_balance") == []  # one alert, not two
    _debit(a.org["id"], "1", "e2")
    assert len(_notes(a, "wallet_empty")) == 1
    with SessionLocal() as db:
        w = wl.get_wallet(db, a.org["id"])
        assert w.low_balance_notified_at is not None  # the AI Team low_balance trigger still fires
        wl.post(db, w, "adjustment", Decimal("2000"), description="Top-up", idempotency_key="t1")
        db.commit()
        assert w.empty_notified_at is None and w.low_balance_notified_at is None
    _debit(a.org["id"], "2000", "e3")
    assert len(_notes(a, "wallet_empty")) == 2


def test_runway_alert_warns_before_the_alert_level(india):
    a = india
    set_balance(a.org["id"], "5000")
    for i in range(7):  # 100 a day over the last 7 days
        _debit(a.org["id"], "100", f"r{i}", days_ago=i)
    with SessionLocal() as db:
        assert wl.run_runway_alerts(db) == 0  # 4300 left at 100 a day lasts 43 days
    for i in range(7):
        _debit(a.org["id"], "500", f"s{i}", days_ago=i)  # now 600 a day, 800 left (above 500): about 1 day
    assert _notes(a, "low_balance") == []
    with SessionLocal() as db:
        assert wl.run_runway_alerts(db) == 1
        assert wl.run_runway_alerts(db) == 0  # not again within 3 days
    [note] = _notes(a, "wallet_runway")
    assert "about 1 day" in note["body"] and "INR 600.00 a day" in note["body"]
