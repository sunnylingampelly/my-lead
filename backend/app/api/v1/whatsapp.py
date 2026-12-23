"""WhatsApp endpoints, scoped to /apps/{app_id}/whatsapp, plus the public Meta sign-up callback and webhook.

The logic is in services/whatsapp; these handlers only parse, commit and shape the response."""
import json
import uuid
from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Query, Request, Response, status
from fastapi.responses import PlainTextResponse, RedirectResponse
from pydantic import BaseModel, Field

from app.api.deps import DB, AppCtx
from app.core.config import settings
from app.core.errors import NotFound, ValidationFailed
from app.core.permissions import Perm
from app.core.rate_limit import hit_key
from app.providers.whatsapp import client as meta
from app.services.agency import oauth_hop
from app.services.whatsapp import accounts, campaigns, messaging, templates, webhooks

router = APIRouter(prefix="/apps/{app_id}/whatsapp", tags=["WhatsApp"])
public = APIRouter(tags=["WhatsApp"])


# ------------------------------------------------------------------ schemas


class TemplateIn(BaseModel):
    name: str = Field(min_length=1, max_length=512)
    language: str = Field("en", max_length=10)
    category: str = Field("MARKETING", max_length=20)
    header: str | None = Field(None, max_length=60)
    # A photo, video or PDF header: the token from POST /templates/header-media (instead of a text header).
    header_media: str | None = Field(None, max_length=4000)
    body: str = Field(min_length=1, max_length=1024)
    footer: str | None = Field(None, max_length=60)
    buttons: list[dict[str, Any]] = Field(default_factory=list, max_length=3)
    examples: list[str] = Field(default_factory=list, max_length=20)
    submit: bool = True


class TemplateUpdate(BaseModel):
    category: str | None = Field(None, max_length=20)
    header: str | None = Field(None, max_length=60)  # "" removes the header
    header_media: str | None = Field(None, max_length=4000)
    body: str | None = Field(None, max_length=1024)
    footer: str | None = Field(None, max_length=60)
    buttons: list[dict[str, Any]] | None = Field(None, max_length=3)
    examples: list[str] | None = Field(None, max_length=20)


class ReplyIn(BaseModel):
    text: str = Field(min_length=1, max_length=4096)


class SendTemplateIn(BaseModel):
    template_id: str = Field(max_length=36)
    variables: dict[str, Any] = Field(default_factory=dict)


class ContactSendIn(SendTemplateIn):
    contact_id: str = Field(max_length=36)


class StatusIn(BaseModel):
    status: Literal["open", "closed"]


class AssignIn(BaseModel):
    user_id: str | None = Field(None, max_length=36)


class CampaignIn(BaseModel):
    name: str | None = Field(None, max_length=160)
    template_id: str | None = Field(None, max_length=36)
    variables: dict[str, Any] | None = None
    audience: dict[str, Any] | None = None


class EstimateIn(BaseModel):
    audience: dict[str, Any] = Field(default_factory=dict)
    template_id: str | None = Field(None, max_length=36)


class ScheduleIn(BaseModel):
    scheduled_at: datetime
    timezone: str = Field("Asia/Kolkata", max_length=64)


class SimulateInboundIn(BaseModel):
    phone: str = Field(min_length=6, max_length=20)
    text: str = Field(min_length=1, max_length=1000)
    name: str | None = Field(None, max_length=120)


# ------------------------------------------------------------------ connection


@router.get("")
def wa_status(ctx: AppCtx, db: DB):
    return accounts.status(db, ctx)


@router.post("/connect")
def connect(request: Request, response: Response, ctx: AppCtx, db: DB):
    hit_key(f"wa_connect:{ctx.user.id}", 20, 600)
    url, browser = accounts.start(db, ctx, getattr(request.state, "session_id", None), oauth_hop.agency_host(request))
    db.commit()
    response.set_cookie(accounts.BROWSER_COOKIE, browser, max_age=accounts.STATE_TTL, path=accounts.cookie_path(),
                        secure=settings.COOKIE_SECURE, httponly=True, samesite="lax")
    return {"url": url}


@router.post("/connect-test")
def connect_test(ctx: AppCtx, db: DB):
    a = accounts.connect_simulated(db, ctx)
    db.commit()
    return accounts.account_out(db, a)


@router.delete("", status_code=status.HTTP_204_NO_CONTENT)
def disconnect(ctx: AppCtx, db: DB):
    accounts.disconnect(db, ctx)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ------------------------------------------------------------------ templates


@router.get("/templates")
def list_templates(ctx: AppCtx, db: DB, status_: str | None = Query(None, alias="status", max_length=20)):
    return templates.list_templates(db, ctx, status_)


@router.post("/templates", status_code=status.HTTP_201_CREATED)
def create_template(body: TemplateIn, ctx: AppCtx, db: DB):
    hit_key(f"wa_template:{ctx.application_id}", 60, 3600)
    data = body.model_dump(exclude={"submit"})
    t = templates.create(db, ctx, data, submit=body.submit)
    db.commit()
    return templates.template_out(t)


@router.post("/templates/header-media")
async def upload_header_media(request: Request, ctx: AppCtx, db: DB):
    """A photo (JPG, PNG), MP4 video or PDF for a template header (multipart: file). Returns a token to save the
    template with, valid for a day."""
    hit_key(f"wa_template:{ctx.application_id}", 60, 3600)
    form = await _one_file(request)
    f = form.get("file")
    if f is None or isinstance(f, str):
        raise ValidationFailed("Attach a file", code="INVALID_UPLOAD", details={"field": "header"})
    out = templates.upload_header_media(db, ctx, f.filename or "file", await f.read())
    db.commit()
    return out


@router.get("/templates/{template_id}/header-media")
def template_header_media(template_id: str, ctx: AppCtx, db: DB):
    """A template's photo, video or PDF header (for the editor's preview)."""
    from app.integrations.storage import get_storage

    accounts.require_enabled()
    ctx.require(Perm.WHATSAPP_READ)
    h = (templates.get(db, ctx, template_id).components or {}).get("header") or {}
    if h.get("type") not in templates.MEDIA_FORMATS or not h.get("storage_key"):
        raise NotFound("This template has no file header")
    return Response(get_storage().get(h["storage_key"]), media_type=h.get("mime_type") or "application/octet-stream",
                    headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "private, max-age=3600",
                             "Content-Security-Policy": "default-src 'none'; sandbox"})


@router.get("/templates/{template_id}")
def get_template(template_id: str, ctx: AppCtx, db: DB):
    ctx.require(Perm.WHATSAPP_READ)
    return templates.template_out(templates.get(db, ctx, template_id))


@router.patch("/templates/{template_id}")
def update_template(template_id: str, body: TemplateUpdate, ctx: AppCtx, db: DB):
    t = templates.update(db, ctx, template_id, body.model_dump(exclude_none=True))
    db.commit()
    return templates.template_out(t)


@router.post("/templates/{template_id}/submit")
def submit_template(template_id: str, ctx: AppCtx, db: DB):
    hit_key(f"wa_template:{ctx.application_id}", 60, 3600)
    t = templates.submit(db, ctx, template_id)
    db.commit()
    return templates.template_out(t)


@router.post("/templates/sync")
def sync_templates(ctx: AppCtx, db: DB):
    hit_key(f"wa_template_sync:{ctx.application_id}", 10, 600)
    n = templates.sync(db, ctx)
    db.commit()
    return {"updated": n}


@router.delete("/templates/{template_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_template(template_id: str, ctx: AppCtx, db: DB):
    templates.delete(db, ctx, template_id)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ------------------------------------------------------------------ inbox


@router.get("/conversations")
def list_conversations(ctx: AppCtx, db: DB, filter_: str = Query("open", alias="filter", max_length=10),
                       q: str | None = Query(None, max_length=120), limit: int = Query(50, ge=1, le=200),
                       offset: int = Query(0, ge=0)):
    return messaging.list_conversations(db, ctx, filter_, q, limit, offset)


@router.get("/conversations/{conv_id}")
def get_conversation(conv_id: str, ctx: AppCtx, db: DB):
    out = messaging.conversation(db, ctx, conv_id)
    db.commit()  # unread reset
    return out


@router.post("/conversations/{conv_id}/reply")
def reply(conv_id: str, body: ReplyIn, ctx: AppCtx, db: DB):
    hit_key(f"wa_reply:{ctx.user.id}", 120, 60)
    m = messaging.reply(db, ctx, conv_id, body.text)
    db.commit()
    return messaging.message_out(m)


MEDIA_LIMIT = 16 * 1024 * 1024 + 64 * 1024  # the largest file plus multipart overhead


async def _one_file(request: Request):
    """The multipart form of an upload, read with a 16 MB cap before parsing."""
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > MEDIA_LIMIT:
        raise ValidationFailed("WhatsApp accepts files up to 16 MB", code="FILE_TOO_LARGE")
    chunks, size = [], 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > MEDIA_LIMIT:
            raise ValidationFailed("WhatsApp accepts files up to 16 MB", code="FILE_TOO_LARGE")
        chunks.append(chunk)
    request._body = b"".join(chunks)  # let Starlette parse the bytes already read (and size-checked)
    try:
        return await request.form(max_files=1, max_fields=5)
    except Exception as exc:  # noqa: BLE001 - malformed multipart
        raise ValidationFailed("Attach one file", code="INVALID_UPLOAD") from exc


@router.post("/conversations/{conv_id}/media")
async def send_media(conv_id: str, request: Request, ctx: AppCtx, db: DB):
    """A photo, document, video or audio file (multipart: file, optional caption), inside the 24-hour window."""
    hit_key(f"wa_reply:{ctx.user.id}", 120, 60)
    form = await _one_file(request)
    f = form.get("file")
    if f is None or isinstance(f, str):
        raise ValidationFailed("Attach a file", code="INVALID_UPLOAD")
    caption = form.get("caption")
    m = messaging.send_media(db, ctx, conv_id, f.filename or "file", await f.read(),
                             caption if isinstance(caption, str) else None)
    db.commit()
    return messaging.message_out(m)


@router.get("/messages/{message_id}/media")
def message_media(message_id: str, ctx: AppCtx, db: DB, download: bool = False):
    """The photo or file of a message (always served with a safe content type, never run in the browser)."""
    from urllib.parse import quote

    data, mime, name = messaging.media_file(db, ctx, message_id)
    db.commit()  # a file downloaded from Meta is now kept in storage
    inline = not download and mime in ("image/jpeg", "image/png", "video/mp4", "audio/mpeg", "audio/ogg", "audio/mp4",
                                       "application/pdf")
    ascii_name = "".join(c if 32 <= ord(c) < 127 and c not in '"\\;' else "_" for c in name) or "file"
    disposition = "inline" if inline else "attachment"
    return Response(data, media_type=mime if inline else "application/octet-stream", headers={
        "Content-Disposition": f"{disposition}; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(name, safe='')}",
        "X-Content-Type-Options": "nosniff", "Cache-Control": "private, max-age=3600",
        "Content-Security-Policy": "default-src 'none'; sandbox"})


@router.post("/conversations/{conv_id}/send-template")
def conversation_template(conv_id: str, body: SendTemplateIn, ctx: AppCtx, db: DB):
    hit_key(f"wa_reply:{ctx.user.id}", 120, 60)
    c = messaging._conv(db, ctx, conv_id)
    if not c.contact_id:
        raise ValidationFailed("This conversation isn't linked to a contact.", code="NO_CONTACT")
    m = messaging.send_template(db, ctx, contact_id=c.contact_id, template_id=body.template_id,
                                variables=body.variables)
    db.commit()
    return messaging.message_out(m)


@router.post("/conversations/{conv_id}/status")
def set_status(conv_id: str, body: StatusIn, ctx: AppCtx, db: DB):
    c = messaging.set_status(db, ctx, conv_id, body.status)
    db.commit()
    return messaging.conversation_out(db, c)


@router.post("/conversations/{conv_id}/assign")
def assign(conv_id: str, body: AssignIn, ctx: AppCtx, db: DB):
    if body.user_id:
        from app.services.crm.common import team

        if body.user_id not in team(db, ctx.organization_id, ctx.application_id):
            raise NotFound("Team member not found")
    c = messaging.assign(db, ctx, conv_id, body.user_id)
    db.commit()
    return messaging.conversation_out(db, c)


@router.post("/send-template")
def contact_template(body: ContactSendIn, ctx: AppCtx, db: DB):
    """Send an approved template to one contact (from the contact's page)."""
    hit_key(f"wa_reply:{ctx.user.id}", 120, 60)
    m = messaging.send_template(db, ctx, contact_id=body.contact_id, template_id=body.template_id,
                                variables=body.variables)
    db.commit()
    return {**messaging.message_out(m), "conversation_id": m.conversation_id}


# ------------------------------------------------------------------ campaigns (Pro)


@router.get("/campaigns")
def list_campaigns(ctx: AppCtx, db: DB, status_: str | None = Query(None, alias="status", max_length=20),
                   limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0)):
    return campaigns.list_campaigns(db, ctx, status_, limit, offset)


@router.post("/campaigns", status_code=status.HTTP_201_CREATED)
def create_campaign(body: CampaignIn, ctx: AppCtx, db: DB):
    c = campaigns.create(db, ctx, body.model_dump(exclude_none=True))
    db.commit()
    return campaigns.get(db, ctx, c.id)


@router.post("/campaigns/estimate")
def estimate(body: EstimateIn, ctx: AppCtx, db: DB):
    ctx.require(Perm.WHATSAPP_READ)
    accounts.require_enabled()
    est = campaigns.estimate(db, ctx, body.audience)
    t = templates.get(db, ctx, body.template_id) if body.template_id else None
    return {**est, "cost": campaigns.cost(db, ctx.organization_id, est["eligible"], t.category if t else None)}


@router.get("/campaigns/{campaign_id}")
def get_campaign(campaign_id: str, ctx: AppCtx, db: DB):
    return campaigns.get(db, ctx, campaign_id)


@router.patch("/campaigns/{campaign_id}")
def update_campaign(campaign_id: str, body: CampaignIn, ctx: AppCtx, db: DB):
    campaigns.update_campaign(db, ctx, campaign_id, body.model_dump(exclude_unset=True))
    db.commit()
    return campaigns.get(db, ctx, campaign_id)


@router.delete("/campaigns/{campaign_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_campaign(campaign_id: str, ctx: AppCtx, db: DB):
    campaigns.delete(db, ctx, campaign_id)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/campaigns/{campaign_id}/send")
def send_campaign(campaign_id: str, ctx: AppCtx, db: DB):
    hit_key(f"wa_launch:{ctx.application_id}", 30, 3600)
    campaigns.send_now(db, ctx, campaign_id)
    return campaigns.get(db, ctx, campaign_id)


@router.post("/campaigns/{campaign_id}/schedule")
def schedule_campaign(campaign_id: str, body: ScheduleIn, ctx: AppCtx, db: DB):
    campaigns.schedule(db, ctx, campaign_id, body.scheduled_at, body.timezone)
    db.commit()
    return campaigns.get(db, ctx, campaign_id)


@router.post("/campaigns/{campaign_id}/{action}")
def campaign_action(campaign_id: str, action: Literal["unschedule", "pause", "resume", "cancel"], ctx: AppCtx,
                    db: DB):
    getattr(campaigns, action)(db, ctx, campaign_id)
    db.commit()
    return campaigns.get(db, ctx, campaign_id)


@router.get("/campaigns/{campaign_id}/recipients")
def campaign_recipients(campaign_id: str, ctx: AppCtx, db: DB,
                        status_: str | None = Query(None, alias="status", max_length=20),
                        limit: int = Query(100, ge=1, le=500), offset: int = Query(0, ge=0)):
    return campaigns.recipients(db, ctx, campaign_id, status_, limit, offset)


# ------------------------------------------------------------------ test mode


def _test_account(db, ctx):
    if settings.whatsapp_live:
        raise ValidationFailed("Test tools are off on a server that sends real WhatsApp messages.",
                               code="NOT_TEST_NUMBER")
    hit_key(f"wa_test:{ctx.application_id}", 120, 3600)
    a = accounts.connected(db, ctx)
    if not a.simulated:
        raise ValidationFailed("Only available on a test number.", code="NOT_TEST_NUMBER")
    return a


@router.post("/test/inbound")
def simulate_inbound(body: SimulateInboundIn, ctx: AppCtx, db: DB):
    """Pretend someone wrote to the test number (runs the same code as Meta's webhook)."""
    accounts.require_enabled()
    ctx.require(Perm.WHATSAPP_REPLY)
    a = _test_account(db, ctx)
    wa_id = messaging.wa_id_for(body.phone)
    if not wa_id:
        raise ValidationFailed("Enter a phone number with country code", code="INVALID_PHONE")
    payload = {"entry": [{"id": a.waba_id, "changes": [{"field": "messages", "value": {
        "metadata": {"phone_number_id": a.phone_number_id},
        "contacts": [{"wa_id": wa_id, "profile": {"name": body.name or ""}}],
        "messages": [{"id": f"wamid.sim-in-{uuid.uuid4().hex}", "from": wa_id, "type": "text",
                      "text": {"body": body.text}}]}}]}]}
    webhooks.apply_payload(db, payload)
    db.commit()
    conv = messaging.list_conversations(db, ctx, "all", wa_id, 1)["items"]
    return {"conversation_id": conv[0]["id"] if conv else None}


@router.post("/test/receipts")
def simulate_receipts(ctx: AppCtx, db: DB, status_: Literal["delivered", "read"] = Query("read", alias="status")):
    """Mark the test number's sent messages as delivered (or read), as Meta's receipts would."""
    from sqlalchemy import select

    from app.models.whatsapp import WaMessage

    accounts.require_enabled()
    ctx.require(Perm.WHATSAPP_REPLY)
    a = _test_account(db, ctx)
    n = 0
    for m in db.scalars(select(WaMessage).where(WaMessage.application_id == ctx.application_id,
                                                WaMessage.direction == "out",
                                                WaMessage.status.in_(("sent", "delivered"))).limit(1000)):
        if messaging.handle_status(db, a, {"id": m.provider_message_id, "status": status_}):
            n += 1
    db.commit()
    return {"updated": n}


@router.get("/test/outbox")
def outbox(ctx: AppCtx, db: DB, limit: int = Query(50, ge=1, le=200)):
    accounts.require_enabled()
    ctx.require(Perm.WHATSAPP_READ)
    from sqlalchemy import select

    from app.models.whatsapp import WaMessage

    _test_account(db, ctx)
    # The outbox file is shared by every test number on this server: show only this application's messages.
    items = meta.read_outbox(1000)
    ours = set(db.scalars(select(WaMessage.provider_message_id).where(
        WaMessage.application_id == ctx.application_id,
        WaMessage.provider_message_id.in_([str(m.get("id")) for m in items]))))
    return {"items": [m for m in items if m.get("id") in ours][:limit]}


# ------------------------------------------------------------------ public: Meta


@public.get("/integrations/whatsapp/callback", include_in_schema=False)
def signup_callback(request: Request, db: DB, code: str | None = Query(None, max_length=2000),
                    state: str | None = Query(None, max_length=2000),
                    error: str | None = Query(None, max_length=200)):
    # A sign-up started on an agency's address is forwarded there to finish (services/agency/oauth_hop.py).
    if hop := oauth_hop.forward(request, state, code=code, error=error):
        return oauth_hop.forward_response(hop)
    url = accounts.callback(db, code=code, state=state, error=error,
                            browser_secret=request.cookies.get(accounts.BROWSER_COOKIE))
    resp = RedirectResponse(url, status_code=302)
    resp.delete_cookie(accounts.BROWSER_COOKIE, path=accounts.cookie_path(), secure=settings.COOKIE_SECURE,
                       httponly=True, samesite="lax")
    return resp


@public.get("/integrations/whatsapp/finish", include_in_schema=False)
def signup_finish(request: Request, db: DB, t: str = Query(..., max_length=6000)):
    """Finish a WhatsApp sign-up started on an agency's own address."""
    return oauth_hop.finish_response(request, t, cookie=accounts.BROWSER_COOKIE, cookie_path=accounts.cookie_path(),
                                     run=lambda h, browser: accounts.callback(
                                         db, code=h["code"], state=h["state"], error=h["error"],
                                         browser_secret=browser))


@public.get("/public/meta/webhook", include_in_schema=False)
def meta_verify(mode: str | None = Query(None, alias="hub.mode", max_length=20),
                token: str | None = Query(None, alias="hub.verify_token", max_length=200),
                challenge: str | None = Query(None, alias="hub.challenge", max_length=200)):
    out = webhooks.verify_challenge(mode, token, challenge)
    if out is None:
        return PlainTextResponse("Forbidden", status_code=403)
    return PlainTextResponse(out)


@public.post("/public/meta/webhook", include_in_schema=False)
async def meta_webhook(request: Request, db: DB):
    limit = 1_000_000
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > limit:
        return PlainTextResponse("Too large", status_code=413)
    chunks, size = [], 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > limit:
            return PlainTextResponse("Too large", status_code=413)
        chunks.append(chunk)
    body = b"".join(chunks)
    if not webhooks.signature_ok(body, request.headers.get("x-hub-signature-256")):
        return PlainTextResponse("Bad signature", status_code=401)
    try:
        payload = json.loads(body)
    except ValueError:
        return PlainTextResponse("Bad JSON", status_code=400)
    if not isinstance(payload, dict):
        return PlainTextResponse("Bad JSON", status_code=400)
    webhooks.store(db, body, payload)
    return PlainTextResponse("OK")
