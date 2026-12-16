"""Messenger and Instagram messages: Meta's webhook events in, replies out, and the inbox side of a conversation.

Webhook: `{"object": "page" | "instagram", "entry": [{"id": <Page id | Instagram account id>, "messaging": [event]}]}`.
An event is a message (from the person, or an "echo" of one the Page sent from another tool such as Meta Business
Suite), a delivery or a read receipt. Messages are stored once (Meta's message id is unique per application).

Rules from Meta: a reply is free-form within 24 hours of the person's last message; from 24 hours to 7 days it is
sent with the HUMAN_AGENT tag (a person answering, never automated or promotional); after 7 days the business has to
wait for the person to write again. There is no Meta charge for these messages, and Lead Orbit adds no fee.

People have no email or phone on Messenger / Instagram, so a conversation is linked to a contact when the person
types an email address or phone number in a message, or a team member saves them as a contact."""
import re
from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy import false, func, or_, select
from sqlalchemy.orm import Session

from app.core.errors import NotFound, ValidationFailed
from app.core.logging import get_logger
from app.core.permissions import Perm
from app.models import Contact, User
from app.models.social import SocialAccount, SocialConversation, SocialMessage
from app.providers import meta_social as meta
from app.providers.whatsapp.client import MetaError
from app.services.social import accounts
from app.services.visibility import ensure_visible, member_context, scoped
from app.utils.time import utcnow

log = get_logger(__name__)
WINDOW = timedelta(hours=24)
HUMAN_AGENT_WINDOW = timedelta(days=7)
CHANNELS = ("messenger", "instagram")
CHANNEL_NAME = {"messenger": "Messenger", "instagram": "Instagram"}
STATUS_ORDER = {"sending": 0, "sent": 1, "delivered": 2, "read": 3}
ATTACHMENT_TYPES = {"image": "image", "video": "video", "audio": "audio", "file": "file", "ig_reel": "video",
                    "reel": "video", "story_mention": "image", "animated_image_share": "image"}
ATTACHMENT_LABEL = {"image": "📷 Photo", "video": "🎥 Video", "audio": "🎤 Voice message", "file": "📄 File"}
SAFE_INLINE = {"image/jpeg", "image/png", "image/gif", "image/webp", "video/mp4", "audio/mpeg", "audio/mp4",
               "audio/aac", "audio/ogg", "audio/wav", "audio/x-wav"}
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,24}")
PHONE_RE = re.compile(r"(?<![\w])\+?\d[\d\s().-]{7,16}\d(?![\w])")


# ------------------------------------------------------------------ window


def reply_mode(conv: SocialConversation, now: datetime | None = None) -> str:
    """"open" (free-form), "human_agent" (24 hours to 7 days, tagged) or "closed" (wait for the person)."""
    if not conv.last_inbound_at:
        return "closed"
    age = (now or utcnow()) - conv.last_inbound_at
    if age <= WINDOW:
        return "open"
    return "human_agent" if age <= HUMAN_AGENT_WINDOW else "closed"


# ------------------------------------------------------------------ webhook: messages in


def _account_for(db: Session, obj: str, entry_id: str) -> tuple[SocialAccount | None, str]:
    channel = "instagram" if obj == "instagram" else "messenger"
    col = SocialAccount.ig_user_id if channel == "instagram" else SocialAccount.page_id
    a = db.scalar(select(SocialAccount).where(col == str(entry_id), SocialAccount.status.in_(("connected", "error")))
                  .order_by(SocialAccount.updated_at.desc()).limit(1)) if entry_id else None
    if a is not None and not (a.instagram_enabled if channel == "instagram" else a.messenger_enabled):
        return None, channel
    return a, channel


def _attachments(message: dict, a: SocialAccount) -> list[dict]:
    from app.integrations.storage import build_key, get_storage

    out = []
    for att in (message.get("attachments") or [])[:10]:
        kind = ATTACHMENT_TYPES.get(str(att.get("type") or ""), None)
        url = ((att.get("payload") or {}).get("url") or "")[:2000]
        if kind is None or not meta.cdn_url_ok(url):
            continue
        item: dict = {"type": kind, "url": url}
        # Meta's links expire, so the file is copied to Lead Orbit's storage now (best effort; retried on open).
        try:
            data, mime = meta.download(url)
            ext = (mime.split("/")[-1].split("+")[0] or "bin")[:8]
            key = build_key(a.organization_id, a.application_id, "social", ext)
            get_storage().put(key, data, mime)
            item.update(storage_key=key, mime_type=mime)
        except MetaError as exc:
            log.info("social_attachment_not_copied", code=exc.code)
        out.append(item)
    return out


def _preview(body: str | None, attachments: list[dict]) -> str:
    if body:
        return " ".join(body.split())[:200]
    return ATTACHMENT_LABEL.get(attachments[0]["type"], "Attachment") if attachments else ""


def _conversation(db: Session, a: SocialAccount, channel: str, user_id: str) -> tuple[SocialConversation, bool]:
    conv = db.scalar(select(SocialConversation).where(SocialConversation.account_id == a.id,
                                                      SocialConversation.channel == channel,
                                                      SocialConversation.external_user_id == user_id))
    if conv is not None:
        return conv, False
    conv = SocialConversation(organization_id=a.organization_id, application_id=a.application_id, account_id=a.id,
                              channel=channel, external_user_id=user_id[:64], status="open", unread=0)
    prof = meta.for_account(a).profile(user_id, channel)
    conv.name = (prof.get("name") or None) and str(prof["name"])[:200]
    conv.username = (prof.get("username") or None) and str(prof["username"])[:100]
    db.add(conv)
    db.flush()
    return conv, True


def _exists(db: Session, application_id: str, mid: str) -> bool:
    return bool(mid) and bool(db.scalar(select(SocialMessage.id).where(SocialMessage.application_id == application_id,
                                                                       SocialMessage.external_id == mid)))


def handle_event(db: Session, obj: str, entry_id: str, ev: dict) -> SocialMessage | None:
    """One messaging event. Returns the message it stored or changed, or None (always None while Messenger &
    Instagram are coming soon)."""
    if not accounts.enabled():
        return None
    a, channel = _account_for(db, obj, entry_id)
    if a is None:
        return None
    if ev.get("delivery") or ev.get("read"):
        return _receipt(db, a, channel, ev)
    msg = ev.get("message") or {}
    postback = ev.get("postback") or {}
    if not msg and not postback:
        return None
    if msg.get("is_deleted") or msg.get("is_unsupported"):
        return None
    mid = str(msg.get("mid") or postback.get("mid") or "")[:200]
    if _exists(db, a.application_id, mid):
        return None
    echo = bool(msg.get("is_echo"))
    person = str(((ev.get("recipient") if echo else ev.get("sender")) or {}).get("id") or "")
    if not person or person in (a.page_id, a.ig_user_id):
        return None
    body = (msg.get("text") or postback.get("title") or "")[:4000] or None
    atts = _attachments(msg, a) if msg else []
    if not body and not atts:
        return None
    conv, _new = _conversation(db, a, channel, person)
    ts = ev.get("timestamp")
    now = utcnow()
    at = datetime.fromtimestamp(int(ts) / 1000, tz=UTC) if isinstance(ts, int | float) and ts > 0 else now
    at = min(at, now)
    m = SocialMessage(organization_id=a.organization_id, application_id=a.application_id, conversation_id=conv.id,
                      direction="out" if echo else "in", body=body, attachments=atts or None, external_id=mid or None,
                      status="sent" if echo else "received", created_at=at)
    db.add(m)
    conv.last_message_at = a.last_message_at = max(conv.last_message_at or at, at)
    conv.preview = _preview(body, atts)
    if not echo:
        conv.last_inbound_at = max(conv.last_inbound_at or at, at)
        conv.unread, conv.status, conv.closed_at = (conv.unread or 0) + 1, "open", None
        contact = _capture_contact(db, a, conv, body) if body else None
        contact = contact or (db.get(Contact, conv.contact_id) if conv.contact_id else None)
        if contact is not None:
            from app.services.crm.common import system_activity

            contact.last_activity_at = now
            system_activity(db, a.organization_id, a.application_id,
                            f"{CHANNEL_NAME[channel]} message: {conv.preview[:120]}", contact_id=contact.id,
                            meta={"social_conversation_id": conv.id, "channel": channel})
        _notify(db, a, conv, contact)
    db.flush()
    return m


def _receipt(db: Session, a: SocialAccount, channel: str, ev: dict) -> SocialMessage | None:
    person = str((ev.get("sender") or {}).get("id") or "")
    conv = db.scalar(select(SocialConversation).where(SocialConversation.account_id == a.id,
                                                      SocialConversation.channel == channel,
                                                      SocialConversation.external_user_id == person)) if person else None
    if conv is None:
        return None
    new = "delivered" if ev.get("delivery") else "read"
    r = ev.get("delivery") or ev.get("read") or {}
    q = select(SocialMessage).where(SocialMessage.conversation_id == conv.id, SocialMessage.direction == "out",
                                    SocialMessage.status.in_(("sent", "delivered")))
    mids = [str(x) for x in (r.get("mids") or [])] + ([str(r["mid"])] if r.get("mid") else [])
    if mids:
        q = q.where(SocialMessage.external_id.in_(mids[:100]))
    elif r.get("watermark"):
        q = q.where(SocialMessage.created_at <= datetime.fromtimestamp(int(r["watermark"]) / 1000, tz=UTC))
    else:
        return None
    last = None
    for m in db.scalars(q.limit(500)):
        if STATUS_ORDER.get(new, 0) > STATUS_ORDER.get(m.status, 0):
            m.status, last = new, m
    if new == "read" and mids and last is None:
        # Instagram's read receipt names the last message read: everything before it was read too.
        target = db.scalar(select(SocialMessage).where(SocialMessage.conversation_id == conv.id,
                                                       SocialMessage.external_id.in_(mids[:100])).limit(1))
        if target is not None:
            for m in db.scalars(select(SocialMessage).where(
                    SocialMessage.conversation_id == conv.id, SocialMessage.direction == "out",
                    SocialMessage.status.in_(("sent", "delivered")), SocialMessage.created_at <= target.created_at)):
                m.status, last = "read", m
    return last


def _notify(db: Session, a: SocialAccount, conv: SocialConversation, contact: Contact | None) -> None:
    from app.services.notification_service import notify

    who = (contact.full_name if contact else None) or conv.name or (f"@{conv.username}" if conv.username else None) \
        or f"{CHANNEL_NAME[conv.channel]} user"
    targets = [conv.assignee_id] if conv.assignee_id else ([contact.owner_id] if contact and contact.owner_id else [])
    for uid in [t for t in targets if t]:
        notify(db, uid, type_="social_message", title=f"{CHANNEL_NAME[conv.channel]} message from {who}"[:160],
               body=(conv.preview or "")[:300], link=f"/apps/{a.application_id}/chat/inbox?s={conv.id}", level="info",
               organization_id=a.organization_id, application_id=a.application_id)


# ------------------------------------------------------------------ contacts


def _contact_from(db: Session, organization_id: str, application_id: str, *, name: str | None, email: str | None,
                  phone: str | None, channel: str, conv_id: str, strict: bool,
                  link_existing: bool = True) -> Contact | None:
    """Find the contact with this email / phone, or create a lead. With strict=False bad values and a full contact
    limit return None instead of raising."""
    from app.services.audience import consent as consent_svc
    from app.services.audience import contacts as csvc
    from app.services.audience.normalize import check_identity, identity_keys, normalize_contact
    from app.services.billing import plans
    from app.services.crm import leads as crm_leads
    from app.services.crm.common import system_ctx
    from app.utils.contact_normalize import InvalidValue

    ctx = system_ctx(db, organization_id, application_id)
    raw: dict = {"attributes": {}}
    for k, v in (("full_name", name), ("email", email), ("phone", phone)):
        if v:
            raw[k] = v
    try:
        n = normalize_contact(raw, default_country=ctx.application.default_country if ctx.application else None,
                              attr_defs=csvc.attr_defs(db, ctx), strict_attributes=False)
        rule = csvc.identity_rule(db, ctx)
        check_identity(rule, n.email, n.phone.e164 if n.phone else None)
    except InvalidValue as exc:
        if strict:
            raise ValidationFailed(str(exc), code="INVALID_CONTACT") from exc
        return None
    email_key, phone_key = identity_keys(rule, n.email, n.phone.e164 if n.phone else None)
    c = csvc._find_conflict(db, ctx, email_key, phone_key)
    if c is not None:
        if not link_existing:
            # Anyone can type a customer's email into a DM; linking the thread to that customer's record is left
            # to a team member ("Save as contact").
            return None
        csvc.apply_normalized(c, n, rule, only_provided=True, keep_existing=True)
        return c
    try:
        plans.check_limit(db, organization_id, "contacts", plans.count_usage(db, organization_id, "contacts"))
    except ValidationFailed:
        if strict:
            raise
        log.warning("social_contact_limit", application_id=application_id)
        return None
    source = CHANNEL_NAME[channel]
    c = Contact(organization_id=organization_id, application_id=application_id, source=source, attributes={})
    csvc.apply_normalized(c, n, rule, only_provided=False)
    c.source, c.lifecycle_stage = source, "lead"
    c.inquiry_at = utcnow()
    db.add(c)
    db.flush()
    consent_svc.record_activity(db, ctx, c.id, "created", f"Contact created from a {source} conversation",
                                {"social_conversation_id": conv_id})
    crm_leads.assign_contact_now(db, c)
    return c


def _capture_contact(db: Session, a: SocialAccount, conv: SocialConversation, text: str) -> Contact | None:
    """A person who types an email or phone number that no contact has yet becomes a new contact. A match with an
    existing contact is not linked automatically: a team member confirms it with "Save as contact"."""
    if conv.contact_id:
        return None
    email = next(iter(EMAIL_RE.findall(text)), None)
    phone = None
    for p in PHONE_RE.findall(text):
        digits = re.sub(r"\D", "", p)
        if 8 <= len(digits) <= 15:
            phone = p.strip()
            break
    if not email and not phone:
        return None
    c = _contact_from(db, a.organization_id, a.application_id, name=conv.name, email=email, phone=phone,
                      channel=conv.channel, conv_id=conv.id, strict=False, link_existing=False)
    if c is not None:
        conv.contact_id = c.id
    return c


# ------------------------------------------------------------------ the inbox


def _filter(stmt, ctx, f: str):
    if f == "open":
        return stmt.where(SocialConversation.status == "open")
    if f == "mine":
        return stmt.where(SocialConversation.assignee_id == ctx.user.id, SocialConversation.status == "open")
    if f == "unassigned":
        return stmt.where(SocialConversation.assignee_id.is_(None), SocialConversation.status == "open")
    if f == "bot":
        return stmt.where(false())
    if f == "closed":
        return stmt.where(SocialConversation.status == "closed")
    return stmt


def conversation_query(ctx, f: str = "open", q: str | None = None, *, columns=None):
    base = select(*columns) if columns is not None else select(SocialConversation)
    stmt = _filter(scoped(base.where(SocialConversation.application_id == ctx.application_id), ctx,
                          SocialConversation), ctx, f)
    if q and q.strip():
        term = f"%{q.strip()[:100]}%"
        mids = select(SocialMessage.conversation_id).where(SocialMessage.application_id == ctx.application_id,
                                                           SocialMessage.body.ilike(term))
        stmt = stmt.where(or_(SocialConversation.name.ilike(term), SocialConversation.username.ilike(term),
                              SocialConversation.id.in_(mids)))
    return stmt


def counts(db: Session, ctx, counted: tuple[str, ...]) -> dict[str, int]:
    base = scoped(select(func.count()).select_from(SocialConversation).where(
        SocialConversation.application_id == ctx.application_id), ctx, SocialConversation)
    return {f: db.scalar(_filter(base, ctx, f)) or 0 for f in counted}


def items(db: Session, rows: list[SocialConversation]) -> list[dict]:
    cids = {r.contact_id for r in rows if r.contact_id}
    cons = {c.id: c for c in db.scalars(select(Contact).where(Contact.id.in_(cids)))} if cids else {}
    uids = {r.assignee_id for r in rows if r.assignee_id}
    users = {u.id: u for u in db.scalars(select(User).where(User.id.in_(uids)))} if uids else {}
    out = []
    for c in rows:
        con, a = cons.get(c.contact_id), users.get(c.assignee_id)
        name = (con.full_name if con else None) or c.name or (f"@{c.username}" if c.username else None) \
            or f"{CHANNEL_NAME.get(c.channel, 'Social')} user"
        out.append({"id": c.id, "channel": "social", "social_channel": c.channel, "status": c.status, "name": name,
                    "username": c.username, "email": con.email if con else None,
                    "assignee": {"id": a.id, "full_name": a.full_name} if a else None, "preview": c.preview,
                    "last_message_at": c.last_message_at.isoformat() if c.last_message_at else None,
                    "unread": c.unread or 0, "tags": [], "contact_id": c.contact_id,
                    "updated_at": c.updated_at.isoformat()})
    return out


def _conv(db: Session, ctx, conv_id: str) -> SocialConversation:
    c = db.get(SocialConversation, conv_id) if conv_id else None
    if c is None or c.application_id != ctx.application_id:
        raise NotFound("Conversation not found")
    return ensure_visible(db, ctx, c, "Conversation")


def message_out(m: SocialMessage, users: dict | None = None) -> dict:
    u = (users or {}).get(m.author_id) if m.author_id else None
    atts = [{"index": i, "type": x.get("type"), "mime_type": x.get("mime_type")}
            for i, x in enumerate(m.attachments or [])]
    return {"id": m.id, "direction": m.direction, "body": m.body, "attachments": atts, "status": m.status,
            "error": m.error_message, "tag": m.tag, "created_at": m.created_at.isoformat(),
            "author": {"id": u.id, "full_name": u.full_name} if u else None}


def detail(db: Session, ctx, conv_id: str) -> dict:
    ctx.require(Perm.SOCIAL_READ)
    c = _conv(db, ctx, conv_id)
    a = db.get(SocialAccount, c.account_id)
    rows = list(db.scalars(select(SocialMessage).where(SocialMessage.conversation_id == c.id)
                           .order_by(SocialMessage.created_at.desc(), SocialMessage.id.desc()).limit(500)))[::-1]
    uids = {m.author_id for m in rows if m.author_id}
    users = {u.id: u for u in db.scalars(select(User).where(User.id.in_(uids)))} if uids else {}
    contact = db.get(Contact, c.contact_id) if c.contact_id else None
    owner = db.get(User, contact.owner_id) if contact and contact.owner_id else None
    mode = reply_mode(c)
    blocked = None
    if a is None or a.status not in ("connected", "error"):
        blocked = {"code": "DISCONNECTED", "message": "This Page was disconnected. Connect it again to reply."}
    elif a.status == "error":
        blocked = {"code": "RECONNECT", "message": "Facebook stopped giving Lead Orbit access to this Page. Connect it "
                                                   "again under Chat → Messenger & Instagram."}
    elif mode == "closed":
        blocked = {"code": "WINDOW_CLOSED", "message": "More than 7 days have passed since their last message. Meta "
                                                       "lets you reply once they write again."}
    expires = None
    if c.last_inbound_at and mode in ("open", "human_agent"):
        expires = (c.last_inbound_at + (WINDOW if mode == "open" else HUMAN_AGENT_WINDOW)).isoformat()
    return {**items(db, [c])[0], "messages": [message_out(m, users) for m in rows],
            "account": {"id": a.id, "page_name": a.page_name, "ig_username": a.ig_username, "simulated": a.simulated}
            if a else None,
            "reply_mode": mode, "window_expires_at": expires, "blocked": blocked,
            "contact": {"id": contact.id, "name": contact.full_name, "email": contact.email, "phone": contact.phone,
                        "company": contact.company, "lifecycle_stage": contact.lifecycle_stage,
                        "lead_score": contact.lead_score,
                        "owner": {"id": owner.id, "full_name": owner.full_name} if owner else None}
            if contact else None,
            "can_reply": ctx.has(Perm.SOCIAL_REPLY)}


def reply(db: Session, ctx, conv_id: str, text: str) -> dict:
    """Send a reply. The message row is committed as "sending" before Meta is called, so a crash can never send it
    twice; Meta's answer then marks it sent or failed."""
    accounts.require_enabled()
    ctx.require(Perm.SOCIAL_REPLY)
    c = _conv(db, ctx, conv_id)
    text = (text or "").strip()
    if not text:
        raise ValidationFailed("Write a message", code="EMPTY_MESSAGE")
    if len(text) > 2000:
        raise ValidationFailed("Messenger and Instagram messages can be up to 2,000 characters", code="TOO_LONG")
    a = db.get(SocialAccount, c.account_id)
    if a is None or a.status != "connected":
        raise ValidationFailed("Connect this Page again to reply.", code="DISCONNECTED")
    mode = reply_mode(c)
    if mode == "closed":
        raise ValidationFailed("More than 7 days have passed since their last message. You can reply once they write "
                               "again.", code="WINDOW_CLOSED")
    tag = "HUMAN_AGENT" if mode == "human_agent" else None
    now = utcnow()
    m = SocialMessage(organization_id=c.organization_id, application_id=c.application_id, conversation_id=c.id,
                      direction="out", body=text, status="sending", tag=tag,
                      author_id=ctx.user.id if ctx.user else None, created_at=now)
    db.add(m)
    c.last_message_at, c.preview, c.unread, c.updated_at = now, _preview(text, []), 0, now
    if c.assignee_id is None and ctx.user:
        c.assignee_id = ctx.user.id
    db.commit()
    try:
        m.external_id = meta.for_account(a).send_text(c.external_user_id, text, tag)[:200]
        m.status = "sent"
    except (MetaError, httpx.HTTPError) as exc:
        m.status, m.error_message = "failed", str(exc)[:500]
        if str(getattr(exc, "code", "") or "") in ("190", "102"):
            accounts.fail(a, exc)
    db.flush()
    return message_out(m, {ctx.user.id: ctx.user} if ctx.user else {})


def assign(db: Session, ctx, conv_id: str, user_id: str | None) -> SocialConversation:
    from app.services.notification_service import notify

    ctx.require(Perm.SOCIAL_REPLY)
    c = _conv(db, ctx, conv_id)
    if user_id:
        if member_context(db, ctx.organization_id, ctx.application_id, user_id) is None:
            raise ValidationFailed("That person can't open this application", code="NOT_A_MEMBER")
        c.assignee_id = user_id
        if ctx.user and user_id != ctx.user.id:
            first = (ctx.user.full_name or "").split(" ")[0] or "A team member"
            notify(db, user_id, type_="social_assigned",
                   title=f"{first} assigned you a {CHANNEL_NAME[c.channel]} conversation"[:160], body=c.preview,
                   link=f"/apps/{c.application_id}/chat/inbox?s={c.id}", organization_id=c.organization_id,
                   application_id=c.application_id)
    else:
        c.assignee_id = None
    c.updated_at = utcnow()
    return c


def set_status(db: Session, ctx, conv_id: str, status: str) -> SocialConversation:
    ctx.require(Perm.SOCIAL_REPLY)
    c = _conv(db, ctx, conv_id)
    if status not in ("open", "closed"):
        raise ValidationFailed("Unknown status")
    c.status = status
    c.closed_at = utcnow() if status == "closed" else None
    if status == "closed":
        c.unread = 0
    c.updated_at = utcnow()
    return c


def mark_read(db: Session, ctx, conv_id: str) -> None:
    ctx.require(Perm.SOCIAL_READ)
    c = _conv(db, ctx, conv_id)
    if ctx.has(Perm.SOCIAL_REPLY):  # a read-only viewer looking doesn't clear the team's unread count
        c.unread = 0


def save_contact(db: Session, ctx, conv_id: str, name: str | None, email: str | None, phone: str | None) -> dict:
    """Save the person as a contact (or link the existing contact with that email / phone)."""
    ctx.require(Perm.SOCIAL_REPLY)
    ctx.require(Perm.CRM_WRITE)
    c = _conv(db, ctx, conv_id)
    if not (email or phone):
        raise ValidationFailed("Add their email or phone number", code="INVALID_CONTACT")
    contact = _contact_from(db, c.organization_id, c.application_id, name=(name or c.name), email=email, phone=phone,
                            channel=c.channel, conv_id=c.id, strict=True)
    c.contact_id = contact.id
    c.updated_at = utcnow()
    db.flush()
    return detail(db, ctx, conv_id)


def attachment_file(db: Session, ctx, message_id: str, index: int) -> tuple[bytes, str, str]:
    """(bytes, MIME type, file name) of a file someone sent."""
    from app.integrations.storage import build_key, get_storage

    ctx.require(Perm.SOCIAL_READ)
    m = db.get(SocialMessage, message_id)
    if m is None or m.application_id != ctx.application_id or not m.conversation_id:
        raise NotFound("File not found")
    _conv(db, ctx, m.conversation_id)
    atts = [dict(x) for x in (m.attachments or [])]
    if not 0 <= index < len(atts):
        raise NotFound("File not found")
    att = atts[index]
    ext_name = f"message-{att.get('type') or 'file'}"
    if att.get("storage_key"):
        return get_storage().get(att["storage_key"]), str(att.get("mime_type") or "application/octet-stream"), ext_name
    try:
        data, mime = meta.download(str(att.get("url") or ""))
    except MetaError as exc:
        raise NotFound("This file is no longer available from Meta") from exc
    key = build_key(m.organization_id, m.application_id, "social", (mime.split("/")[-1] or "bin")[:8])
    get_storage().put(key, data, mime)
    att.update(storage_key=key, mime_type=mime)
    atts[index] = att
    m.attachments = atts
    return data, mime, ext_name


def simulate_inbound(db: Session, ctx, account_id: str, channel: str, text: str, name: str | None = None,
                     conversation_id: str | None = None) -> dict:
    """A test Page only: pretend a person wrote (the same path as Meta's webhook)."""
    import uuid

    accounts.require_enabled()
    ctx.require(Perm.SOCIAL_REPLY)
    a = accounts.get_account(db, ctx, account_id)
    if not a.simulated or accounts.configured():
        raise ValidationFailed("Only available on a test Page.", code="NOT_TEST_PAGE")
    if channel not in CHANNELS:
        raise ValidationFailed("Unknown channel")
    person = None
    if conversation_id:
        conv = _conv(db, ctx, conversation_id)
        if conv.account_id != a.id:
            raise NotFound("Conversation not found")
        person, channel = conv.external_user_id, conv.channel
    person = person or f"sim-user-{uuid.uuid4().hex[:10]}"
    entry = a.ig_user_id if channel == "instagram" else a.page_id
    ev = {"sender": {"id": person}, "recipient": {"id": entry}, "timestamp": int(utcnow().timestamp() * 1000),
          "message": {"mid": f"sim-in-{uuid.uuid4().hex}", "text": (text or "Hi! Is this still available?")[:2000]}}
    m = handle_event(db, "instagram" if channel == "instagram" else "page", entry, ev)
    if m is None:
        raise ValidationFailed("Turn this channel on for the Page first.", code="CHANNEL_OFF")
    conv = db.get(SocialConversation, m.conversation_id)
    if conv.name is None and not conversation_id:
        conv.name = (name or ("Test Instagram user" if channel == "instagram" else "Test Messenger user"))[:200]
        conv.username = "test.person" if channel == "instagram" else None
    db.flush()
    return {"conversation_id": conv.id}
