"""Messenger and Instagram DMs: connecting Facebook Pages (/apps/{app_id}/social) and the social conversations of the
unified inbox (/apps/{app_id}/chat/inbox/social/...)."""
from typing import Literal

from fastapi import APIRouter, Depends, Query, Request, Response, status
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field

from app.api.deps import DB, AppCtx
from app.core.config import settings
from app.core.rate_limit import hit_key, rate_limit
from app.schemas.chat import AssignBody
from app.services.agency import oauth_hop
from app.services.social import accounts, messaging

router = APIRouter(prefix="/apps/{app_id}", tags=["Messenger & Instagram"])
public = APIRouter(tags=["Messenger & Instagram"])


class PageIn(BaseModel):
    page_id: str = Field(..., min_length=1, max_length=64)


class ChannelsIn(BaseModel):
    messenger_enabled: bool | None = None
    instagram_enabled: bool | None = None


class SimulateIn(BaseModel):
    channel: Literal["messenger", "instagram"] = "messenger"
    text: str = Field("", max_length=2000)
    name: str | None = Field(None, max_length=200)
    conversation_id: str | None = Field(None, max_length=36)


class ReplyIn(BaseModel):
    body: str = Field(..., min_length=1, max_length=2000)


class SaveContactIn(BaseModel):
    name: str | None = Field(None, max_length=200)
    email: str | None = Field(None, max_length=320)
    phone: str | None = Field(None, max_length=40)


# ------------------------------------------------------------------ connecting Pages


@router.get("/social")
def social_overview(ctx: AppCtx, db: DB):
    return accounts.overview(db, ctx)


@router.post("/social/connect")
def social_connect(request: Request, response: Response, ctx: AppCtx, db: DB):
    """Facebook Login URL for connecting a Page (sets the browser-binding cookie)."""
    hit_key(f"meta_social_connect:{ctx.user.id}", 20, 600)
    url, browser = accounts.start(db, ctx, getattr(request.state, "session_id", None), oauth_hop.agency_host(request))
    db.commit()
    response.set_cookie(accounts.BROWSER_COOKIE, browser, max_age=accounts.STATE_TTL, path=accounts.cookie_path(),
                        secure=settings.COOKIE_SECURE, httponly=True, samesite="lax")
    return {"url": url}


@router.post("/social/connect-test")
def social_connect_test(ctx: AppCtx, db: DB):
    accounts.connect_test(db, ctx)
    db.commit()
    return accounts.overview(db, ctx)


@router.get("/social/pages")
def social_pages(ctx: AppCtx, db: DB):
    """The Pages to choose from after signing in with Facebook."""
    return accounts.pending_pages(db, ctx)


@router.post("/social/page")
def social_choose_page(body: PageIn, ctx: AppCtx, db: DB):
    accounts.choose_page(db, ctx, body.page_id)
    db.commit()
    return accounts.overview(db, ctx)


@router.patch("/social/accounts/{account_id}")
def social_set_channels(account_id: str, body: ChannelsIn, ctx: AppCtx, db: DB):
    accounts.set_channels(db, ctx, account_id, body.messenger_enabled, body.instagram_enabled)
    db.commit()
    return accounts.overview(db, ctx)


@router.delete("/social/accounts/{account_id}")
def social_disconnect(account_id: str, ctx: AppCtx, db: DB):
    accounts.disconnect(db, ctx, account_id)
    db.commit()
    return accounts.overview(db, ctx)


@router.post("/social/accounts/{account_id}/simulate")
def social_simulate(account_id: str, body: SimulateIn, ctx: AppCtx, db: DB):
    """Test Page only: pretend someone sent a message (the same path as Meta's webhook)."""
    hit_key(f"meta_social_sim:{account_id}", 60, 3600)
    out = messaging.simulate_inbound(db, ctx, account_id, body.channel, body.text, body.name, body.conversation_id)
    db.commit()
    return out


# ------------------------------------------------------------------ inbox conversations


@router.get("/chat/inbox/social/{conv_id}")
def social_detail(conv_id: str, ctx: AppCtx, db: DB):
    return messaging.detail(db, ctx, conv_id)


@router.post("/chat/inbox/social/{conv_id}/messages", status_code=status.HTTP_201_CREATED)
def social_reply(conv_id: str, body: ReplyIn, ctx: AppCtx, db: DB):
    hit_key(f"meta_social_reply:{ctx.user.id}", 120, 60)
    m = messaging.reply(db, ctx, conv_id, body.body)
    db.commit()
    return m


@router.post("/chat/inbox/social/{conv_id}/assign")
def social_assign(conv_id: str, body: AssignBody, ctx: AppCtx, db: DB):
    messaging.assign(db, ctx, conv_id, body.user_id)
    db.commit()
    return messaging.detail(db, ctx, conv_id)


@router.post("/chat/inbox/social/{conv_id}/close")
def social_close(conv_id: str, ctx: AppCtx, db: DB):
    messaging.set_status(db, ctx, conv_id, "closed")
    db.commit()
    return messaging.detail(db, ctx, conv_id)


@router.post("/chat/inbox/social/{conv_id}/reopen")
def social_reopen(conv_id: str, ctx: AppCtx, db: DB):
    messaging.set_status(db, ctx, conv_id, "open")
    db.commit()
    return messaging.detail(db, ctx, conv_id)


@router.post("/chat/inbox/social/{conv_id}/read", status_code=status.HTTP_204_NO_CONTENT)
def social_read(conv_id: str, ctx: AppCtx, db: DB):
    messaging.mark_read(db, ctx, conv_id)
    db.commit()


@router.post("/chat/inbox/social/{conv_id}/contact")
def social_save_contact(conv_id: str, body: SaveContactIn, ctx: AppCtx, db: DB):
    out = messaging.save_contact(db, ctx, conv_id, body.name, body.email, body.phone)
    db.commit()
    return out


@router.get("/chat/inbox/social/messages/{message_id}/attachments/{index}")
def social_attachment(message_id: str, index: int, ctx: AppCtx, db: DB, download: bool = False):
    """A file someone sent (always served with a safe content type, never run in the browser)."""
    data, mime, name = messaging.attachment_file(db, ctx, message_id, index)
    db.commit()  # a file downloaded from Meta is now kept in storage
    inline = not download and mime in messaging.SAFE_INLINE
    disposition = "inline" if inline else "attachment"
    return Response(data, media_type=mime if inline else "application/octet-stream", headers={
        "Content-Disposition": f"{disposition}; filename=\"{name}\"",
        "X-Content-Type-Options": "nosniff", "Cache-Control": "private, max-age=3600",
        "Content-Security-Policy": "default-src 'none'; sandbox"})


@public.get("/integrations/meta-social/callback", include_in_schema=False,
            dependencies=[Depends(rate_limit("meta_social_callback", 30))])
def social_callback(request: Request, db: DB, code: str | None = Query(None, max_length=2000),
                    state: str | None = Query(None, max_length=2000), error: str | None = Query(None, max_length=200)):
    # Started on an agency's address: finish there (services/agency/oauth_hop.py).
    if hop := oauth_hop.forward(request, state, code=code, error=error):
        return oauth_hop.forward_response(hop)
    url = accounts.callback(db, code=code, state=state, error=error,
                            browser_secret=request.cookies.get(accounts.BROWSER_COOKIE))
    resp = RedirectResponse(url, status_code=302)
    resp.delete_cookie(accounts.BROWSER_COOKIE, path=accounts.cookie_path(), secure=settings.COOKIE_SECURE,
                       httponly=True, samesite="lax")
    return resp


@public.get("/integrations/meta-social/finish", include_in_schema=False,
            dependencies=[Depends(rate_limit("meta_social_callback", 30))])
def social_finish(request: Request, db: DB, t: str = Query(..., max_length=6000)):
    """Finish connecting a Page started on an agency's own address."""
    return oauth_hop.finish_response(request, t, cookie=accounts.BROWSER_COOKIE, cookie_path=accounts.cookie_path(),
                                     run=lambda h, browser: accounts.callback(
                                         db, code=h["code"], state=h["state"], error=h["error"],
                                         browser_secret=browser))
