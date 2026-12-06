"""Lead Orbit public REST API (/api/public/v1), for developers and agencies.

Authentication: `Authorization: Bearer lo_live_...` with an API key created in the application's
Settings → API & webhooks. A key belongs to one application and has the `read` scope, or `read` and `write`.
It is separate from the app's own API (/api/v1, signed-in users): app tokens are not accepted here, and keys are not
accepted there. Pro plan only (PLAN_FEATURE otherwise). Rate limited per key (429 RATE_LIMITED).

Lists are paginated (`page`, `page_size` up to 100), ordered by `updated_at` then `id`, and accept `updated_since`
(ISO 8601) for incremental sync. Errors use the same envelope as the rest of the API:
`{"error": {"code", "message", "details", "request_id"}}`.
"""
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request, Response, status
from sqlalchemy.orm import Session

from app.api.deps import DB
from app.core.config import settings
from app.core.errors import Unauthorized
from app.core.rate_limit import hit_key
from app.schemas.developers import (
    PublicContactUpdate,
    PublicContactUpsert,
    PublicDealCreate,
    PublicDealUpdate,
    PublicNoteIn,
    PublicTagsIn,
    PublicTaskCreate,
)
from app.services.developers import api_keys, public_crm, serializers
from app.services.developers.api_keys import ApiKeyContext

PUBLIC_API_PREFIX = "/api/public/v1"
router = APIRouter(tags=["Public API"])


def api_key_context(request: Request, response: Response, db: DB) -> ApiKeyContext:
    header = request.headers.get("authorization") or ""
    scheme, _, raw = header.partition(" ")
    if scheme.lower() != "bearer" or not raw.strip():
        raise Unauthorized("Send your API key in the header Authorization: Bearer <key>", code="API_KEY_REQUIRED")
    ctx = api_keys.authenticate(db, raw)
    limit = settings.PUBLIC_API_RATE_LIMIT_PER_MINUTE
    remaining = hit_key(f"apikey:{ctx.api_key_id}", limit, 60)
    response.headers["X-RateLimit-Limit"] = str(limit)
    response.headers["X-RateLimit-Remaining"] = str(remaining)
    request.state.api_key_id = ctx.api_key_id
    return ctx


Ctx = Annotated[ApiKeyContext, Depends(api_key_context)]


def _write(ctx: Ctx) -> ApiKeyContext:
    ctx.require_scope("write")
    return ctx


WriteCtx = Annotated[ApiKeyContext, Depends(_write)]
PageNo = Annotated[int, Query(ge=1, le=100_000)]
PageSize = Annotated[int, Query(ge=1, le=100)]
Since = Annotated[datetime | None, Query(description="Only records changed at or after this time (ISO 8601)")]


def _list(items: list, total: int, page: int, page_size: int) -> dict:
    return {"items": items, "total": total, "page": page, "page_size": page_size,
            "has_more": page * page_size < total}


def _contact_out(db: Session, c) -> dict:
    db.refresh(c)  # tags are a view-only relationship: reload after changes
    return serializers.contact(c)


@router.get("/me")
def whoami(ctx: Ctx):
    """The application and key this request is using. Handy to check a key works."""
    return {"application": {"id": ctx.application.id, "name": ctx.application.name},
            "organization": {"id": ctx.organization.id, "name": ctx.organization.name},
            "key": {"id": ctx.api_key_id, "name": ctx.user.name, "scopes": sorted(ctx.scopes)}}


# ------------------------------------------------------------------ contacts

@router.get("/contacts")
def list_contacts(ctx: Ctx, db: DB, page: PageNo = 1, page_size: PageSize = 50, updated_since: Since = None,
                  email: str | None = Query(None, max_length=320), phone: str | None = Query(None, max_length=40)):
    rows, total = public_crm.list_contacts(db, ctx, page=page, page_size=page_size, updated_since=updated_since,
                                           email=email, phone=phone)
    return _list([serializers.contact(c) for c in rows], total, page, page_size)


@router.post("/contacts")
def upsert_contact(body: PublicContactUpsert, ctx: WriteCtx, db: DB, response: Response):
    """Create a contact, or update the existing one with the same email or phone. 201 when created, 200 when an
    existing contact was updated."""
    c, created = public_crm.upsert_contact(db, ctx, body)
    db.commit()
    response.status_code = status.HTTP_201_CREATED if created else status.HTTP_200_OK
    return {**_contact_out(db, c), "created": created}


@router.get("/contacts/{contact_id}")
def get_contact(contact_id: str, ctx: Ctx, db: DB):
    return serializers.contact(public_crm.get_contact(db, ctx, contact_id))


@router.patch("/contacts/{contact_id}")
def update_contact(contact_id: str, body: PublicContactUpdate, ctx: WriteCtx, db: DB):
    c = public_crm.update_contact(db, ctx, contact_id, body)
    db.commit()
    return _contact_out(db, c)


@router.post("/contacts/{contact_id}/tags")
def add_contact_tags(contact_id: str, body: PublicTagsIn, ctx: WriteCtx, db: DB):
    """Add tags by name (created when new). Existing tags are kept."""
    c = public_crm.get_contact(db, ctx, contact_id)
    public_crm.add_tags(db, ctx, c, body.tags)
    db.commit()
    return _contact_out(db, c)


@router.post("/contacts/{contact_id}/notes", status_code=status.HTTP_201_CREATED)
def add_contact_note(contact_id: str, body: PublicNoteIn, ctx: WriteCtx, db: DB):
    n = public_crm.add_note(db, ctx, contact_id, body)
    db.commit()
    return serializers.note(n)


# ------------------------------------------------------------------ pipelines

@router.get("/pipelines")
def list_pipelines(ctx: Ctx, db: DB):
    """Pipelines with their stages (in board order) and the lost reasons a Lost move can use."""
    rows = public_crm.list_pipelines(db, ctx)
    reasons = public_crm.list_lost_reasons(db, ctx)
    db.commit()  # the default pipeline is created the first time
    return {"items": [serializers.pipeline(db, p) for p in rows],
            "lost_reasons": [{"id": r.id, "name": r.name} for r in reasons]}


# ------------------------------------------------------------------ deals

@router.get("/deals")
def list_deals(ctx: Ctx, db: DB, page: PageNo = 1, page_size: PageSize = 50, updated_since: Since = None,
               pipeline_id: str | None = Query(None, max_length=36), stage_id: str | None = Query(None, max_length=36),
               status_: Literal["open", "won", "lost"] | None = Query(None, alias="status"),
               contact_id: str | None = Query(None, max_length=36)):
    rows, total = public_crm.list_deals(db, ctx, page=page, page_size=page_size, updated_since=updated_since,
                                        pipeline_id=pipeline_id, stage_id=stage_id, status=status_,
                                        contact_id=contact_id)
    return _list(serializers.deals(db, rows), total, page, page_size)


@router.post("/deals", status_code=status.HTTP_201_CREATED)
def create_deal(body: PublicDealCreate, ctx: WriteCtx, db: DB):
    d = public_crm.create_deal(db, ctx, body)
    db.commit()
    return serializers.deal(db, d)


@router.get("/deals/{deal_id}")
def get_deal(deal_id: str, ctx: Ctx, db: DB):
    return serializers.deal(db, public_crm.get_deal(db, ctx, deal_id))


@router.patch("/deals/{deal_id}")
def update_deal(deal_id: str, body: PublicDealUpdate, ctx: WriteCtx, db: DB):
    """Update fields and/or move the deal with `stage_id`. A Won or Lost stage closes the deal; Lost needs
    `lost_reason_id` (see GET /pipelines)."""
    d = public_crm.update_deal(db, ctx, deal_id, body)
    db.commit()
    db.refresh(d)
    return serializers.deal(db, d)


# ------------------------------------------------------------------ tasks

@router.post("/tasks", status_code=status.HTTP_201_CREATED)
def create_task(body: PublicTaskCreate, ctx: WriteCtx, db: DB):
    t = public_crm.create_task(db, ctx, body)
    db.commit()
    return serializers.task(t)
