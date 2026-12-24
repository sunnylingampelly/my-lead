"""Buying numbers inside Lead Orbit (Vobiz), all offline: KYC before buying, the first month charged from the wallet,
the managed account the business can't edit, monthly rent with pause and release, the requests sent to Vobiz, and
calls on a bought number billed with the telephony added."""
from datetime import timedelta
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import select

from app.core.config import settings
from app.core.database import SessionLocal
from app.models.notification import Notification
from app.models.voice import VoiceCall, VoiceCallerId, VoiceConnection
from app.providers.voice import vobiz
from app.services.voice import connections, numbers, rules, shop
from app.utils.time import utcnow
from tests import test_voice_ai
from tests.test_voice_ai import _live_call, balance, set_balance
from tests.voice_helpers import answered_ago

app_in = test_voice_ai.app_in
_clean_call_log = test_voice_ai._clean_call_log


def _rent(a, price: int = 1299) -> Decimal:
    """A month's rent in the test wallet's currency."""
    from app.services.billing import wallet as wl

    with SessionLocal() as db:
        return wl.convert(price, "INR", wl.get_wallet(db, a.org["id"]).currency)


def _verified(a) -> dict:
    r = a.post(f"{a.v}/shop/kyc", json={"business_type": "proprietorship"})
    assert r.status_code == 200, r.text
    return r.json()


def test_buying_a_number_needs_kyc_and_the_first_month_from_the_wallet(app_in):
    a = app_in
    s = a.get(f"{a.v}/shop").json()
    assert s["available"] and s["simulated"] and s["kyc_status"] == "not_started"
    assert {t["key"] for t in s["business_types"]} >= {"individual", "private_limited"}
    found = a.get(f"{a.v}/shop/numbers").json()["items"]
    assert found and all(n["number"].startswith("+91") and n["monthly_price"] == 1299 for n in found)
    pick = found[0]["number"]
    # No KYC yet: nothing can be bought.
    r = a.post(f"{a.v}/shop/numbers", json={"number": pick})
    assert r.status_code == 422 and r.json()["error"]["code"] == "KYC_REQUIRED"
    assert a.post(f"{a.v}/shop/kyc", json={"business_type": "pirate"}).status_code == 422
    assert _verified(a) == {"url": None, "kyc_status": "verified"}  # simulated: approved at once
    # An empty wallet can't pay the first month: nothing is bought.
    set_balance(a.org["id"], str(_rent(a) / 2))
    r = a.post(f"{a.v}/shop/numbers", json={"number": pick})
    assert r.status_code == 422 and r.json()["error"]["code"] == "INSUFFICIENT_BALANCE"
    with SessionLocal() as db:
        assert db.scalar(select(VoiceCallerId).where(VoiceCallerId.number == pick)) is None
    set_balance(a.org["id"], str(_rent(a) * 3))
    r = a.post(f"{a.v}/shop/numbers", json={"number": pick, "label": "Sales line"})
    assert r.status_code == 201, r.text
    n = r.json()
    assert n["number"] == pick and n["monthly_price"] == 1299 and n["currency"] == "INR" and not n["unpaid"]
    assert balance(a.org["id"]) == _rent(a) * 2
    assert a.post(f"{a.v}/shop/numbers", json={"number": "+918000000001"}).json()["error"]["code"] == "NUMBER_TAKEN"
    # A number you already have is neither listed nor bought (or charged) twice.
    assert pick not in [x["number"] for x in a.get(f"{a.v}/shop/numbers").json()["items"]]
    assert a.post(f"{a.v}/shop/numbers", json={"number": pick}).json()["error"]["code"] == "NUMBER_TAKEN"
    assert balance(a.org["id"]) == _rent(a) * 2
    # It is listed with the business's numbers, on Lead Orbit's managed account.
    items = a.get(f"{a.v}/connections").json()["items"]
    mine = next(c for c in items if c["managed"])
    assert mine["provider"] == "vobiz" and mine["provider_name"] == "Lead Orbit" and mine["kyc_status"] == "verified"
    assert [x["number"] for x in mine["numbers"]] == [pick]
    # Its credentials can't be changed, numbers can't be added by hand, and it can't be disconnected.
    for method, path, body in (("patch", f"/connections/{mine['id']}", {"credentials": {"auth_id": "x"}}),
                               ("post", f"/connections/{mine['id']}/numbers", {"number": "+918047110000"}),
                               ("delete", f"/connections/{mine['id']}", None)):
        r = getattr(a, method)(f"{a.v}{path}", **({"json": body} if body else {}))
        assert r.status_code == 422 and r.json()["error"]["code"] == "MANAGED", (path, r.text)
    # Campaigns can call from it.
    with SessionLocal() as db:
        c = numbers.pick_caller(db, application_id=a.app_id, country="IN", kind=("series_160", "exophone"),
                                contact_id="c-1")
        assert c.number == pick and c.provider == "vobiz"
    # Removing it gives it back.
    assert a.delete(f"{a.v}/numbers/{n['id']}").status_code == 204
    with SessionLocal() as db:
        assert db.get(VoiceCallerId, n["id"]) is None


def test_monthly_rent_pauses_then_releases_an_unpaid_number(app_in):
    a = app_in
    _verified(a)
    set_balance(a.org["id"], str(_rent(a)))
    pick = a.get(f"{a.v}/shop/numbers").json()["items"][1]["number"]
    nid = a.post(f"{a.v}/shop/numbers", json={"number": pick}).json()["id"]
    # 30 days later the wallet is short: the number is paused and the admins are told.
    set_balance(a.org["id"], str(_rent(a) / 2))
    with SessionLocal() as db:
        db.get(VoiceCallerId, nid).paid_until = utcnow() - timedelta(hours=1)
        db.commit()
        assert shop.renew_due(db) == 1
    with SessionLocal() as db:
        n = db.get(VoiceCallerId, nid)
        assert n.status == "unpaid" and n.renewal_failed_at is not None
        assert numbers.pick_caller(db, application_id=a.app_id, country="IN", kind="exophone",
                                   contact_id="c-1").provider == "simulation"
        assert db.scalar(select(Notification).where(Notification.type == "voice_number_unpaid"))
    assert a.get(f"{a.v}/connections").json()["items"][0]["numbers"][0]["unpaid"] is True
    # After a top-up the business pays at once and the number works again.
    assert a.post(f"{a.v}/shop/numbers/{nid}/pay").json()["error"]["code"] == "INSUFFICIENT_BALANCE"
    set_balance(a.org["id"], str(_rent(a) * 2))
    r = a.post(f"{a.v}/shop/numbers/{nid}/pay")
    assert r.status_code == 200 and r.json()["unpaid"] is False and r.json()["status"] == "active"
    assert balance(a.org["id"]) == _rent(a)
    # Unpaid again, and still unpaid after the grace period: released.
    set_balance(a.org["id"], "0")
    with SessionLocal() as db:
        n = db.get(VoiceCallerId, nid)
        n.paid_until = utcnow() - timedelta(hours=3)  # a different due time from the one just paid
        db.commit()
        shop.renew_due(db)
        n = db.get(VoiceCallerId, nid)
        n.renewal_failed_at = utcnow() - timedelta(days=settings.VOICE_NUMBER_GRACE_DAYS + 1)
        db.commit()
        shop.renew_due(db)
    with SessionLocal() as db:
        assert db.get(VoiceCallerId, nid) is None


def test_prices():
    assert shop.price_for(430) == Decimal("1299")
    assert shop.price_for(0) == shop.MIN_PRICE
    assert shop.price_for("bad") == shop.MIN_PRICE
    call = VoiceCall(country="IN", agent_id="agent", provider="vobiz")
    assert rules.call_price(call) == pytest.approx(4.99 + settings.VOICE_NUMBER_MINUTE_INR)
    call.provider = "plivo"
    assert rules.call_price(call) == pytest.approx(4.99)


# ------------------------------------------------------------------ what is sent to Vobiz


class _FakeHttp:
    def __init__(self, replies: dict):
        self.replies, self.sent = replies, []

    def __call__(self, method, url, headers=None, timeout=None, **kw):
        self.sent.append((method, url, headers, kw.get("json"), kw.get("params")))
        for key, (code, body) in self.replies.items():
            if key in url:
                return httpx.Response(code, json=body)
        return httpx.Response(200, json={})


def test_vobiz_requests(monkeypatch):
    fake = _FakeHttp({
        "sub-accounts/SA_1/kyc-sessions": (201, {"widget_url": "https://kyc.vobiz.ai/s/abc"}),
        "kyc/status": (200, {"overall_status": "verified", "kyc_calls_blocked": False}),
        "sub-accounts/": (200, {"sub_account": {"auth_id": "SA_1", "auth_token": "tok-1"}}),
        "inventory/numbers": (200, {"items": [{"e164": "+918071234567", "region": "Bengaluru", "monthly_fee": 430}]}),
        "Call/dead": (404, {"error": "not found"}),
        "Call/old-1": (200, {"call_status": "completed"}),
        "Call/live-1": (200, {"call_status": "in-progress"}),
    })
    monkeypatch.setattr(vobiz.httpx, "request", fake)
    p = vobiz.VobizPartner("MA_MASTER", "master-secret")
    assert p.create_sub_account("Lead Orbit - Acme", "o@acme.test", "individual") == ("SA_1", "tok-1")
    method, url, headers, body, _ = fake.sent[-1]
    assert url.endswith("/accounts/MA_MASTER/sub-accounts/") and body["kyc_mode"] == "customer_use"
    assert headers == {"X-Auth-ID": "MA_MASTER", "X-Auth-Token": "master-secret"}
    assert p.kyc_session("SA_1", "https://app.test/back") == "https://kyc.vobiz.ai/s/abc"
    assert fake.sent[-1][3]["flow_type"] == "redirect"
    assert p.kyc_status("SA_1")["overall_status"] == "verified"
    assert p.inventory("IN", "80")[0]["e164"] == "+918071234567" and fake.sent[-1][4]["search"] == "80"
    p.purchase("+918071234567")
    assert fake.sent[-1][3] == {"e164": "+918071234567", "currency": "INR"}
    p.assign("+918071234567", "SA_1")
    assert fake.sent[-1][1].endswith("/account/MA_MASTER/numbers/%2B918071234567/assign-subaccount")
    p.release("+918071234567")
    assert fake.sent[-1][0] == "DELETE" and fake.sent[-1][1].endswith("/numbers/%2B918071234567")
    # The workspace's sub-account: inbound set-up and live-call checks.
    c = vobiz.VobizVoiceProvider("SA_1", "tok-1")
    c.configure_inbound("+918071234567", "app-9")
    assert fake.sent[-1][1].endswith("/Account/SA_1/numbers/%2B918071234567/application")
    assert fake.sent[-1][3] == {"application_id": "app-9"}
    assert c.call_live("dead") is False and c.call_live("live-1") is True
    assert c.call_live("old-1") is False  # a finished call's id can't be replayed as a new inbound call
    # A KYC link must be on vobiz.ai.
    monkeypatch.setattr(vobiz.httpx, "request", _FakeHttp({"kyc-sessions": (201, {"widget_url": "https://evil.test/k"})}))
    with pytest.raises(ValueError):
        p.kyc_session("SA_1", "https://app.test/back")
    monkeypatch.setattr(vobiz.httpx, "request", _FakeHttp({"": (401, {})}))
    with pytest.raises(vobiz.ProviderAuthError):
        p.kyc_status("SA_1")


def test_vobiz_hangup_without_duration_uses_the_answer_and_end_times():
    p = vobiz.parse_callback({"CallUUID": "u1", "CallStatus": "completed", "AnswerTime": "2026-12-24 10:00:05",
                              "EndTime": "2026-12-24 10:01:15"})
    assert p["sid"] == "u1" and p["talk_seconds"] == 70
    assert vobiz.parse_callback({"CallStatus": "completed", "Duration": "12"})["talk_seconds"] == 12
    assert vobiz.parse_callback({"CallStatus": "completed", "AnswerTime": "x"})["talk_seconds"] == 0


class _FakePartner:
    def __init__(self):
        self.calls = []
        self.kyc = {"overall_status": "pending", "kyc_calls_blocked": True}

    def create_sub_account(self, name, email, business_type):
        self.calls.append(("sub", business_type, email))
        return "SA_LIVE1", "tok-live"

    def kyc_session(self, sub_id, redirect_url):
        self.calls.append(("kyc", redirect_url))
        return "https://kyc.vobiz.ai/s/xyz"

    def kyc_status(self, sub_id):
        return self.kyc

    def inventory(self, country="IN", search=None, per_page=50):
        return [{"e164": "+918071234567", "region": "Bengaluru", "monthly_fee": 500}]

    def purchase(self, e164, currency="INR"):
        self.calls.append(("buy", e164))
        return {}

    def assign(self, e164, sub_id):
        self.calls.append(("assign", e164, sub_id))

    def release(self, e164):
        self.calls.append(("release", e164))


def test_live_kyc_and_purchase_go_through_vobiz(app_in, monkeypatch):
    a = app_in
    fake = _FakePartner()
    monkeypatch.setattr(settings, "COMMUNICATION_MODE", "live")
    monkeypatch.setattr(settings, "VOBIZ_AUTH_ID", None)
    assert a.get(f"{a.v}/shop").json()["available"] is False  # live calls but no Vobiz account: buying is off
    r = a.post(f"{a.v}/shop/kyc", json={"business_type": "individual"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "SHOP_UNAVAILABLE"
    monkeypatch.setattr(settings, "VOBIZ_AUTH_ID", "MA_MASTER")
    monkeypatch.setattr(settings, "VOBIZ_AUTH_TOKEN", "master-secret")
    monkeypatch.setattr(shop, "_partner", lambda: fake)
    r = a.post(f"{a.v}/shop/kyc", json={"business_type": "individual"})
    assert r.json() == {"url": "https://kyc.vobiz.ai/s/xyz", "kyc_status": "pending"}
    # The sub-account logs in as a Lead Orbit address, never the customer's (they can't take it over).
    assert fake.calls[0][:2] == ("sub", "individual") and fake.calls[0][2].endswith("@leadorbit.si")
    assert fake.calls[0][2].startswith("numbers+")
    assert fake.calls[1][1].endswith(f"/apps/{a.app_id}/voice/numbers?kyc=done")
    set_balance(a.org["id"], str(_rent(a) * 3))
    r = a.post(f"{a.v}/shop/numbers", json={"number": "+918071234567"})
    assert r.json()["error"]["code"] == "KYC_REQUIRED"  # Vobiz still says pending
    fake.kyc = {"overall_status": "", "kyc_calls_blocked": False}
    assert a.get(f"{a.v}/shop?check=true").json()["kyc_status"] == "pending"  # only Vobiz's verdict counts
    fake.kyc = {"overall_status": "verified", "kyc_calls_blocked": False}
    assert a.get(f"{a.v}/shop?check=true").json()["kyc_status"] == "verified"
    r = a.post(f"{a.v}/shop/numbers", json={"number": "+918071234567"})
    assert r.status_code == 201 and r.json()["monthly_price"] == 1499
    assert ("buy", "+918071234567") in fake.calls and ("assign", "+918071234567", "SA_LIVE1") in fake.calls
    with SessionLocal() as db:
        conn = db.scalar(select(VoiceConnection).where(VoiceConnection.application_id == a.app_id))
        assert conn.managed and connections.creds(conn) == {"auth_id": "SA_LIVE1", "auth_token": "tok-live"}
    assert "tok-live" not in a.get(f"{a.v}/connections").text
    assert a.delete(f"{a.v}/numbers/{r.json()['id']}").status_code == 204
    assert ("release", "+918071234567") in fake.calls


def test_a_call_on_a_bought_number_is_billed_with_the_telephony(app_in):
    a = app_in
    _verified(a)
    set_balance(a.org["id"], str(_rent(a) * 5))
    call_id, cid = _live_call(a)  # set up before buying: the estimate then still shows the plain AI rate
    pick = a.get(f"{a.v}/shop/numbers").json()["items"][2]["number"]
    a.post(f"{a.v}/shop/numbers", json={"number": pick})
    # With a bought number, estimates and wallet holds include its telephony.
    cost = a.get(f"{a.v}/campaigns/{cid}/readiness").json()["cost"]
    assert cost["per_minute"] == pytest.approx(4.99 + settings.VOICE_NUMBER_MINUTE_INR)
    with SessionLocal() as db:
        conn = db.scalar(select(VoiceConnection).where(VoiceConnection.application_id == a.app_id,
                                                       VoiceConnection.managed.is_(True)))
        call = db.get(VoiceCall, call_id)
        call.provider, call.status, call.answered_at, call.ended_at = "vobiz", "dialing", None, None
        db.commit()
        answer = connections.answer_url(conn, call_id, call.attempts).split("/api/v1", 1)[1]
        status = connections.status_url(conn, call_id, call.attempts).split("/api/v1", 1)[1]
    r = a.client.post(f"/api/v1{answer}", data={"CallUUID": "vb-1", "CallStatus": "in-progress"})
    assert r.status_code == 200 and f"/public/voice/stream/vobiz/{call_id}/" in r.text
    a.client.post(f"/api/v1{status}", data={"CallUUID": "vb-1", "CallStatus": "in-progress"})
    answered_ago(call_id, 80)
    done = {"CallUUID": "vb-1", "CallStatus": "completed", "AnswerTime": "2026-12-24 10:00:00",
            "EndTime": "2026-12-24 10:01:15"}
    assert a.client.post(f"/api/v1{status}", data=done).status_code == 204
    with SessionLocal() as db:
        call = db.get(VoiceCall, call_id)
        assert call.status == "completed" and call.duration_seconds == 75 and call.billable_minutes == 2
        assert float(call.cost) == pytest.approx(2 * (4.99 + settings.VOICE_NUMBER_MINUTE_INR))
    # Another provider's token can't report on it.
    assert a.client.post(f"/api/v1/webhooks/voice/vobiz/{'z' * 40}/status/{call_id}/1", data=done).status_code == 401


def test_shop_safety(app_in, monkeypatch):
    """Production never sells made-up numbers; a bought number can't be moved to your own account; a release Vobiz
    doesn't take is retried; deleting the workspace gives its numbers back."""
    a = app_in
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    assert a.get(f"{a.v}/shop").json()["available"] is False
    assert a.post(f"{a.v}/shop/kyc", json={"business_type": "individual"}).json()["error"]["code"] == "SHOP_UNAVAILABLE"
    monkeypatch.setattr(settings, "ENVIRONMENT", "test")
    _verified(a)
    set_balance(a.org["id"], str(_rent(a) * 5))
    picks = [x["number"] for x in a.get(f"{a.v}/shop/numbers").json()["items"][3:5]]
    ids = [a.post(f"{a.v}/shop/numbers", json={"number": p}).json()["id"] for p in picks]
    from tests.voice_helpers import connect_provider

    own = connect_provider(a, "plivo")
    r = a.post(f"{a.v}/connections/{own['id']}/numbers", json={"number": picks[0], "kind": "exophone"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "NUMBER_BOUGHT_HERE"
    # Vobiz is down when the number is released: it stays (not callable, not charged) and is retried.
    calls = []

    def flaky(number):
        calls.append(number)
        return len(calls) > 1

    monkeypatch.setattr(shop, "_release_at_vobiz", flaky)
    monkeypatch.setattr(shop, "_is_sim", lambda conn: False)  # as if this were a real Vobiz number
    assert a.delete(f"{a.v}/numbers/{ids[0]}").status_code == 204
    with SessionLocal() as db:
        n = db.get(VoiceCallerId, ids[0])
        assert n.status == "releasing" and n.outbound is False
        assert numbers.pick_caller(db, application_id=a.app_id, country="IN", kind="exophone",
                                   contact_id="c-9").number != picks[0]
        shop.renew_due(db)
    with SessionLocal() as db:
        assert db.get(VoiceCallerId, ids[0]) is None and len(calls) == 2
    # Deleting the workspace gives the rest back and removes its account.
    monkeypatch.setattr(shop, "_release_at_vobiz", lambda number: True)
    with SessionLocal() as db:
        from app.models import Application
        from app.services import application_service

        application_service.soft_delete(db, db.get(Application, a.app_id), actor_user_id=None, summary="test")
        db.commit()
        assert db.get(VoiceCallerId, ids[1]) is None
        assert shop.managed(db, a.app_id) is None
