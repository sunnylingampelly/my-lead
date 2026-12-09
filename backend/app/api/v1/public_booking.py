"""Public booking endpoints called from booking pages (hosted or embedded; CORS handled for /public/booking in
main.py). No authentication: the page's public id identifies it; cancel and reschedule use the unguessable token
from the visitor's email. Every request is rate limited."""
from datetime import date

from fastapi import APIRouter, Query, Request

from app.api.deps import DB
from app.core.rate_limit import client_ip
from app.schemas.booking import PublicBookIn, PublicCancelIn, PublicRescheduleIn
from app.services.booking import public
from app.services.booking.emails import calendar_links, manage_url
from app.services.calendar import events as calendar_events
from app.services.crm.quotes import payment_url

router = APIRouter(prefix="/public/booking", tags=["Booking pages (public)"])


def _send(emails: list[tuple[str, str]]) -> None:
    from app.tasks.booking import send_booking_email
    from app.workers.dispatch import dispatch

    for booking_id, kind in emails:
        dispatch(send_booking_email, booking_id, kind)


def _summary(db, b) -> dict:
    from app.models import Organization
    from app.models.booking import BookingPage

    page = db.get(BookingPage, b.page_id)
    org = db.get(Organization, b.organization_id)
    links = calendar_links(b, page, org.name if org else "") if page else {}
    from app.services.crm.quotes import for_booking

    p = for_booking(db, b.id)
    payment = {"amount": float(p.amount), "url": payment_url(p)} if p is not None and p.status == "pending" else None
    return {"payment": payment, "id": b.id, "status": b.status, "start": b.start_at.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "end": b.end_at.strftime("%Y-%m-%dT%H:%M:%SZ"), "timezone": b.visitor_timezone,
            "manage_url": manage_url(b), "calendar": links,
            "message": page.confirmation_message if page else None}


@router.post("/manage/{token}/cancel")
def cancel(token: str, body: PublicCancelIn, request: Request, db: DB):
    b = public.cancel_by_token(db, token, body.reason, client_ip(request))
    db.commit()
    if b.email:
        _send([(b.id, "cancelled")])
    calendar_events.queue(db, b)
    return {"ok": True, "status": b.status}


@router.post("/manage/{token}/reschedule")
def reschedule(token: str, body: PublicRescheduleIn, request: Request, db: DB):
    b = public.reschedule_by_token(db, token, body.start, body.timezone, client_ip(request))
    db.commit()
    if b.email and b.rescheduled_from_id:
        _send([(b.id, "rescheduled")])
    if b.rescheduled_from_id:
        calendar_events.queue(db, b)
    return {"ok": True, "booking": _summary(db, b)}


@router.get("/{public_id}/slots")
def slots(public_id: str, request: Request, db: DB, start: date | None = None, days: int = Query(7, ge=1, le=42),
          tz: str = Query("UTC", max_length=64), token: str | None = Query(None, max_length=64)):
    page = public.page_by_public_id(db, public_id)
    public.limit("slots_ip", client_ip(request))
    return public.visitor_slots(db, page, start=start, days=days, tz_name=tz, exclude_token=token)


@router.post("/{public_id}/book")
def book(public_id: str, body: PublicBookIn, request: Request, db: DB):
    page = public.page_by_public_id(db, public_id)
    out = public.book(db, page, body, ip=client_ip(request), user_agent=request.headers.get("user-agent"))
    db.commit()
    if out.booking is None:  # honeypot: looks like success
        return {"ok": True, "booking": None, "message": page.confirmation_message}
    _send(out.emails)
    calendar_events.queue(db, out.booking)
    return {"ok": True, "booking": _summary(db, out.booking), "message": page.confirmation_message}
