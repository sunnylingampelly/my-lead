"""Inbound email webhooks: replies to email we sent, delivered by the mail service that receives
INBOUND_EMAIL_DOMAIN (see docs/SERVER_SETUP.md). Each email is stored first, then classified and matched in the
worker (services/inbox/inbound.py), so a slow step never makes the provider retry.

* POST /webhooks/email/inbound          generic JSON ({"raw": "<RFC 822>"} or parsed fields); header
                                        X-Inbound-Secret: <INBOUND_EMAIL_WEBHOOK_SECRET>, or X-Signature: hex
                                        HMAC-SHA256 of the body with that secret.
* POST /webhooks/email/inbound/ses      Amazon SES receipt rule -> SNS topic (signature verified like SES events).
* POST /webhooks/email/inbound/brevo    Brevo inbound parsing, ?token=<INBOUND_EMAIL_WEBHOOK_SECRET>.
"""
import hashlib
import hmac
import json

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app.api.deps import DB
from app.core.config import settings
from app.core.errors import Unauthorized
from app.services.inbox import inbound, parsing

router = APIRouter(tags=["Inbound email"])
MAX_BODY = 12 * 1024 * 1024


def _not_configured() -> JSONResponse | None:
    if not settings.INBOUND_EMAIL_WEBHOOK_SECRET:
        return JSONResponse({"error": "inbound email is not configured"}, status_code=503)
    return None


def _json(body: bytes):
    try:
        return json.loads(body)
    except ValueError:
        return None


def _accept(db, provider: str, event_id: str, parsed: parsing.Parsed, raw: str | None) -> bool:
    row = inbound.store(db, provider, event_id, parsed, raw)
    if row is not None:
        inbound.queue(row.id)
    return row is not None


@router.post("/webhooks/email/inbound", include_in_schema=False)
async def generic_inbound(request: Request, db: DB):
    if (resp := _not_configured()) is not None:
        return resp
    body = await request.body()
    if len(body) > MAX_BODY:
        return JSONResponse({"error": "too large"}, status_code=413)
    secret = settings.INBOUND_EMAIL_WEBHOOK_SECRET or ""
    given = request.headers.get("x-inbound-secret", "")
    signature = request.headers.get("x-signature", "")
    expected = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    if not ((given and hmac.compare_digest(given, secret)) or (signature and hmac.compare_digest(signature, expected))):
        raise Unauthorized("Invalid secret", code="INVALID_SIGNATURE")
    payload = _json(body)
    if not isinstance(payload, dict):
        return JSONResponse({"error": "invalid json"}, status_code=400)
    p = parsing.from_generic(payload)
    stored = _accept(db, "generic", str(payload.get("id") or p.message_id or hashlib.sha256(body).hexdigest()), p,
                     str(payload["raw"]) if payload.get("raw") else body.decode("utf-8", "replace"))
    return {"received": True, "duplicate": not stored}


@router.post("/webhooks/email/inbound/ses", include_in_schema=False)
async def ses_inbound(request: Request, db: DB):
    from app.providers.email.webhooks import WebhookError, verify_sns

    msg = _json(await request.body())
    if not isinstance(msg, dict):
        return JSONResponse({"error": "invalid json"}, status_code=400)
    if settings.SES_VERIFY_SNS_SIGNATURES:
        try:
            verify_sns(msg)
        except WebhookError:
            raise Unauthorized("Invalid signature", code="INVALID_SIGNATURE") from None
    if settings.INBOUND_EMAIL_SNS_TOPIC_ARN and msg.get("TopicArn") != settings.INBOUND_EMAIL_SNS_TOPIC_ARN:
        raise Unauthorized("Unexpected topic", code="INVALID_SIGNATURE")
    if msg.get("Type") == "SubscriptionConfirmation":
        import httpx

        url = msg.get("SubscribeURL", "")
        if url.startswith("https://sns.") and ".amazonaws.com/" in url:
            httpx.get(url, timeout=10)
        return {"confirmed": True}
    note = _json((msg.get("Message") or "").encode())
    p = parsing.from_ses(note) if isinstance(note, dict) else None
    if p is None:
        return {"received": True, "ignored": True}
    mail = note.get("mail") or {}
    stored = _accept(db, "ses", str(mail.get("messageId") or msg.get("MessageId") or ""), p,
                     note.get("content") or msg.get("Message"))
    return {"received": True, "duplicate": not stored}


@router.post("/webhooks/email/inbound/brevo", include_in_schema=False)
async def brevo_inbound(request: Request, db: DB, token: str = ""):
    if (resp := _not_configured()) is not None:
        return resp
    if not hmac.compare_digest(token, settings.INBOUND_EMAIL_WEBHOOK_SECRET or ""):
        raise Unauthorized("Invalid token", code="INVALID_SIGNATURE")
    payload = _json(await request.body())
    items = payload.get("items") if isinstance(payload, dict) else payload if isinstance(payload, list) else None
    if not isinstance(items, list):
        return JSONResponse({"error": "invalid json"}, status_code=400)
    stored = 0
    for item in items[:50]:
        if not isinstance(item, dict):
            continue
        p = parsing.from_brevo(item)
        uuid_ = item.get("Uuid")
        eid = (uuid_[0] if isinstance(uuid_, list) and uuid_ else uuid_) or item.get("MessageId") or p.message_id
        stored += _accept(db, "brevo", str(eid or ""), p, json.dumps(item)[:inbound.MAX_RAW])
    return {"received": True, "stored": stored}
