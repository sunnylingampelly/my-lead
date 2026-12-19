"""Google Sheets sync of an application (Settings > Integrations): the Google connection and the feeds. The OAuth
callback Google redirects the browser to is /integrations/google-sheets/oauth/callback."""
from fastapi import APIRouter, Query, Request, Response, status
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field

from app.api.deps import DB, AppCtx
from app.core.config import settings
from app.core.rate_limit import hit_key
from app.services.agency import oauth_hop
from app.services.integrations import sheets

router = APIRouter(prefix="/apps/{app_id}/integrations/google-sheets", tags=["Integrations"])
public = APIRouter(prefix="/integrations/google-sheets", tags=["Integrations"])


class FeedIn(BaseModel):
    name: str = Field("", max_length=120)
    event: str = Field(min_length=3, max_length=40)
    form_id: str | None = Field(None, max_length=36)


class FeedUpdate(BaseModel):
    name: str | None = Field(None, max_length=120)
    enabled: bool | None = None


@router.get("")
def sheets_status(ctx: AppCtx, db: DB):
    out = sheets.status(db, ctx)
    out["feeds"] = [sheets.feed_out(f) for f in sheets.list_feeds(db, ctx)] if out["configured"] else []
    return out


@router.post("/connect")
def connect(request: Request, response: Response, ctx: AppCtx, db: DB):
    hit_key(f"sheets_connect:{ctx.user.id}", 20, 600)
    url, browser = sheets.start(db, ctx, getattr(request.state, "session_id", None), oauth_hop.agency_host(request))
    db.commit()
    response.set_cookie(sheets.BROWSER_COOKIE, browser, max_age=sheets.STATE_TTL, path=sheets.cookie_path(),
                        secure=settings.COOKIE_SECURE, httponly=True, samesite="lax")
    return {"url": url}


@router.delete("", status_code=status.HTTP_204_NO_CONTENT)
def disconnect(ctx: AppCtx, db: DB):
    sheets.disconnect(db, ctx)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/feeds", status_code=status.HTTP_201_CREATED)
def create_feed(body: FeedIn, ctx: AppCtx, db: DB):
    hit_key(f"sheets_feed:{ctx.application_id}", 30, 600)
    f = sheets.create_feed(db, ctx, name=body.name, event=body.event, form_id=body.form_id)
    db.commit()
    return sheets.feed_out(f)


@router.patch("/feeds/{feed_id}")
def update_feed(feed_id: str, body: FeedUpdate, ctx: AppCtx, db: DB):
    f = sheets.update_feed(db, ctx, feed_id, enabled=body.enabled, name=body.name)
    db.commit()
    return sheets.feed_out(f)


@router.delete("/feeds/{feed_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_feed(feed_id: str, ctx: AppCtx, db: DB):
    sheets.delete_feed(db, ctx, feed_id)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@public.get("/oauth/callback", include_in_schema=False)
def oauth_callback(request: Request, db: DB, code: str | None = Query(None, max_length=2000),
                   state: str | None = Query(None, max_length=2000), error: str | None = Query(None, max_length=100)):
    # A flow started on an agency's address is forwarded there to finish (services/agency/oauth_hop.py).
    if hop := oauth_hop.forward(request, state, code=code, error=error):
        return oauth_hop.forward_response(hop)
    url = sheets.callback(db, code=code, state=state, error=error,
                          browser_secret=request.cookies.get(sheets.BROWSER_COOKIE))
    resp = RedirectResponse(url, status_code=302)
    resp.delete_cookie(sheets.BROWSER_COOKIE, path=sheets.cookie_path(), secure=settings.COOKIE_SECURE,
                       httponly=True, samesite="lax")
    return resp


@public.get("/oauth/finish", include_in_schema=False)
def oauth_finish(request: Request, db: DB, t: str = Query(..., max_length=6000)):
    """Finish a Google Sheets connection started on an agency's own address (services/agency/oauth_hop.py)."""
    return oauth_hop.finish_response(request, t, cookie=sheets.BROWSER_COOKIE, cookie_path=sheets.cookie_path(),
                                     run=lambda h, browser: sheets.callback(db, code=h["code"], state=h["state"],
                                                                            error=h["error"], browser_secret=browser))
