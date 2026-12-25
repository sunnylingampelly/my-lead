"""Inbound AI calls on the business's own numbers: choosing one of its connected numbers (no fee: the business pays
its provider), Twilio and Plivo asking what to do with a call (answered with a stream to our WebSocket, Twilio's
request signed), Exotel's Voicebot stream, booking a meeting from the conversation ([BOOK|...] marker), and not
answering when paused or the wallet is empty.

The AI reply stream and the audio bridge are faked: nothing reaches the network."""
import json
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.core.database import SessionLocal
from app.models import ApplicationSettings
from app.models.booking import Booking
from app.models.voice import VoiceCall, VoiceConnection, VoiceReceptionist
from app.providers.voice.twilio import signature
from app.services.billing import wallet as wl
from app.services.voice import ai, connections
from app.utils.time import utcnow
from tests.test_booking_pages import _page
from tests.test_voice_ai import _Socket
from tests.voice_helpers import connect_provider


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
    from sqlalchemy import update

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
    a.conn = connect_provider(a, "twilio", [("+12125550101", "local"), ("+12125550102", "local")])
    a.nums = {n["number"]: n["id"] for n in a.conn["numbers"]}
    return a


def _create(a, number: str = "+12125550101", **extra):
    r = a.post(f"{a.v}/receptionists", json={"name": "Front desk", "agent_id": a.agent_id,
                                             "number_id": a.nums[number], **extra})
    assert r.status_code == 201, r.text
    return r.json()


def _twilio_incoming(a, to: str, from_: str, sid: str = "CA1", sign: bool = True):
    with SessionLocal() as db:
        conn = db.get(VoiceConnection, a.conn["id"])
        url = connections.incoming_url(conn)
        token = connections.creds(conn)["auth_token"]
    params = {"CallSid": sid, "To": to, "From": from_, "Direction": "inbound"}
    sig = signature(token, url, params) if sign else "bad"
    return a.client.post("/api/v1" + url.split("/api/v1", 1)[1], data=params,
                         headers={"x-twilio-signature": sig})


def test_an_agent_answers_one_of_your_numbers(rc):
    a = rc
    before = _balance(a.org["id"])
    meta = a.get(f"{a.v}/receptionists").json()["meta"]
    assert {n["number"] for n in meta["numbers"] if n["available"]} == {"+12125550101", "+12125550102"}
    r = _create(a)
    assert r["number"] == "+12125550101" and r["status"] == "active" and r["provider"] == "twilio"
    assert _balance(a.org["id"]) == before  # no number fee: the business pays its provider
    assert a.get(f"{a.v}/campaigns").json()["total"] == 0  # its inbound campaign isn't listed
    meta = a.get(f"{a.v}/receptionists").json()["meta"]
    assert {n["number"] for n in meta["numbers"] if n["available"]} == {"+12125550102"}
    # One agent per number; the number must be one of yours; the agent must be active.
    again = a.post(f"{a.v}/receptionists", json={"agent_id": a.agent_id, "number_id": a.nums["+12125550101"]})
    assert again.status_code == 422 and again.json()["error"]["code"] == "NUMBER_IN_USE"
    bad = a.post(f"{a.v}/receptionists", json={"agent_id": a.agent_id, "number_id": "not-a-number"})
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "INVALID_REFERENCE"
    assert a.post(f"{a.v}/agents/{a.agent_id}/deactivate").status_code == 200
    off = a.post(f"{a.v}/receptionists", json={"agent_id": a.agent_id, "number_id": a.nums["+12125550102"]})
    assert off.status_code == 422 and off.json()["error"]["code"] == "AGENT_NOT_ACTIVE"
    # Stopping frees the number again.
    assert a.delete(f"{a.v}/receptionists/{r['id']}").status_code == 204
    assert a.get(f"{a.v}/receptionists").json()["items"] == []
    # Removing the number stops its agent too.
    assert a.post(f"{a.v}/agents/{a.agent_id}/activate").status_code == 200
    r2 = _create(a, "+12125550102")
    assert a.delete(f"{a.v}/numbers/{a.nums['+12125550102']}").status_code == 204
    with SessionLocal() as db:
        assert db.get(VoiceReceptionist, r2["id"]).status == "lapsed"


def test_incoming_call_is_answered_and_books_a_meeting(rc, monkeypatch):
    a = rc
    page = _page(a, name="Cleaning", availability={a.user["id"]: {str(d): [{"start": "09:00", "end": "17:00"}]
                                                                  for d in range(7)}},
                 min_notice_minutes=0)
    r = _create(a, booking_page_id=page["id"])
    assert _twilio_incoming(a, r["number"], "+14155552671", sign=False).status_code == 401
    res = _twilio_incoming(a, r["number"], "+14155552671")
    assert res.status_code == 200 and "<Connect><Stream url=" in res.text
    with SessionLocal() as db:
        call = db.scalar(select(VoiceCall).where(VoiceCall.campaign_id == r["campaign_id"]))
        call_id = call.id
        assert call.to_phone == "+14155552671" and call.from_number == r["number"] and call.agent_id == a.agent_id
        assert call.provider == "twilio" and call.provider_call_id == "CA1"
    assert f"/public/voice/stream/twilio/{call_id}/" in res.text

    # The agent sees the free times and books one with the marker; the caller hears the confirmation. (The same
    # conversation runs over the stream bridge; the relay socket drives it directly here.)
    seen = {}

    async def booking_reply(agent, messages, values):
        seen["agent"] = agent
        slot = agent["booking"]["times"][0]["start"]
        yield "text", f"Great, I'm booking that for you now. [BOOK|{slot}|Ravi Kumar|ravi@example.com]"
        yield "done", "end_turn"

    monkeypatch.setattr(ai, "stream_reply", booking_reply)
    with _Socket(call_id) as ws:  # the conversation, as the audio bridge drives it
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


def test_calls_are_not_answered_when_paused_or_the_wallet_is_empty(rc):
    a = rc
    r = _create(a)
    a.patch(f"{a.v}/receptionists/{r['id']}", json={"status": "paused"})
    assert "<Reject/>" in _twilio_incoming(a, r["number"], "+14155552671", sid="CA2").text
    a.patch(f"{a.v}/receptionists/{r['id']}", json={"status": "active"})
    _set_balance(a.org["id"], "0")
    assert "<Reject/>" in _twilio_incoming(a, r["number"], "+14155552671", sid="CA3").text
    _set_balance(a.org["id"], "100")
    assert "<Reject/>" in _twilio_incoming(a, "+19999999999", "+14155552671", sid="CA4").text  # not one of ours
    assert "<Stream" in _twilio_incoming(a, r["number"], "+14155552671", sid="CA5").text
    # Another connection's token can't be used for this account's calls.
    assert a.client.post("/api/v1/public/voice/twilio/not-a-real-token-at-all-xxxxxx/incoming",
                         data={"To": r["number"]}).status_code == 401


def test_exotel_voicebot_stream_answers_one_of_your_exophones(rc, monkeypatch):
    """Exotel streams an inbound call straight to us: the start event says who called which ExoPhone."""
    from app.services.voice import exotel_stream

    a = rc
    conn = connect_provider(a, "exotel", [("+918047112233", "exophone")])
    num_id = conn["numbers"][0]["id"]
    r = a.post(f"{a.v}/receptionists", json={"agent_id": a.agent_id, "number_id": num_id})
    assert r.status_code == 201 and "Voicebot" in (r.json()["setup_note"] or "")
    ran = {}

    class FakeBridge:
        def __init__(self, call_id, receive, send, **kw):
            ran["call_id"], ran["wire"], self.receive = call_id, kw["wire"].name, receive

        async def run(self):
            ran["first"] = await self.receive()  # the start event is handed on to the bridge

    monkeypatch.setattr(exotel_stream, "ExotelBridge", FakeBridge)
    url = r.json()["setup_url"].split("/api/v1", 1)[1]
    with a.client.websocket_connect(f"/api/v1{url}") as ws:
        ws.send_text(json.dumps({"event": "connected"}))
        ws.send_text(json.dumps({"event": "start", "stream_sid": "S1", "start": {
            "stream_sid": "S1", "call_sid": "EX1", "from": "09876543210", "to": "08047112233"}}))
        try:
            ws.receive_text()
        except Exception:  # noqa: BLE001 - the server closes the socket when the (fake) bridge is done
            pass
    assert ran["wire"] == "exotel" and ran["first"]["event"] == "start"
    with SessionLocal() as db:
        call = db.get(VoiceCall, ran["call_id"])
        assert call.to_phone == "+919876543210" and call.from_number == "+918047112233" and call.provider == "exotel"


def test_only_a_few_calls_are_answered_at_once_and_each_needs_wallet_cover(rc, monkeypatch):
    """A burst of incoming calls can't run the wallet far below zero: at most VOICE_MAX_INBOUND_CALLS at once per
    workspace, and the wallet must cover a few minutes for every live call."""
    from datetime import timedelta

    from app.core.config import settings

    a = rc
    r = _create(a)
    _create(a, "+12125550102", name="Second line")
    monkeypatch.setattr(settings, "VOICE_MAX_INBOUND_CALLS", 1)
    assert "<Stream" in _twilio_incoming(a, r["number"], "+14155552671", sid="CA-1").text
    # The first call holds the workspace's only line, on either number.
    assert "<Reject/>" in _twilio_incoming(a, r["number"], "+14155552672", sid="CA-2").text
    assert "<Reject/>" in _twilio_incoming(a, "+12125550102", "+14155552673", sid="CA-3").text
    with SessionLocal() as db:
        first = db.scalar(select(VoiceCall).where(VoiceCall.provider_call_id == "CA-1"))
        first.status = "completed"
        db.commit()
    assert "<Stream" in _twilio_incoming(a, r["number"], "+14155552674", sid="CA-4").text
    # A call that never reached the agent (still "ringing" minutes later) gives its line back.
    with SessionLocal() as db:
        stuck = db.scalar(select(VoiceCall).where(VoiceCall.provider_call_id == "CA-4"))
        stuck.created_at = utcnow() - timedelta(minutes=5)
        db.commit()
    assert "<Stream" in _twilio_incoming(a, r["number"], "+14155552675", sid="CA-5").text

    # The wallet must cover the reserve for every live call and the new one.
    monkeypatch.setattr(settings, "VOICE_MAX_INBOUND_CALLS", 5)
    monkeypatch.setattr(settings, "VOICE_INBOUND_RESERVE_MINUTES", 1_000_000)
    assert "<Reject/>" in _twilio_incoming(a, r["number"], "+14155552676", sid="CA-6").text
    with SessionLocal() as db:
        assert db.scalar(select(VoiceCall).where(VoiceCall.provider_call_id == "CA-6")) is None


def test_a_number_can_be_answered_again_after_stopping(rc):
    a = rc
    first = _create(a)
    assert a.delete(f"{a.v}/receptionists/{first['id']}").status_code == 204
    meta = a.get(f"{a.v}/receptionists").json()["meta"]
    assert next(n for n in meta["numbers"] if n["number"] == "+12125550101")["available"]
    again = _create(a)
    assert again["id"] != first["id"] and again["number_id"] == a.nums["+12125550101"]


def test_unsigned_plivo_and_exotel_calls_are_answered_only_when_the_provider_confirms_them(rc, monkeypatch):
    """Plivo and Exotel don't sign incoming calls: before a paid AI agent answers, Lead Orbit asks the provider
    whether the account really has that call in progress."""
    from app.core.config import settings
    from app.providers.voice.plivo import PlivoVoiceProvider

    a = rc
    pl = connect_provider(a, "plivo", [("+12125550133", "local")])
    a.nums["+12125550133"] = pl["numbers"][0]["id"]
    _create(a, "+12125550133")
    with SessionLocal() as db:
        url = connections.incoming_url(db.get(VoiceConnection, pl["id"]))
    path = "/api/v1" + url.split("/api/v1", 1)[1]
    asked = []
    monkeypatch.setattr(settings, "VOICE_MODE", "live")
    monkeypatch.setattr(PlivoVoiceProvider, "call_live", lambda self, uuid: asked.append(uuid) or uuid == "real-uuid-1")
    params = {"CallUUID": "forged-uuid", "To": "12125550133", "From": "14155550100"}
    assert "Hangup" in a.client.post(path, data=params).text
    assert "Hangup" in a.client.post(path, data={**params, "CallUUID": "x"}).text  # not even a plausible id
    r = a.client.post(path, data={**params, "CallUUID": "real-uuid-1"})
    assert "/public/voice/stream/plivo/" in r.text
    assert asked == ["forged-uuid", "real-uuid-1"]
    with SessionLocal() as db:
        assert db.scalar(select(VoiceCall.id).where(VoiceCall.provider_call_id == "forged-uuid")) is None


def test_a_connection_can_only_report_on_its_own_workspaces_calls(rc):
    """Another workspace's Exotel token can't finish (and bill) this workspace's call."""
    from app.models.email import WebhookEvent
    from app.tasks.voice import process_voice_webhook

    a = rc
    _create(a)
    _twilio_incoming(a, "+12125550101", "+14155550100", sid="CA-own")
    with SessionLocal() as db:
        call = db.scalar(select(VoiceCall).where(VoiceCall.provider_call_id == "CA-own"))
        call.provider = "exotel"  # so only the workspace check can stop it
        call_id, attempt = call.id, call.attempts
        w = WebhookEvent(provider="voice_exotel", event_id="forged:terminal:completed",
                         payload={"sid": "forged", "event": "terminal", "status": "completed", "talk_seconds": 900,
                                  "call_ref": call_id, "attempt": attempt, "app_ref": "another-workspace"})
        db.add(w)
        db.commit()
        wid = w.id
    assert process_voice_webhook(wid) == "ignored"
    with SessionLocal() as db:
        call = db.get(VoiceCall, call_id)
        assert call.status not in ("completed", "voicemail") and not call.cost
