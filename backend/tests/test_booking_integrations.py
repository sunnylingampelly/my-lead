"""Bookings for integrations: booking.created / booking.rescheduled / booking.cancelled webhook events, the AI Team
"lead received" and "booking created" triggers, and a contact's bookings (the contact page card) with sales-rep
visibility. HTTP and DNS are mocked."""
import secrets
from datetime import timedelta

from sqlalchemy import select

from app.core.database import SessionLocal
from app.models import CrmEvent
from app.models.ai_team import AgentRun, AiAgent
from app.models.booking import Booking
from app.services.ai_team import runner
from app.utils.time import utcnow
from tests.conftest import invite_and_join
from tests.test_booking_pages import _book, _bookings, _day, _ist, _page
from tests.test_outbound_webhooks import _endpoint, receiver  # noqa: F401  (fixture)


def test_booking_webhooks_created_rescheduled_cancelled(owner, receiver):  # noqa: F811
    a = owner
    a.app_id = a.app["id"]
    a.b = f"/apps/{a.app_id}/bookings"
    a.rec = receiver
    wh = f"/apps/{a.app_id}/developers/webhooks"
    r = a.post(wh, json={"url": "https://hooks.example.com/leadorbit",
                         "events": ["booking.created", "booking.rescheduled", "booking.cancelled"]})
    assert r.status_code == 201, r.text
    meta = a.get(f"/apps/{a.app_id}/developers/meta")
    if meta.status_code == 200:  # the event picker lists the booking events
        keys = {e["key"] for e in meta.json()["events"]}
        assert {"booking.created", "booking.rescheduled", "booking.cancelled"} <= keys
    page = _page(a)
    day = _day()
    assert _book(a, page, _ist(day, "09:00")).status_code == 200
    [b] = _bookings(a.app_id)
    created = a.rec.events("booking.created")
    assert len(created) == 1
    data = created[0]["data"]
    assert data["booking"]["id"] == b.id and data["booking"]["status"] == "confirmed"
    assert data["booking"]["booking_page"] == {"id": page["id"], "name": page["name"]}
    assert data["booking"]["email"] == "ravi@example.com" and data["contact"]["email"] == "ravi@example.com"
    assert data["booking"]["host"]["id"] == a.user["id"]

    r = a.client.post(f"/api/v1/public/booking/manage/{b.manage_token}/reschedule",
                      json={"start": _ist(day, "11:00"), "timezone": "Asia/Kolkata"})
    assert r.status_code == 200, r.text
    old, new = _bookings(a.app_id)
    moved = a.rec.events("booking.rescheduled")
    assert len(moved) == 1 and len(a.rec.events("booking.created")) == 1  # a move is not a new booking
    assert moved[0]["data"]["booking"]["id"] == new.id and moved[0]["data"]["previous_booking_id"] == old.id
    assert not a.rec.events("booking.cancelled")  # the old time becoming "rescheduled" is not a cancellation

    r = a.post(f"{a.b}/{new.id}/status", json={"status": "cancelled", "reason": "Host unwell",
                                               "notify_visitor": False})
    assert r.status_code == 200, r.text
    [cancelled] = a.rec.events("booking.cancelled")
    assert cancelled["data"]["booking"]["status"] == "cancelled"
    assert cancelled["data"]["booking"]["cancel_reason"] == "Host unwell"
    assert cancelled["data"]["booking"]["cancelled_by"] == "team"
    # Test events carry sample data for each booking event.
    ep = a.get(wh).json()[0]
    for kind in ("booking.created", "booking.rescheduled", "booking.cancelled"):
        d = a.post(f"{wh}/{ep['id']}/test", json={"event": kind})
        assert d.status_code == 200, d.text
    sample = [c["json"] for c in a.rec.calls if c["json"]["test"]]
    assert {s["type"] for s in sample} == {"booking.created", "booking.rescheduled", "booking.cancelled"}
    assert all(s["data"]["booking"]["booking_page"]["name"] for s in sample)


def test_ai_agent_triggers_for_lead_sources_and_bookings(owner):
    from app.services.ai_team.templates import EVENTS

    a = owner

    assert "lead_received" in EVENTS and "booking_created" in EVENTS
    with SessionLocal() as db:
        agent = AiAgent(organization_id=a.org["id"], application_id=a.app["id"], name="Greeter",
                        instructions="Welcome new leads", trigger={"type": "event",
                                                                   "events": ["lead_received", "booking_created"],
                                                                   "filters": {}},
                        allowed_tools=[], mode="approve", enabled=True, owner_id=a.user["id"],
                        event_cursor=utcnow() - timedelta(minutes=5))
        db.add(agent)
        for kind in ("lead_received", "booking_created", "form_submitted"):
            db.add(CrmEvent(organization_id=a.org["id"], application_id=a.app["id"], kind=kind, data={}))
        db.commit()
        agent_id = agent.id
    with SessionLocal() as db:
        assert runner.scan_events(db) == 2
        runs = list(db.scalars(select(AgentRun).where(AgentRun.agent_id == agent_id)))
        assert sorted(r.trigger_data["event"] for r in runs) == ["booking_created", "lead_received"]


def _insert_booking(app: dict, org_id: str, page_id: str, contact_id: str | None, host_id: str | None,
                    days: int, status: str = "confirmed") -> str:
    start = (utcnow() + timedelta(days=days)).replace(microsecond=0)
    with SessionLocal() as db:
        b = Booking(organization_id=org_id, application_id=app["id"], page_id=page_id, contact_id=contact_id,
                    host_id=host_id, start_at=start, end_at=start + timedelta(minutes=30), status=status,
                    slot_key=None, name="Visitor", email=None, phone=None, answers={},
                    manage_token=secrets.token_urlsafe(32), external_refs={})
        db.add(b)
        db.commit()
        return b.id


def test_contact_bookings_list_is_scoped_for_sales_reps(owner):
    a = owner
    app_id = a.app["id"]
    rep = invite_and_join(a, "rep@example.com", "sales_rep", [app_id])
    rep2 = invite_and_join(a, "rep2@example.com", "sales_rep", [app_id])
    mine = a.post(f"/apps/{app_id}/contacts", json={"email": "mira@example.com", "first_name": "Mira",
                                                     "owner_id": rep.user["id"]}).json()
    theirs = a.post(f"/apps/{app_id}/contacts", json={"email": "tara@example.com", "first_name": "Tara",
                                                       "owner_id": rep2.user["id"]}).json()
    page = a.post(f"/apps/{app_id}/bookings/pages", json={"name": "Demo"}).json()
    upcoming = _insert_booking(a.app, a.org["id"], page["id"], mine["id"], a.user["id"], 2)
    past = _insert_booking(a.app, a.org["id"], page["id"], mine["id"], a.user["id"], -2, "completed")
    other = _insert_booking(a.app, a.org["id"], page["id"], theirs["id"], a.user["id"], 3)
    hosted = _insert_booking(a.app, a.org["id"], page["id"], theirs["id"], rep.user["id"], 4)

    # The owner sees everything, filtered by contact and time.
    url = f"/apps/{app_id}/bookings"
    r = a.get(url, params={"contact_id": mine["id"], "when": "all"})
    assert r.status_code == 200 and {b["id"] for b in r.json()} == {upcoming, past}
    assert [b["id"] for b in a.get(url, params={"contact_id": mine["id"], "when": "upcoming"}).json()] == [upcoming]
    assert [b["id"] for b in a.get(url, params={"contact_id": mine["id"], "when": "past"}).json()] == [past]

    # A sales rep (no booking-pages permission) reads the bookings of a contact they own...
    r = rep.get(url, params={"contact_id": mine["id"], "when": "all"})
    assert r.status_code == 200, r.text
    assert {b["id"] for b in r.json()} == {upcoming, past}
    assert rep.get(f"{url}/{upcoming}").status_code == 200
    # ...but not of a contact they can't see (404, like another tenant), nor the whole list.
    assert rep.get(url, params={"contact_id": theirs["id"], "when": "all"}).status_code == 404
    assert rep.get(url, params={"when": "all"}).status_code == 403
    assert rep.get(f"{url}/{other}").status_code == 404
    # A booking they host is visible to them even for someone else's contact.
    assert rep.get(f"{url}/{hosted}").status_code == 200
    # The other rep sees only their own contact's bookings.
    assert {b["id"] for b in rep2.get(url, params={"contact_id": theirs["id"], "when": "all"}).json()} == {
        other, hosted}
    assert rep2.get(f"{url}/{upcoming}").status_code == 404
