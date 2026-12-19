"""Lead Orbit Meet: a room per booking on a "Lead Orbit Meet" page (link in the confirmation, kept on reschedule,
cancelled with the booking), guests joining without an account and hosts from the app, the signalling WebSocket
between two browsers (offer / answer relay, chat, connection reports, a third person refused), attendance and no-show
detection, Cloudflare TURN credentials, and the relay statistics.

Nothing here reaches the network (Cloudflare TURN is an httpx.MockTransport)."""
import json
import time
from datetime import timedelta

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from starlette.websockets import WebSocketDisconnect

from app.core.config import settings
from app.core.database import SessionLocal
from app.main import app
from app.models import ContactActivity, CrmTask
from app.models.booking import Booking
from app.models.meetings import Meeting, MeetingParticipant, MeetingRecording
from app.services.meetings import ice, rooms
from app.utils.time import utcnow
from tests.conftest import mailbox
from tests.test_booking_pages import _book, _day, _ist, _page


@pytest.fixture
def mt(owner):
    a = owner
    a.app_id = a.app["id"]
    a.b = f"/apps/{a.app_id}/bookings"
    a.m = f"/apps/{a.app_id}/meetings"
    return a


def _meeting_for(bid: str) -> Meeting:
    with SessionLocal() as db:
        return db.scalar(select(Meeting).where(Meeting.booking_id == bid))


def _booked(a, at="10:00"):
    page = _page(a, location_type="orbit_meet")
    r = _book(a, page, _ist(_day(), at))
    assert r.status_code == 200, r.text
    return page, r.json()["booking"]["id"]


def test_a_booking_gets_a_room_with_its_link_in_the_confirmation(mt):
    a = mt
    page, bid = _booked(a)
    m = _meeting_for(bid)
    assert m is not None and m.status == "scheduled" and m.guest_name == "Ravi Kumar"
    url = rooms.join_url(m)
    assert url.endswith(f"/m/{m.token}")
    [mail] = mailbox("ravi@example.com")
    assert url in mail["text"] and "Lead Orbit Meet" in mail["text"]
    assert a.get(f"{a.b}/{bid}").json()["meeting_url"] == url

    info = a.client.get(f"/api/v1/public/meet/{m.token}").json()
    assert info["title"] == "Site visit with Ravi Kumar" and info["guest_name"] == "Ravi Kumar"
    assert info["closed"] is None and info["booking_page_url"].endswith(f"/embed/book/{page['slug']}")
    assert a.client.get("/api/v1/public/meet/nope").status_code == 404

    # Rescheduling keeps the same room and link; cancelling closes it.
    with SessionLocal() as db:
        manage = db.get(Booking, bid).manage_token
    r = a.client.post(f"/api/v1/public/booking/manage/{manage}/reschedule",
                      json={"start": _ist(_day(), "11:00"), "timezone": "Asia/Kolkata"})
    new_id = r.json()["booking"]["id"]
    moved = _meeting_for(new_id)
    assert moved.id == m.id and moved.token == m.token and moved.scheduled_start != m.scheduled_start
    assert a.get(f"{a.b}/{new_id}").json()["meeting_url"] == url
    with SessionLocal() as db:
        manage = db.get(Booking, new_id).manage_token
    a.client.post(f"/api/v1/public/booking/manage/{manage}/cancel", json={})
    assert _meeting_for(new_id).status == "cancelled"
    r = a.client.post(f"/api/v1/public/meet/{m.token}/join", json={"name": "Ravi"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "MEETING_CANCELLED"


def test_two_browsers_signal_through_the_room_and_a_third_is_refused(mt):
    a = mt
    _, bid = _booked(a)
    m = _meeting_for(bid)
    host = a.post(f"{a.m}/{m.id}/join", json={}).json()
    guest = a.client.post(f"/api/v1/public/meet/{m.token}/join", json={"name": ""}).json()
    assert guest["role"] == "guest" and guest["name"] == "Ravi Kumar"  # the booked name by default
    assert guest["ice_servers"] == [{"urls": ["stun:stun.cloudflare.com:3478"]}]
    third = a.client.post(f"/api/v1/public/meet/{m.token}/join", json={"name": "Eve"}).json()

    with TestClient(app) as c:  # one event loop for every socket, like one server process
        with c.websocket_connect(f"/api/v1/public/meet/ws?token={host['token']}") as hs:
            hello = hs.receive_json()
            assert hello == {"type": "welcome", "you": host["participant_id"], "peers": [], "recording": "off"}
            with c.websocket_connect(f"/api/v1/public/meet/ws?token={guest['token']}") as gs:
                g_hello = gs.receive_json()
                assert [p["role"] for p in g_hello["peers"]] == ["host"]
                joined = hs.receive_json()
                assert joined["type"] == "peer-joined" and joined["peer"]["id"] == guest["participant_id"]
                # The host offers, the guest answers: the server only passes the messages on.
                hs.send_text(json.dumps({"type": "signal", "to": guest["participant_id"],
                                         "data": {"description": {"type": "offer", "sdp": "v=0..."}}}))
                got = gs.receive_json()
                assert got == {"type": "signal", "from": host["participant_id"],
                               "data": {"description": {"type": "offer", "sdp": "v=0..."}}}
                gs.send_text(json.dumps({"type": "chat", "text": "Hello!"}))
                chat = hs.receive_json()
                assert chat["text"] == "Hello!" and chat["name"] == "Ravi Kumar"
                mine = gs.receive_json()  # the sender gets their own line back, so it shows in their chat panel
                assert mine["type"] == "chat" and mine["from"] == guest["participant_id"] and mine["text"] == "Hello!"
                gs.send_text(json.dumps({"type": "stats", "connection": {"type": "relay", "protocol": "udp",
                                                                         "network": "cellular", "junk": {"x": 1}}}))
                gs.send_text(json.dumps({"type": "ping"}))
                assert gs.receive_json() == {"type": "pong"}
                # A third person can't join a 1:1 room.
                with c.websocket_connect(f"/api/v1/public/meet/ws?token={third['token']}") as ts:
                    assert ts.receive_json() == {"type": "full"}
            assert hs.receive_json() == {"type": "peer-left", "from": guest["participant_id"],
                                         "id": guest["participant_id"]}
        with pytest.raises(WebSocketDisconnect):  # a forged token is refused
            with c.websocket_connect("/api/v1/public/meet/ws?token=forged") as bad:
                bad.receive_json()
        for _ in range(200):  # the server records the host leaving just after the socket closes
            with SessionLocal() as db:
                if db.get(Meeting, m.id).status == "ended":
                    break
            time.sleep(0.05)

    with SessionLocal() as db:
        mm = db.get(Meeting, m.id)
        assert mm.host_joined_at and mm.guest_joined_at and mm.started_at and mm.status == "ended"
        g = db.get(MeetingParticipant, guest["participant_id"])
        assert g.connection == {"type": "relay", "protocol": "udp", "network": "cellular"} and g.left_at
    stats = a.get(f"{a.m}/relay-stats").json()
    assert stats["connections"] == 1 and stats["relayed"] == 1 and stats["by_network"]["cellular"]["relayed"] == 1
    out = a.get(f"{a.m}?when=past").json()
    assert out[0]["id"] == m.id and {p["role"] for p in out[0]["participants"]} == {"host", "guest"}


def test_no_show_marks_the_booking_and_invites_them_to_rebook(mt):
    a = mt
    _, bid = _booked(a)
    m = _meeting_for(bid)
    with SessionLocal() as db:
        out = rooms.sweep(db, now=m.scheduled_start + timedelta(minutes=5))
        assert out["no_show"] == 0  # too early
        out = rooms.sweep(db, now=m.scheduled_start + timedelta(minutes=11))
        assert out["no_show"] == 1
        assert db.get(Booking, bid).status == "no_show" and db.get(Meeting, m.id).no_show == "guest"
        task = db.scalar(select(CrmTask).where(CrmTask.title.like("Follow up: Ravi Kumar missed%")))
        assert task is not None and task.assignee_id == a.user["id"]
        assert rooms.sweep(db, now=m.scheduled_start + timedelta(minutes=20))["no_show"] == 0  # once
    last = mailbox("ravi@example.com")[-1]
    assert last["subject"].startswith("We missed you") and "/embed/book/" in last["text"]


def test_a_held_meeting_completes_the_booking_with_attendance_on_the_timeline(mt):
    a = mt
    _, bid = _booked(a)
    m = _meeting_for(bid)
    with SessionLocal() as db:
        db.execute(update(Meeting).where(Meeting.id == m.id).values(
            host_joined_at=m.scheduled_start, guest_joined_at=m.scheduled_start, started_at=m.scheduled_start,
            status="ended", together_seconds=1500))
        db.commit()
        out = rooms.sweep(db, now=m.scheduled_end + timedelta(minutes=31))
        assert out["completed"] == 1
        b = db.get(Booking, bid)
        assert b.status == "completed"
        act = db.scalar(select(ContactActivity).where(ContactActivity.contact_id == b.contact_id,
                                                      ContactActivity.type == "meeting_held"))
        assert act is not None and "25 min" in act.description


def test_start_a_meeting_now_and_end_it(mt):
    a = mt
    r = a.post(a.m, json={"title": "Quick demo", "minutes": 20})
    assert r.status_code == 201, r.text
    m = r.json()
    assert m["url"].startswith(settings.FRONTEND_URL.rstrip("/") + "/m/") and m["status"] == "scheduled"
    assert a.post(f"{a.m}/{m['id']}/end").json()["status"] == "cancelled"  # nobody joined
    token = m["url"].rsplit("/", 1)[1]
    assert a.client.post(f"/api/v1/public/meet/{token}/join", json={"name": "X"}).status_code == 409


def test_turn_credentials_come_from_cloudflare(mt, monkeypatch):
    def cf(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/turn/keys/key123/credentials/generate-ice-servers"
        assert request.headers["authorization"] == "Bearer tok"
        return httpx.Response(201, json={"iceServers": {"urls": ["turn:turn.cloudflare.com:3478?transport=udp",
                                                                 "turns:turn.cloudflare.com:443?transport=tcp"],
                                                        "username": "u", "credential": "c"}})

    monkeypatch.setattr(ice, "transport", httpx.MockTransport(cf))
    monkeypatch.setattr(settings, "CLOUDFLARE_TURN_KEY_ID", "key123")
    monkeypatch.setattr(settings, "CLOUDFLARE_TURN_API_TOKEN", "tok")
    servers = ice.ice_servers()
    assert servers[0] == ice.STUN and servers[1]["username"] == "u" and "turns:" in servers[1]["urls"][1]

    def down(request):
        raise httpx.ConnectError("down", request=request)

    monkeypatch.setattr(ice, "transport", httpx.MockTransport(down))
    assert ice.ice_servers() == [ice.STUN]  # calls can still connect directly


# ------------------------------------------------------------------ recording with consent, AI notes


def _ws(c, token):
    return c.websocket_connect(f"/api/v1/public/meet/ws?token={token}")


def _until(ws, kind, state=None):
    """The next message of this kind (and recording state), skipping others."""
    while True:
        msg = ws.receive_json()
        if msg["type"] == kind and (state is None or msg.get("state") == state):
            return msg


def test_recording_needs_everyone_to_agree(mt):
    a = mt
    _, bid = _booked(a)
    m = _meeting_for(bid)
    host = a.post(f"{a.m}/{m.id}/join", json={}).json()
    guest = a.client.post(f"/api/v1/public/meet/{m.token}/join", json={"name": "Ravi"}).json()
    piece = b"\x1aE\xdf\xa3fake-webm"
    up = "/api/v1/public/meet/recording"
    with TestClient(app) as c:
        with _ws(c, host["token"]) as hs, _ws(c, guest["token"]) as gs:
            _until(hs, "peer-joined")
            gs.send_text(json.dumps({"type": "record", "on": True}))  # only the host may start it
            hs.send_text(json.dumps({"type": "record", "on": True}))
            _until(gs, "recording", "pending")
            # Nobody records before everyone agreed.
            r = c.post(f"{up}?token={host['token']}&seq=0&offset_ms=0&duration_ms=60000", content=piece)
            assert r.status_code == 409 and r.json()["error"]["code"] == "NOT_RECORDING"
            gs.send_text(json.dumps({"type": "consent", "granted": False}))
            assert _until(hs, "recording", "declined")["by"] == "Ravi"
            # Asked again, the guest agrees: recording is on for both.
            hs.send_text(json.dumps({"type": "record", "on": True}))
            _until(gs, "recording", "pending")
            gs.send_text(json.dumps({"type": "consent", "granted": True}))
            _until(hs, "recording", "on")
            for p, seq, off in ((host, 0, 0), (guest, 0, 1000), (host, 1, 60000)):
                r = c.post(f"{up}?token={p['token']}&seq={seq}&offset_ms={off}&duration_ms=60000", content=piece)
                assert r.status_code == 200, r.text
            assert c.post(f"{up}?token={host['token']}&seq=0&offset_ms=0&duration_ms=60000",
                          content=piece).json()["duplicate"]
            hs.send_text(json.dumps({"type": "record", "on": False}))
            _until(gs, "recording", "off")
    with SessionLocal() as db:
        g = db.get(MeetingParticipant, guest["participant_id"])
        assert g.consent == "granted" and g.consent_at is not None
        assert len(list(db.scalars(select(MeetingRecording).where(MeetingRecording.meeting_id == m.id)))) == 3


def _recorded_meeting(a):
    from app.integrations.storage import build_key, get_storage

    _, bid = _booked(a)
    m = _meeting_for(bid)
    host = a.post(f"{a.m}/{m.id}/join", json={}).json()
    guest = a.client.post(f"/api/v1/public/meet/{m.token}/join", json={"name": "Ravi"}).json()
    with SessionLocal() as db:
        db.execute(update(Meeting).where(Meeting.id == m.id).values(
            recording="off", recording_started_at=m.scheduled_start, status="ended", started_at=m.scheduled_start,
            host_joined_at=m.scheduled_start, guest_joined_at=m.scheduled_start, together_seconds=900))
        for i, (p, off) in enumerate(((host, 0), (guest, 30_000))):
            key = get_storage().put(build_key(m.organization_id, m.application_id, "meetings", "webm"), b"audio",
                                    "audio/webm")
            db.add(MeetingRecording(organization_id=m.organization_id, application_id=m.application_id,
                                    meeting_id=m.id, participant_id=p["participant_id"], seq=i, offset_ms=off,
                                    duration_ms=60_000, storage_key=key, bytes=5, created_at=utcnow()))
        db.commit()
    return m, bid


def test_ai_notes_from_the_recording_are_charged_and_become_tasks(mt, monkeypatch):
    from decimal import Decimal

    from app.services.ai_team import llm
    from app.services.billing import wallet as wl
    from app.services.meetings import notes

    a = mt
    m, bid = _recorded_meeting(a)
    seen = {}

    def stt(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/audio/transcriptions")
        assert b"openai/gpt-4o-mini-transcribe" in request.content and request.headers["authorization"] == "Bearer k"
        return httpx.Response(200, json={"text": "We need solar for 3 floors." if len(seen) == 0 else "Budget 4 lakh."})

    def fake_structured(instructions, user_text, name, schema, **kw):
        seen["prompt"] = user_text
        return ({"summary": "Ravi wants solar for 3 floors, budget 4 lakh.", "key_points": ["3 floors", "4 lakh"],
                 "action_items": [{"title": "Send a quote", "owner": "host", "due_in_days": 2}],
                 "follow_up_email": {"subject": "Your solar quote", "body": "Hi Ravi, ..."},
                 "next_step": "Send quote", "sentiment": "positive"},
                llm.Turn(text="{}", input_tokens=900, output_tokens=200, model="openai/gpt-6-luna"))

    monkeypatch.setattr(settings, "OPENROUTER_API_KEY", "k")
    monkeypatch.setattr(notes, "transport", httpx.MockTransport(stt))
    monkeypatch.setattr(llm, "structured", fake_structured)
    with SessionLocal() as db:
        w = wl.get_wallet(db, a.org["id"])
        wl.post(db, w, "adjustment", Decimal("500"), description="Test", idempotency_key=f"t:{utcnow().timestamp()}")
        db.commit()
        before = wl.dec(wl.get_wallet(db, a.org["id"]).balance)
        out = rooms.sweep(db, now=m.scheduled_end + timedelta(minutes=31))  # the call is over: notes are made
        assert out["completed"] == 1
    got = a.get(f"{a.m}/{m.id}").json()
    assert got["notes_status"] == "ready" and got["summary"].startswith("Ravi wants solar")
    assert [t["speaker"] for t in got["transcript"]] == ["Olivia Owner", "Ravi"]
    assert "Olivia Owner (host): We need solar" in seen["prompt"]
    assert got["notes"]["minutes"] == 2.0 and got["notes_charge"]["amount"] > 0
    with SessionLocal() as db:
        assert wl.dec(wl.get_wallet(db, a.org["id"]).balance) < before
    # The team approves the suggested action item: it becomes a task (once).
    r = a.post(f"{a.m}/{m.id}/action-items/0/task")
    assert r.status_code == 200 and r.json()["task_id"]
    assert a.post(f"{a.m}/{m.id}/action-items/0/task").json()["task_id"] == r.json()["task_id"]
    with SessionLocal() as db:
        t = db.get(CrmTask, r.json()["task_id"])
        assert t.title == "Send a quote" and t.contact_id == got["contact_id"]
        act = db.scalar(select(ContactActivity).where(ContactActivity.type == "meeting_notes"))
        assert act is not None and "solar" in act.meta["summary"] and act.meta["meeting_id"] == m.id


def _notes_with_crm(a, monkeypatch, crm_update, seen=None, m=None):
    """A recorded meeting whose (faked) AI notes suggest `crm_update`."""
    from app.services.ai_team import llm, metering
    from app.services.meetings import notes

    m = m or _recorded_meeting(a)[0]

    def fake_structured(instructions, user_text, name, schema, **kw):
        if seen is not None:
            seen["prompt"] = user_text
        return ({"summary": "Ravi wants solar.", "key_points": [], "action_items": [],
                 "follow_up_email": {"subject": "Quote", "body": "Hi Ravi"}, "next_step": "Send quote",
                 "sentiment": "positive", "crm_update": crm_update},
                llm.Turn(text="{}", input_tokens=10, output_tokens=10, model="openai/gpt-6-luna"))

    monkeypatch.setattr(settings, "OPENROUTER_API_KEY", "k")
    monkeypatch.setattr(notes, "transport", httpx.MockTransport(lambda r: httpx.Response(200, json={"text": "hi"})))
    monkeypatch.setattr(llm, "structured", fake_structured)
    monkeypatch.setattr(metering, "can_afford", lambda db, org, app=None: True)
    monkeypatch.setattr(metering, "charge", lambda *a, **k: None)
    with SessionLocal() as db:
        db.get(Meeting, m.id).notes_status = "queued"
        db.commit()
        assert notes.process(db, m.id) == "ready"
    return m


def test_notes_suggest_deal_updates_that_the_team_applies(mt, monkeypatch):
    a = mt
    seen = {}
    # The guest already has an open deal at "Qualified"; the call agreed a price and a date.
    m, _ = _recorded_meeting(a)
    contact_id = m.contact_id
    deal = a.post(f"/apps/{a.app_id}/crm/deals", json={"title": "Solar for Ravi", "contact_id": contact_id,
                                                       "amount": "300000"}).json()
    stages = {s["name"]: s["id"] for s in a.get(f"/apps/{a.app_id}/crm/pipelines").json()[0]["stages"]}
    a.post(f"/apps/{a.app_id}/crm/deals/{deal['id']}/move", json={"stage_id": stages["Qualified"]})
    close = (utcnow() + timedelta(days=20)).date().isoformat()
    m = _notes_with_crm(a, monkeypatch, {"stage": "proposal sent", "amount": 400000,
                                         "expected_close_date": close, "reason": "Agreed 4 lakh"}, seen, m)
    assert "Solar for Ravi" in seen["prompt"] and "stage Qualified" in seen["prompt"]
    got = a.get(f"{a.m}/{m.id}").json()
    crm = got["notes"]["crm"]
    assert crm["deal_id"] == deal["id"] and crm["reason"] == "Agreed 4 lakh"
    assert [s["field"] for s in crm["suggestions"]] == ["stage", "amount", "expected_close_date"]
    assert crm["suggestions"][0]["label"] == "Move to Proposal sent"
    assert got["deal"]["id"] == deal["id"] and got["deal"]["stage"] == "Qualified"
    # Nothing changed until the team applies each suggestion.
    for i in range(3):
        r = a.post(f"{a.m}/{m.id}/crm-updates/{i}/apply")
        assert r.status_code == 200, r.text
    got = r.json()
    assert all(s["status"] == "applied" for s in got["notes"]["crm"]["suggestions"])
    assert got["deal"]["stage"] == "Proposal sent" and got["deal"]["amount"] == 400000
    assert got["deal"]["expected_close_date"] == close
    d = a.get(f"/apps/{a.app_id}/crm/deals/{deal['id']}").json()
    assert d["stage_id"] == stages["Proposal sent"] and float(d["amount"]) == 400000
    # Applying again is a no-op; a bad index is refused.
    assert a.post(f"{a.m}/{m.id}/crm-updates/0/apply").status_code == 200
    assert a.post(f"{a.m}/{m.id}/crm-updates/9/apply").json()["error"]["code"] == "INVALID_ITEM"


def test_bad_crm_suggestions_are_dropped_and_a_deal_can_be_created(mt, monkeypatch):
    a = mt
    # No deal yet; the AI's stage is "Lost" (never suggested), the date is in the past: only the amount stays.
    m = _notes_with_crm(a, monkeypatch, {"stage": "Lost", "amount": 250000, "expected_close_date": "2001-01-01",
                                         "reason": "Budget 2.5 lakh"})
    got = a.get(f"{a.m}/{m.id}").json()
    crm = got["notes"]["crm"]
    assert crm["deal_id"] is None and [s["field"] for s in crm["suggestions"]] == ["amount"]
    assert got["deal"] is None
    assert a.post(f"{a.m}/{m.id}/crm-updates/0/apply").json()["error"]["code"] == "NO_DEAL"
    r = a.post(f"{a.m}/{m.id}/deal")
    assert r.status_code == 200, r.text
    got = r.json()
    assert got["deal"]["amount"] == 250000 and got["deal"]["stage"] == "New" and got["deal"]["status"] == "open"
    assert got["notes"]["crm"]["deal_id"] == got["deal"]["id"]
    assert got["notes"]["crm"]["suggestions"][0]["status"] == "applied"
    # Creating again returns the same deal.
    assert a.post(f"{a.m}/{m.id}/deal").json()["deal"]["id"] == got["deal"]["id"]
    with SessionLocal() as db:
        from app.models import Deal

        d = db.get(Deal, got["deal"]["id"])
        assert d.contact_id == got["contact_id"] and d.source == "meeting"


def test_notes_wait_for_credit_and_simulate_without_a_key(mt, monkeypatch):
    from app.services.ai_team import metering
    from app.services.meetings import notes

    a = mt
    m, _ = _recorded_meeting(a)
    monkeypatch.setattr(settings, "OPENROUTER_API_KEY", "k")
    monkeypatch.setattr(metering, "can_afford", lambda db, org, app=None: False)
    with SessionLocal() as db:
        mm = db.get(Meeting, m.id)
        mm.notes_status = "queued"
        db.commit()
        assert notes.process(db, m.id) == "no_credit"
    monkeypatch.setattr(settings, "OPENROUTER_API_KEY", None)
    r = a.post(f"{a.m}/{m.id}/notes")
    assert r.status_code == 200, r.text
    got = a.get(f"{a.m}/{m.id}").json()
    assert got["notes_status"] == "ready" and got["notes"]["simulated"] and got["notes_charge"] is None


def test_recording_audio_is_deleted_after_the_retention_period(mt):
    a = mt
    m, _ = _recorded_meeting(a)
    with SessionLocal() as db:
        assert rooms.delete_old_audio(db) == 0
        assert rooms.delete_old_audio(db, now=utcnow() + timedelta(days=settings.MEET_RECORDING_RETENTION_DAYS + 1)) == 2
        assert all(r.storage_key is None for r in db.scalars(select(MeetingRecording).where(
            MeetingRecording.meeting_id == m.id)))
        assert db.get(Meeting, m.id).recording_deleted_at is not None
