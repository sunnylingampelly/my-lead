"""Booking upgrades: Google Meet links made with the host's calendar event (emailed once, kept on reschedule),
paid booking pages (a UPI payment request per booking that follows reschedules and closes on cancel), and lead forms
that send people on to a booking page with their details filled in (rules by answer, else a default page).

Google is the fake from test_calendar_sync (httpx.MockTransport): nothing reaches the network."""
import json
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from sqlalchemy import select

from app.core.config import settings
from app.core.database import SessionLocal
from app.models.booking import Booking
from app.models.quotes import PaymentRequest
from app.services.calendar import events as calendar_events
from app.services.calendar import google
from tests.conftest import mailbox
from tests.test_booking_pages import _book, _day, _ist, _page
from tests.test_calendar_sync import FakeGoogle, _connect
from tests.test_forms import CONTACT, _create, _publish, _submit, _update_draft


class MeetGoogle(FakeGoogle):
    """Answers a conferenceData createRequest with a Meet link, like Google does."""

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url.path.startswith("/calendar/v3/calendars/") and request.method in ("POST", "PATCH"):
            assert request.url.params.get("conferenceDataVersion") == "1"
            body = json.loads(request.content)
            if "conferenceData" in body:
                rid = body["conferenceData"]["createRequest"]["requestId"]
                body["hangoutLink"] = f"https://meet.google.com/{rid[-12:]}"
                request = httpx.Request(request.method, request.url, headers=request.headers, json=body)
        return super().__call__(request)


@pytest.fixture
def meet(monkeypatch):
    g = MeetGoogle()
    monkeypatch.setattr(google, "transport", httpx.MockTransport(g))
    monkeypatch.setattr(settings, "GOOGLE_OAUTH_CLIENT_ID", "client-id.apps.googleusercontent.com")
    monkeypatch.setattr(settings, "GOOGLE_OAUTH_CLIENT_SECRET", "client-secret")
    return g


@pytest.fixture
def bk(owner):
    a = owner
    a.app_id = a.app["id"]
    a.b = f"/apps/{a.app_id}/bookings"
    a.c = f"/apps/{a.app_id}/crm"
    return a


def _booking(bid: str) -> Booking:
    with SessionLocal() as db:
        return db.get(Booking, bid)


def _payments(bid: str) -> list[PaymentRequest]:
    with SessionLocal() as db:
        return list(db.scalars(select(PaymentRequest).where(PaymentRequest.booking_id == bid)))


# ------------------------------------------------------------------ Google Meet


def test_google_meet_needs_every_host_calendar(bk, meet):
    page = _page(bk)
    r = bk.patch(f"{bk.b}/pages/{page['id']}", json={"location_type": "google_meet"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "MEET_NEEDS_CALENDAR"
    _connect(bk, meet)
    r = bk.patch(f"{bk.b}/pages/{page['id']}", json={"location_type": "google_meet"})
    assert r.status_code == 200, r.text


def test_meet_link_is_made_emailed_once_and_kept_on_reschedule(bk, meet):
    _connect(bk, meet)
    page = _page(bk, location_type="google_meet")
    day = _day()
    r = _book(bk, page, _ist(day, "10:00"))
    assert r.status_code == 200, r.text
    bid = r.json()["booking"]["id"]
    ev = meet.events[("primary", calendar_events.event_id_for(bid))]
    assert ev["conferenceData"]["createRequest"]["conferenceSolutionKey"] == {"type": "hangoutsMeet"}
    url = _booking(bid).external_refs["meeting"]["url"]
    assert url.startswith("https://meet.google.com/")

    mails = mailbox("ravi@example.com")
    assert [m["subject"].split(":")[0] for m in mails] == ["Confirmed", "Your Google Meet link"]
    assert "we'll email you the link" in mails[0]["text"] and url in mails[1]["text"]
    out = bk.get(f"{bk.b}/{bid}").json()
    assert out["meeting_url"] == url

    # A second sync changes nothing and sends nothing.
    with SessionLocal() as db:
        calendar_events.sync(db, bid)
    assert len(mailbox("ravi@example.com")) == 2

    # The manage page shows the link; rescheduling moves the event and keeps the link (emailed again with the new
    # time's details).
    token = _booking(bid).manage_token
    assert url in bk.client.get(f"/embed/booking/manage/{token}").text
    r = bk.client.post(f"/api/v1/public/booking/manage/{token}/reschedule",
                       json={"start": _ist(day, "11:00"), "timezone": "Asia/Kolkata"})
    assert r.status_code == 200, r.text
    new_id = r.json()["booking"]["id"]
    assert _booking(new_id).external_refs["meeting"]["url"] == url
    assert "conferenceData" not in json.loads(meet.event_requests[-1].content)  # no second Meet
    last = mailbox("ravi@example.com")[-1]
    assert last["subject"].startswith("Your Google Meet link") and url in last["text"]


# ------------------------------------------------------------------ paid bookings


def test_price_needs_a_upi_id(bk):
    page = _page(bk)
    r = bk.patch(f"{bk.b}/pages/{page['id']}", json={"price": 500})
    assert r.status_code == 422 and r.json()["error"]["code"] == "NO_UPI_ID"
    assert bk.patch(f"{bk.c}/quote-settings", json={"upi_id": "clinic@okicici", "payee_name": "Smile Clinic"}) \
        .status_code == 200
    r = bk.patch(f"{bk.b}/pages/{page['id']}", json={"price": 0.5})
    assert r.status_code == 422
    r = bk.patch(f"{bk.b}/pages/{page['id']}", json={"price": 500})
    assert r.status_code == 200 and r.json()["price"] == 500
    r = bk.patch(f"{bk.b}/pages/{page['id']}", json={"price": None})
    assert r.status_code == 200 and r.json()["price"] is None


def test_paid_booking_payment_flow(bk):
    bk.patch(f"{bk.c}/quote-settings", json={"upi_id": "clinic@okicici", "payee_name": "Smile Clinic"})
    page = _page(bk, price=750)
    assert "₹750.00" in bk.client.get(f"/embed/book/{page['slug']}").text
    day = _day()
    r = _book(bk, page, _ist(day, "10:00"))
    assert r.status_code == 200, r.text
    b = r.json()["booking"]
    assert b["payment"]["amount"] == 750 and "/public/pay-requests/" in b["payment"]["url"]
    [p] = _payments(b["id"])
    assert p.deal_id is None and p.upi_id == "clinic@okicici" and p.payee_name == "Smile Clinic"
    assert p.note == page["name"]
    [mail] = mailbox("ravi@example.com")
    assert "Payment due: Rs 750.00" in mail["text"] and b["payment"]["url"] in mail["text"]

    # The pay page works like a deal's; the host is told when the visitor reports the payment.
    path = urlparse(b["payment"]["url"]).path
    page_html = bk.client.get(path)
    assert page_html.status_code == 200 and "upi://pay?pa=clinic@okicici" in page_html.text
    r = bk.client.post(path, data={"reference": "412345678901", "name": "Ravi"}, follow_redirects=False)
    assert r.status_code == 200, r.text
    detail = bk.get(f"{bk.b}/{b['id']}").json()
    assert detail["payment"]["status"] == "claimed" and detail["payment"]["reference"] == "412345678901"

    # Rescheduling moves the payment to the new booking; the team confirms it there.
    token = _booking(b["id"]).manage_token
    r = bk.client.post(f"/api/v1/public/booking/manage/{token}/reschedule",
                       json={"start": _ist(day, "11:00"), "timezone": "Asia/Kolkata"})
    new_id = r.json()["booking"]["id"]
    assert _payments(b["id"]) == [] and len(_payments(new_id)) == 1
    pid = _payments(new_id)[0].id
    r = bk.post(f"{bk.c}/payment-requests/{pid}/confirm")
    assert r.status_code == 200 and r.json()["status"] == "paid"
    assert "received, thank you" in bk.client.get(f"/embed/booking/manage/{_booking(new_id).manage_token}").text


def test_cancelling_closes_an_unpaid_payment(bk):
    bk.patch(f"{bk.c}/quote-settings", json={"upi_id": "clinic@okicici"})
    page = _page(bk, price=300)
    bid = _book(bk, page, _ist(_day(), "10:00")).json()["booking"]["id"]
    r = bk.post(f"{bk.b}/{bid}/status", json={"status": "cancelled", "notify_visitor": False})
    assert r.status_code == 200, r.text
    assert [p.status for p in _payments(bid)] == ["cancelled"]


def test_free_pages_and_pages_without_upi_make_no_payment(bk):
    page = _page(bk)
    b = _book(bk, page, _ist(_day(), "10:00")).json()["booking"]
    assert b["payment"] is None and _payments(b["id"]) == []


# ------------------------------------------------------------------ forms that route to booking pages


def _route(fa, form, **success):
    def mutate(d):
        d["success"].update({"mode": "redirect", "redirect_url": None, **success})
    _update_draft(fa, form, mutate)
    return _publish(fa, form)


def test_form_sends_people_to_a_booking_page_with_their_details(bk):
    bk.f = f"/apps/{bk.app_id}/forms"
    default = _page(bk, name="Consultation")
    vip = _page(bk, name="Priority call")
    form = _create(bk)
    field_ids = [f["id"] for f in bk.get(f"{bk.f}/{form['id']}").json()["draft"]["fields"]]
    msg_field = next(f for f in field_ids if f == "message")

    # Nothing to redirect to: refused; a booking page from another application: refused.
    def bad(d):
        d["success"].update({"mode": "redirect", "redirect_url": None})
    _update_draft(bk, form, bad)
    r = bk.post(f"{bk.f}/{form['id']}/publish")
    assert r.status_code == 422 and r.json()["error"]["code"] == "REDIRECT_REQUIRED"

    pub = _route(bk, form, booking_page_id=default["id"],
                 booking_rules=[{"field": msg_field, "value": "urgent", "page_id": vip["id"]}])
    r = _submit(bk, pub, CONTACT)
    assert r.status_code == 200, r.text
    url = urlparse(r.json()["redirect_url"])
    assert url.path == f"/embed/book/{default['slug']}"
    q = parse_qs(url.query)
    assert q["name"] == ["Asha Rao"] and q["email"] == ["asha@example.com"]

    r = _submit(bk, pub, {**CONTACT, "email": "neha@example.com", "message": "URGENT"}, client_id="client-0002")
    assert urlparse(r.json()["redirect_url"]).path == f"/embed/book/{vip['slug']}"

    # The booking page reads the prefill.
    assert "prefill" in bk.client.get("/embed/booking-assets/booking.js").text
