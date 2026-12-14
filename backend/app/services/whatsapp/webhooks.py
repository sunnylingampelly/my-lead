"""Meta's webhook for WhatsApp: verify, store once, process in the background.

Meta POSTs `{"object": "whatsapp_business_account", "entry": [{"id": <WABA id>, "changes": [{"field", "value"}]}]}`
signed with the app secret (X-Hub-Signature-256). Each POST is stored as one WebhookEvent (deduplicated on the body's
hash) and processed by a Celery task:
* field "messages": value.messages (people writing in) -> messaging.handle_inbound; value.statuses (delivery
  receipts) -> messaging.handle_status. The account is found by value.metadata.phone_number_id.
* field "message_template_status_update": approved / rejected / paused -> templates.apply_status.
* field "phone_number_quality_update": the number's quality rating and messaging limit.
* field "account_update": a ban or restriction on the business account, shown as the account's last_error.
* field "leadgen" (object "page"): a new Facebook / Instagram lead ad lead -> lead_sources.facebook.handle_webhook.
* entry.messaging (object "page" = Messenger, "instagram" = Instagram DMs): messages, echoes, delivery and read
  receipts -> social.messaging.handle_event."""
import hashlib
import hmac

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.models.email import WebhookEvent
from app.models.whatsapp import WaAccount
from app.utils.time import utcnow

log = get_logger(__name__)
PROVIDER = "meta"


def verify_challenge(mode: str | None, token: str | None, challenge: str | None) -> str | None:
    """Meta's GET when the webhook is set up. Returns the challenge to echo, or None to refuse."""
    expected = settings.META_WEBHOOK_VERIFY_TOKEN or ""
    if mode == "subscribe" and expected and token and challenge and \
            hmac.compare_digest(token.encode("utf-8", "replace"), expected.encode()):
        return challenge
    return None


def signature_ok(body: bytes, header: str | None) -> bool:
    secret = settings.META_APP_SECRET or ""
    if not secret or not header or not header.startswith("sha256="):
        return False
    digest = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(header.removeprefix("sha256=").encode("utf-8", "replace"), digest.encode())


def store(db: Session, body: bytes, payload: dict) -> str | None:
    """Store a verified POST once and queue it. Returns the event id, or None for a duplicate."""
    event_id = hashlib.sha256(body).hexdigest()
    if db.scalar(select(WebhookEvent.id).where(WebhookEvent.provider == PROVIDER, WebhookEvent.event_id == event_id)):
        return None
    fields = sorted({str(ch.get("field") or "") for e in payload.get("entry") or [] for ch in e.get("changes") or []}
                    | {"messaging" for e in payload.get("entry") or [] if e.get("messaging")})
    w = WebhookEvent(provider=PROVIDER, channel="whatsapp", event_id=event_id, event_type=",".join(fields)[:60] or None,
                     payload=payload, signature_valid=True)
    db.add(w)
    db.commit()
    from app.tasks.whatsapp import process_meta_webhook
    from app.workers.dispatch import dispatch

    dispatch(process_meta_webhook, w.id)
    return w.id


def _account(db: Session, phone_number_id: str | None) -> WaAccount | None:
    """Messages are routed only by the number they were sent to: one business account can hold several businesses'
    numbers (agencies), so the business account id alone never decides whose inbox a message lands in."""
    if not phone_number_id:
        return None
    return db.scalar(select(WaAccount).where(WaAccount.phone_number_id == str(phone_number_id),
                                             WaAccount.status == "connected").order_by(WaAccount.created_at).limit(1))


def apply_payload(db: Session, payload: dict) -> int:
    """Apply everything in one webhook body. Returns how many items changed something."""
    from app.services.whatsapp import messaging, templates

    applied = 0
    obj = str(payload.get("object") or "")
    for entry in payload.get("entry") or []:
        waba_id = str(entry.get("id") or "") or None
        if entry.get("messaging") and obj in ("page", "instagram"):
            from app.services.social import messaging as social

            for ev in entry.get("messaging") or []:
                if isinstance(ev, dict) and social.handle_event(db, obj, waba_id or "", ev) is not None:
                    applied += 1
        for change in entry.get("changes") or []:
            field, value = change.get("field"), change.get("value") or {}
            if field == "leadgen":
                from app.services.lead_sources import facebook

                applied += facebook.handle_webhook(db, {**value, "page_id": value.get("page_id") or waba_id})
                continue
            if field == "messages":
                a = _account(db, (value.get("metadata") or {}).get("phone_number_id"))
                if a is None:
                    continue
                names = {str(c.get("wa_id")): (c.get("profile") or {}).get("name")
                         for c in value.get("contacts") or []}
                for msg in value.get("messages") or []:
                    if messaging.handle_inbound(db, a, msg, names.get(str(msg.get("from")))) is not None:
                        applied += 1
                for st in value.get("statuses") or []:
                    if messaging.handle_status(db, a, st) is not None:
                        applied += 1
            elif field == "message_template_status_update":
                tid = value.get("message_template_id")
                applied += templates.apply_status(db, str(tid) if tid else None, value.get("message_template_name"),
                                                  value.get("message_template_language"), value.get("event") or "",
                                                  value.get("reason"), waba_id)
            elif field == "template_category_update":
                tid = value.get("message_template_id")
                applied += templates.apply_category(db, str(tid) if tid else None,
                                                    value.get("new_category") or value.get("category"), waba_id)
            elif field == "phone_number_quality_update":
                for a in db.scalars(select(WaAccount).where(WaAccount.waba_id == waba_id)) if waba_id else []:
                    if value.get("current_limit"):
                        a.messaging_limit = str(value["current_limit"])[:40]
                    event = str(value.get("event") or "")
                    a.quality_rating = {"FLAGGED": "RED", "UNFLAGGED": "GREEN", "DOWNGRADE": "YELLOW",
                                        "UPGRADE": "GREEN"}.get(event, a.quality_rating)
                    applied += 1
            elif field == "account_update":
                event = str(value.get("event") or "")
                for a in db.scalars(select(WaAccount).where(WaAccount.waba_id == waba_id)) if waba_id else []:
                    if event in ("DISABLED_UPDATE", "ACCOUNT_VIOLATION", "ACCOUNT_RESTRICTION"):
                        a.last_error = f"Meta: {event.replace('_', ' ').lower()}"[:500]
                    elif event in ("VERIFIED_ACCOUNT", "ACCOUNT_RESTORED"):
                        a.last_error = None
                    applied += 1
        db.flush()
    return applied


def process(webhook_event_id: str) -> str:
    with SessionLocal() as db:
        w = db.get(WebhookEvent, webhook_event_id)
        if w is None or w.status in ("processed", "ignored"):
            return w.status if w else "missing"
        try:
            applied = apply_payload(db, w.payload or {})
        except Exception as exc:  # noqa: BLE001 - keep the event for a retry from the admin page
            db.rollback()
            log.exception("meta_webhook_failed", webhook_event_id=webhook_event_id)
            w = db.get(WebhookEvent, webhook_event_id)
            w.status, w.error, w.processed_at = "failed", type(exc).__name__[:500], utcnow()
            db.commit()
            return "failed"
        w.status = "processed" if applied else "ignored"
        w.error = None if applied else "No matching account, message or template"
        w.processed_at = utcnow()
        db.commit()
        return w.status
