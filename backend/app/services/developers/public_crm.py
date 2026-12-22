"""What the public REST API does, on top of the app's own services (audience contacts, CRM deals, tasks and
notes). Only listing queries live here; every write goes through the same service the app uses, so validation,
identity matching, plan limits, assignment rules, automations and webhooks behave exactly as in the app."""
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import ValidationFailed
from app.core.permissions import Perm
from app.models import Contact, Deal, LostReason, Pipeline
from app.schemas.audience import ConsentInput, ContactCreate, ContactUpdate
from app.schemas.crm import DealCreate, DealUpdate, NoteCreate, TaskCreate
from app.schemas.developers import (
    PublicContactFields,
    PublicContactUpdate,
    PublicDealCreate,
    PublicDealUpdate,
    PublicNoteIn,
    PublicTaskCreate,
)
from app.services.audience import collections
from app.services.audience import consent as consent_svc
from app.services.audience import contacts as contacts_svc
from app.services.audience.normalize import identity_keys
from app.services.crm import deals as deals_svc
from app.services.crm import work
from app.services.crm.common import ensure_defaults, get_in_app
from app.services.visibility import scoped

_CONTACT_EXCLUDE = {"tags", "consent"}


def _page(q, order, page: int, page_size: int, db: Session) -> tuple[list, int]:
    total = db.scalar(select(func.count()).select_from(q.order_by(None).subquery())) or 0
    rows = list(db.scalars(q.order_by(*order).offset((page - 1) * page_size).limit(page_size)))
    return rows, total


# ------------------------------------------------------------------ contacts

def list_contacts(db: Session, ctx, *, page: int, page_size: int, updated_since: datetime | None,
                  email: str | None, phone: str | None) -> tuple[list[Contact], int]:
    ctx.require(Perm.AUDIENCE_READ)
    q = scoped(select(Contact).where(Contact.application_id == ctx.application_id), ctx, Contact)
    if updated_since is not None:
        q = q.where(Contact.updated_at >= updated_since)
    if email:
        q = q.where(Contact.email == email.strip().lower())
    if phone:
        q = q.where(Contact.phone == phone.strip())
    return _page(q, (Contact.updated_at, Contact.id), page, page_size, db)


def get_contact(db: Session, ctx, contact_id: str) -> Contact:
    ctx.require(Perm.AUDIENCE_READ)
    return contacts_svc.get_contact(db, ctx, contact_id)


def _find_existing(db: Session, ctx, data: ContactCreate) -> Contact | None:
    """The contact this payload identifies, by the application's identity rule (email and/or phone)."""
    n = contacts_svc._normalize(db, ctx, data, contacts_svc.attr_defs(db, ctx))
    ek, pk = identity_keys(contacts_svc.identity_rule(db, ctx), n.email, n.phone.e164 if n.phone else None)
    return contacts_svc._find_conflict(db, ctx, ek, pk) if (ek or pk) else None


def _grant_consent(db: Session, ctx, c: Contact, body: PublicContactFields) -> None:
    if body.consent is None:
        return
    for ch in ("email", "voice"):
        if getattr(body.consent, ch):
            consent_svc.grant(db, ctx, c, ch, method="api", source=body.consent.source,
                              evidence=body.consent.evidence)


def add_tags(db: Session, ctx, c: Contact, names: list[str]) -> None:
    ctx.require(Perm.AUDIENCE_WRITE)
    if names:
        contacts_svc.add_tags(db, ctx, [c.id], collections.get_or_create_tags(db, ctx, names))


def upsert_contact(db: Session, ctx, body: PublicContactFields) -> tuple[Contact, bool]:
    """Create the contact, or update the one with the same email or phone. Returns (contact, created)."""
    ctx.require(Perm.AUDIENCE_WRITE)
    fields = body.model_dump(exclude_unset=True, exclude=_CONTACT_EXCLUDE)
    if fields.get("attributes") is None:
        fields.pop("attributes", None)
    existing = _find_existing(db, ctx, ContactCreate(**fields))
    if existing is not None:
        fields.pop("source", None)  # the first source that brought the contact keeps the credit
        c = contacts_svc.update_contact(db, ctx, existing.id, ContactUpdate(**fields))
        _grant_consent(db, ctx, c, body)
        created = False
    else:
        consent = body.consent
        c = contacts_svc.create_contact(db, ctx, ContactCreate(
            **fields, consent=ConsentInput(email=consent.email, voice=consent.voice,
                                           source=consent.source or "Lead Orbit API", evidence=consent.evidence)
            if consent else ConsentInput()))
        created = True
    add_tags(db, ctx, c, body.tags or [])
    return c, created


def update_contact(db: Session, ctx, contact_id: str, body: PublicContactUpdate) -> Contact:
    ctx.require(Perm.AUDIENCE_WRITE)
    fields = body.model_dump(exclude_unset=True, exclude=_CONTACT_EXCLUDE)
    if fields.get("attributes") is None:
        fields.pop("attributes", None)
    c = contacts_svc.update_contact(db, ctx, contact_id, ContactUpdate(**fields))
    _grant_consent(db, ctx, c, body)
    add_tags(db, ctx, c, body.tags or [])
    return c


def add_note(db: Session, ctx, contact_id: str, body: PublicNoteIn):
    c = contacts_svc.get_contact(db, ctx, contact_id)
    return work.create_note(db, ctx, NoteCreate(body=body.body, pinned=body.pinned, contact_id=c.id))


# ------------------------------------------------------------------ deals, pipelines, tasks

def list_deals(db: Session, ctx, *, page: int, page_size: int, updated_since: datetime | None,
               pipeline_id: str | None, stage_id: str | None, status: str | None,
               contact_id: str | None) -> tuple[list[Deal], int]:
    ctx.require(Perm.CRM_READ)
    q = scoped(select(Deal).where(Deal.application_id == ctx.application_id), ctx, Deal)
    if updated_since is not None:
        q = q.where(Deal.updated_at >= updated_since)
    for col, val in ((Deal.pipeline_id, pipeline_id), (Deal.stage_id, stage_id), (Deal.status, status),
                     (Deal.contact_id, contact_id)):
        if val:
            q = q.where(col == val)
    return _page(q, (Deal.updated_at, Deal.id), page, page_size, db)


def get_deal(db: Session, ctx, deal_id: str) -> Deal:
    ctx.require(Perm.CRM_READ)
    return get_in_app(db, ctx, Deal, deal_id, "Deal")


def create_deal(db: Session, ctx, body: PublicDealCreate) -> Deal:
    values = body.model_dump(exclude_unset=True)
    values.setdefault("source", "api")
    return deals_svc.create_deal(db, ctx, DealCreate(**values))


def update_deal(db: Session, ctx, deal_id: str, body: PublicDealUpdate) -> Deal:
    """Field changes first, then the stage move (which closes the deal on a Won or Lost stage)."""
    values = body.model_dump(exclude_unset=True, exclude={"stage_id", "lost_reason_id", "lost_note"})
    d = get_in_app(db, ctx, Deal, deal_id, "Deal")
    if values:
        deals_svc.update_deal(db, ctx, d.id, DealUpdate(**values))
    if body.stage_id:
        deals_svc.move_deal(db, ctx, d.id, body.stage_id, lost_reason_id=body.lost_reason_id,
                            lost_note=body.lost_note)
    elif not values:
        raise ValidationFailed("Nothing to update", code="EMPTY_UPDATE")
    return d


def list_pipelines(db: Session, ctx) -> list[Pipeline]:
    ctx.require(Perm.CRM_READ)
    ensure_defaults(db, ctx)
    return list(db.scalars(select(Pipeline).where(Pipeline.application_id == ctx.application_id)
                           .order_by(Pipeline.position, Pipeline.name)))


def list_lost_reasons(db: Session, ctx) -> list[LostReason]:
    ctx.require(Perm.CRM_READ)
    ensure_defaults(db, ctx)
    return list(db.scalars(select(LostReason).where(LostReason.application_id == ctx.application_id,
                                                    LostReason.active.is_(True))
                           .order_by(LostReason.position, LostReason.name)))


def create_task(db: Session, ctx, body: PublicTaskCreate):
    return work.create_task(db, ctx, TaskCreate(**body.model_dump(exclude_unset=True)))
