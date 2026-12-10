"""Erasure (DPDP) reaches the newer areas too: bookings, meetings (transcript, notes and the recorded audio), the email
inbox, cold-outreach replies and the prospect record, quotes, payment requests and lead-source deliveries. Amounts,
times and counts stay (the business's own records); who the person was and what they said goes."""
from datetime import timedelta

from sqlalchemy import select

from app.core.database import SessionLocal
from app.integrations.storage import build_key, get_storage
from app.models.booking import Booking
from app.models.inbox import EmailThread, EmailThreadMessage, InboundEmail
from app.models.lead_sources import LeadSource, LeadSourceDelivery
from app.models.meetings import Meeting, MeetingParticipant, MeetingRecording
from app.models.outreach import OutreachMailbox, OutreachReply
from app.models.prospects import ProspectCompany, ProspectPerson
from app.models.quotes import PaymentRequest, Quote
from app.utils.time import utcnow
from tests.test_booking_pages import _book, _day, _ist, _page

EMAIL, PHONE = "ravi@example.com", "+919876543210"


def test_erasure_covers_bookings_meetings_inbox_outreach_quotes_and_lead_sources(owner):
    a = owner
    a.app_id = a.app["id"]
    a.b = f"/apps/{a.app_id}/bookings"
    org, app_id = a.org["id"], a.app_id
    t = {"organization_id": org, "application_id": app_id}
    page = _page(a, location_type="orbit_meet")
    bid = _book(a, page, _ist(_day(), "10:00"), answers={}).json()["booking"]["id"]
    contact_id = a.get(f"{a.b}/{bid}").json()["contact_id"]
    deal = a.post(f"/apps/{app_id}/crm/deals", json={"title": "Solar", "contact_id": contact_id})
    assert deal.status_code == 201, deal.text
    with SessionLocal() as db:
        b = db.get(Booking, bid)
        cid = b.contact_id
        m = db.scalar(select(Meeting).where(Meeting.booking_id == bid))
        guest = MeetingParticipant(meeting_id=m.id, role="guest", name="Ravi Kumar", connection={"type": "host"},
                                   created_at=utcnow(), **t)
        db.add(guest)
        db.flush()
        key = get_storage().put(build_key(org, app_id, "meetings", "webm"), b"audio", "audio/webm")
        db.add(MeetingRecording(meeting_id=m.id, participant_id=guest.id, seq=0, offset_ms=0, duration_ms=60000,
                                storage_key=key, bytes=5, created_at=utcnow(), **t))
        m.transcript = [{"speaker": "Ravi Kumar", "role": "guest", "start_ms": 0, "text": "My budget is 4 lakh"}]
        m.summary, m.notes = "Ravi wants solar", {"key_points": ["4 lakh"]}
        thread = EmailThread(contact_id=cid, subject="Re: offer", from_email=EMAIL, from_name="Ravi", **t)
        db.add(thread)
        db.flush()
        db.add(EmailThreadMessage(thread_id=thread.id, direction="in", from_email=EMAIL, body="Call me on 98765",
                                  **t))
        db.add(InboundEmail(provider="test", provider_event_id="e1", contact_id=cid, thread_id=thread.id,
                            from_email=EMAIL, subject="Re: offer", parsed={"text": "Call me"}, raw="raw mime",
                            status="processed", **t))
        mb = OutreachMailbox(email="me@acme.example", from_name="Me", **t)
        db.add(mb)
        comp = ProspectCompany(name="Ravi Traders", source="osm", **t)
        db.add(comp)
        db.flush()
        db.add(ProspectPerson(company_id=comp.id, full_name="Ravi Kumar", email=EMAIL, contact_id=cid, **t))
        db.add(OutreachReply(mailbox_id=mb.id, uid_key="1:1", kind="reply", from_email=EMAIL, subject="Interested",
                             body="Yes call me", **t))
        db.add(Quote(number="Q-1", deal_id=deal.json()["id"], contact_id=cid, title="Solar", status="sent", currency="INR", items=[],
                     subtotal=100, discount_total=0, tax_total=0, total=100, token="qt-erase-1",
                     buyer={"name": "Ravi Kumar", "email": EMAIL, "phone": PHONE, "company": "Ravi Traders",
                            "gstin": "27AAPFU0939F1ZV"}, seller={}, accepted_by="Ravi Kumar",
                     valid_until=(utcnow() + timedelta(days=5)).date(), **t))
        db.add(PaymentRequest(booking_id=bid, contact_id=cid, amount=500, currency="INR", upi_id="x@okicici",
                              status="claimed", token="pr-erase-1", reference="412345678901", payer_name="Ravi",
                              **t))
        src = LeadSource(name="IndiaMART", kind="indiamart", public_key="ls-erase-test", **t)
        db.add(src)
        db.flush()
        db.add(LeadSourceDelivery(source_id=src.id, status="ok", payload={"SENDER_NAME": "Ravi", "MOBILE": PHONE},
                                  contact_id=cid, **t))
        db.commit()
        mid, thread_id = m.id, thread.id

    r = a.post(f"/apps/{app_id}/contacts/{cid}/erase", json={"confirm": "ERASE"})
    assert r.status_code == 200, r.text
    details = r.json()["details"]
    for k in ("bookings", "meetings", "meeting_recordings", "email_threads", "outreach_replies", "prospect_people",
              "quotes", "payment_requests", "lead_source_deliveries"):
        assert details.get(k, 0) >= 1, k

    with SessionLocal() as db:
        b = db.get(Booking, bid)
        assert b.contact_id is None and b.email is None and b.phone is None and b.name == "[erased]"
        assert b.start_at is not None  # the schedule stays
        m = db.get(Meeting, mid)
        assert m.transcript is None and m.summary is None and m.notes is None and m.guest_name is None
        assert db.scalar(select(MeetingRecording).where(MeetingRecording.meeting_id == mid)) is None
        try:
            get_storage().get(key)
            raise AssertionError("audio still stored")
        except (FileNotFoundError, OSError):
            pass
        assert {p.name for p in db.scalars(select(MeetingParticipant).where(
            MeetingParticipant.meeting_id == mid, MeetingParticipant.role == "guest"))} == {"[erased]"}
        msg = db.scalar(select(EmailThreadMessage).where(EmailThreadMessage.thread_id == thread_id))
        assert msg.body == "[erased]" and msg.from_email is None
        assert db.get(EmailThread, thread_id).from_email is None
        ib = db.scalar(select(InboundEmail).where(InboundEmail.provider_event_id == "e1"))
        assert ib.raw is None and ib.parsed == {} and ib.from_email is None
        rep = db.scalar(select(OutreachReply).where(OutreachReply.uid_key == "1:1"))
        assert rep.body is None and rep.from_email == "erased"
        assert db.scalar(select(ProspectPerson).where(ProspectPerson.email == EMAIL)) is None
        q = db.scalar(select(Quote).where(Quote.token == "qt-erase-1"))
        assert q.buyer == {"company": "Ravi Traders", "gstin": "27AAPFU0939F1ZV"} and q.accepted_by is None
        assert float(q.total) == 100  # the amount stays
        p = db.scalar(select(PaymentRequest).where(PaymentRequest.token == "pr-erase-1"))
        assert p.payer_name is None and p.contact_id is None and float(p.amount) == 500
        d = db.scalar(select(LeadSourceDelivery).where(LeadSourceDelivery.source_id == src.id))
        assert d.payload is None and d.contact_id is None
