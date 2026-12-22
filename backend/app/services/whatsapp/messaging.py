"""WhatsApp conversations: messages in (Meta webhook), replies and template sends out, delivery receipts, opt-outs
and Lead Orbit's per-message fee.

* A message in finds the contact by number (creating a lead if it's someone new), opens or updates the conversation
  and starts Meta's 24-hour customer-service window, in which free-form replies are allowed (and free of our fee).
  STOP / UNSUBSCRIBE turns WhatsApp marketing off for that person; START turns it back on.
* Outside the window only an approved template can be sent. Marketing templates need the person's WhatsApp opt-in;
  utility templates (updates about something they asked for) don't.
* Each template message is charged Lead Orbit's small fee from the wallet (WHATSAPP_FEE; the customer pays Meta for
  the message directly). Bulk campaigns hold and settle like other campaigns (services/whatsapp/campaigns.py).
* Delivery receipts from Meta move a message through sent -> delivered -> read (never backwards), or to failed."""
from datetime import timedelta
from decimal import Decimal

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import NotFound, ValidationFailed
from app.core.logging import get_logger
from app.core.permissions import Perm
from app.models import Contact, User
from app.models.whatsapp import WaAccount, WaConversation, WaMessage
from app.providers.whatsapp import client as meta
from app.services.whatsapp import accounts, templates
from app.utils.time import utcnow

log = get_logger(__name__)
WINDOW = timedelta(hours=24)
STOP_WORDS = {"stop", "unsubscribe", "stop all", "cancel", "opt out", "optout", "band karo"}
START_WORDS = {"start", "subscribe", "unstop", "opt in", "optin"}
STATUS_ORDER = {"queued": 0, "sending": 1, "sent": 2, "delivered": 3, "read": 4}


def wa_id_for(phone: str | None) -> str | None:
    digits = "".join(ch for ch in (phone or "") if ch.isdigit())
    return digits or None


def window_open(conv: WaConversation | None, now=None) -> bool:
    return bool(conv and conv.last_inbound_at and conv.last_inbound_at > (now or utcnow()) - WINDOW)


# ------------------------------------------------------------------ fee


def fee_for(db: Session, organization_id: str, category: str | None) -> tuple[Decimal, str]:
    from app.services.billing import wallet as wl

    w = wl.get_wallet(db, organization_id)
    table = settings.WHATSAPP_FEE.get(w.currency) or settings.WHATSAPP_FEE["USD"]
    return wl.dec(Decimal(str(table.get((category or "service").lower(), 0)))), w.currency


def _charge_one(db: Session, m: WaMessage) -> None:
    """A 1:1 template message: charge the fee now (campaign messages settle with their campaign)."""
    from app.services.billing import wallet as wl

    if not m.fee or m.campaign_id:
        return
    w = wl.get_wallet(db, m.organization_id)
    wl.post(db, w, "usage", -m.fee, description=f"WhatsApp message ({m.category})", idempotency_key=f"wa:{m.id}",
            application_id=m.application_id, channel="whatsapp", reference_type="wa_message", reference_id=m.id,
            meta={"category": m.category})


def _refund(db: Session, m: WaMessage) -> None:
    """A message Meta accepted but then couldn't deliver: its fee comes back. 1:1 sends were charged at once;
    campaign messages may already be in a settlement, so the settled amount is reduced by what is credited."""
    from app.models.billing import UsageSettlement
    from app.models.whatsapp import WaCampaign
    from app.services.billing import wallet as wl

    fee = wl.dec(m.fee or 0)
    m.fee = Decimal(0)
    if fee <= 0:
        return
    w = wl.get_wallet(db, m.organization_id)
    amount = fee
    if m.campaign_id:
        s = db.scalar(select(UsageSettlement).where(UsageSettlement.channel == "whatsapp",
                                                    UsageSettlement.campaign_id == m.campaign_id))
        if s is None or wl.dec(s.charged) <= 0:
            return  # not charged yet: the next settlement uses the zeroed fee
        camp = db.get(WaCampaign, m.campaign_id)
        mult = wl._multiplier(db, m.organization_id, "whatsapp")
        amount = min(wl.dec(wl.convert(fee, (camp.currency if camp else None) or w.currency, w.currency) * mult),
                     wl.dec(s.charged))
        s.charged = wl.dec(s.charged) - amount
    if amount > 0:
        wl.post(db, w, "usage", amount, description="WhatsApp message not delivered: fee returned",
                idempotency_key=f"wa-refund:{m.id}", application_id=m.application_id, channel="whatsapp",
                reference_type="wa_message", reference_id=m.id, meta={"refund": True})


# ------------------------------------------------------------------ output


def conversation_out(db: Session, c: WaConversation, contact: Contact | None = None, users: dict | None = None) -> dict:
    contact = contact if contact is not None else (db.get(Contact, c.contact_id) if c.contact_id else None)
    who = (users or {}).get(c.assignee_id) if users else (db.get(User, c.assignee_id) if c.assignee_id else None)
    return {"id": c.id, "wa_id": c.wa_id, "phone": f"+{c.wa_id}", "profile_name": c.profile_name,
            "contact": {"id": contact.id, "name": contact.full_name or contact.phone or c.profile_name,
                        "whatsapp_consent": contact.whatsapp_consent,
                        "opted_out": contact.whatsapp_unsubscribed_at is not None} if contact else None,
            "status": c.status, "assignee": {"id": who.id, "name": who.full_name or who.email} if who else None,
            "preview": c.preview, "unread": c.unread, "last_message_at": c.last_message_at,
            "window_open": window_open(c), "window_closes_at": (c.last_inbound_at + WINDOW) if c.last_inbound_at else None}


def message_out(m: WaMessage, users: dict | None = None) -> dict:
    author = (users or {}).get(m.author_id)
    media = None
    if m.media:
        media = {"filename": m.media.get("filename"), "mime_type": m.media.get("mime_type"), "size": m.media.get("size"),
                 "available": bool(m.media.get("storage_key") or m.media.get("id")),
                 # A template's file header: image, video or document (other messages use their own kind).
                 "kind": m.media.get("kind")}
        if m.kind == "location":
            media = {k: m.media.get(k) for k in ("name", "address", "latitude", "longitude")}
    return {"id": m.id, "direction": m.direction, "kind": m.kind, "body": m.body, "media": media,
            "status": m.status, "error": m.error_message, "category": m.category, "fee": float(m.fee or 0),
            "template_id": m.template_id, "campaign_id": m.campaign_id, "created_at": m.created_at,
            "author": {"id": author.id, "name": author.full_name or author.email} if author else None}


def _conv(db: Session, ctx, conv_id: str) -> WaConversation:
    c = db.get(WaConversation, conv_id)
    if c is None or c.application_id != ctx.application_id:
        raise NotFound("Conversation not found")
    return c


def list_conversations(db: Session, ctx, f: str = "open", q: str | None = None, limit: int = 50,
                       offset: int = 0) -> dict:
    accounts.require_enabled()
    ctx.require(Perm.WHATSAPP_READ)
    base = select(WaConversation).where(WaConversation.application_id == ctx.application_id)
    if f == "open":
        base = base.where(WaConversation.status == "open")
    elif f == "closed":
        base = base.where(WaConversation.status == "closed")
    elif f == "mine":
        base = base.where(WaConversation.assignee_id == ctx.user.id, WaConversation.status == "open")
    elif f == "unread":
        base = base.where(WaConversation.unread > 0)
    if q and q.strip():
        like = f"%{q.strip()}%"
        base = base.outerjoin(Contact, Contact.id == WaConversation.contact_id).where(or_(
            WaConversation.profile_name.ilike(like), WaConversation.wa_id.ilike(f"%{wa_id_for(q) or q.strip()}%"),
            Contact.first_name.ilike(like), Contact.last_name.ilike(like)))
    total = db.scalar(select(func.count()).select_from(base.subquery())) or 0
    rows = list(db.scalars(base.order_by(WaConversation.last_message_at.desc()).limit(max(1, min(limit, 200)))
                           .offset(max(0, offset))))
    contacts = {c.id: c for c in db.scalars(select(Contact).where(Contact.id.in_([r.contact_id for r in rows
                                                                                     if r.contact_id])))}
    users = {u.id: u for u in db.scalars(select(User).where(User.id.in_([r.assignee_id for r in rows
                                                                         if r.assignee_id])))}
    unread = db.scalar(select(func.count()).where(WaConversation.application_id == ctx.application_id,
                                                  WaConversation.unread > 0)) or 0
    return {"items": [conversation_out(db, r, contacts.get(r.contact_id), users) for r in rows], "total": total,
            "unread": unread}


def conversation(db: Session, ctx, conv_id: str) -> dict:
    accounts.require_enabled()
    ctx.require(Perm.WHATSAPP_READ)
    c = _conv(db, ctx, conv_id)
    msgs = list(db.scalars(select(WaMessage).where(WaMessage.conversation_id == c.id)
                           .order_by(WaMessage.created_at.desc()).limit(300)))[::-1]
    users = {u.id: u for u in db.scalars(select(User).where(User.id.in_([m.author_id for m in msgs if m.author_id])))}
    if c.unread:
        c.unread = 0
    return {**conversation_out(db, c), "messages": [message_out(m, users) for m in msgs]}


def set_status(db: Session, ctx, conv_id: str, status: str) -> WaConversation:
    accounts.require_enabled()
    ctx.require(Perm.WHATSAPP_REPLY)
    c = _conv(db, ctx, conv_id)
    if status not in ("open", "closed"):
        raise ValidationFailed("Unknown status", code="INVALID_STATUS")
    c.status = status
    return c


def assign(db: Session, ctx, conv_id: str, user_id: str | None) -> WaConversation:
    accounts.require_enabled()
    ctx.require(Perm.WHATSAPP_REPLY)
    c = _conv(db, ctx, conv_id)
    c.assignee_id = user_id or None
    return c


# ------------------------------------------------------------------ sending


def _ensure_conversation(db: Session, a: WaAccount, contact: Contact) -> WaConversation:
    wa_id = wa_id_for(contact.phone)
    if not wa_id:
        raise ValidationFailed("This contact has no phone number.", code="NO_PHONE")
    c = db.scalar(select(WaConversation).where(WaConversation.application_id == a.application_id,
                                               WaConversation.wa_id == wa_id))
    if c is None:
        c = WaConversation(organization_id=a.organization_id, application_id=a.application_id, account_id=a.id,
                           contact_id=contact.id, wa_id=wa_id, status="open")
        db.add(c)
        db.flush()
    elif c.contact_id is None:
        c.contact_id = contact.id
    return c


def _deliver(db: Session, a: WaAccount, m: WaMessage, payload: dict) -> WaMessage:
    """Send one message. The row is committed as "sending" first, so if anything fails after Meta accepts it the
    message is still on record (and, with an idempotency key, never sent again); one left in "sending" by a crash
    is marked failed by sweep_stale(), never re-sent."""
    m.status, m.claimed_at = "sending", utcnow()
    db.flush()
    db.commit()
    res = meta.for_account(a).send(m.to_wa_id or "", payload)
    m.attempts += 1
    if res.accepted:
        m.status, m.provider_message_id, m.sent_at = "sent", res.provider_message_id, utcnow()
    else:
        m.status, m.error_code, m.error_message, m.failed_at = "failed", res.error_code, res.error_message, utcnow()
    return m


def _touch(conv: WaConversation, preview: str) -> None:
    conv.last_message_at = utcnow()
    conv.preview = preview[:200]


def reply(db: Session, ctx, conv_id: str, text: str) -> WaMessage:
    """A free-form reply, only inside the 24-hour window (free of our fee)."""
    accounts.require_enabled()
    ctx.require(Perm.WHATSAPP_REPLY)
    c = _conv(db, ctx, conv_id)
    a = accounts.connected(db, ctx)
    body = (text or "").strip()
    if not body:
        raise ValidationFailed("Write a message", code="EMPTY_MESSAGE")
    if not window_open(c):
        raise ValidationFailed("More than 24 hours since they last wrote, so WhatsApp only allows a template now.",
                               code="WINDOW_CLOSED")
    m = WaMessage(organization_id=a.organization_id, application_id=a.application_id, conversation_id=c.id,
                  contact_id=c.contact_id, to_wa_id=c.wa_id, direction="out", kind="text", body=body[:4096],
                  category="service", status="queued", author_id=ctx.user.id, created_at=utcnow())
    db.add(m)
    db.flush()
    _deliver(db, a, m, {"type": "text", "text": {"body": m.body, "preview_url": True}})
    _touch(c, f"You: {body}")
    if c.status == "closed":
        c.status = "open"
    return m


def send_template(db: Session, ctx, *, contact_id: str, template_id: str, variables: dict | None = None,
                  author_id: str | None = None, idempotency_key: str | None = None) -> WaMessage:
    """One approved template to one contact (from the inbox, a contact's page or an automation step). With an
    idempotency key (automation: run + step), a second call returns the first message instead of sending again."""
    from app.services.billing import wallet as wl

    if idempotency_key:
        done = db.scalar(select(WaMessage).where(WaMessage.idempotency_key == idempotency_key))
        if done is not None:
            return done
    accounts.require_enabled()
    ctx.require(Perm.WHATSAPP_REPLY)
    a = accounts.connected(db, ctx)
    contact = db.get(Contact, contact_id)
    if contact is None or contact.application_id != ctx.application_id:
        raise NotFound("Contact not found")
    t = templates.get(db, ctx, template_id)
    if t.status != "approved":
        raise ValidationFailed("Only templates Meta has approved can be sent.", code="TEMPLATE_NOT_APPROVED")
    if contact.whatsapp_unsubscribed_at is not None:
        raise ValidationFailed("They asked not to get WhatsApp messages (replied STOP).", code="OPTED_OUT")
    if t.category == "MARKETING" and not contact.whatsapp_consent:
        raise ValidationFailed("Marketing messages need their WhatsApp opt-in first.", code="NO_WHATSAPP_OPT_IN")
    fee, _cur = fee_for(db, a.organization_id, t.category)
    if fee > 0:
        from app.services.agency import budgets

        budgets.require(db, a.organization_id, a.application_id, fee)
    if fee > 0 and wl.available(db, wl.get_wallet(db, a.organization_id)) < fee:
        raise ValidationFailed("Your wallet is too low to send this. Top up and try again.", code="INSUFFICIENT_FUNDS")
    try:
        header = templates.header_media(db, t, a, meta.for_account(a))
    except meta.MetaError as exc:
        raise ValidationFailed(f"WhatsApp didn't accept the template's header file: {exc}",
                               code="MEDIA_UPLOAD_FAILED") from exc
    c = _ensure_conversation(db, a, contact)
    values = templates.values_for(t, variables, contact)
    m = WaMessage(organization_id=a.organization_id, application_id=a.application_id, conversation_id=c.id,
                  contact_id=contact.id, to_wa_id=c.wa_id, direction="out", kind="template",
                  media=templates.message_media(header),
                  body=templates.render(t, values), template_id=t.id, template_vars=values,
                  category=t.category.lower(), fee=fee, status="queued",
                  author_id=author_id or (ctx.user.id if ctx.user else None),
                  idempotency_key=(idempotency_key or None) and idempotency_key[:100], created_at=utcnow())
    db.add(m)
    db.flush()
    _deliver(db, a, m, templates.send_payload(t, values, header))
    if m.status != "failed":
        _charge_one(db, m)
    else:
        m.fee = Decimal(0)
    _touch(c, f"You: {m.body}")
    return m


# ------------------------------------------------------------------ incoming (Meta webhook)


def _contact_for(db: Session, a: WaAccount, wa_id: str, profile_name: str | None) -> Contact | None:
    """The contact with this number, or a new lead. None when the plan's contact limit is full."""
    from app.services.audience import consent as consent_svc
    from app.services.audience import contacts as csvc
    from app.services.audience.normalize import identity_keys, normalize_contact
    from app.services.billing import plans
    from app.services.crm import leads as crm_leads
    from app.services.crm.common import system_ctx
    from app.utils.contact_normalize import InvalidValue

    ctx = system_ctx(db, a.organization_id, a.application_id)
    raw: dict = {"phone": f"+{wa_id}", "attributes": {}}
    if profile_name:
        raw["full_name"] = profile_name[:200]
    try:
        n = normalize_contact(raw, default_country=None, attr_defs=csvc.attr_defs(db, ctx), strict_attributes=False)
    except InvalidValue:
        return None
    rule = csvc.identity_rule(db, ctx)
    _, phone_key = identity_keys(rule, None, n.phone.e164 if n.phone else None)
    c = csvc._find_conflict(db, ctx, None, phone_key) if phone_key else None
    if c is None and n.phone:
        c = db.scalar(select(Contact).where(Contact.application_id == a.application_id, Contact.phone == n.phone.e164))
    if c is not None:
        return c
    try:
        plans.check_limit(db, a.organization_id, "contacts", plans.count_usage(db, a.organization_id, "contacts"))
    except ValidationFailed:
        log.warning("whatsapp_contact_limit", application_id=a.application_id)
        return None
    c = Contact(organization_id=a.organization_id, application_id=a.application_id, source="WhatsApp", attributes={})
    csvc.apply_normalized(c, n, rule, only_provided=False)
    c.source, c.lifecycle_stage = "WhatsApp", "lead"
    db.add(c)
    db.flush()
    consent_svc.record_activity(db, ctx, c.id, "created", "Contact created from a WhatsApp message", {"wa_id": wa_id})
    crm_leads.assign_contact_now(db, c)
    return c


def _keyword(db: Session, a: WaAccount, contact: Contact, text: str) -> str | None:
    from app.services.audience import consent as consent_svc
    from app.services.crm.common import system_ctx

    word = " ".join(text.lower().split())
    ctx = system_ctx(db, a.organization_id, a.application_id)
    if word in STOP_WORDS:
        consent_svc.revoke(db, ctx, contact, "whatsapp", method="keyword", source="WhatsApp reply")
        return "stop"
    if word in START_WORDS:
        if a.simulated:
            return "start_ignored"  # a test number can't create opt-in evidence (it could carry over to a real one)
        consent_svc.grant(db, ctx, contact, "whatsapp", method="keyword", source="WhatsApp reply",
                          evidence=f"Replied “{text.strip()[:40]}” on WhatsApp at {utcnow():%Y-%m-%d %H:%M UTC}")
        return "start"
    return None


def _inbound_body(msg: dict) -> tuple[str, str, dict | None]:
    kind = str(msg.get("type") or "text")
    if kind == "text":
        return kind, str((msg.get("text") or {}).get("body") or ""), None
    if kind == "button":
        return kind, str((msg.get("button") or {}).get("text") or ""), None
    if kind == "interactive":
        it = msg.get("interactive") or {}
        reply_ = it.get("button_reply") or it.get("list_reply") or {}
        return kind, str(reply_.get("title") or ""), None
    if kind in ("image", "video", "audio", "document", "sticker"):
        m = msg.get(kind) or {}
        return kind, str(m.get("caption") or f"[{kind}]"), {"id": m.get("id"), "mime_type": m.get("mime_type"),
                                                            "filename": m.get("filename")}
    if kind == "location":
        loc = msg.get("location") or {}
        return kind, f"Location: {loc.get('name') or ''} {loc.get('latitude')},{loc.get('longitude')}".strip(), loc
    if kind == "reaction":
        return kind, str((msg.get("reaction") or {}).get("emoji") or ""), None
    return "unsupported", f"[{kind} message]", None


def handle_inbound(db: Session, a: WaAccount, msg: dict, profile_name: str | None) -> WaMessage | None:
    """One message from a person. Idempotent on Meta's message id."""
    from app.services.crm.common import record_event, system_activity

    mid = str(msg.get("id") or "")
    if mid and db.scalar(select(WaMessage.id).where(WaMessage.application_id == a.application_id,
                                                    WaMessage.provider_message_id == mid, WaMessage.direction == "in")):
        return None
    wa_id = str(msg.get("from") or "")
    if not wa_id:
        return None
    contact = _contact_for(db, a, wa_id, profile_name)
    conv = db.scalar(select(WaConversation).where(WaConversation.application_id == a.application_id,
                                                  WaConversation.wa_id == wa_id))
    if conv is None:
        conv = WaConversation(organization_id=a.organization_id, application_id=a.application_id, account_id=a.id,
                              contact_id=contact.id if contact else None, wa_id=wa_id, status="open")
        db.add(conv)
        db.flush()
    kind, body, media = _inbound_body(msg)
    now = utcnow()
    m = WaMessage(organization_id=a.organization_id, application_id=a.application_id, conversation_id=conv.id,
                  contact_id=contact.id if contact else None, to_wa_id=None, direction="in", kind=kind,
                  body=body[:4096], media=media, provider_message_id=mid or None, status="received", created_at=now)
    db.add(m)
    conv.profile_name = profile_name or conv.profile_name
    conv.contact_id = conv.contact_id or (contact.id if contact else None)
    conv.last_inbound_at = conv.last_message_at = now
    conv.preview, conv.unread, conv.status = body[:200], conv.unread + 1, "open"
    keyword = _keyword(db, a, contact, body) if contact and kind in ("text", "button") else None
    if contact is not None:
        contact.last_activity_at = now
        system_activity(db, a.organization_id, a.application_id, f"WhatsApp message: {body[:120]}",
                        contact_id=contact.id, meta={"conversation_id": conv.id, "channel": "whatsapp"})
        record_event(db, a.organization_id, a.application_id, "whatsapp_received", contact_id=contact.id,
                     data={"conversation_id": conv.id, "keyword": keyword})
    db.flush()
    if mid:
        meta.for_account(a).mark_read(mid)
    _notify(db, a, conv, contact, body)
    return m


def _notify(db: Session, a: WaAccount, conv: WaConversation, contact: Contact | None, body: str) -> None:
    from app.services.notification_service import notify

    who = (contact.full_name if contact else None) or conv.profile_name or f"+{conv.wa_id}"
    targets = [conv.assignee_id] if conv.assignee_id else ([contact.owner_id] if contact and contact.owner_id else [])
    for uid in [t for t in targets if t]:
        notify(db, uid, type_="whatsapp_message", title=f"WhatsApp from {who}"[:160], body=body[:300],
               link=f"/apps/{a.application_id}/whatsapp?c={conv.id}", level="info",
               organization_id=a.organization_id, application_id=a.application_id)


def handle_status(db: Session, a: WaAccount, st: dict) -> WaMessage | None:
    """A delivery receipt: sent, delivered, read or failed (out-of-order safe)."""
    mid = str(st.get("id") or "")
    m = db.scalar(select(WaMessage).where(WaMessage.application_id == a.application_id,
                                          WaMessage.provider_message_id == mid, WaMessage.direction == "out")) \
        if mid else None
    if m is None:
        return None
    new = str(st.get("status") or "")
    now = utcnow()
    if new == "failed":
        err = (st.get("errors") or [{}])[0]
        if m.status not in ("delivered", "read"):
            m.status, m.failed_at = "failed", now
            m.error_code = str(err.get("code") or "")[:40] or None
            m.error_message = str((err.get("error_data") or {}).get("details") or err.get("title") or
                                  err.get("message") or "Failed")[:500]
            _refund(db, m)  # not charged for a message that never arrived
        return m
    if STATUS_ORDER.get(new, -1) > STATUS_ORDER.get(m.status, -1):
        m.status = new
    if new == "delivered":
        m.delivered_at = m.delivered_at or now
    if new == "read":
        m.read_at = m.read_at or now
        m.delivered_at = m.delivered_at or now
    return m


# ------------------------------------------------------------------ media (images, documents, video, audio)

MB = 1024 * 1024
# extension -> (WhatsApp message type, MIME type, largest size Meta accepts for it, capped at 16 MB here)
MEDIA_TYPES: dict[str, tuple[str, str, int]] = {
    "jpg": ("image", "image/jpeg", 5 * MB), "jpeg": ("image", "image/jpeg", 5 * MB), "png": ("image", "image/png", 5 * MB),
    "pdf": ("document", "application/pdf", 16 * MB), "txt": ("document", "text/plain", 16 * MB),
    "csv": ("document", "text/csv", 16 * MB),
    "doc": ("document", "application/msword", 16 * MB),
    "docx": ("document", "application/vnd.openxmlformats-officedocument.wordprocessingml.document", 16 * MB),
    "xls": ("document", "application/vnd.ms-excel", 16 * MB),
    "xlsx": ("document", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", 16 * MB),
    "ppt": ("document", "application/vnd.ms-powerpoint", 16 * MB),
    "pptx": ("document", "application/vnd.openxmlformats-officedocument.presentationml.presentation", 16 * MB),
    "mp4": ("video", "video/mp4", 16 * MB), "3gp": ("video", "video/3gpp", 16 * MB),
    "mp3": ("audio", "audio/mpeg", 16 * MB), "ogg": ("audio", "audio/ogg", 16 * MB), "aac": ("audio", "audio/aac", 16 * MB),
    "m4a": ("audio", "audio/mp4", 16 * MB), "amr": ("audio", "audio/amr", 16 * MB),
}
# The first bytes a real file of that kind starts with (a renamed .exe isn't sent as a "photo").
MAGIC: dict[str, tuple[bytes, ...]] = {"jpg": (b"\xff\xd8\xff",), "jpeg": (b"\xff\xd8\xff",), "png": (b"\x89PNG",),
                                       "pdf": (b"%PDF",), "docx": (b"PK",), "xlsx": (b"PK",), "pptx": (b"PK",)}


def _media_kind(filename: str, data: bytes) -> tuple[str, str, str]:
    name = (filename or "file").replace("\\", "/").split("/")[-1].strip()[:200] or "file"
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if ext not in MEDIA_TYPES:
        raise ValidationFailed("WhatsApp can send photos (JPG, PNG), PDFs, Office files, text files, MP4 videos and "
                               "audio files.", code="FILE_TYPE_NOT_ALLOWED")
    kind, mime, limit = MEDIA_TYPES[ext]
    if not data:
        raise ValidationFailed("The file is empty", code="EMPTY_FILE")
    if len(data) > limit:
        raise ValidationFailed(f"WhatsApp accepts {kind}s up to {limit // MB} MB", code="FILE_TOO_LARGE")
    if ext in MAGIC and not data.startswith(MAGIC[ext]):
        raise ValidationFailed("That file doesn't look like a real ." + ext + " file", code="FILE_TYPE_NOT_ALLOWED")
    return kind, mime, name


def send_media(db: Session, ctx, conv_id: str, filename: str, data: bytes, caption: str | None = None) -> WaMessage:
    """A photo, document, video or audio file as a reply (inside the 24-hour window, free of our fee). The file is
    kept in Lead Orbit's storage so it can be shown in the inbox later."""
    from app.integrations.storage import build_key, get_storage

    accounts.require_enabled()
    ctx.require(Perm.WHATSAPP_REPLY)
    c = _conv(db, ctx, conv_id)
    a = accounts.connected(db, ctx)
    if not window_open(c):
        raise ValidationFailed("More than 24 hours since they last wrote, so WhatsApp only allows a template now.",
                               code="WINDOW_CLOSED")
    kind, mime, name = _media_kind(filename, data)
    text = (caption or "").strip()[:1024] or None
    key = build_key(a.organization_id, a.application_id, "whatsapp", name.rsplit(".", 1)[-1])
    get_storage().put(key, data, mime)
    client = meta.for_account(a)
    try:
        media_id = client.upload_media(data, mime, name)
    except meta.MetaError as exc:
        raise ValidationFailed(f"WhatsApp didn't accept the file: {exc}", code="MEDIA_UPLOAD_FAILED") from exc
    m = WaMessage(organization_id=a.organization_id, application_id=a.application_id, conversation_id=c.id,
                  contact_id=c.contact_id, to_wa_id=c.wa_id, direction="out", kind=kind, body=text,
                  media={"id": media_id, "storage_key": key, "mime_type": mime, "filename": name, "size": len(data)},
                  category="service", status="queued", author_id=ctx.user.id, created_at=utcnow())
    db.add(m)
    db.flush()
    obj: dict = {"id": media_id}
    if text and kind != "audio":
        obj["caption"] = text
    if kind == "document":
        obj["filename"] = name
    _deliver(db, a, m, {"type": kind, kind: obj})
    _touch(c, f"You: {text or {'image': '📷 Photo', 'document': f'📄 {name}', 'video': '🎥 Video', 'audio': '🎵 Audio'}[kind]}")
    if c.status == "closed":
        c.status = "open"
    return m


def media_file(db: Session, ctx, message_id: str) -> tuple[bytes, str, str]:
    """(bytes, MIME type, file name) of a message's photo or file. A file someone sent is downloaded from Meta the
    first time it is opened (Meta keeps it for 30 days) and kept in Lead Orbit's storage after that."""
    from app.integrations.storage import build_key, get_storage

    accounts.require_enabled()
    ctx.require(Perm.WHATSAPP_READ)
    m = db.get(WaMessage, message_id)
    if m is None or m.application_id != ctx.application_id or not m.media:
        raise NotFound("File not found")
    media = dict(m.media)
    name = str(media.get("filename") or f"whatsapp-{m.kind}")
    if media.get("storage_key"):
        return get_storage().get(media["storage_key"]), str(media.get("mime_type") or "application/octet-stream"), name
    a = accounts.get(db, m.application_id)
    if a is None or not media.get("id"):
        raise NotFound("File not found")
    try:
        data, mime = meta.for_account(a).download_media(str(media["id"]))
    except meta.MetaError as exc:
        raise NotFound("This file is no longer available from WhatsApp") from exc
    ext = next((e for e, (_k, mt, _l) in MEDIA_TYPES.items() if mt == mime), "bin")
    key = build_key(m.organization_id, m.application_id, "whatsapp", ext)
    get_storage().put(key, data, mime)
    media.update(storage_key=key, mime_type=mime)
    m.media = media
    return data, mime, name if "." in name else f"{name}.{ext}"


def sweep_stale(db: Session) -> int:
    """1:1 and automation messages left in "sending" by a crash: marked failed, never sent again (the person may
    already have it)."""
    from sqlalchemy import update

    return db.execute(update(WaMessage).where(
        WaMessage.campaign_id.is_(None), WaMessage.status == "sending",
        WaMessage.claimed_at < utcnow() - timedelta(minutes=10),
    ).values(status="failed", error_code="interrupted", failed_at=utcnow(), fee=0,
             error_message="Sending was interrupted; not retried to avoid a duplicate message")).rowcount or 0
