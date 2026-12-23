"""Lead sources (inbound lead webhooks): setup, field mapping, test leads and the delivery log.
Scoped to /apps/{app_id}/lead-sources."""
from typing import Literal

from fastapi import APIRouter, Query, Request, Response, status
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field

from app.api.deps import DB, AppCtx
from app.core.config import settings
from app.core.permissions import Perm
from app.core.rate_limit import hit_key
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
from app.services.agency import oauth_hop
from app.services.lead_sources import facebook, service

router = APIRouter(prefix="/apps/{app_id}/lead-sources", tags=["Lead sources"])
public = APIRouter(tags=["Lead sources"])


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
    ctx.require(Perm.LEAD_SOURCES_READ)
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


# ------------------------------------------------------------------ Facebook & Instagram lead ads


class FacebookPageIn(BaseModel):
    page_id: str = Field(min_length=1, max_length=64)


class FacebookFormsIn(BaseModel):
    form_ids: list[str] = Field(default_factory=list, max_length=100)


class FacebookFetchIn(BaseModel):
    days: int = Field(7, ge=1, le=90)


class FacebookTestLeadIn(BaseModel):
    platform: Literal["fb", "ig"] = "fb"


def _fb_out(ctx, db, source_id: str) -> LeadSourceOut:
    return service.to_out(ctx, service.get_source(db, ctx, source_id))


@router.post("/{source_id}/facebook/connect")
def facebook_connect(source_id: str, request: Request, response: Response, ctx: AppCtx, db: DB):
    """Facebook Login URL for connecting a Page (sets the browser-binding cookie)."""
    hit_key(f"fb_leads_connect:{ctx.user.id}", 20, 600)
    url, browser = facebook.start(db, ctx, source_id, getattr(request.state, "session_id", None),
                                  oauth_hop.agency_host(request))
    db.commit()
    response.set_cookie(facebook.BROWSER_COOKIE, browser, max_age=facebook.STATE_TTL, path=facebook.cookie_path(),
                        secure=settings.COOKIE_SECURE, httponly=True, samesite="lax")
    return {"url": url}


@router.post("/{source_id}/facebook/connect-test", response_model=LeadSourceOut)
def facebook_connect_test(source_id: str, ctx: AppCtx, db: DB):
    facebook.connect_test(db, ctx, source_id)
    db.commit()
    return _fb_out(ctx, db, source_id)


@router.get("/{source_id}/facebook/pages")
def facebook_pages(source_id: str, ctx: AppCtx, db: DB):
    """The Pages to choose from after signing in with Facebook."""
    return facebook.pending_pages(db, ctx, source_id)


@router.post("/{source_id}/facebook/page", response_model=LeadSourceOut)
def facebook_choose_page(source_id: str, body: FacebookPageIn, ctx: AppCtx, db: DB):
    facebook.choose_page(db, ctx, source_id, body.page_id)
    db.commit()
    return _fb_out(ctx, db, source_id)


@router.delete("/{source_id}/facebook", response_model=LeadSourceOut)
def facebook_disconnect(source_id: str, ctx: AppCtx, db: DB):
    facebook.disconnect(db, ctx, source_id)
    db.commit()
    return _fb_out(ctx, db, source_id)


@router.get("/{source_id}/facebook/forms")
def facebook_forms(source_id: str, ctx: AppCtx, db: DB):
    return facebook.forms(db, ctx, source_id)


@router.put("/{source_id}/facebook/forms", response_model=LeadSourceOut)
def facebook_set_forms(source_id: str, body: FacebookFormsIn, ctx: AppCtx, db: DB):
    """Which lead forms to accept (none chosen = every form on the Page)."""
    facebook.set_forms(db, ctx, source_id, body.form_ids)
    db.commit()
    return _fb_out(ctx, db, source_id)


@router.post("/{source_id}/facebook/fetch")
def facebook_fetch(source_id: str, ctx: AppCtx, db: DB, body: FacebookFetchIn | None = None):
    """Read recent leads from Facebook now (already-received leads are skipped)."""
    hit_key(f"fb_leads_fetch:{source_id}", 6, 600)
    out = facebook.fetch_recent(db, ctx, source_id, body.days if body else 7)
    db.commit()
    return out


@router.post("/{source_id}/facebook/test-lead")
def facebook_test_lead(source_id: str, ctx: AppCtx, db: DB, body: FacebookTestLeadIn | None = None):
    """Test Page only: pretend Meta sent a new lead through the webhook."""
    hit_key(f"fb_leads_test:{source_id}", 60, 3600)
    out = facebook.simulate_lead(db, ctx, source_id, body.platform if body else "fb")
    db.commit()
    return out


@public.get("/integrations/facebook-leads/callback", include_in_schema=False)
def facebook_callback(request: Request, db: DB, code: str | None = Query(None, max_length=2000),
                      state: str | None = Query(None, max_length=2000),
                      error: str | None = Query(None, max_length=200)):
    # Started on an agency's address: finish there (services/agency/oauth_hop.py).
    if hop := oauth_hop.forward(request, state, code=code, error=error):
        return oauth_hop.forward_response(hop)
    url = facebook.callback(db, code=code, state=state, error=error,
                            browser_secret=request.cookies.get(facebook.BROWSER_COOKIE))
    resp = RedirectResponse(url, status_code=302)
    resp.delete_cookie(facebook.BROWSER_COOKIE, path=facebook.cookie_path(), secure=settings.COOKIE_SECURE,
                       httponly=True, samesite="lax")
    return resp


@public.get("/integrations/facebook-leads/finish", include_in_schema=False)
def facebook_finish(request: Request, db: DB, t: str = Query(..., max_length=6000)):
    """Finish connecting a Page for lead ads started on an agency's own address."""
    return oauth_hop.finish_response(request, t, cookie=facebook.BROWSER_COOKIE, cookie_path=facebook.cookie_path(),
                                     run=lambda h, browser: facebook.callback(
                                         db, code=h["code"], state=h["state"], error=h["error"],
                                         browser_secret=browser))
