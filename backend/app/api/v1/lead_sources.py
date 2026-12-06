"""Lead sources (inbound lead webhooks): setup, field mapping, test leads and the delivery log.
Scoped to /apps/{app_id}/lead-sources."""
from fastapi import APIRouter, Query, Response, status

from app.api.deps import DB, AppCtx
from app.core.permissions import Perm
from app.schemas.lead_sources import (
    DeliveryOut,
    LeadSourceCreate,
    LeadSourceOut,
    LeadSourceUpdate,
    PullRunIn,
    PullRunOut,
    PullSettingsIn,
    SampleLeadIn,
    SampleLeadOut,
)
from app.services.lead_sources import service

router = APIRouter(prefix="/apps/{app_id}/lead-sources", tags=["Lead sources"])


@router.get("", response_model=list[LeadSourceOut])
def list_sources(ctx: AppCtx, db: DB):
    return service.list_sources(db, ctx)


@router.get("/meta")
def sources_meta(ctx: AppCtx, db: DB):
    return service.meta(db, ctx)


@router.post("", response_model=LeadSourceOut, status_code=status.HTTP_201_CREATED)
def create_source(body: LeadSourceCreate, ctx: AppCtx, db: DB):
    s = service.create_source(db, ctx, body)
    db.commit()
    return service.to_out(ctx, s)


@router.get("/{source_id}", response_model=LeadSourceOut)
def get_source(source_id: str, ctx: AppCtx, db: DB):
    ctx.require(Perm.FORMS_READ)
    return service.to_out(ctx, service.get_source(db, ctx, source_id))


@router.patch("/{source_id}", response_model=LeadSourceOut)
def update_source(source_id: str, body: LeadSourceUpdate, ctx: AppCtx, db: DB):
    s = service.update_source(db, ctx, source_id, body)
    db.commit()
    return service.to_out(ctx, s)


@router.post("/{source_id}/rotate-url", response_model=LeadSourceOut)
def rotate_url(source_id: str, ctx: AppCtx, db: DB):
    s = service.rotate_url(db, ctx, source_id)
    db.commit()
    return service.to_out(ctx, s)


@router.delete("/{source_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_source(source_id: str, ctx: AppCtx, db: DB):
    service.delete_source(db, ctx, source_id)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{source_id}/deliveries", response_model=list[DeliveryOut])
def list_deliveries(source_id: str, ctx: AppCtx, db: DB, status_: str | None = Query(None, alias="status")):
    return service.deliveries(db, ctx, source_id, status_)


@router.post("/{source_id}/test", response_model=SampleLeadOut)
def send_test_lead(source_id: str, ctx: AppCtx, db: DB, body: SampleLeadIn | None = None):
    d = service.send_test(db, ctx, source_id, body.payload if body else None)
    db.commit()
    return SampleLeadOut(delivery=d)


@router.put("/{source_id}/indiamart-pull", response_model=LeadSourceOut)
def save_pull_settings(source_id: str, body: PullSettingsIn, ctx: AppCtx, db: DB):
    """IndiaMART sources: save or remove the Lead Manager CRM key and turn automatic pulling on or off."""
    s = service.save_pull_settings(db, ctx, source_id, body)
    db.commit()
    return service.to_out(ctx, s)


@router.post("/{source_id}/indiamart-pull/run", response_model=PullRunOut)
def pull_now(source_id: str, ctx: AppCtx, db: DB, body: PullRunIn | None = None):
    """Pull from IndiaMART now (or the last 7 days with backfill). IndiaMART allows one pull every 5 minutes."""
    return service.pull_now(db, ctx, source_id, backfill=bool(body and body.backfill))
