"""DPDP tooling for the team: privacy notice settings, readiness checklist, the privacy request queue, a contact's
consent ledger and the data processing agreement template. Privacy admin needs privacy.manage (owners and admins);
the consent history follows contact visibility (audience.read)."""
from typing import Literal

from fastapi import APIRouter, Query, Request
from fastapi.responses import Response

from app.api.deps import DB, AppCtx, OrgCtx, ip_of
from app.core.errors import NotFound
from app.core.permissions import Perm
from app.models import User
from app.schemas.dpdp import (
    BreachIn,
    BreachStepIn,
    BreachUpdate,
    ConsentEventOut,
    FulfilErasureIn,
    PrivacySettingsUpdate,
    RequestNoteIn,
    RequestStatusIn,
    StaffRequestIn,
)
from app.services import consent_ledger as ledger
from app.services.audience.contacts import get_contact
from app.services.dpdp import breaches, dpa
from app.services.dpdp import requests as preq
from app.services.dpdp import settings as psettings

router = APIRouter(tags=["Privacy (DPDP)"])


@router.get("/apps/{app_id}/privacy/settings")
def get_settings(ctx: AppCtx, db: DB):
    """Readable by every member (the form and booking builders show the notice); changed by privacy managers."""
    s = psettings.get_or_create(db, ctx.organization_id, ctx.application_id)
    db.commit()
    return psettings.out(s)


@router.put("/apps/{app_id}/privacy/settings")
def update_settings(body: PrivacySettingsUpdate, ctx: AppCtx, db: DB):
    s = psettings.update(db, ctx, body)
    db.commit()
    return psettings.out(s)


@router.get("/apps/{app_id}/privacy/readiness")
def readiness(ctx: AppCtx, db: DB):
    ctx.require(Perm.PRIVACY_MANAGE)
    out = psettings.readiness(db, ctx)
    db.commit()
    return out


@router.get("/apps/{app_id}/privacy/requests")
def list_requests(ctx: AppCtx, db: DB, page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=100),
                  status: Literal["open", "in_progress", "completed", "rejected"] | None = None):
    return preq.list_requests(db, ctx, status, page, page_size)


@router.post("/apps/{app_id}/privacy/requests", status_code=201)
def log_request(body: StaffRequestIn, ctx: AppCtx, db: DB):
    ctx.require(Perm.PRIVACY_MANAGE)
    contact = get_contact(db, ctx, body.contact_id) if body.contact_id else None
    from app.services.dpdp.portal import _label

    r = preq.create(db, organization_id=ctx.organization_id, application_id=ctx.application_id, contact=contact,
                    kind=body.kind, message=body.message, source="staff", actor_user_id=ctx.user.id,
                    subject_label=_label(contact) if contact else None)
    db.commit()
    return preq.detail(db, ctx, r.id)


@router.get("/apps/{app_id}/privacy/requests/{request_id}")
def request_detail(request_id: str, ctx: AppCtx, db: DB):
    return preq.detail(db, ctx, request_id)


@router.post("/apps/{app_id}/privacy/requests/{request_id}/status")
def request_status(request_id: str, body: RequestStatusIn, request: Request, ctx: AppCtx, db: DB):
    out = preq.update_status(db, ctx, request_id, body.status, body.note, ip_of(request))
    db.commit()
    return out


@router.post("/apps/{app_id}/privacy/requests/{request_id}/notes")
def request_note(request_id: str, body: RequestNoteIn, ctx: AppCtx, db: DB):
    out = preq.add_note(db, ctx, request_id, body.note)
    db.commit()
    return out


@router.post("/apps/{app_id}/privacy/requests/{request_id}/fulfil-erasure")
def fulfil_erasure(request_id: str, body: FulfilErasureIn, request: Request, ctx: AppCtx, db: DB):
    """Erase the requester everywhere (send `{"confirm": "ERASE"}`) and close the request."""
    out = preq.fulfil_erasure(db, ctx, request_id, body.confirm, ip_of(request))
    db.commit()
    return out


@router.get("/apps/{app_id}/contacts/{contact_id}/consent-ledger", response_model=list[ConsentEventOut])
def consent_ledger(contact_id: str, ctx: AppCtx, db: DB):
    ctx.require(Perm.AUDIENCE_READ)
    c = get_contact(db, ctx, contact_id)
    rows = ledger.history(db, ctx.application_id, c.id)
    ids = {r.actor_user_id for r in rows if r.actor_user_id}
    names = dict(db.query(User.id, User.full_name).filter(User.id.in_(ids)).all()) if ids else {}
    return [ConsentEventOut(id=r.id, purpose=r.purpose, purpose_label=ledger.PURPOSES.get(r.purpose, r.purpose),
                            action=r.action, source=r.source, source_ref=r.source_ref, source_label=r.source_label,
                            notice_version=r.notice_version, consent_text=r.consent_text, user_agent=r.user_agent,
                            ip_recorded=bool(r.ip_hash), actor_type=r.actor_type,
                            actor_name=names.get(r.actor_user_id), created_at=r.created_at) for r in rows]


@router.get("/organizations/{organization_id}/dpa-template", responses={200: {"content": {"text/markdown": {}}}})
def dpa_template(ctx: OrgCtx, db: DB):
    """A data processing agreement template (Markdown) with the organization's name filled in. A template to be
    reviewed by a lawyer, not legal advice."""
    if ctx.organization is None:
        raise NotFound("Organization not found")
    body = dpa.render(ctx.organization.name)
    return Response(body, media_type="text/markdown; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="lead-orbit-dpa-template.md"',
                             "Cache-Control": "no-store"})


# ------------------------------------------------------------------ breach register (Rule 7)

@router.get("/apps/{app_id}/privacy/breaches")
def list_breaches(ctx: AppCtx, db: DB):
    return breaches.list_breaches(db, ctx)


@router.post("/apps/{app_id}/privacy/breaches", status_code=201)
def create_breach(body: BreachIn, ctx: AppCtx, db: DB):
    out = breaches.create(db, ctx, body.model_dump())
    db.commit()
    return out


@router.get("/apps/{app_id}/privacy/breaches/{breach_id}")
def get_breach(breach_id: str, ctx: AppCtx, db: DB):
    return breaches.detail(db, ctx, breach_id)


@router.patch("/apps/{app_id}/privacy/breaches/{breach_id}")
def update_breach(breach_id: str, body: BreachUpdate, ctx: AppCtx, db: DB):
    out = breaches.update(db, ctx, breach_id, body.model_dump(exclude_unset=True))
    db.commit()
    return out


@router.post("/apps/{app_id}/privacy/breaches/{breach_id}/steps")
def breach_step(breach_id: str, body: BreachStepIn, ctx: AppCtx, db: DB):
    out = breaches.set_step(db, ctx, breach_id, body.step, body.done)
    db.commit()
    return out
