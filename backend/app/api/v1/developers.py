"""Developers settings of an application: API keys and outbound webhook endpoints (with their delivery log and
test events). Scoped to /apps/{app_id}/developers. Creating keys and endpoints is Pro-only (PLAN_FEATURE)."""
from fastapi import APIRouter, Response, status
from sqlalchemy.orm import Session

from app.api.deps import DB, AppCtx
from app.api.public_api import PUBLIC_API_PREFIX
from app.core.config import settings
from app.core.permissions import Perm
from app.models import User
from app.models.developers import API_SCOPES, WEBHOOK_EVENTS, ApiKey, WebhookEndpoint
from app.schemas.developers import (
    ApiKeyCreate,
    ApiKeyCreated,
    ApiKeyOut,
    ApiKeyUpdate,
    WebhookDeliveryOut,
    WebhookEndpointCreate,
    WebhookEndpointOut,
    WebhookEndpointUpdate,
    WebhookTestIn,
)
from app.services.billing import plans
from app.services.developers import api_keys, webhooks

router = APIRouter(prefix="/apps/{app_id}/developers", tags=["Developers"])
NO_CONTENT = status.HTTP_204_NO_CONTENT


def _key_out(db: Session, k: ApiKey) -> ApiKeyOut:
    u = db.get(User, k.created_by_id) if k.created_by_id else None
    return ApiKeyOut(id=k.id, name=k.name, key_prefix=k.key_prefix, scopes=list(k.scopes or []),
                     last_used_at=k.last_used_at, revoked_at=k.revoked_at, created_at=k.created_at,
                     created_by=(u.full_name or u.email) if u else None)


def _endpoint_out(ctx, e: WebhookEndpoint) -> WebhookEndpointOut:
    return WebhookEndpointOut(id=e.id, url=e.url, description=e.description, events=list(e.events or []),
                              enabled=e.enabled, secret=webhooks.secret_of(e) if ctx.has(Perm.SETTINGS_WRITE) else None,
                              failure_count=e.failure_count or 0, disabled_reason=e.disabled_reason,
                              last_success_at=e.last_success_at, last_failure_at=e.last_failure_at,
                              created_at=e.created_at, updated_at=e.updated_at)


@router.get("/meta")
def developers_meta(ctx: AppCtx, db: DB):
    """What the settings page needs: whether the plan includes the API, the base URL, scopes and events."""
    ctx.require(Perm.SETTINGS_READ)
    return {"api_access": plans.has_feature(db, ctx.organization_id, api_keys.FEATURE),
            "base_url": settings.BACKEND_PUBLIC_URL.rstrip("/") + PUBLIC_API_PREFIX,
            "scopes": list(API_SCOPES),
            "events": [{"key": k, "label": webhooks.EVENT_LABELS[k]} for k in WEBHOOK_EVENTS],
            "signature_header": webhooks.SIGNATURE_HEADER,
            "can_manage": ctx.has(Perm.SETTINGS_WRITE)}


# ------------------------------------------------------------------ API keys

@router.get("/keys", response_model=list[ApiKeyOut])
def list_keys(ctx: AppCtx, db: DB):
    return [_key_out(db, k) for k in api_keys.list_keys(db, ctx)]


@router.post("/keys", response_model=ApiKeyCreated, status_code=status.HTTP_201_CREATED)
def create_key(body: ApiKeyCreate, ctx: AppCtx, db: DB):
    k, raw = api_keys.create_key(db, ctx, body.name, list(body.scopes))
    db.commit()
    return ApiKeyCreated(**_key_out(db, k).model_dump(), key=raw)


@router.patch("/keys/{key_id}", response_model=ApiKeyOut)
def rename_key(key_id: str, body: ApiKeyUpdate, ctx: AppCtx, db: DB):
    k = api_keys.rename_key(db, ctx, key_id, body.name)
    db.commit()
    return _key_out(db, k)


@router.post("/keys/{key_id}/revoke", response_model=ApiKeyOut)
def revoke_key(key_id: str, ctx: AppCtx, db: DB):
    k = api_keys.revoke_key(db, ctx, key_id)
    db.commit()
    return _key_out(db, k)


# ------------------------------------------------------------------ webhook endpoints

@router.get("/webhooks", response_model=list[WebhookEndpointOut])
def list_endpoints(ctx: AppCtx, db: DB):
    return [_endpoint_out(ctx, e) for e in webhooks.list_endpoints(db, ctx)]


@router.post("/webhooks", response_model=WebhookEndpointOut, status_code=status.HTTP_201_CREATED)
def create_endpoint(body: WebhookEndpointCreate, ctx: AppCtx, db: DB):
    e = webhooks.create_endpoint(db, ctx, url=body.url, events=body.events, description=body.description,
                                 enabled=body.enabled)
    db.commit()
    return _endpoint_out(ctx, e)


@router.get("/webhooks/{endpoint_id}", response_model=WebhookEndpointOut)
def get_endpoint(endpoint_id: str, ctx: AppCtx, db: DB):
    ctx.require(Perm.SETTINGS_READ)
    return _endpoint_out(ctx, webhooks.get_endpoint(db, ctx, endpoint_id))


@router.patch("/webhooks/{endpoint_id}", response_model=WebhookEndpointOut)
def update_endpoint(endpoint_id: str, body: WebhookEndpointUpdate, ctx: AppCtx, db: DB):
    e = webhooks.update_endpoint(db, ctx, endpoint_id, body.model_dump(exclude_unset=True))
    db.commit()
    return _endpoint_out(ctx, e)


@router.post("/webhooks/{endpoint_id}/rotate-secret", response_model=WebhookEndpointOut)
def rotate_secret(endpoint_id: str, ctx: AppCtx, db: DB):
    e = webhooks.rotate_secret(db, ctx, endpoint_id)
    db.commit()
    return _endpoint_out(ctx, e)


@router.delete("/webhooks/{endpoint_id}", status_code=NO_CONTENT)
def delete_endpoint(endpoint_id: str, ctx: AppCtx, db: DB):
    webhooks.delete_endpoint(db, ctx, endpoint_id)
    db.commit()
    return Response(status_code=NO_CONTENT)


@router.get("/webhooks/{endpoint_id}/deliveries", response_model=list[WebhookDeliveryOut])
def list_deliveries(endpoint_id: str, ctx: AppCtx, db: DB):
    return webhooks.list_deliveries(db, ctx, endpoint_id)


@router.post("/webhooks/{endpoint_id}/test", response_model=WebhookDeliveryOut)
def send_test(endpoint_id: str, ctx: AppCtx, db: DB, body: WebhookTestIn | None = None):
    """Send a sample event now and return the result (status, response, error)."""
    return webhooks.send_test(db, ctx, endpoint_id, body.event if body else None)
