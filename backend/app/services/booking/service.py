"""Booking page management for the team: CRUD with validation and plan gates, the bookings list and status changes
(cancel, no-show, completed). Scoped to /apps/{app_id}/bookings; uses the lead form permissions."""
import re
import secrets
import unicodedata
from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import NotFound, ValidationFailed
from app.core.permissions import Perm
from app.models import Contact, User
from app.models.booking import Booking, BookingPage
from app.schemas.booking import (
    BookingOut,
    BookingPageOut,
    BookingPageUpdate,
    BookingStatusIn,
    EmbedInfo,
    clean_ranges,
)
from app.services import audit_service, visibility
from app.services.agency import brand as brand_links
from app.services.billing import plans
from app.services.crm.common import team
from app.utils.time import utcnow

DEFAULT_HOURS = {str(d): ([{"start": "09:00", "end": "17:00"}] if d < 5 else []) for d in range(7)}
DEFAULT_QUESTIONS = {"email": "required", "phone": "optional", "custom": []}
LOCATION_LABELS = {"phone": "Phone call", "video": "Video call", "in_person": "In person",
                   "google_meet": "Google Meet", "teams": "Microsoft Teams", "zoom": "Zoom",
                   "orbit_meet": "Video call (Lead Orbit Meet)"}


def location_label(page: BookingPage) -> str:
    """How a page's location reads to the person booking; an agency's (white label) pages don't name Lead Orbit."""
    if page.location_type == "orbit_meet":
        from app.core import host_org

        if host_org.org_brand(page.organization_id):
            return "Video call"
    return LOCATION_LABELS.get(page.location_type, "Meeting")


def _count_pages(db: Session, organization_id: str) -> int:
    return db.scalar(select(func.count(BookingPage.id)).where(BookingPage.organization_id == organization_id)) or 0


plans.register_usage_counter("booking_pages", _count_pages)


# ------------------------------------------------------------------ helpers


def backend_url() -> str:
    return settings.BACKEND_PUBLIC_URL.rstrip("/")


def hosted_url(page: BookingPage) -> str:
    """The booking page's own link (shared with customers): on the agency's address on white label."""
    return f"{brand_links.backend_base(page.organization_id)}/embed/book/{page.slug}"


def embed_info(page: BookingPage) -> EmbedInfo:
    b = backend_url()
    script = f"{b}/embed/booking.js"
    return EmbedInfo(
        hosted_url=hosted_url(page), iframe_url=f"{b}/embed/booking/{page.public_id}", script_url=script,
        inline=f'<script src="{script}" async></script>\n<div data-leadorbit-booking="{page.public_id}"></div>',
        popup=(f'<button type="button" data-leadorbit-booking-popup="{page.public_id}">Book a time</button>\n'
               f'<script src="{script}" async></script>'))


def branding(db: Session, organization_id: str) -> bool:
    """Starter pages show "Powered by Lead Orbit"; Pro removes it."""
    return not plans.has_feature(db, organization_id, "remove_branding")


def page_tz(db: Session, page: BookingPage) -> str:
    from app.models import Application

    app = db.get(Application, page.application_id)
    return (app.timezone if app else None) or "UTC"


def valid_hosts(db: Session, page: BookingPage) -> list[str]:
    """The page's hosts who can still work leads in this application, in page order."""
    members = team(db, page.organization_id, page.application_id)
    return [h for h in page.host_ids or [] if h in members]


def to_out(db: Session, page: BookingPage) -> BookingPageOut:
    upcoming = db.scalar(select(func.count(Booking.id)).where(
        Booking.page_id == page.id, Booking.status == "confirmed", Booking.start_at >= utcnow())) or 0
    return BookingPageOut(
        id=page.id, public_id=page.public_id, slug=page.slug, name=page.name, description=page.description,
        duration_minutes=page.duration_minutes, slot_interval_minutes=page.slot_interval_minutes,
        location_type=page.location_type, location_value=page.location_value, host_ids=list(page.host_ids or []),
        availability=page.availability or {}, overrides=list(page.overrides or []),
        buffer_before_minutes=page.buffer_before_minutes, buffer_after_minutes=page.buffer_after_minutes,
        min_notice_minutes=page.min_notice_minutes, max_days_ahead=page.max_days_ahead,
        max_per_day=page.max_per_day, questions=page.questions or DEFAULT_QUESTIONS,
        confirmation_message=page.confirmation_message, color=page.color, enabled=page.enabled,
        price=float(page.price) if page.price else None, timezone=page_tz(db, page),
        branding=branding(db, page.organization_id), embed=embed_info(page),
        upcoming_count=upcoming, last_booked_at=page.last_booked_at, created_at=page.created_at,
        updated_at=page.updated_at)


def get_page(db: Session, ctx, page_id: str) -> BookingPage:
    p = db.get(BookingPage, page_id) if page_id else None
    if p is None or p.application_id != ctx.application_id:
        raise NotFound("Booking page not found")
    return p


def _audit(db: Session, ctx, action: str, p: BookingPage, summary: str) -> None:
    audit_service.record(db, action, actor_user_id=ctx.user.id if ctx.user else None,
                         organization_id=ctx.organization_id, application_id=ctx.application_id,
                         target_type="booking_page", target_id=p.id, summary=summary[:255], meta={})


def _slugify(name: str) -> str:
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")[:50].strip("-")
    return s if len(s) >= 3 else f"book-{s}".strip("-") if s else "book"


def _free_slug(db: Session, base: str) -> str:
    slug = base
    while db.scalar(select(BookingPage.id).where(BookingPage.slug == slug)) is not None:
        slug = f"{base[:50]}-{secrets.token_hex(2)}"
    return slug


def _new_public_id(db: Session) -> str:
    while True:
        pid = secrets.token_urlsafe(9).replace("-", "x").replace("_", "z")
        if db.scalar(select(BookingPage.id).where(BookingPage.public_id == pid)) is None:
            return pid


# ------------------------------------------------------------------ pages


def list_pages(db: Session, ctx) -> list[BookingPageOut]:
    ctx.require(Perm.BOOKINGS_READ)
    pages = db.scalars(select(BookingPage).where(BookingPage.application_id == ctx.application_id)
                       .order_by(BookingPage.created_at.desc()))
    return [to_out(db, p) for p in pages]


def meta(db: Session, ctx) -> dict:
    ctx.require(Perm.BOOKINGS_READ)
    from app.services.calendar import connections as calendar_connections

    members = sorted(team(db, ctx.organization_id, ctx.application_id).values(),
                     key=lambda u: (u.full_name or u.email).lower())
    sync_on = calendar_connections.any_configured()
    zoom_on = calendar_connections.zoom.configured()
    # Only whether each host's calendar is connected: the Google account itself stays private to the host.
    cal = calendar_connections.host_statuses(db, [u.id for u in members]) if sync_on else {}
    prov = calendar_connections.host_providers(db, [u.id for u in members]) if sync_on else {}
    return {
        "hosts": [{"id": u.id, "full_name": u.full_name, "email": u.email,
                   "calendar": cal.get(u.id) if sync_on else None, "calendar_provider": prov.get(u.id),
                   "zoom": (calendar_connections.zoom_active(db, u.id) is not None) if zoom_on else None}
                  for u in members],
        "calendar_sync": sync_on,
        # Online meeting locations available here (each needs every host on that provider's calendar).
        "meeting_providers": {"google_meet": calendar_connections.google.configured(),
                              "teams": calendar_connections.microsoft.configured(),
                              "zoom": calendar_connections.zoom.configured()},
        "timezone": ctx.application.timezone or "UTC",
        "usage": {"used": _count_pages(db, ctx.organization_id),
                  "limit": plans.limit(db, ctx.organization_id, "booking_pages")},
        "round_robin": plans.has_feature(db, ctx.organization_id, "booking_round_robin"),
        "branding": branding(db, ctx.organization_id),
        "booking_url_base": f"{backend_url()}/embed/book/",
    }


def create_page(db: Session, ctx, name: str) -> BookingPage:
    ctx.require(Perm.BOOKINGS_WRITE)
    plans.check_limit(db, ctx.organization_id, "booking_pages", _count_pages(db, ctx.organization_id))
    members = team(db, ctx.organization_id, ctx.application_id)
    host = ctx.user.id if ctx.user and ctx.user.id in members else next(iter(members), None)
    if host is None:
        raise ValidationFailed("Add a team member who can work CRM leads first: they host the bookings.",
                               code="NO_HOSTS")
    p = BookingPage(organization_id=ctx.organization_id, application_id=ctx.application_id,
                    public_id=_new_public_id(db), slug=_free_slug(db, _slugify(name)), name=name.strip()[:120],
                    duration_minutes=30, location_type="phone", host_ids=[host], rr_cursor=0,
                    availability={host: DEFAULT_HOURS}, overrides=[], buffer_before_minutes=0,
                    buffer_after_minutes=0, min_notice_minutes=240, max_days_ahead=30, questions=DEFAULT_QUESTIONS,
                    confirmation_message="You're booked! We've emailed you the details and a calendar invite.",
                    color="#4f46e5", enabled=True, created_by_id=ctx.user.id if ctx.user else None)
    db.add(p)
    db.flush()
    _audit(db, ctx, "booking_page.created", p, f"Created booking page {p.name}")
    return p


def update_page(db: Session, ctx, page_id: str, body: BookingPageUpdate) -> BookingPage:
    ctx.require(Perm.BOOKINGS_WRITE)
    p = get_page(db, ctx, page_id)
    v = body.model_dump(exclude_unset=True)
    for key in ("name", "duration_minutes", "location_type", "buffer_before_minutes", "buffer_after_minutes",
                "min_notice_minutes", "max_days_ahead", "color", "enabled"):
        if v.get(key) is not None:
            setattr(p, key, v[key].strip() if isinstance(v[key], str) and key == "name" else v[key])
    for key in ("description", "location_value", "confirmation_message"):
        if key in v:
            setattr(p, key, (v[key] or "").strip() or None)
    for key in ("slot_interval_minutes", "max_per_day"):
        if key in v:
            setattr(p, key, v[key])
    if "price" in v:
        price = round(v["price"] or 0, 2)
        if price and price < 1:
            raise ValidationFailed("Enter a price of at least ₹1, or leave it empty for free bookings",
                                   code="INVALID_PRICE", details={"field": "price"})
        if price and not p.price:
            plans.require_feature(db, ctx.organization_id, "paid_booking")
        if price:
            from app.models.quotes import QuoteSettings

            s = db.get(QuoteSettings, ctx.application_id)
            if s is None or not s.upi_id:
                raise ValidationFailed("Add your UPI ID in CRM settings > Quotes and payments to take payments",
                                       code="NO_UPI_ID", details={"field": "price"})
        p.price = price or None
    if v.get("slug") and v["slug"] != p.slug:
        if db.scalar(select(BookingPage.id).where(BookingPage.slug == v["slug"], BookingPage.id != p.id)):
            raise ValidationFailed("That link is already taken. Try another.", code="SLUG_TAKEN",
                                   details={"field": "slug"})
        p.slug = v["slug"]
    if v.get("host_ids") is not None:
        members = team(db, ctx.organization_id, ctx.application_id)
        hosts = list(dict.fromkeys(v["host_ids"]))
        if any(h not in members for h in hosts):
            raise ValidationFailed("Hosts must be team members who can work CRM leads in this application",
                                   code="INVALID_HOST", details={"field": "host_ids"})
        if len(hosts) > 1:
            plans.require_feature(db, ctx.organization_id, "booking_round_robin")
        p.host_ids = hosts
        p.rr_cursor = 0
    hosts = list(p.host_ids or [])
    if body.availability is not None:
        p.availability = {h: {d: clean_ranges(body.availability[h].get(d, [])) for d in map(str, range(7))}
                          for h in hosts if h in body.availability}
    # A newly added host without hours starts with the default week.
    p.availability = {**{h: DEFAULT_HOURS for h in hosts}, **{h: w for h, w in (p.availability or {}).items()
                                                              if h in hosts}}
    if body.overrides is not None:
        seen = set()
        out = []
        for o in sorted(body.overrides, key=lambda x: x.date):
            if o.host_id and o.host_id not in hosts:
                raise ValidationFailed("A date override names someone who isn't a host of this page",
                                       code="INVALID_HOST", details={"field": "overrides"})
            key = (o.date, o.host_id)
            if key in seen:
                raise ValidationFailed(f"{o.date.isoformat()} has two overrides", code="DUPLICATE_OVERRIDE",
                                       details={"field": "overrides"})
            seen.add(key)
            out.append({"date": o.date.isoformat(), "host_id": o.host_id, "ranges": clean_ranges(o.ranges),
                        "label": (o.label or "").strip() or None})
        p.overrides = out
    elif p.overrides:
        p.overrides = [o for o in p.overrides if not o.get("host_id") or o["host_id"] in hosts]
    if body.questions is not None:
        custom, used = [], set()
        for i, q in enumerate(body.questions.custom):
            qid = q.id if q.id and re.fullmatch(r"[a-z0-9_]{1,24}", q.id) and q.id not in used else f"q{i + 1}"
            while qid in used:
                qid = f"q{secrets.token_hex(2)}"
            used.add(qid)
            custom.append({"id": qid, "label": q.label.strip(), "type": q.type, "required": q.required,
                           "options": q.options if q.type == "select" else []})
        p.questions = {"email": body.questions.email, "phone": body.questions.phone, "custom": custom,
                       "marketing_consent": body.questions.marketing_consent.model_dump()}
    if p.location_type in ("video", "in_person") and not (p.location_value or "").strip() and "location_value" in v:
        raise ValidationFailed("Add the video link or the address", code="LOCATION_REQUIRED",
                               details={"field": "location_value"})
    if p.location_type == "zoom" and ("location_type" in v or "host_ids" in v):
        from app.services.calendar import connections

        if any(connections.zoom_active(db, h) is None for h in hosts):
            raise ValidationFailed("Zoom meetings are made in each host's Zoom account. Every host needs to connect "
                                   "Zoom (Account > Calendar) first.", code="MEET_NEEDS_CALENDAR",
                                   details={"field": "location_type"})
    if p.location_type in ("google_meet", "teams") and ("location_type" in v or "host_ids" in v):
        from app.services.calendar import connections

        want, label, cal = (("google", "Google Meet", "Google Calendar") if p.location_type == "google_meet"
                            else ("microsoft", "Microsoft Teams", "Outlook Calendar (a Microsoft 365 work account)"))
        if any((c := connections.active(db, h)) is None or c.provider != want for h in hosts):
            raise ValidationFailed(f"{label} links come from each host's calendar. Every host needs to connect "
                                   f"{cal} (Account > Calendar) first.", code="MEET_NEEDS_CALENDAR",
                                   details={"field": "location_type"})
    try:
        with db.begin_nested():
            db.flush()
    except IntegrityError as exc:
        raise ValidationFailed("That link is already taken. Try another.", code="SLUG_TAKEN",
                               details={"field": "slug"}) from exc
    _audit(db, ctx, "booking_page.updated", p, f"Updated booking page {p.name}")
    return p


def delete_page(db: Session, ctx, page_id: str) -> None:
    ctx.require(Perm.BOOKINGS_WRITE)
    p = get_page(db, ctx, page_id)
    upcoming = db.scalar(select(func.count(Booking.id)).where(
        Booking.page_id == p.id, Booking.status == "confirmed", Booking.start_at >= utcnow())) or 0
    if upcoming:
        raise ValidationFailed(f"This page has {upcoming} upcoming booking(s). Turn it off instead, or cancel them "
                               "first.", code="HAS_UPCOMING_BOOKINGS")
    _audit(db, ctx, "booking_page.deleted", p, f"Deleted booking page {p.name}")
    db.delete(p)


# ------------------------------------------------------------------ bookings


def meeting_url(b: Booking | None) -> str | None:
    m = (b.external_refs or {}).get("meeting") if b is not None else None
    return m.get("url") if isinstance(m, dict) else None


def _payments(db: Session, booking_ids: list[str]) -> dict[str, dict]:
    from app.models.quotes import PaymentRequest
    from app.services.crm.quotes import payment_out

    if not booking_ids:
        return {}
    rows = db.scalars(select(PaymentRequest).where(PaymentRequest.booking_id.in_(booking_ids))
                      .order_by(PaymentRequest.created_at))
    return {p.booking_id: payment_out(db, p) for p in rows}


def booking_out(b: Booking, pages: dict[str, BookingPage], users: dict[str, User],
                payments: dict[str, dict] | None = None) -> BookingOut:
    host = users.get(b.host_id) if b.host_id else None
    page = pages.get(b.page_id)
    return BookingOut(id=b.id, page_id=b.page_id, page_name=page.name if page else None, contact_id=b.contact_id,
                      host_id=b.host_id, host_name=(host.full_name or host.email) if host else None,
                      start_at=b.start_at, end_at=b.end_at, status=b.status, name=b.name, email=b.email,
                      phone=b.phone, answers=b.answers or {}, visitor_timezone=b.visitor_timezone,
                      cancel_reason=b.cancel_reason, cancelled_by=b.cancelled_by,
                      rescheduled_from_id=b.rescheduled_from_id, rescheduled_to_id=b.rescheduled_to_id,
                      meeting_url=meeting_url(b), payment=(payments or {}).get(b.id), created_at=b.created_at)


def list_bookings(db: Session, ctx, *, page_id: str | None = None, status: str | None = None,
                  when: str = "upcoming", host_id: str | None = None, contact_id: str | None = None,
                  limit: int = 200) -> list[BookingOut]:
    """Bookings of the application. A contact's bookings (the contact page) can also be read with CRM access alone;
    sales reps only ever see bookings they host or of contacts they can see."""
    if contact_id and not ctx.has(Perm.BOOKINGS_READ):
        from app.services.audience.contacts import get_contact

        ctx.require(Perm.CRM_READ)
        get_contact(db, ctx, contact_id)  # 404 for a contact this person can't see
    else:
        ctx.require(Perm.BOOKINGS_READ)
    q = visibility.scoped(select(Booking).where(Booking.application_id == ctx.application_id), ctx, Booking)
    if page_id:
        q = q.where(Booking.page_id == page_id)
    if status:
        q = q.where(Booking.status == status)
    if host_id:
        q = q.where(Booking.host_id == host_id)
    if contact_id:
        q = q.where(Booking.contact_id == contact_id)
    now = utcnow()
    if when == "upcoming":
        q = q.where(Booking.end_at >= now).order_by(Booking.start_at)
    elif when == "past":
        q = q.where(Booking.end_at < now).order_by(Booking.start_at.desc())
    else:
        q = q.order_by(Booking.start_at.desc())
    rows = list(db.scalars(q.limit(max(1, min(limit, 500)))))
    pages = {p.id: p for p in db.scalars(select(BookingPage).where(
        BookingPage.id.in_({b.page_id for b in rows})))} if rows else {}
    ids = {b.host_id for b in rows if b.host_id}
    users = {u.id: u for u in db.scalars(select(User).where(User.id.in_(ids)))} if ids else {}
    pays = _payments(db, [b.id for b in rows])
    return [booking_out(b, pages, users, pays) for b in rows]


def get_booking(db: Session, ctx, booking_id: str) -> Booking:
    b = db.get(Booking, booking_id) if booking_id else None
    if b is None or b.application_id != ctx.application_id:
        raise NotFound("Booking not found")
    return visibility.ensure_visible(db, ctx, b, "Booking")


def running_late(db: Session, ctx, booking_id: str, minutes: int) -> Booking:
    """Email the guest that the host is running `minutes` late (once per booking and number of minutes), and note it
    on the contact's timeline. Only for a confirmed booking starting within the next 3 hours or up to 1 hour ago."""
    from app.services.booking.emails import LATE_MINUTES

    if not (ctx.has(Perm.BOOKINGS_WRITE) or ctx.has(Perm.CRM_WRITE)):
        ctx.require(Perm.BOOKINGS_WRITE)
    b = get_booking(db, ctx, booking_id)
    if minutes not in LATE_MINUTES:
        raise ValidationFailed("Choose 5, 10, 15, 20 or 30 minutes", code="INVALID_MINUTES")
    now = utcnow()
    if b.status != "confirmed" or not (now - timedelta(hours=1) <= b.start_at <= now + timedelta(hours=3)):
        raise ValidationFailed("You can only send this for a confirmed booking that starts soon",
                               code="NOT_STARTING_SOON")
    if not b.email:
        raise ValidationFailed("This booking has no email address to tell", code="NO_EMAIL")
    if b.contact_id:
        from app.services.crm.common import system_activity

        system_activity(db, ctx.organization_id, ctx.application_id,
                        f"Told {b.name} you're running about {minutes} minutes late",
                        actor_id=ctx.user.id if ctx.user else None, contact_id=b.contact_id,
                        meta={"booking_id": b.id, "minutes": minutes})
    return b


def one_out(db: Session, b: Booking) -> BookingOut:
    page = db.get(BookingPage, b.page_id)
    host = db.get(User, b.host_id) if b.host_id else None
    return booking_out(b, {page.id: page} if page else {}, {host.id: host} if host else {}, _payments(db, [b.id]))


def set_status(db: Session, ctx, booking_id: str, body: BookingStatusIn) -> tuple[Booking, bool]:
    """Returns (booking, whether to email the visitor a cancellation)."""
    from app.services.booking import public

    ctx.require(Perm.BOOKINGS_WRITE)
    b = get_booking(db, ctx, booking_id)
    if b.status in ("cancelled", "rescheduled"):
        raise ValidationFailed("This booking was already cancelled or moved", code="BOOKING_CLOSED")
    if body.status == b.status:
        return b, False
    if body.status == "cancelled":
        if b.start_at < utcnow() - timedelta(days=1):
            raise ValidationFailed("This booking is in the past. Mark it as a no-show or completed instead.",
                                   code="BOOKING_PAST")
        public.cancel(db, b, by="team", reason=body.reason, actor_id=ctx.user.id if ctx.user else None)
        return b, bool(body.notify_visitor and b.email)
    if body.status in ("no_show", "completed") and b.start_at > utcnow():
        raise ValidationFailed("You can mark a booking only once its time has started", code="BOOKING_UPCOMING")
    b.status = body.status
    if b.contact_id and db.get(Contact, b.contact_id):
        from app.services.audience import consent as consent_svc
        from app.services.crm.common import system_ctx

        labels = {"no_show": "No-show", "completed": "Completed", "confirmed": "Reopened"}
        page = db.get(BookingPage, b.page_id)
        consent_svc.record_activity(db, system_ctx(db, b.organization_id, b.application_id), b.contact_id,
                                    f"booking_{body.status}",
                                    f"{labels[body.status]}: {page.name if page else 'booking'}"[:255],
                                    {"booking_id": b.id, "page_id": b.page_id},
                                    actor_id=ctx.user.id if ctx.user else None)
    return b, False


def location_text(page: BookingPage, b: Booking | None = None) -> str:
    if page.location_type == "phone":
        return "Phone call (we'll call the number you gave)"
    if page.location_type in ("google_meet", "teams", "zoom", "orbit_meet"):
        url, label = meeting_url(b), location_label(page)
        return f"{label}: {url}" if url else f"{label} (we'll email you the link)"
    return f"{location_label(page)}: {page.location_value}" if page.location_value else location_label(page)
