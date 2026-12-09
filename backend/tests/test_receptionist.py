"""Inbound AI receptionist: taking a dedicated US number (charged monthly from the wallet, one included on Pro,
taken out of the outbound pool), an incoming Telnyx call answered and handed to the agent, booking a meeting from
the conversation ([BOOK|...] marker), renewals (pause when unpaid, release after the grace period) and releasing.

Telnyx is the FakeTelnyx from voice_helpers; the AI reply stream is faked: nothing reaches the network."""
import base64
import json
import time
from datetime import timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select, update

from app.core.config import settings
from app.core.database import SessionLocal
from app.models import ApplicationSettings, Notification
from app.models.booking import Booking
from app.models.voice import PhoneNumber, VoiceCall, VoiceReceptionist
from app.services.billing import wallet as wl
from app.services.voice import ai, numbers, receptionist, relay
from app.utils.time import utcnow
from tests.conftest import make_pro
from tests.test_booking_pages import _page
from tests.voice_helpers import TelnyxHooks, add_pool_number

pytestmark = pytest.mark.real_plans  # Starter as in production: Pro's included number really is Pro's


def _balance(org_id: str) -> Decimal:
    with SessionLocal() as db:
        return wl.dec(wl.get_wallet(db, org_id).balance)


def _set_balance(org_id: str, amount: str) -> None:
    with SessionLocal() as db:
        w = wl.get_wallet(db, org_id)
        wl.post(db, w, "adjustment", Decimal(amount) - wl.dec(w.balance), description="Test adjustment",
                idempotency_key=f"adj:{amount}:{w.balance}:{utcnow().timestamp()}")
        db.commit()


@pytest.fixture
def rc(owner):
    a = owner
    r = a.post("/applications", json={"organization_id": a.org["id"], "name": "US clinic", "default_country": "US",
                                      "timezone": "America/New_York"})
    a.app_id = r.json()["id"]
    a.app = {"id": a.app_id}
    a.v = f"/apps/{a.app_id}/voice"
    a.b = f"/apps/{a.app_id}/bookings"
    with SessionLocal() as db:
        db.execute(update(ApplicationSettings).where(ApplicationSettings.application_id == a.app_id)
                   .values(business_name="Smile Dental"))
        db.commit()
    ag = a.post(f"{a.v}/agents", json={"name": "Maya", "template": "lead_qualification"}).json()
    assert a.post(f"{a.v}/agents/{ag['id']}/activate").status_code == 200
    a.agent_id = ag["id"]
    _set_balance(a.org["id"], "5000")
    add_pool_number("+12125550101", "US", "local")
    add_pool_number("+12125550102", "US", "local")
    return a


def _create(a, **extra):
    r = a.post(f"{a.v}/receptionists", json={"name": "Front desk", "agent_id": a.agent_id, **extra})
    assert r.status_code == 201, r.text
    return r.json()


def test_taking_a_number_charges_the_wallet_and_leaves_the_outbound_pool(rc):
    a = rc
    before = _balance(a.org["id"])
    meta = a.get(f"{a.v}/receptionists").json()["meta"]
    assert meta["monthly_price_usd"] == 3.0
    r = _create(a)
    assert r["number"] == "+12125550101" and r["status"] == "active" and not r["included"]
    with SessionLocal() as db:
        w = wl.get_wallet(db, a.org["id"])
        expected = wl.convert(Decimal("3"), "USD", w.currency)
        pn = db.scalar(select(PhoneNumber).where(PhoneNumber.number == r["number"]))
        assert pn.status == "assigned" and pn.application_id == a.app_id
        # Outbound calls never use it.
        assert numbers.pick_caller(db, country="US", kind="local", contact_id="x").number == "+12125550102"
    assert _balance(a.org["id"]) == before - expected
    # Its inbound campaign never shows in the campaign list.
    assert a.get(f"{a.v}/campaigns").json()["total"] == 0

    # Not enough money: refused, nothing taken.
    _set_balance(a.org["id"], "0")
    add_pool_number("+12125550103", "US", "local")
    r2 = a.post(f"{a.v}/receptionists", json={"agent_id": a.agent_id})
    assert r2.status_code == 422 and r2.json()["error"]["code"] == "INSUFFICIENT_BALANCE"

    # Releasing gives the number back to the pool.
    assert a.delete(f"{a.v}/receptionists/{r['id']}").status_code == 204
    with SessionLocal() as db:
        assert db.scalar(select(PhoneNumber.status).where(PhoneNumber.number == r["number"])) == "available"
    assert a.get(f"{a.v}/receptionists").json()["items"] == []


def test_pro_includes_one_number(rc):
    a = rc
    make_pro(a.org["id"])
    before = _balance(a.org["id"])
    first = _create(a)
    assert first["included"] and _balance(a.org["id"]) == before
    second = _create(a)
    assert not second["included"] and _balance(a.org["id"]) < before


def test_agent_must_be_active(rc):
    a = rc
    assert a.post(f"{a.v}/agents/{a.agent_id}/deactivate").status_code == 200
    r = a.post(f"{a.v}/receptionists", json={"agent_id": a.agent_id})
    assert r.status_code == 422 and r.json()["error"]["code"] == "AGENT_NOT_ACTIVE"


def _incoming(hooks: TelnyxHooks, to: str, from_: str, ccid: str = "cc-in-1"):
    body = json.dumps({"data": {"id": f"evt-in-{ccid}", "event_type": "call.initiated", "occurred_at": None,
                                "payload": {"call_control_id": ccid, "direction": "incoming", "to": to,
                                            "from": from_}}}).encode()
    ts = str(int(time.time()))
    sig = base64.b64encode(hooks.priv.sign(ts.encode() + b"|" + body)).decode()
    return hooks.client.post("/api/v1/webhooks/voice/telnyx", content=body,
                             headers={"content-type": "application/json", "telnyx-signature-ed25519": sig,
                                      "telnyx-timestamp": ts})


def test_incoming_call_is_answered_and_books_a_meeting(rc, monkeypatch):
    a = rc
    page = _page(a, name="Cleaning", availability={a.user["id"]: {str(d): [{"start": "09:00", "end": "17:00"}]
                                                                  for d in range(7)}},
                 min_notice_minutes=0)
    r = _create(a, booking_page_id=page["id"])
    hooks = TelnyxHooks(a.client, monkeypatch, "pending", 1)
    assert _incoming(hooks, r["number"], "+14155552671").status_code == 204
    assert hooks.api.commands[0][0] == "answer"
    call_id = hooks.api.commands[0][1]
    with SessionLocal() as db:
        call = db.get(VoiceCall, call_id)
        assert call.to_phone == "+14155552671" and call.from_number == r["number"] and call.agent_id == a.agent_id
        assert call.campaign_id == r["campaign_id"]
    # Telnyx confirms the answer: the agent starts at once (no answering-machine detection on inbound calls).
    hooks.call_id = call_id
    hooks.post("call.answered", occurred_at="2026-07-01T10:00:00Z")
    kind, url, greeting, _ = hooks.api.commands[-1]
    assert kind == "relay" and f"/public/voice/agent/{call_id}/ws" in url

    # The agent sees the free times and books one with the marker; the caller hears the confirmation.
    seen = {}

    async def booking_reply(agent, messages, values):
        seen["agent"] = agent
        slot = agent["booking"]["times"][0]["start"]
        yield "text", f"Great, I'm booking that for you now. [BOOK|{slot}|Ravi Kumar|ravi@example.com]"
        yield "done", "end_turn"

    monkeypatch.setattr(ai, "stream_reply", booking_reply)
    with a.client.websocket_connect(f"/api/v1/public/voice/agent/{call_id}/ws?token={relay.ws_token(call_id)}") as ws:
        ws.send_text(json.dumps({"type": "setup"}))
        ws.send_text(json.dumps({"type": "prompt", "voicePrompt": "I'd like a cleaning tomorrow", "last": True}))
        texts = []
        while True:
            m = json.loads(ws.receive_text())
            if m["type"] == "text":
                texts.append(m["token"])
                if m["last"]:
                    break
    spoken = "".join(texts)
    assert seen["agent"]["inbound"] and seen["agent"]["booking"]["name"] == "Cleaning"
    assert "[" not in spoken and "You're booked for" in spoken and "emailed you" in spoken
    with SessionLocal() as db:
        b = db.scalar(select(Booking).where(Booking.page_id == page["id"]))
        assert b.name == "Ravi Kumar" and b.phone == "+14155552671" and b.email == "ravi@example.com"
        assert db.get(VoiceCall, call_id).contact_id == b.contact_id


def test_calls_are_not_answered_when_paused_or_the_wallet_is_empty(rc, monkeypatch):
    a = rc
    r = _create(a)
    hooks = TelnyxHooks(a.client, monkeypatch, "pending", 1)
    a.patch(f"{a.v}/receptionists/{r['id']}", json={"status": "paused"})
    _incoming(hooks, r["number"], "+14155552671", ccid="cc-1")
    assert hooks.api.commands == [("hangup",)]
    a.patch(f"{a.v}/receptionists/{r['id']}", json={"status": "active"})
    _set_balance(a.org["id"], "0")
    _incoming(hooks, r["number"], "+14155552671", ccid="cc-2")
    assert hooks.api.commands[-1] == ("hangup",)
    _incoming(hooks, "+19999999999", "+14155552671", ccid="cc-3")  # not one of ours
    assert hooks.api.commands[-1] == ("hangup",)


def test_renewal_charges_then_pauses_then_releases(rc):
    a = rc
    r = _create(a)
    with SessionLocal() as db:
        db.execute(update(VoiceReceptionist).where(VoiceReceptionist.id == r["id"])
                   .values(paid_until=utcnow() - timedelta(minutes=1)))
        db.commit()
    before = _balance(a.org["id"])
    with SessionLocal() as db:
        assert receptionist.renew_due(db) == 1
    assert _balance(a.org["id"]) < before
    # Unpaid: paused and the admins are told; after the grace period the number goes back to the pool.
    _set_balance(a.org["id"], "0")
    with SessionLocal() as db:
        db.execute(update(VoiceReceptionist).where(VoiceReceptionist.id == r["id"])
                   .values(paid_until=utcnow() - timedelta(hours=2)))  # the next period
        db.commit()
        receptionist.renew_due(db)
        rr = db.get(VoiceReceptionist, r["id"])
        assert rr.status == "paused" and rr.renewal_failed_at is not None
        assert db.scalar(select(Notification).where(Notification.user_id == a.user["id"],
                                                    Notification.type == "receptionist_unpaid"))
    with SessionLocal() as db:
        receptionist.renew_due(db, now=utcnow() + timedelta(days=settings.RECEPTIONIST_GRACE_DAYS + 1))
        assert db.get(VoiceReceptionist, r["id"]).status == "lapsed"
        assert db.scalar(select(PhoneNumber.status).where(PhoneNumber.number == r["number"])) == "available"
