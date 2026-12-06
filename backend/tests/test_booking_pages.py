"""Booking pages: slot rules (availability, timezone, buffers, notice, overrides, days ahead, per-day cap, existing
bookings), double-booking protection (sequential and concurrent), what a booking does (contact, timeline, task,
CRM event, host notification, confirmation email with .ics), cancel / reschedule by token, reminders, round robin,
spam protection, the Starter limits and branding, and tenant isolation."""
import threading
import time
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import select

from app.core.database import SessionLocal
from app.models import Contact, ContactActivity, CrmEvent, CrmTask, Notification
from app.models.booking import Booking, BookingPage
from app.schemas.booking import PublicBookIn
from app.services.booking import public, slots
from app.services.forms import security
from app.utils.time import utcnow
from tests.conftest import Api, invite_and_join, mailbox, make_pro

ALL_DAY = {str(d): [{"start": "09:00", "end": "12:00"}] for d in range(7)}


@pytest.fixture
def bk(owner):
    a = owner
    a.app_id = a.app["id"]
    a.b = f"/apps/{a.app_id}/bookings"
    return a


def _page(a, name="Site visit", **settings) -> dict:
    r = a.post(f"{a.b}/pages", json={"name": name})
    assert r.status_code == 201, r.text
    p = r.json()
    body = {"min_notice_minutes": 0, "availability": {a.user["id"]: ALL_DAY}, **settings}
    r = a.patch(f"{a.b}/pages/{p['id']}", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def _token(page: dict) -> str:
    return security.render_token(f"bk:{page['public_id']}", now=time.time() - 10)


def _day(offset: int = 3) -> date:
    """A date a few days ahead in India (the test application's timezone)."""
    return (utcnow() + timedelta(hours=5, minutes=30)).date() + timedelta(days=offset)


def _slots(a, page, day: date, tz="Asia/Kolkata", days=1, token=None) -> list[str]:
    params = {"start": day.isoformat(), "days": days, "tz": tz}
    if token:
        params["token"] = token
    r = a.client.get(f"/api/v1/public/booking/{page['public_id']}/slots", params=params)
    assert r.status_code == 200, r.text
    return [s for v in r.json()["days"].values() for s in v]


def _book(a, page, start: str, email="ravi@example.com", **extra):
    body = {"start": start, "timezone": "Asia/Kolkata", "name": "Ravi Kumar", "email": email,
            "phone": "+91 98765 43210", "render_token": _token(page), **extra}
    return a.client.post(f"/api/v1/public/booking/{page['public_id']}/book", json=body)


def _ist(day: date, hhmm: str) -> str:
    h, m = map(int, hhmm.split(":"))
    dt = datetime(day.year, day.month, day.day, h, m, tzinfo=UTC) - timedelta(hours=5, minutes=30)
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _bookings(app_id: str) -> list[Booking]:
    with SessionLocal() as db:
        return list(db.scalars(select(Booking).where(Booking.application_id == app_id).order_by(Booking.created_at)))


# ------------------------------------------------------------------ slot rules (pure)


def _rules(**kw) -> BookingPage:
    base = dict(duration_minutes=30, slot_interval_minutes=None, buffer_before_minutes=0, buffer_after_minutes=0,
                min_notice_minutes=0, max_days_ahead=30, max_per_day=None, overrides=[],
                availability={"h1": {"0": [{"start": "09:00", "end": "12:00"}]}})
    base.update(kw)
    return BookingPage(**base)


def _local(slots_: dict, tz="Asia/Kolkata") -> list[str]:
    z = slots.zone(tz)
    return [s.astimezone(z).strftime("%a %H:%M") for s in slots_]


SUNDAY = datetime(2026, 12, 6, 6, 0, tzinfo=UTC)  # Sunday 11:30 in India; Monday is 7 December
MON, TUE = date(2026, 12, 7), date(2026, 12, 8)
IST = slots.zone("Asia/Kolkata")


def test_slots_follow_availability_interval_and_timezone():
    got = slots.compute(_rules(), IST, SUNDAY, MON, TUE, ["h1"], {}, {})
    assert _local(got) == ["Mon 09:00", "Mon 09:30", "Mon 10:00", "Mon 10:30", "Mon 11:00", "Mon 11:30"]
    assert next(iter(got)) == datetime(2026, 12, 7, 3, 30, tzinfo=UTC)  # 09:00 IST
    assert all(v == ["h1"] for v in got.values())
    # A 45-minute meeting every 30 minutes must still end by 12:00.
    got = slots.compute(_rules(duration_minutes=45, slot_interval_minutes=30), IST, SUNDAY, MON, MON, ["h1"], {}, {})
    assert _local(got)[-1] == "Mon 11:00"
    # Hours are wall-clock time in the application's timezone.
    ny = slots.zone("America/New_York")
    got = slots.compute(_rules(), ny, SUNDAY, MON, MON, ["h1"], {}, {})
    assert next(iter(got)) == datetime(2026, 12, 7, 14, 0, tzinfo=UTC)


def test_slots_respect_notice_days_ahead_overrides_and_daily_cap():
    monday_8am = datetime(2026, 12, 7, 2, 30, tzinfo=UTC)  # 08:00 IST
    got = slots.compute(_rules(min_notice_minutes=120), IST, monday_8am, MON, MON, ["h1"], {}, {})
    assert _local(got)[0] == "Mon 10:00"
    every_day = {"h1": {str(d): [{"start": "09:00", "end": "10:00"}] for d in range(7)}}
    got = slots.compute(_rules(availability=every_day, max_days_ahead=1), IST, SUNDAY, MON, TUE, ["h1"], {}, {})
    assert {s.astimezone(IST).date() for s in got} == {MON}
    # A page-wide holiday closes the day; a host-specific override wins over it.
    holiday = [{"date": "2026-12-07", "host_id": None, "ranges": []}]
    assert slots.compute(_rules(overrides=holiday), IST, SUNDAY, MON, MON, ["h1"], {}, {}) == {}
    special = holiday + [{"date": "2026-12-07", "host_id": "h1", "ranges": [{"start": "14:00", "end": "15:00"}]}]
    got = slots.compute(_rules(overrides=special), IST, SUNDAY, MON, MON, ["h1"], {}, {})
    assert _local(got) == ["Mon 14:00", "Mon 14:30"]
    # Extra hours on a day that is normally closed.
    tue = [{"date": "2026-12-08", "host_id": None, "ranges": [{"start": "18:00", "end": "18:30"}]}]
    assert _local(slots.compute(_rules(overrides=tue), IST, SUNDAY, TUE, TUE, ["h1"], {}, {})) == ["Tue 18:00"]
    assert slots.compute(_rules(max_per_day=2), IST, SUNDAY, MON, MON, ["h1"], {}, {MON: 2}) == {}


def test_slots_avoid_existing_bookings_with_buffers():
    busy = {"h1": [(datetime(2026, 12, 7, 4, 30, tzinfo=UTC), datetime(2026, 12, 7, 5, 0, tzinfo=UTC))]}  # 10:00 IST
    got = slots.compute(_rules(), IST, SUNDAY, MON, MON, ["h1"], busy, {})
    assert "Mon 10:00" not in _local(got) and "Mon 09:30" in _local(got) and "Mon 10:30" in _local(got)
    got = slots.compute(_rules(buffer_before_minutes=15, buffer_after_minutes=15), IST, SUNDAY, MON, MON, ["h1"],
                        busy, {})
    assert _local(got) == ["Mon 09:00", "Mon 11:00", "Mon 11:30"]
    # With two hosts the slot stays open while one of them is free.
    two = _rules(availability={"h1": {"0": [{"start": "09:00", "end": "12:00"}]},
                               "h2": {"0": [{"start": "10:00", "end": "11:00"}]}})
    got = slots.compute(two, IST, SUNDAY, MON, MON, ["h1", "h2"], busy, {})
    ten = datetime(2026, 12, 7, 4, 30, tzinfo=UTC)
    assert got[ten] == ["h2"] and got[datetime(2026, 12, 7, 5, 0, tzinfo=UTC)] == ["h1", "h2"]


# ------------------------------------------------------------------ public API


def test_slots_api_in_the_visitors_timezone(bk):
    page = _page(bk)
    day = _day()
    ist = _slots(bk, page, day)
    assert ist[0] == _ist(day, "09:00") and len(ist) == 6
    # 09:00 in India is the previous evening in Los Angeles: those slots belong to the previous date there.
    r = bk.client.get(f"/api/v1/public/booking/{page['public_id']}/slots",
                      params={"start": (day - timedelta(days=1)).isoformat(), "days": 1, "tz": "America/Los_Angeles"})
    la = r.json()
    assert la["timezone"] == "America/Los_Angeles" and _ist(day, "09:00") in la["days"][(day - timedelta(days=1))
                                                                                         .isoformat()]
    # An unknown timezone falls back to UTC instead of failing.
    assert _slots(bk, page, day, tz="Not/AZone")
    # A switched-off page is not public.
    bk.patch(f"{bk.b}/pages/{page['id']}", json={"enabled": False})
    assert bk.client.get(f"/api/v1/public/booking/{page['public_id']}/slots").status_code == 404
    assert bk.client.get(f"/embed/book/{page['slug']}").status_code == 404


def test_booking_creates_contact_task_event_notification_and_email(bk):
    page = _page(bk, questions={"email": "required", "phone": "required",
                                "custom": [{"label": "Budget", "type": "select", "options": ["50L", "1Cr"],
                                            "required": True}]})
    qid = page["questions"]["custom"][0]["id"]
    day = _day()
    start = _ist(day, "10:00")
    bad = _book(bk, page, start, answers={})
    assert bad.status_code == 422 and qid in bad.json()["error"]["details"]["fields"]
    r = _book(bk, page, start, answers={qid: "1Cr"})
    assert r.status_code == 200, r.text
    out = r.json()["booking"]
    assert out["start"] == start and "/embed/booking/manage/" in out["manage_url"]
    assert out["calendar"]["google"].startswith("https://calendar.google.com/")
    assert start not in _slots(bk, page, day)

    with SessionLocal() as db:
        [b] = db.scalars(select(Booking)).all()
        assert b.status == "confirmed" and b.host_id == bk.user["id"] and b.answers[qid]["value"] == "1Cr"
        assert b.end_at - b.start_at == timedelta(minutes=30) and b.visitor_timezone == "Asia/Kolkata"
        c = db.get(Contact, b.contact_id)
        assert (c.email, c.phone, c.first_name, c.lifecycle_stage) == ("ravi@example.com", "+919876543210", "Ravi",
                                                                      "lead")
        ev = db.scalar(select(CrmEvent).where(CrmEvent.kind == "booking_created"))
        assert ev.contact_id == c.id and ev.data["booking_page_id"] == page["id"]
        acts = {x.type for x in db.scalars(select(ContactActivity).where(ContactActivity.contact_id == c.id))}
        assert {"created", "booking_created"} <= acts
        task = db.get(CrmTask, b.task_id)
        assert task.type == "meeting" and task.assignee_id == bk.user["id"] and task.due_at == b.start_at
        n = db.scalar(select(Notification).where(Notification.type == "booking_created"))
        assert n.user_id == bk.user["id"] and "Ravi Kumar" in n.title

    [mail] = mailbox("ravi@example.com")
    assert mail["subject"].startswith("Confirmed: Site visit")
    assert mail["attachments"][0]["name"] == "invite.ics" and "text/calendar" in mail["attachments"][0]["content_type"]
    assert "calendar.google.com" in mail["text"] and "/embed/booking/manage/" in mail["text"]
    assert "Acme Corp" in mail["from"]

    # The same person booking again updates the same contact; the team sees both bookings.
    assert _book(bk, page, _ist(day, "11:00"), answers={qid: "50L"}).status_code == 200
    with SessionLocal() as db:
        assert db.query(Contact).count() == 1
    rows = bk.get(bk.b, params={"when": "upcoming"}).json()
    assert [x["start_at"][:16] for x in rows] == [start[:16], _ist(day, "11:00")[:16]]
    assert rows[0]["page_name"] == "Site visit" and rows[0]["host_name"]
    assert bk.get(bk.b, params={"contact_id": rows[0]["contact_id"]}).json()[0]["id"] == rows[0]["id"]


def test_ics_invite():
    from app.services.booking.emails import ics

    page = BookingPage(name="Consultation", description="Bring reports; and, your ID", location_type="in_person",
                       location_value="12 MG Road, Pune", duration_minutes=30)
    b = Booking(id="b-1", name="Asha", email="asha@example.com", manage_token="t" * 40,
                start_at=datetime(2026, 12, 7, 4, 30, tzinfo=UTC), end_at=datetime(2026, 12, 7, 5, 0, tzinfo=UTC))
    text = ics(b, page, "Acme Clinic", None).decode()
    assert "BEGIN:VEVENT" in text and "DTSTART:20261207T043000Z" in text and "DTEND:20261207T050000Z" in text
    assert "UID:b-1@" in text and "\r\n" in text and "Bring reports\\; and\\, your ID" in text
    assert "METHOD:CANCEL" in ics(b, page, "Acme Clinic", None, cancel=True).decode()


def test_double_booking_is_prevented(bk):
    page = _page(bk, slot_interval_minutes=15)
    day = _day()
    assert _book(bk, page, _ist(day, "09:00")).status_code == 200
    again = _book(bk, page, _ist(day, "09:00"), email="other@example.com")
    assert again.status_code == 409 and again.json()["error"]["code"] == "SLOT_TAKEN"
    overlap = _book(bk, page, _ist(day, "09:15"), email="other@example.com")
    assert overlap.status_code == 409
    assert _ist(day, "09:15") not in _slots(bk, page, day) and _ist(day, "09:30") in _slots(bk, page, day)
    # A time that was never offered can't be booked either.
    assert _book(bk, page, _ist(day, "13:00"), email="x@example.com").status_code == 409
    # The database refuses a second holder of the same slot.
    from sqlalchemy.exc import IntegrityError

    [b] = _bookings(bk.app_id)
    with SessionLocal() as db, pytest.raises(IntegrityError):
        db.add(Booking(organization_id=b.organization_id, application_id=b.application_id, page_id=b.page_id,
                       host_id=b.host_id, start_at=b.start_at, end_at=b.end_at, status="confirmed",
                       slot_key=b.slot_key, name="Dup", answers={}, manage_token="z" * 40, external_refs={}))
        db.commit()


def test_concurrent_bookings_get_one_slot(bk):
    page = _page(bk)
    start = datetime.fromisoformat(_ist(_day(), "10:00").replace("Z", "+00:00"))
    results: list[str] = []
    barrier = threading.Barrier(4)

    def attempt(i: int):
        with SessionLocal() as db:
            p = db.get(BookingPage, page["id"])
            body = PublicBookIn(start=start, timezone="Asia/Kolkata", name=f"Visitor {i}", email=f"v{i}@example.com",
                                render_token=_token(page))
            barrier.wait()
            try:
                public.book(db, p, body, ip=f"10.0.0.{i}")
                db.commit()
                results.append("ok")
            except Exception as exc:  # noqa: BLE001
                db.rollback()
                results.append(getattr(exc, "code", type(exc).__name__))

    threads = [threading.Thread(target=attempt, args=(i,), daemon=True) for i in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert len(results) == 4, results  # every attempt finished: none stuck on a lock
    assert results.count("ok") == 1, results
    assert len([b for b in _bookings(bk.app_id) if b.status == "confirmed"]) == 1


def test_cancel_and_reschedule_with_the_emailed_link(bk):
    page = _page(bk)
    day = _day()
    assert _book(bk, page, _ist(day, "09:00")).status_code == 200
    [b] = _bookings(bk.app_id)
    token = b.manage_token
    html = bk.client.get(f"/embed/booking/manage/{token}")
    assert html.status_code == 200 and "Reschedule" in html.text and "frame-ancestors" in \
        html.headers["content-security-policy"]
    assert bk.client.get("/embed/booking/manage/not-a-real-token-at-all").status_code == 404
    # The visitor's own time counts as free while they pick a new one.
    assert _ist(day, "09:00") in _slots(bk, page, day, token=token)

    r = bk.client.post(f"/api/v1/public/booking/manage/{token}/reschedule",
                       json={"start": _ist(day, "11:00"), "timezone": "Asia/Kolkata"})
    assert r.status_code == 200, r.text
    old, new = _bookings(bk.app_id)
    assert (old.status, old.slot_key, old.rescheduled_to_id) == ("rescheduled", None, new.id)
    assert new.status == "confirmed" and new.rescheduled_from_id == old.id and new.manage_token != token
    assert new.contact_id == old.contact_id
    with SessionLocal() as db:
        assert db.get(CrmTask, old.task_id) is None and db.get(CrmTask, new.task_id).due_at == new.start_at
        assert db.scalar(select(Notification).where(Notification.type == "booking_rescheduled")) is not None
    assert _ist(day, "09:00") in _slots(bk, page, day)
    assert mailbox("ravi@example.com")[-1]["subject"].startswith("Rescheduled:")
    # The old link no longer changes anything.
    assert bk.client.post(f"/api/v1/public/booking/manage/{token}/cancel", json={}).status_code == 422

    r = bk.client.post(f"/api/v1/public/booking/manage/{new.manage_token}/cancel", json={"reason": "Travelling"})
    assert r.status_code == 200 and r.json()["status"] == "cancelled"
    [_, cancelled] = _bookings(bk.app_id)
    assert cancelled.cancel_reason == "Travelling" and cancelled.cancelled_by == "visitor" and cancelled.slot_key is None
    last = mailbox("ravi@example.com")[-1]
    assert last["subject"].startswith("Cancelled:") and last["attachments"][0]["name"] == "cancel.ics"
    assert _ist(day, "11:00") in _slots(bk, page, day)
    with SessionLocal() as db:
        acts = {x.type for x in db.scalars(select(ContactActivity).where(ContactActivity.contact_id == new.contact_id))}
        assert {"booking_created", "booking_rescheduled", "booking_cancelled"} <= acts
        assert db.scalar(select(Notification).where(Notification.type == "booking_cancelled")) is not None


def test_team_actions_on_bookings(bk):
    page = _page(bk)
    assert _book(bk, page, _ist(_day(), "09:00")).status_code == 200
    [b] = _bookings(bk.app_id)
    early = bk.post(f"{bk.b}/{b.id}/status", json={"status": "no_show"})
    assert early.status_code == 422 and early.json()["error"]["code"] == "BOOKING_UPCOMING"
    r = bk.post(f"{bk.b}/{b.id}/status", json={"status": "cancelled", "reason": "Doctor unavailable"})
    assert r.status_code == 200 and r.json()["status"] == "cancelled" and r.json()["cancelled_by"] == "team"
    assert mailbox("ravi@example.com")[-1]["subject"].startswith("Cancelled:")
    assert bk.post(f"{bk.b}/{b.id}/status", json={"status": "completed"}).status_code == 422
    # A past booking can be marked as completed or a no-show.
    assert _book(bk, page, _ist(_day(), "10:00"), email="p@example.com").status_code == 200
    past = [x for x in _bookings(bk.app_id) if x.status == "confirmed"][0]
    with SessionLocal() as db:
        x = db.get(Booking, past.id)
        x.start_at, x.end_at = utcnow() - timedelta(hours=2), utcnow() - timedelta(hours=1)
        db.commit()
    assert bk.post(f"{bk.b}/{past.id}/status", json={"status": "no_show"}).json()["status"] == "no_show"
    assert [x["id"] for x in bk.get(bk.b, params={"when": "past"}).json()] == [past.id]
    # Pages with upcoming bookings can't be deleted.
    assert _book(bk, page, _ist(_day(), "11:00"), email="q@example.com").status_code == 200
    d = bk.delete(f"{bk.b}/pages/{page['id']}")
    assert d.status_code == 422 and d.json()["error"]["code"] == "HAS_UPCOMING_BOOKINGS"


def test_reminders_24h_and_1h(bk):
    from app.tasks.booking import booking_reminders

    page = _page(bk)
    assert _book(bk, page, _ist(_day(), "09:00")).status_code == 200
    [b] = _bookings(bk.app_id)
    with SessionLocal() as db:
        x = db.get(Booking, b.id)
        x.start_at = utcnow() + timedelta(hours=20)
        x.end_at = x.start_at + timedelta(minutes=30)
        x.created_at = utcnow() - timedelta(days=3)
        db.commit()
    assert booking_reminders.apply().get() == 1
    assert mailbox("ravi@example.com")[-1]["subject"] == "Reminder: Site visit tomorrow"
    assert booking_reminders.apply().get() == 0  # sent once
    with SessionLocal() as db:
        x = db.get(Booking, b.id)
        x.start_at = utcnow() + timedelta(minutes=50)
        db.commit()
    assert booking_reminders.apply().get() == 1
    assert mailbox("ravi@example.com")[-1]["subject"] == "Reminder: Site visit in about an hour"
    # Booked an hour ahead: the confirmation is enough, no reminder.
    assert _book(bk, page, _ist(_day(), "10:00"), email="late@example.com").status_code == 200
    with SessionLocal() as db:
        late = db.scalar(select(Booking).where(Booking.email == "late@example.com"))
        late.start_at = utcnow() + timedelta(minutes=40)
        late.created_at = utcnow() - timedelta(minutes=20)
        db.commit()
    assert booking_reminders.apply().get() == 0


def test_spam_protection(bk):
    page = _page(bk)
    start = _ist(_day(), "09:00")
    trap = _book(bk, page, start, hp="http://spam.example")
    assert trap.status_code == 200 and trap.json()["booking"] is None and _bookings(bk.app_id) == []
    fast = _book(bk, page, start, render_token=security.render_token(f"bk:{page['public_id']}"))
    assert fast.status_code == 422 and fast.json()["error"]["code"] == "TOO_FAST"
    forged = _book(bk, page, start, render_token=security.render_token(f"bk:{page['public_id']}x", now=1))
    assert forged.status_code == 422 and forged.json()["error"]["code"] == "INVALID_TOKEN"
    public.LIMITS["book_ip"] = (5, 600)  # the three attempts above count too
    try:
        codes = [_book(bk, page, _ist(_day(), t), email=f"{i}@example.com").status_code
                 for i, t in enumerate(["10:00", "10:30", "11:00"])]
    finally:
        public.LIMITS["book_ip"] = (10, 600)
    assert codes == [200, 200, 429]


def test_round_robin_between_hosts(bk):
    second = invite_and_join(bk, "host2@example.com", "campaign_manager", [bk.app_id])
    page = _page(bk, host_ids=[bk.user["id"], second.user["id"]],
                 availability={bk.user["id"]: ALL_DAY, second.user["id"]: ALL_DAY})
    day = _day()
    for i, t in enumerate(["09:00", "09:00", "10:00", "10:00"]):
        assert _book(bk, page, _ist(day, t), email=f"rr{i}@example.com").status_code == 200, t
    hosts = [b.host_id for b in _bookings(bk.app_id)]
    # The first host, then the other (the first is busy), then back to the first: they take turns.
    assert hosts == [bk.user["id"], second.user["id"], bk.user["id"], second.user["id"]]
    assert _book(bk, page, _ist(day, "11:00"), email="rr5@example.com").status_code == 200
    assert _book(bk, page, _ist(day, "11:30"), email="rr6@example.com").status_code == 200
    assert [b.host_id for b in _bookings(bk.app_id)][4:] == [bk.user["id"], second.user["id"]]
    assert _ist(day, "09:00") not in _slots(bk, page, day)  # both hosts taken
    assert _book(bk, page, _ist(day, "09:00"), email="late@example.com").status_code == 409
    # Hosts must be team members of this application.
    stranger = Api().register("stranger@example.com")
    bad = bk.patch(f"{bk.b}/pages/{page['id']}", json={"host_ids": [stranger.user["id"]]})
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "INVALID_HOST"


def test_page_settings_validation(bk):
    page = _page(bk, slug="site-visit")
    assert page["slug"] == "site-visit" and page["embed"]["hosted_url"].endswith("/embed/book/site-visit")
    assert page["questions"]["email"] == "required"
    other = bk.post(f"{bk.b}/pages", json={"name": "Second"}).json()
    taken = bk.patch(f"{bk.b}/pages/{other['id']}", json={"slug": "site-visit"})
    assert taken.status_code == 422 and taken.json()["error"]["code"] == "SLUG_TAKEN"
    assert bk.patch(f"{bk.b}/pages/{other['id']}", json={"slug": "Bad Slug!"}).status_code == 422
    assert bk.patch(f"{bk.b}/pages/{other['id']}", json={
        "availability": {bk.user["id"]: {"0": [{"start": "10:00", "end": "09:00"}]}}}).status_code == 422
    assert bk.patch(f"{bk.b}/pages/{other['id']}", json={
        "questions": {"email": "optional", "phone": "optional"}}).status_code == 422
    six = [{"label": f"Q{i}"} for i in range(6)]
    assert bk.patch(f"{bk.b}/pages/{other['id']}", json={"questions": {"custom": six}}).status_code == 422
    merged = bk.patch(f"{bk.b}/pages/{other['id']}", json={"availability": {bk.user["id"]: {
        "1": [{"start": "09:00", "end": "11:00"}, {"start": "10:00", "end": "12:00"}]}}}).json()
    assert merged["availability"][bk.user["id"]]["1"] == [{"start": "09:00", "end": "12:00"}]
    meta = bk.get(f"{bk.b}/meta").json()
    assert meta["timezone"] == "Asia/Kolkata" and meta["hosts"][0]["id"] == bk.user["id"]
    hosted = bk.client.get("/embed/book/site-visit")
    assert hosted.status_code == 200 and "Site visit" in hosted.text and "Acme Corp" in hosted.text
    assert "Powered by Lead Orbit" not in hosted.text  # the suite unlocks Pro features on Starter
    assert bk.client.get(f"/embed/booking/{page['public_id']}").status_code == 200
    assert bk.client.get("/embed/booking.js").status_code == 200
    assert bk.client.get("/embed/booking-assets/booking.js").status_code == 200
    assert bk.client.get("/embed/booking-assets/nope.js").status_code == 404


@pytest.mark.real_plans
def test_starter_allows_one_page_single_host_and_shows_branding(bk):
    page = _page(bk)
    second = bk.post(f"{bk.b}/pages", json={"name": "Another"})
    assert second.status_code == 422 and second.json()["error"]["code"] == "PLAN_LIMIT"
    assert second.json()["error"]["details"]["label"] == "booking pages"
    host2 = invite_and_join(bk, "host2@example.com", "campaign_manager", [bk.app_id])
    rr = bk.patch(f"{bk.b}/pages/{page['id']}", json={"host_ids": [bk.user["id"], host2.user["id"]]})
    assert rr.status_code == 422 and rr.json()["error"]["details"]["feature"] == "booking_round_robin"
    assert "Powered by Lead Orbit" in bk.client.get(f"/embed/book/{page['slug']}").text
    assert bk.get(f"{bk.b}/meta").json()["usage"] == {"used": 1, "limit": 1}

    make_pro(bk.org["id"])
    assert bk.post(f"{bk.b}/pages", json={"name": "Another"}).status_code == 201
    assert bk.patch(f"{bk.b}/pages/{page['id']}",
                    json={"host_ids": [bk.user["id"], host2.user["id"]]}).status_code == 200
    assert "Powered by Lead Orbit" not in bk.client.get(f"/embed/book/{page['slug']}").text


def test_booking_trigger_for_automations(bk):
    from app.core.database import SessionLocal as S
    from app.services.automation.graph import TRIGGER_NAMES, TRIGGERS
    from app.services.crm.automation import candidates, trigger_issue

    assert "booking_created" in TRIGGERS and TRIGGER_NAMES["booking_created"]
    page = _page(bk)
    assert _book(bk, page, _ist(_day(), "09:00")).status_code == 200
    with S() as db:
        since = utcnow() - timedelta(minutes=5)
        assert len(candidates(db, bk.app_id, {"kind": "booking_created"}, since, True, 10)) == 1
        assert len(candidates(db, bk.app_id, {"kind": "booking_created", "booking_page_id": page["id"]}, since, True,
                              10)) == 1
        assert candidates(db, bk.app_id, {"kind": "booking_created", "booking_page_id": "other"}, since, True, 10) == []
        assert trigger_issue(db, bk.app_id, {"kind": "booking_created", "booking_page_id": "nope"})
        assert trigger_issue(db, bk.app_id, {"kind": "booking_created", "booking_page_id": page["id"]}) is None


def test_tenant_isolation(bk):
    page = _page(bk)
    assert _book(bk, page, _ist(_day(), "09:00")).status_code == 200
    [b] = _bookings(bk.app_id)
    other = Api().register("other@example.com", "Other Owner")
    other.org = other.create_org("Other Co")
    other.app = other.create_app(other.org["id"], "Other App")
    ob = f"/apps/{other.app['id']}/bookings"
    assert other.get(f"{ob}/pages").json() == [] and other.get(ob).json() == []
    assert other.get(f"{ob}/pages/{page['id']}").status_code == 404
    assert other.patch(f"{ob}/pages/{page['id']}", json={"name": "Mine"}).status_code == 404
    assert other.delete(f"{ob}/pages/{page['id']}").status_code == 404
    assert other.get(f"{ob}/{b.id}").status_code == 404
    assert other.post(f"{ob}/{b.id}/status", json={"status": "cancelled"}).status_code == 404
    assert other.get(f"{bk.b}/pages").status_code in (403, 404)
    assert other.get(bk.b).status_code in (403, 404)
    # Someone from another organization can't be made a host.
    assert bk.patch(f"{bk.b}/pages/{page['id']}", json={"host_ids": [other.user["id"]]}).status_code == 422
    # Viewers see pages and bookings but can't change them.
    viewer = invite_and_join(bk, "viewer@example.com", "viewer", [bk.app_id])
    assert viewer.get(f"{bk.b}/pages").status_code == 200 and len(viewer.get(bk.b).json()) == 1
    assert viewer.post(f"{bk.b}/pages", json={"name": "x"}).status_code == 403
    assert viewer.post(f"{bk.b}/{b.id}/status", json={"status": "cancelled"}).status_code == 403
