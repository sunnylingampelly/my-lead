"""What visitors do on a booking page: see free slots, book, and cancel or reschedule with the link in their email.

Booking is race-safe: the hosts' users rows are locked (SELECT ... FOR UPDATE, in id order), the slot is re-checked
with locking reads (which see the latest committed bookings), and the booking's `slot_key` is unique, so the same
host can never be booked twice for overlapping times.

A booking creates or updates the contact (same identity rules as lead forms), adds a timeline entry, a "meeting"
task for the host, the CRM event `booking_created` (automation trigger) and a notification for the host (emailed
and pushed as a "leads" alert). The visitor's confirmation email (with an .ics invite) is sent after the commit.

Every input here comes from the internet and is treated as hostile."""
import secrets
import time
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import Conflict, NotFound, ValidationFailed
from app.core.logging import get_logger
from app.core.rate_limit import hit_key
from app.models import Contact, CrmTask, User
from app.models.booking import Booking, BookingPage
from app.schemas.booking import PublicBookIn
from app.services.audience import consent as consent_svc
from app.services.audience.contacts import _find_conflict, apply_normalized, attr_defs, identity_rule
from app.services.audience.normalize import check_identity, identity_keys, normalize_contact
from app.services.billing import plans
from app.services.booking import slots
from app.services.booking.service import page_tz, valid_hosts
from app.services.calendar import busy as calendar_busy
from app.services.crm.common import record_event, system_ctx
from app.services.forms import security
from app.services.notification_service import notify
from app.utils.contact_normalize import InvalidValue, normalize_email, parse_phone
from app.utils.time import utcnow

log = get_logger(__name__)
MIN_SECONDS = 2.0  # a human needs at least this long between seeing the page and booking
MAX_TOKEN_AGE = 2 * 86400
# Tunable (tests lower them): (limit, window seconds).
LIMITS = {"book_ip": (10, 600), "book_page": (120, 60), "slots_ip": (120, 60), "manage_ip": (30, 600)}


def limit(kind: str, key: str) -> None:
    n, window = LIMITS[kind]
    hit_key(f"booking:{kind}:{key}", n, window)


def render_token(page: BookingPage) -> str:
    return security.render_token(f"bk:{page.public_id}")


# ------------------------------------------------------------------ lookups


def page_by_public_id(db: Session, public_id: str) -> BookingPage:
    p = db.scalar(select(BookingPage).where(BookingPage.public_id == (public_id or "")[:24]))
    if p is None or not p.enabled or not _taking_leads(db, p):
        raise NotFound("This booking page is not available")
    return p


def page_by_slug(db: Session, slug: str) -> BookingPage:
    p = db.scalar(select(BookingPage).where(BookingPage.slug == (slug or "")[:80].lower()))
    if p is None or not p.enabled or not _taking_leads(db, p):
        raise NotFound("This booking page is not available")
    return p


def _taking_leads(db: Session, p: BookingPage) -> bool:
    from app.models import Application
    from app.services.agency.lifecycle import taking_leads

    return taking_leads(db.get(Application, p.application_id))  # an archived agency client takes no bookings


def booking_by_token(db: Session, token: str) -> Booking:
    t = (token or "")[:64]
    b = db.scalar(select(Booking).where(Booking.manage_token == t)) if len(t) >= 20 else None
    if b is None:
        raise NotFound("This booking link isn't valid")
    return b


# ------------------------------------------------------------------ slots


def visitor_slots(db: Session, page: BookingPage, *, start: date | None, days: int, tz_name: str,
                  exclude_token: str | None = None) -> dict:
    tz = slots.zone(tz_name) if slots.valid_zone(tz_name) else slots.zone("UTC")
    now = utcnow()
    first = start or now.astimezone(tz).date()
    exclude = None
    if exclude_token:
        b = db.scalar(select(Booking).where(Booking.manage_token == exclude_token[:64]))
        exclude = b.id if b is not None and b.page_id == page.id else None
    found = slots.for_visitor(db, page, slots.zone(page_tz(db, page)), valid_hosts(db, page), now, tz, first, days,
                              exclude_id=exclude)
    return {"timezone": str(tz), "start": first.isoformat(), "days": found}


# ------------------------------------------------------------------ booking


@dataclass
class BookOutcome:
    booking: Booking | None
    emails: list = field(default_factory=list)  # (booking id, kind) visitor emails to send after commit
    spam: bool = False


def _parse_start(start: datetime) -> datetime:
    if start.tzinfo is None:
        start = start.replace(tzinfo=UTC)
    return start.astimezone(UTC).replace(microsecond=0)


def _take_slot(db: Session, page: BookingPage, start: datetime, *, exclude_id: str | None = None) -> str:
    """Lock the hosts, re-check the slot and pick the host (round robin). Raises Conflict when it's gone."""
    hosts = valid_hosts(db, page)
    if not hosts:
        raise Conflict("This page has no one to book with right now.", code="NO_HOSTS")
    # Read the hosts' Google Calendar busy times now (usually already cached): under the locks below only the cache
    # is consulted, so Google is never waited on while hosts are locked.
    calendar_busy.for_hosts(hosts, start - timedelta(days=2), start + timedelta(days=2))
    db.execute(select(User.id).where(User.id.in_(sorted(hosts))).order_by(User.id).with_for_update()).all()
    tz = slots.zone(page_tz(db, page))
    d = start.astimezone(tz).date()
    free = slots.available(db, page, tz, hosts, utcnow(), d, d, exclude_id=exclude_id, lock=True)
    candidates = free.get(start)
    if not candidates:
        raise Conflict("Sorry, that time was just taken. Please choose another time.", code="SLOT_TAKEN")
    order = list(page.host_ids or [])
    n = len(order)
    for i in range(n):
        idx = (page.rr_cursor + i) % n
        if order[idx] in candidates:
            page.rr_cursor = (idx + 1) % n
            return order[idx]
    return candidates[0]


def _insert(db: Session, b: Booking) -> None:
    try:
        with db.begin_nested():
            db.add(b)
            db.flush()
    except IntegrityError as exc:
        raise Conflict("Sorry, that time was just taken. Please choose another time.", code="SLOT_TAKEN") from exc


def slot_key(host_id: str, start: datetime) -> str:
    return f"{host_id}|{start.strftime('%Y-%m-%dT%H:%M:%SZ')}"


def _validate(page: BookingPage, body: PublicBookIn, default_country: str | None) -> tuple[dict, dict]:
    """(identity {name, email, phone, phone_country}, answers) or ValidationFailed with field errors."""
    q = page.questions or {}
    errors: dict[str, str] = {}
    name = " ".join((body.name or "").split())[:160]
    if not name:
        errors["name"] = "Please enter your name"
    email = None
    if (body.email or "").strip():
        try:
            email = normalize_email(body.email.strip()[:320])
        except InvalidValue:
            errors["email"] = "Enter a valid email address"
    elif q.get("email", "required") == "required":
        errors["email"] = "Please enter your email address"
    phone = phone_country = None
    phone_rule = q.get("phone", "optional")
    if phone_rule != "hidden":
        if (body.phone or "").strip():
            try:
                p = parse_phone(body.phone.strip()[:40], (body.phone_country or default_country or "").upper() or None)
            except InvalidValue:
                p = None
            if p is None:
                errors["phone"] = "Enter a valid phone number"
            else:
                phone, phone_country = p.e164, p.country
        elif phone_rule == "required":
            errors["phone"] = "Please enter your phone number"
    answers = {}
    raw = body.answers if isinstance(body.answers, dict) else {}
    for c in q.get("custom") or []:
        v = str(raw.get(c["id"]) or "").strip()
        if not v:
            if c.get("required"):
                errors[c["id"]] = "This field is required"
            continue
        if c["type"] == "select" and v not in (c.get("options") or []):
            errors[c["id"]] = "Choose one of the listed options"
            continue
        v = v[:5000 if c["type"] == "textarea" else 500]
        answers[c["id"]] = {"label": c["label"], "value": v}
    if errors:
        raise ValidationFailed("Please check the highlighted fields.", code="INVALID_FIELDS",
                               details={"fields": errors})
    return {"name": name, "email": email, "phone": phone, "phone_country": phone_country}, answers


def book(db: Session, page: BookingPage, body: PublicBookIn, *, ip: str, user_agent: str | None = None) -> BookOutcome:
    limit("book_ip", f"{ip}:{page.id}")
    limit("book_page", page.id)
    if body.hp.strip():
        log.info("booking_honeypot", page_id=page.id)
        return BookOutcome(None, spam=True)  # bots see success and learn nothing
    shown_at = security.rendered_at(f"bk:{page.public_id}", body.render_token)
    now_s = time.time()
    if shown_at is None or now_s - shown_at > MAX_TOKEN_AGE:
        raise ValidationFailed("This page has expired. Reload it and try again.", code="INVALID_TOKEN")
    if now_s - shown_at < MIN_SECONDS:
        raise ValidationFailed("That was quick! Please take a moment and try again.", code="TOO_FAST")
    return _create(db, page, body, ip=ip, user_agent=user_agent)


def book_by_phone(db: Session, page: BookingPage, *, start: datetime, name: str, phone: str | None,
                  email: str | None, timezone: str) -> BookOutcome:
    """A booking the AI receptionist makes during a phone call (no web page, so no render token or honeypot)."""
    if not page.enabled:
        raise NotFound("This booking page is not available")
    body = PublicBookIn(start=start, timezone=timezone, name=name[:160], email=email, phone=phone,
                        page_url=None)
    return _create(db, page, body, ip="phone", user_agent="Lead Orbit AI receptionist")


def _create(db: Session, page: BookingPage, body: PublicBookIn, *, ip: str, user_agent: str | None) -> BookOutcome:
    tz_name = body.timezone if slots.valid_zone(body.timezone) else "UTC"
    ctx = system_ctx(db, page.organization_id, page.application_id)
    # Like lead sources: numbers without a country code are read as the app's country, else India.
    who, answers = _validate(page, body, (ctx.application.default_country if ctx.application else None) or "IN")
    start = _parse_start(body.start)
    host = _take_slot(db, page, start)
    b = Booking(organization_id=page.organization_id, application_id=page.application_id, page_id=page.id,
                host_id=host, start_at=start, end_at=start + timedelta(minutes=page.duration_minutes),
                status="confirmed", slot_key=slot_key(host, start), name=who["name"], email=who["email"],
                phone=who["phone"], answers=answers, visitor_timezone=tz_name,
                manage_token=secrets.token_urlsafe(32), page_url=_clean_url(body.page_url),
                ip_hash=security.ip_hash(ip), external_refs={})
    _insert(db, b)
    page.last_booked_at = utcnow()
    contact = _upsert_contact(db, ctx, page, who)
    if contact is not None:
        b.contact_id = contact.id
        _record_consent(db, ctx, page, contact, body, ip, user_agent)
    _after_booking(db, ctx, page, b, contact)
    if page.price:
        from app.services.crm import quotes as quote_svc

        quote_svc.booking_payment(db, page, b)
    out = BookOutcome(b)
    if b.email:
        out.emails.append((b.id, "confirmed"))
    return out


def _record_consent(db: Session, ctx, page: BookingPage, contact: Contact, body: PublicBookIn, ip: str,
                    user_agent: str | None) -> None:
    """Consent ledger: booking uses the person's details to provide the appointment they asked for (shown with the
    application's privacy notice); the optional marketing checkbox grants email consent with its exact wording."""
    from app.services import consent_ledger as ledger
    from app.services.consent_ledger import Evidence
    from app.services.dpdp.settings import public_notice

    notice = public_notice(db, page.application_id)
    label = f"Booking page: {page.name}"[:255]
    ledger.record_for(db, contact, "processing_for_service", "given", "booking", evidence=Evidence(
        consent_text=(f"Booked “{page.name}”. " + ((notice or {}).get("text") or "")).strip(), source_ref=page.id,
        source_label=label, ip=ip, user_agent=user_agent))
    mc = (page.questions or {}).get("marketing_consent") or {}
    if body.marketing_consent and mc.get("enabled") and contact.email:
        try:
            consent_svc.grant(db, ctx, contact, "email", method="booking", source=label,
                              evidence=f"Ticked “{mc.get('text')}” on booking page {page.name}", ip=ip[:64],
                              info=Evidence(consent_text=mc.get("text"), source_ref=page.id, source_label=label,
                                            user_agent=user_agent))
        except ValidationFailed:
            log.info("booking_consent_not_granted", page_id=page.id)


def _clean_url(u: str | None) -> str | None:
    u = (u or "").strip()
    return u[:1000] if u.startswith(("http://", "https://")) else None


def _upsert_contact(db: Session, ctx, page: BookingPage, who: dict) -> Contact | None:
    source = f"Booking: {page.name}"[:60]
    raw = {"full_name": who["name"], "source": source}
    if who["email"]:
        raw["email"] = who["email"]
    if who["phone"]:
        raw["phone"] = who["phone"]
    defs = attr_defs(db, ctx)
    try:
        n = normalize_contact(raw, default_country=ctx.application.default_country, attr_defs=defs,
                              phone_country_hint=who["phone_country"], strict_attributes=False)
    except InvalidValue as exc:
        log.info("booking_contact_normalize_failed", page_id=page.id, error=str(exc)[:120])
        return None
    rule = identity_rule(db, ctx)
    phone = n.phone.e164 if n.phone else None
    try:
        check_identity(rule, n.email, phone)
    except InvalidValue:
        return None  # kept as a booking only: nothing identifies a contact under this application's rule
    email_key, phone_key = identity_keys(rule, n.email, phone)
    c = _find_conflict(db, ctx, email_key, phone_key)
    created = False
    if c is not None:
        n.provided.discard("source")  # the first source that brought the contact keeps the credit
        for attr, key in (("email", email_key), ("phone", phone_key)):
            if key and _find_conflict(db, ctx, key if attr == "email" else None, key if attr == "phone" else None,
                                      exclude_id=c.id):
                n.provided.discard(attr)  # never take an identifier another contact already uses
        if c.email and n.email and n.email != c.email:
            n.provided.discard("email")  # an existing address is not replaced from a public page
        apply_normalized(c, n, rule, only_provided=True, keep_existing=True)
    else:
        cap = plans.limit(db, ctx.organization_id, "contacts")
        if cap is not None and plans.count_usage(db, ctx.organization_id, "contacts") >= cap:
            log.warning("booking_contact_limit_reached", page_id=page.id)
            return None
        c = Contact(organization_id=ctx.organization_id, application_id=ctx.application_id, source=source,
                    attributes={})
        apply_normalized(c, n, rule, only_provided=False)
        c.source = source
        try:
            with db.begin_nested():
                db.add(c)
                db.flush()
            created = True
        except IntegrityError:
            c = _find_conflict(db, ctx, email_key, phone_key)
            if c is None:
                return None
    c.last_activity_at = c.inquiry_at = utcnow()  # inquiry_at: TRAI 7-day follow-up window
    if created:
        consent_svc.record_activity(db, ctx, c.id, "created", f"Contact created from booking page {page.name}"[:255],
                                    {"source": source, "page_id": page.id})
        from app.services.crm.companies import relink_contact

        relink_contact(db, c, company_changed=bool(c.company), email_changed=bool(c.email))
    if c.lifecycle_stage in (None, "", "subscriber", "other"):
        c.lifecycle_stage = "lead"
    return c


def when_text(b: Booking, tz_name: str) -> str:
    tz = slots.zone(tz_name)
    s = b.start_at.astimezone(tz)
    return f"{s:%a %d %b %Y, %I:%M %p} ({tz_name.replace('_', ' ')})".replace(" 0", " ")


def _after_booking(db: Session, ctx, page: BookingPage, b: Booking, contact: Contact | None,
                   rescheduled_from: Booking | None = None) -> None:
    if page.location_type == "orbit_meet":  # the room exists before the confirmation email goes out
        from app.services.meetings import rooms

        b.contact_id = b.contact_id or (contact.id if contact else None)
        rooms.for_booking(db, page, b, rescheduled_from)
    app_tz = page_tz(db, page)
    when = when_text(b, app_tz)
    verb = "Rescheduled" if rescheduled_from else "Booked"
    if contact is not None:
        consent_svc.record_activity(
            db, ctx, contact.id, "booking_rescheduled" if rescheduled_from else "booking_created",
            f"{verb} {page.name} for {when}"[:255],
            {"booking_id": b.id, "page_id": page.id, "start_at": b.start_at.isoformat(), "host_id": b.host_id})
    task = CrmTask(organization_id=b.organization_id, application_id=b.application_id,
                   title=f"{page.name} with {b.name}"[:200], type="meeting", priority="normal", due_at=b.start_at,
                   notes=_task_notes(page, b), assignee_id=b.host_id,
                   contact_id=contact.id if contact else None, status="open")
    db.add(task)
    db.flush()
    b.task_id = task.id
    if rescheduled_from is not None and rescheduled_from.task_id:
        old = db.get(CrmTask, rescheduled_from.task_id)
        if old is not None and old.status == "open":
            db.delete(old)
    if contact is not None:
        if rescheduled_from is None:
            from app.services.crm import leads as crm_leads
            from app.services.forms.submit import _rescore

            if contact.owner_id is None:
                crm_leads.assign_contact_now(db, contact)
            record_event(db, b.organization_id, b.application_id, "booking_created", contact_id=contact.id,
                         data={"booking_page_id": page.id, "booking_id": b.id, "host_id": b.host_id,
                               "start_at": b.start_at.isoformat()})
            _rescore(db, contact)
    if b.host_id:
        notify(db, b.host_id, type_="booking_rescheduled" if rescheduled_from else "booking_created",
               title=f"{'Booking moved' if rescheduled_from else 'New booking'}: {b.name}, {page.name}"[:160],
               body=when, link=f"/apps/{b.application_id}/bookings?booking={b.id}", level="success",
               organization_id=b.organization_id, application_id=b.application_id)


def _task_notes(page: BookingPage, b: Booking) -> str:
    rows = [f"Booked through {page.name}."]
    if b.email:
        rows.append(f"Email: {b.email}")
    if b.phone:
        rows.append(f"Phone: {b.phone}")
    for a in (b.answers or {}).values():
        rows.append(f"{a.get('label')}: {a.get('value')}")
    return "\n".join(rows)[:5000]


# ------------------------------------------------------------------ cancel / reschedule


def cancel(db: Session, b: Booking, *, by: str, reason: str | None = None, actor_id: str | None = None) -> None:
    page = db.get(BookingPage, b.page_id)
    b.status, b.slot_key, b.cancelled_at, b.cancelled_by = "cancelled", None, utcnow(), by
    b.cancel_reason = (reason or "").strip()[:500] or None
    if b.task_id:
        t = db.get(CrmTask, b.task_id)
        if t is not None and t.status == "open":
            db.delete(t)
        b.task_id = None
    from app.models.quotes import PaymentRequest

    for p in db.scalars(select(PaymentRequest).where(PaymentRequest.booking_id == b.id,
                                                    PaymentRequest.status == "pending")):
        p.status, p.updated_at = "cancelled", utcnow()  # a reported or confirmed payment stays for the team
    from app.services.meetings import rooms

    rooms.cancel_for_booking(db, b)
    name = page.name if page else "booking"
    if b.contact_id and db.get(Contact, b.contact_id):
        consent_svc.record_activity(db, system_ctx(db, b.organization_id, b.application_id), b.contact_id,
                                    "booking_cancelled",
                                    f"Cancelled {name}" + (" by the team" if by == "team" else ""),
                                    {"booking_id": b.id, "page_id": b.page_id, "reason": b.cancel_reason},
                                    actor_id=actor_id)
    if by == "visitor" and b.host_id:
        notify(db, b.host_id, type_="booking_cancelled", title=f"Booking cancelled: {b.name}, {name}"[:160],
               body=b.cancel_reason, link=f"/apps/{b.application_id}/bookings?booking={b.id}", level="warning",
               organization_id=b.organization_id, application_id=b.application_id)


def _open_for_change(b: Booking) -> None:
    if b.status != "confirmed":
        raise ValidationFailed("This booking can no longer be changed.", code="BOOKING_CLOSED")
    if b.start_at <= utcnow():
        raise ValidationFailed("This booking has already started.", code="BOOKING_PAST")


def cancel_by_token(db: Session, token: str, reason: str | None, ip: str) -> Booking:
    limit("manage_ip", ip)
    b = booking_by_token(db, token)
    _open_for_change(b)
    cancel(db, b, by="visitor", reason=reason)
    return b


def reschedule_by_token(db: Session, token: str, start: datetime, tz_name: str, ip: str) -> Booking:
    """Moves the booking: the old one becomes "rescheduled" and a new confirmed booking takes the new time."""
    limit("manage_ip", ip)
    old = booking_by_token(db, token)
    _open_for_change(old)
    page = db.get(BookingPage, old.page_id)
    if page is None or not page.enabled:
        raise NotFound("This booking page is not available")
    start = _parse_start(start)
    if start == old.start_at:
        return old
    host = _take_slot(db, page, start, exclude_id=old.id)
    old.status, old.slot_key = "rescheduled", None
    db.flush()
    new = Booking(organization_id=old.organization_id, application_id=old.application_id, page_id=page.id,
                  contact_id=old.contact_id, host_id=host, start_at=start,
                  end_at=start + timedelta(minutes=page.duration_minutes), status="confirmed",
                  slot_key=slot_key(host, start), name=old.name, email=old.email, phone=old.phone,
                  answers=old.answers or {}, visitor_timezone=tz_name if slots.valid_zone(tz_name)
                  else old.visitor_timezone, manage_token=secrets.token_urlsafe(32), rescheduled_from_id=old.id,
                  page_url=old.page_url, ip_hash=old.ip_hash, external_refs={})
    _insert(db, new)
    old.rescheduled_to_id = new.id
    contact = db.get(Contact, old.contact_id) if old.contact_id else None
    _after_booking(db, system_ctx(db, page.organization_id, page.application_id), page, new, contact,
                   rescheduled_from=old)
    # The booking's payment (and its Meet link: services/calendar/events.py) moves with it.
    from app.models.quotes import PaymentRequest

    for p in db.scalars(select(PaymentRequest).where(PaymentRequest.booking_id == old.id)):
        p.booking_id = new.id
    return new
