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
from app.models.meetings import Meeting, MeetingParticipant
from app.services.meetings import ice, rooms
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
            assert hello == {"type": "welcome", "you": host["participant_id"], "peers": []}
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
