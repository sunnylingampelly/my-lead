"""My day (overdue and today's tasks, today's bookings with "Running late", deals going cold, new leads) and the
running-late email to a booking's guest."""
from datetime import timedelta

from sqlalchemy import update

from app.core.database import SessionLocal
from app.models import Contact, CrmTask, Deal
from app.models.booking import Booking
from app.utils.time import utcnow
from tests.conftest import mailbox
from tests.test_booking_pages import _book, _day, _ist, _page


def test_my_day_and_running_late(owner):
    a = owner
    a.app_id = a.app["id"]
    a.b = f"/apps/{a.app_id}/bookings"
    c = f"/apps/{a.app_id}/crm"
    me = a.user["id"]
    now = utcnow()

    # Tasks: one overdue, one due later today, one next week (not shown).
    for title, due in (("Call Asha back", now - timedelta(hours=3)), ("Send the quote", now + timedelta(minutes=30)),
                       ("Quarterly review", now + timedelta(days=7))):
        r = a.post(f"{c}/tasks", json={"title": title, "due_at": due.isoformat(), "assignee_id": me})
        assert r.status_code == 201, r.text
    # A booking starting now (so "Running late" can be sent), hosted by me.
    page = _page(a)
    r = _book(a, page, _ist(_day(), "10:00"))
    assert r.status_code == 200, r.text
    bid = r.json()["booking"]["id"]
    with SessionLocal() as db:
        db.execute(update(Booking).where(Booking.id == bid).values(
            start_at=now - timedelta(minutes=5), end_at=now + timedelta(minutes=25), host_id=me))
        db.commit()
    # A deal going cold and a new lead assigned to me.
    deal = a.post(f"{c}/deals", json={"title": "Solar for Asha"}).json()
    contact = a.post(f"/apps/{a.app_id}/contacts", json={"first_name": "Meera", "email": "meera@example.com"}).json()
    with SessionLocal() as db:
        db.execute(update(Deal).where(Deal.id == deal["id"]).values(
            owner_id=me, rotting_since=now - timedelta(days=2), last_activity_at=now - timedelta(days=12)))
        db.execute(update(Contact).where(Contact.id == contact["id"]).values(owner_id=me, lifecycle_stage="lead"))
        db.commit()

    d = a.get(f"{c}/my-day").json()
    assert [t["title"] for t in d["overdue"]] == ["Call Asha back"]
    assert [t["title"] for t in d["today"]] == ["Send the quote"]
    [booking] = [x for x in d["agenda"] if x["kind"] == "booking"]
    assert booking["id"] == bid and booking["can_run_late"] is True and booking["title"].endswith("with Ravi Kumar")
    assert [x["title"] for x in d["deals_going_cold"]] == ["Solar for Asha"]
    assert d["deals_going_cold"][0]["idle_days"] == 12
    assert "Meera" in [x["name"] for x in d["new_leads"]]
    assert d["counts"]["overdue"] == 1 and d["counts"]["today"] == 1

    # Running late: the guest gets an email, the contact's timeline gets a note.
    before = len(mailbox("ravi@example.com"))
    r = a.post(f"{a.b}/{bid}/running-late", json={"minutes": 10})
    assert r.status_code == 200, r.text
    mails = mailbox("ravi@example.com")
    assert len(mails) == before + 1 and "about 10 minutes late" in mails[-1]["subject"]
    assert a.post(f"{a.b}/{bid}/running-late", json={"minutes": 7}).json()["error"]["code"] == "INVALID_MINUTES"
    # Not for a booking that's days away.
    with SessionLocal() as db:
        db.execute(update(Booking).where(Booking.id == bid).values(start_at=now + timedelta(days=2),
                                                                     end_at=now + timedelta(days=2, minutes=30)))
        db.commit()
    assert a.post(f"{a.b}/{bid}/running-late", json={"minutes": 5}).json()["error"]["code"] == "NOT_STARTING_SOON"
    # Done tasks drop off.
    with SessionLocal() as db:
        db.execute(update(CrmTask).where(CrmTask.title == "Call Asha back").values(status="done"))
        db.commit()
    assert a.get(f"{c}/my-day").json()["counts"]["overdue"] == 0
