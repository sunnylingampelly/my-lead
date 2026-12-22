"""The public REST API beyond CRM records: lead forms and their submissions, booking pages and bookings, contact
lists, email campaigns (read-only, with their numbers), and REST hooks (Zapier / Make subscribe to events by
creating a webhook endpoint through the API and remove it when the Zap is turned off).

Writes go through the app's own services (list membership, booking cancellation, webhook endpoints), so the same
rules, audit entries and webhooks apply."""
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import NotFound, ValidationFailed
from app.core.permissions import Perm
from app.models import ContactList
from app.models.booking import Booking, BookingPage
from app.models.developers import WEBHOOK_EVENTS, WebhookEndpoint
from app.models.email import EmailCampaign
from app.models.forms import LeadForm, LeadFormSubmission
from app.services.developers.public_crm import _page
from app.services.developers.serializers import _iso
from app.services.visibility import scoped

HOOK_TAG = "[hook]"  # description prefix of endpoints made through the API (Zapier, Make)


# ------------------------------------------------------------------ forms

def _fields(form: LeadForm) -> list[dict]:
    d = form.published or form.draft or {}
    return [{"id": f.get("id"), "label": f.get("label") or f.get("id"), "type": f.get("type")}
            for f in d.get("fields") or [] if f.get("type") not in ("heading", "paragraph", "divider")]


def form_out(form: LeadForm) -> dict:
    return {"id": form.id, "name": form.name, "status": form.status, "fields": _fields(form),
            "published_at": _iso(form.published_at), "last_submission_at": _iso(form.last_submission_at),
            "created_at": _iso(form.created_at), "updated_at": _iso(form.updated_at)}


def submission_out(form: LeadForm, s: LeadFormSubmission, labels: dict | None = None) -> dict:
    labels = labels if labels is not None else {f["id"]: f["label"] for f in _fields(form)}
    values = s.values or {}
    return {"id": s.id, "form_id": s.form_id, "status": s.status, "contact_id": s.contact_id, "deal_id": s.deal_id,
            "values": values, "answers": {labels.get(k, k): v for k, v in values.items()},
            "page_url": s.page_url, "referrer": s.referrer, "utm": s.utm or {}, "country": s.country,
            "created_at": _iso(s.created_at)}


def list_forms(db: Session, ctx) -> list[LeadForm]:
    ctx.require(Perm.FORMS_READ)
    return list(db.scalars(select(LeadForm).where(LeadForm.application_id == ctx.application_id)
                           .order_by(LeadForm.created_at)))


def get_form(db: Session, ctx, form_id: str) -> LeadForm:
    ctx.require(Perm.FORMS_READ)
    f = db.get(LeadForm, form_id) if form_id else None
    if f is None or f.application_id != ctx.application_id:
        raise NotFound("Form not found")
    return f


def list_submissions(db: Session, ctx, form_id: str, *, page: int, page_size: int,
                     since: datetime | None) -> tuple[LeadForm, list, int]:
    form = get_form(db, ctx, form_id)
    q = select(LeadFormSubmission).where(LeadFormSubmission.form_id == form.id,
                                         LeadFormSubmission.status != "spam")
    if since is not None:
        q = q.where(LeadFormSubmission.created_at >= since)
    rows, total = _page(q, (LeadFormSubmission.created_at, LeadFormSubmission.id), page, page_size, db)
    return form, rows, total


# ------------------------------------------------------------------ booking pages and bookings

def booking_page_out(p: BookingPage) -> dict:
    from app.services.booking.service import hosted_url

    return {"id": p.id, "name": p.name, "slug": p.slug, "url": hosted_url(p), "duration_minutes": p.duration_minutes,
            "location_type": p.location_type, "price": float(p.price) if p.price else None, "enabled": p.enabled,
            "host_ids": list(p.host_ids or []), "created_at": _iso(p.created_at), "updated_at": _iso(p.updated_at)}


def list_booking_pages(db: Session, ctx) -> list[BookingPage]:
    ctx.require(Perm.BOOKINGS_READ)
    return list(db.scalars(select(BookingPage).where(BookingPage.application_id == ctx.application_id)
                           .order_by(BookingPage.created_at)))


def list_bookings(db: Session, ctx, *, page: int, page_size: int, updated_since: datetime | None,
                  status: str | None, page_id: str | None, start_from: datetime | None,
                  start_to: datetime | None) -> tuple[list, int]:
    ctx.require(Perm.BOOKINGS_READ)
    q = scoped(select(Booking).where(Booking.application_id == ctx.application_id), ctx, Booking)
    if updated_since is not None:
        q = q.where(Booking.updated_at >= updated_since)
    if status:
        q = q.where(Booking.status == status)
    if page_id:
        q = q.where(Booking.page_id == page_id)
    if start_from is not None:
        q = q.where(Booking.start_at >= start_from)
    if start_to is not None:
        q = q.where(Booking.start_at < start_to)
    return _page(q, (Booking.updated_at, Booking.id), page, page_size, db)


def get_booking(db: Session, ctx, booking_id: str) -> Booking:
    ctx.require(Perm.BOOKINGS_READ)
    b = db.get(Booking, booking_id) if booking_id else None
    if b is None or b.application_id != ctx.application_id:
        raise NotFound("Booking not found")
    return b


def cancel_booking(db: Session, ctx, booking_id: str, reason: str | None, notify_visitor: bool) -> tuple[Booking, bool]:
    from app.schemas.booking import BookingStatusIn
    from app.services.booking import service

    ctx.require(Perm.BOOKINGS_WRITE)
    get_booking(db, ctx, booking_id)
    return service.set_status(db, ctx, booking_id, BookingStatusIn(status="cancelled", reason=reason,
                                                                    notify_visitor=notify_visitor))


# ------------------------------------------------------------------ lists

def list_out(li: ContactList) -> dict:
    return {"id": li.id, "name": li.name, "description": li.description, "created_at": _iso(li.created_at)}


def list_lists(db: Session, ctx) -> list[ContactList]:
    ctx.require(Perm.AUDIENCE_READ)
    return list(db.scalars(select(ContactList).where(ContactList.application_id == ctx.application_id)
                           .order_by(ContactList.name)))


def add_to_list(db: Session, ctx, list_id: str, contact_ids: list[str]) -> int:
    from app.services.audience import collections

    return collections.add_list_members(db, ctx, list_id, contact_ids)


# ------------------------------------------------------------------ campaigns

def campaign_out(c: EmailCampaign, stats) -> dict:
    s = stats.model_dump() if stats is not None else {}
    return {"id": c.id, "name": c.name, "status": c.status, "subject": c.subject, "from_email": c.from_email,
            "recipient_count": c.recipient_count or 0, "scheduled_at": _iso(c.scheduled_at),
            "launched_at": _iso(c.launched_at), "completed_at": _iso(c.completed_at),
            "stats": {k: s.get(k, 0) for k in ("recipients", "sent", "delivered", "bounced", "complained",
                                               "unique_opens", "unique_clicks", "unsubscribed")},
            "created_at": _iso(c.created_at), "updated_at": _iso(c.updated_at)}


def list_campaigns(db: Session, ctx, *, page: int, page_size: int, updated_since: datetime | None,
                   status: str | None) -> tuple[list[dict], int]:
    from app.services.email.campaigns import stats_for

    ctx.require(Perm.CAMPAIGNS_READ)
    q = select(EmailCampaign).where(EmailCampaign.application_id == ctx.application_id)
    if updated_since is not None:
        q = q.where(EmailCampaign.updated_at >= updated_since)
    if status:
        q = q.where(EmailCampaign.status == status)
    rows, total = _page(q, (EmailCampaign.updated_at, EmailCampaign.id), page, page_size, db)
    stats = stats_for(db, [c.id for c in rows])
    return [campaign_out(c, stats.get(c.id)) for c in rows], total


def get_campaign(db: Session, ctx, campaign_id: str) -> dict:
    from app.services.email.campaigns import stats_for

    ctx.require(Perm.CAMPAIGNS_READ)
    c = db.get(EmailCampaign, campaign_id) if campaign_id else None
    if c is None or c.application_id != ctx.application_id:
        raise NotFound("Campaign not found")
    return campaign_out(c, stats_for(db, [c.id]).get(c.id))


# ------------------------------------------------------------------ REST hooks (Zapier, Make)

def hook_out(e: WebhookEndpoint) -> dict:
    return {"id": e.id, "target_url": e.url, "event": (e.events or [None])[0], "events": list(e.events or []),
            "enabled": e.enabled, "created_at": _iso(e.created_at)}


def subscribe(db: Session, ctx, target_url: str, event: str, source: str | None) -> WebhookEndpoint:
    """A webhook endpoint for one event, made by an integration on the customer's behalf (unsigned use is fine:
    Zapier and Make check nothing, but the secret is there for anyone who wants it)."""
    from app.services.developers import webhooks

    ctx.require_scope("write")
    if event not in WEBHOOK_EVENTS:
        raise ValidationFailed(f"Unknown event. Use one of: {', '.join(WEBHOOK_EVENTS)}", code="INVALID_EVENT",
                               details={"field": "event"})
    label = f"{HOOK_TAG} {(source or 'Integration').strip()[:40]}"
    return webhooks.create_endpoint(db, ctx, url=target_url, events=[event], description=label, internal=True)


def unsubscribe(db: Session, ctx, hook_id: str) -> None:
    from app.services.developers import webhooks

    ctx.require_scope("write")
    e = db.get(WebhookEndpoint, hook_id) if hook_id else None
    if e is None or e.application_id != ctx.application_id or not (e.description or "").startswith(HOOK_TAG):
        raise NotFound("Subscription not found")
    webhooks.delete_endpoint(db, ctx, e.id, internal=True)


def samples(db: Session, ctx, event: str, limit: int = 3) -> list[dict]:
    """Recent real examples of an event's payload (Zapier's "pull a sample"), else a made-up one."""
    from app.services.developers import events as dev_events
    from app.services.developers import webhooks
    from app.services.developers.webhooks import envelope, new_event_id

    if event not in WEBHOOK_EVENTS:
        raise ValidationFailed("Unknown event", code="INVALID_EVENT", details={"field": "event"})
    found: list[dict] = []
    for ev in dev_events.recent(db, ctx.application_id, event, limit):
        data = dev_events.build_data(db, ev)
        if data is not None:
            found.append(envelope(ev["id"], event, ctx.application_id, data, created_at=ev.get("created_at")))
    return found or [envelope(new_event_id(), event, ctx.application_id, webhooks.sample_data(event))]
