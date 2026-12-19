"""Emails to the person who booked: confirmation (with an .ics invite and Google / Outlook links), cancellation,
and reminders 24 hours and 1 hour before. Sent from the platform's system email, branded with the business name.

Reminders are claimed atomically (UPDATE ... WHERE sent_at IS NULL) so parallel beat runs can't send twice. A
booking made less than a day ahead gets no 24-hour reminder (the confirmation just went out), likewise the
1-hour reminder for bookings made within two hours."""
from datetime import datetime, timedelta
from html import escape
from urllib.parse import urlencode

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.logging import get_logger
from app.models import Organization, User
from app.models.booking import Booking, BookingPage
from app.services.agency import brand as brand_links
from app.services.booking.public import when_text
from app.services.booking.service import location_text, meeting_url
from app.services.mail_templates import RenderedEmail, _layout
from app.utils.time import utcnow

log = get_logger(__name__)
# meeting_link: the Google Meet / Teams link, sent once the host's calendar made it (after the confirmation).
# no_show: Lead Orbit Meet saw they never joined; invites them to book a new time.
KINDS = ("confirmed", "rescheduled", "cancelled", "reminder_24h", "reminder_1h", "meeting_link", "no_show",
         "running_late")
LATE_MINUTES = (5, 10, 15, 20, 30)


def manage_url(b: Booking) -> str:
    return f"{brand_links.backend_base(b.organization_id)}/embed/booking/manage/{b.manage_token}"


def _stamp(dt: datetime) -> str:
    return dt.strftime("%Y%m%dT%H%M%SZ")


def _ics_text(v: str) -> str:
    return (v or "").replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\r", "") \
        .replace("\n", "\\n")


def _fold(line: str) -> str:
    out, b = [], line.encode("utf-8")
    while len(b) > 73:
        cut = 73
        while cut > 0 and (b[cut] & 0xC0) == 0x80:  # don't split a UTF-8 character
            cut -= 1
        out.append(b[:cut].decode("utf-8"))
        b = b[cut:]
    out.append(b.decode("utf-8"))
    return "\r\n ".join(out)


def ics(b: Booking, page: BookingPage, business: str, host: User | None, *, cancel: bool = False,
        sequence: int | None = None) -> bytes:
    """An iCalendar invite (METHOD:REQUEST) or cancellation (METHOD:CANCEL) for the booking."""
    summary = f"{page.name} with {business}"
    desc = f"{page.description or ''}\n\nChange or cancel: {manage_url(b)}".strip()
    lines = [
        "BEGIN:VCALENDAR", "VERSION:2.0", f"PRODID:-//{settings.APP_NAME}//Booking//EN",
        f"METHOD:{'CANCEL' if cancel else 'REQUEST'}", "CALSCALE:GREGORIAN", "BEGIN:VEVENT",
        f"UID:{b.id}@leadorbit-booking", f"DTSTAMP:{_stamp(utcnow())}", f"DTSTART:{_stamp(b.start_at)}",
        f"DTEND:{_stamp(b.end_at)}", f"SUMMARY:{_ics_text(summary)}", f"DESCRIPTION:{_ics_text(desc)}",
        f"LOCATION:{_ics_text(location_text(page, b))}", f"STATUS:{'CANCELLED' if cancel else 'CONFIRMED'}",
        f"SEQUENCE:{sequence if sequence is not None else (2 if cancel else 0)}",
    ]
    if meeting_url(b):
        lines.append(f"URL:{meeting_url(b)}")
    lines += [
    ]
    if host is not None and host.email:
        lines.append(f"ORGANIZER;CN={_ics_text(host.full_name or business)}:mailto:{settings.SYSTEM_EMAIL_FROM_ADDRESS}")
    if b.email:
        lines.append(f"ATTENDEE;CN={_ics_text(b.name)};RSVP=FALSE:mailto:{b.email}")
    lines += ["END:VEVENT", "END:VCALENDAR"]
    return ("\r\n".join(_fold(x) for x in lines) + "\r\n").encode("utf-8")


def calendar_links(b: Booking, page: BookingPage, business: str) -> dict[str, str]:
    title = f"{page.name} with {business}"
    details = f"{page.description or ''}\n\nChange or cancel: {manage_url(b)}".strip()
    google = "https://calendar.google.com/calendar/render?" + urlencode({
        "action": "TEMPLATE", "text": title, "dates": f"{_stamp(b.start_at)}/{_stamp(b.end_at)}",
        "details": details, "location": location_text(page, b)})
    outlook = "https://outlook.live.com/calendar/0/deeplink/compose?" + urlencode({
        "path": "/calendar/action/compose", "rru": "addevent", "subject": title,
        "startdt": b.start_at.strftime("%Y-%m-%dT%H:%M:%SZ"), "enddt": b.end_at.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "body": details, "location": location_text(page, b)})
    return {"google": google, "outlook": outlook}


def render_email(b: Booking, page: BookingPage, business: str, kind: str,
                 payment: dict | None = None, minutes: int | None = None, host_name: str | None = None) -> RenderedEmail:
    tz = b.visitor_timezone or "UTC"
    when = when_text(b, tz)
    first = (b.name or "there").split(" ")[0]
    where = location_text(page, b)
    detail_rows = (f"<p><strong>{escape(page.name)}</strong><br>{escape(when)}<br>{escape(where)}</p>")
    links = calendar_links(b, page, business)
    manage = manage_url(b)
    if kind == "cancelled":
        subject = f"Cancelled: {page.name} on {when}"
        body = (f"<p>Hi {escape(first)},</p><p>Your booking with {escape(business)} has been cancelled.</p>"
                + detail_rows + (f"<p>Reason: {escape(b.cancel_reason)}</p>" if b.cancel_reason else ""))
        text = f"Hi {first},\n\nYour booking with {business} has been cancelled.\n\n{page.name}\n{when}\n{where}"
        return RenderedEmail(subject=subject[:200], text=text, html=_layout(
            "Booking cancelled", body, None, None, "Want a new time? Visit the booking page again.", brand=business))
    if kind == "running_late":
        who = host_name or business
        late = f"about {minutes} minutes" if minutes else "a few minutes"
        subject = f"Running {late} late: {page.name}"
        url = meeting_url(b)
        body = (f"<p>Hi {escape(first)},</p><p>{escape(who)} is running {escape(late)} late for your booking. "
                "Sorry for the wait; please keep your time, we'll start as soon as we can.</p>" + detail_rows
                + (f'<p><a href="{escape(url)}">Join link</a> (still the same)</p>' if url else ""))
        text = (f"Hi {first},\n\n{who} is running {late} late for your booking. Sorry for the wait; please keep "
                f"your time, we'll start as soon as we can.\n\n{page.name}\n{when}\n{where}"
                + (f"\nJoin link (still the same): {url}" if url else ""))
        return RenderedEmail(subject=subject[:200], text=text, html=_layout(
            f"Running {late} late", body, "Join" if url else None, url, "You get this email because you booked "
            "this time.", brand=business))
    if kind == "no_show":
        from app.services.booking.service import hosted_url

        again = hosted_url(page)
        subject = f"We missed you: {page.name}"
        body = (f"<p>Hi {escape(first)},</p><p>We didn't see you at your booking with {escape(business)}.</p>"
                + detail_rows + "<p>No problem: pick a new time that suits you.</p>")
        text = (f"Hi {first},\n\nWe didn't see you at your booking with {business}.\n\n{page.name}\n{when}\n\n"
                f"Pick a new time: {again}")
        return RenderedEmail(subject=subject[:200], text=text, html=_layout(
            "We missed you", body, "Book a new time", again, "You get this email because you booked this time.",
            brand=business))
    if kind == "meeting_link":
        url = meeting_url(b) or ""
        app_name = {"teams": "Microsoft Teams", "zoom": "Zoom"}.get(page.location_type, "Google Meet")
        subject = f"Your {app_name} link: {page.name} on {when}"
        body = (f"<p>Hi {escape(first)},</p><p>Here is the video link for your booking with {escape(business)}.</p>"
                + detail_rows + f'<p><a href="{escape(url)}">Join with {app_name}</a></p>'
                "<p>The attached invite updates the event in your calendar.</p>")
        text = (f"Hi {first},\n\nHere is the video link for your booking with {business}.\n\n{page.name}\n{when}\n"
                f"Join with {app_name}: {url}\n\nNeed to change or cancel? {manage}")
        return RenderedEmail(subject=subject[:200], text=text, html=_layout(
            "Your meeting link", body, "Reschedule or cancel", manage, "You get this email because you booked this "
            "time.", brand=business))
    if kind.startswith("reminder"):
        soon = "tomorrow" if kind == "reminder_24h" else "in about an hour"
        subject = f"Reminder: {page.name} {soon}"
        intro = f"This is a reminder of your booking with {business} {soon}."
        title = "Your booking is coming up"
    elif kind == "rescheduled":
        subject = f"Rescheduled: {page.name} on {when}"
        intro = f"Your booking with {business} has moved to a new time."
        title = "Your booking is rescheduled"
    else:
        subject = f"Confirmed: {page.name} on {when}"
        intro = f"Your booking with {business} is confirmed."
        title = "You're booked"
    message = (page.confirmation_message or "").strip() if kind in ("confirmed", "rescheduled") else ""
    pay = payment if kind in ("confirmed", "rescheduled") else None
    pay_html = (f'<p><strong>Payment due: ₹{pay["amount"]:,.2f}</strong>. <a href="{escape(pay["url"])}">Pay by '
                'UPI</a> and enter the transaction reference so we can confirm it.</p>') if pay else ""
    pay_text = f"Payment due: Rs {pay['amount']:,.2f}. Pay by UPI: {pay['url']}\n\n" if pay else ""
    cal = (f'<p>Add to your calendar: <a href="{escape(links["google"])}">Google</a> · '
           f'<a href="{escape(links["outlook"])}">Outlook</a> · or open the attached invite.</p>')
    body = (f"<p>Hi {escape(first)},</p><p>{escape(intro)}</p>" + detail_rows
            + (f"<p>{escape(message)}</p>" if message else "") + pay_html + cal)
    text = (f"Hi {first},\n\n{intro}\n\n{page.name}\n{when}\n{where}\n\n" + (f"{message}\n\n" if message else "")
            + pay_text + f"Add to Google Calendar: {links['google']}\nAdd to Outlook: {links['outlook']}\n\n"
            f"Need to change or cancel? {manage}")
    return RenderedEmail(subject=subject[:200], text=text, html=_layout(
        title, body, "Reschedule or cancel", manage, "You get this email because you booked this time.",
        brand=business))


def send(db: Session, booking_id: str, kind: str, minutes: int | None = None) -> bool:
    """Send one visitor email now (from a task, after the commit)."""
    from app.providers.email.base import OutboundEmail
    from app.providers.email.factory import get_system_email_provider

    b = db.get(Booking, booking_id)
    page = db.get(BookingPage, b.page_id) if b else None
    if b is None or page is None or not b.email or kind not in KINDS:
        return False
    org = db.get(Organization, b.organization_id)
    business = (org.name if org else None) or settings.APP_NAME
    host = db.get(User, b.host_id) if b.host_id else None
    pay = None
    if kind in ("confirmed", "rescheduled"):
        from app.services.crm.quotes import for_booking, payment_out

        p = for_booking(db, b.id)
        pay = payment_out(db, p) if p is not None and p.status in ("pending", "claimed") else None
    mail = render_email(b, page, business, kind, pay, minutes=minutes,
                        host_name=(host.full_name or None) if host else None)
    cancel = kind == "cancelled"
    attach = () if kind in ("reminder_1h", "no_show", "running_late") else (
        ("cancel.ics" if cancel else "invite.ics", "text/calendar; charset=utf-8; method="
         + ("CANCEL" if cancel else "REQUEST"),
         ics(b, page, business, host, cancel=cancel, sequence=1 if kind == "meeting_link" else None)),)
    try:
        res = get_system_email_provider().send(OutboundEmail(
            to_email=b.email, to_name=b.name, subject=mail.subject, html=mail.html, text=mail.text,
            from_email=settings.SYSTEM_EMAIL_FROM_ADDRESS, from_name=business[:80],
            reply_to=(host.email if host and host.email else settings.SYSTEM_EMAIL_REPLY_TO),
            tags=(f"system:booking_{kind}",), attachments=attach,
            idempotency_key=f"booking:{b.id}:{kind}" + (f":{minutes}" if kind == "running_late" else "")))
        return res.accepted
    except Exception:  # noqa: BLE001 - logged; the booking itself is saved
        log.exception("booking_email_failed", kind=kind)
        return False


def due_reminders(db: Session, now: datetime | None = None) -> list[tuple[str, str]]:
    """Claim reminders that are due and return (booking id, kind) to send. Commits the claims."""
    now = now or utcnow()
    out: list[tuple[str, str]] = []
    for kind, ahead, made_before in (("reminder_24h", timedelta(hours=24), timedelta(hours=25)),
                                     ("reminder_1h", timedelta(hours=1), timedelta(hours=2))):
        col = Booking.reminder_24h_sent_at if kind == "reminder_24h" else Booking.reminder_1h_sent_at
        rows = db.execute(select(Booking.id, Booking.start_at, Booking.created_at).where(
            Booking.status == "confirmed", Booking.email.is_not(None), col.is_(None),
            Booking.start_at > now, Booking.start_at <= now + ahead).limit(500)).all()
        for bid, start, created in rows:
            claimed = db.execute(update(Booking).where(Booking.id == bid, col.is_(None)).values({col: now}))
            # Booked too close to the time: marked as handled without an email (the confirmation is recent).
            if claimed.rowcount == 1 and start - created >= made_before:
                out.append((bid, kind))
    db.commit()
    return out
