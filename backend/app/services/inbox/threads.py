"""The unified inbox: website chats, email replies and Messenger / Instagram DMs (services/social) in one list
(channel filter, assignment, open / closed),
and the email side of it: a thread's messages, replying by email (the CRM one-off email path, threaded with
In-Reply-To / References), assigning, closing and reopening.

Visibility: sales reps see the chats assigned to them and the email threads assigned to them or with a contact
they can see (services/visibility.py); everything else is a 404 for them, like another tenant's record.
"""
from sqlalchemy import false, func, literal, or_, select, union_all
from sqlalchemy.orm import Session

from app.core.errors import NotFound, ValidationFailed
from app.core.permissions import Perm
from app.models import Contact, User
from app.models.chat import ChatConversation
from app.models.email import EmailSender
from app.models.inbox import EmailThread, EmailThreadMessage
from app.schemas.common import PageParams
from app.services.chat import inbox as chat_inbox
from app.services.notification_service import notify
from app.services.visibility import ensure_visible, member_context, scoped
from app.utils.time import utcnow

CHANNELS = ("all", "chat", "email", "social")
COUNTED = ("open", "mine", "unassigned", "bot")


# ------------------------------------------------------------------ listing


def _email_filter(stmt, ctx, f: str):
    if f == "open":
        return stmt.where(EmailThread.status == "open")
    if f == "mine":
        return stmt.where(EmailThread.assignee_id == ctx.user.id, EmailThread.status == "open")
    if f == "unassigned":
        return stmt.where(EmailThread.assignee_id.is_(None), EmailThread.status == "open")
    if f == "bot":
        return stmt.where(false())
    if f == "closed":
        return stmt.where(EmailThread.status == "closed")
    return stmt


def thread_query(ctx, f: str = "open", q: str | None = None, *, columns=None):
    if f not in chat_inbox.FILTERS:
        raise ValidationFailed("Unknown filter")
    base = select(*columns) if columns is not None else select(EmailThread)
    stmt = _email_filter(scoped(base.where(EmailThread.application_id == ctx.application_id), ctx, EmailThread),
                         ctx, f)
    if q and q.strip():
        term = f"%{q.strip()[:100]}%"
        mids = select(EmailThreadMessage.thread_id).where(EmailThreadMessage.application_id == ctx.application_id,
                                                          EmailThreadMessage.body.ilike(term))
        stmt = stmt.where(or_(EmailThread.subject.ilike(term), EmailThread.from_email.ilike(term),
                              EmailThread.from_name.ilike(term), EmailThread.id.in_(mids)))
    return stmt


def email_counts(db: Session, ctx) -> dict[str, int]:
    base = scoped(select(func.count()).select_from(EmailThread).where(
        EmailThread.application_id == ctx.application_id), ctx, EmailThread)
    return {f: db.scalar(_email_filter(base, ctx, f)) or 0 for f in COUNTED}


def _thread_items(db: Session, rows: list[EmailThread]) -> list[dict]:
    cids = {r.contact_id for r in rows if r.contact_id}
    cons = {c.id: c for c in db.scalars(select(Contact).where(Contact.id.in_(cids)))} if cids else {}
    uids = {r.assignee_id for r in rows if r.assignee_id}
    users = {u.id: u for u in db.scalars(select(User).where(User.id.in_(uids)))} if uids else {}
    out = []
    for t in rows:
        c, a = cons.get(t.contact_id), users.get(t.assignee_id)
        out.append({"id": t.id, "channel": "email", "status": t.status,
                    "name": (c.full_name if c else None) or t.from_name or (c.email if c else None) or t.from_email
                    or "Unknown sender", "email": (c.email if c else None) or t.from_email, "subject": t.subject,
                    "assignee": {"id": a.id, "full_name": a.full_name} if a else None,
                    "preview": t.last_message_preview,
                    "last_message_at": t.last_message_at.isoformat() if t.last_message_at else None,
                    "unread": t.unread or 0, "tags": [], "contact_id": t.contact_id,
                    "updated_at": t.updated_at.isoformat()})
    return out


def list_items(db: Session, ctx, params: PageParams, channel: str = "all", f: str = "open",
               q: str | None = None) -> dict:
    """Chats, email threads and social DMs together, newest activity first."""
    from app.models.social import SocialConversation
    from app.services.social import accounts as social_accounts
    from app.services.social import messaging as social

    # Messenger & Instagram stay out of the inbox while they are coming soon.
    chat_ok = ctx.has(Perm.CHAT_READ)
    social_ok = ctx.has(Perm.SOCIAL_READ) and social_accounts.enabled()
    if not (chat_ok or social_ok):
        ctx.require(Perm.CHAT_READ)
    if channel not in CHANNELS:
        raise ValidationFailed("Unknown channel")
    if channel in ("chat", "email"):
        ctx.require(Perm.CHAT_READ)
    if channel == "social":
        ctx.require(Perm.SOCIAL_READ)
    parts = []
    if channel in ("all", "chat") and chat_ok:
        parts.append(chat_inbox.conversation_query(ctx, f, q, columns=(
            ChatConversation.id.label("id"), literal("chat").label("channel"),
            func.coalesce(ChatConversation.last_message_at, ChatConversation.updated_at).label("at"))))
    if channel in ("all", "email") and chat_ok:
        parts.append(thread_query(ctx, f, q, columns=(
            EmailThread.id.label("id"), literal("email").label("channel"),
            func.coalesce(EmailThread.last_message_at, EmailThread.updated_at).label("at"))))
    if channel in ("all", "social") and social_ok:
        parts.append(social.conversation_query(ctx, f, q, columns=(
            SocialConversation.id.label("id"), literal("social").label("channel"),
            func.coalesce(SocialConversation.last_message_at, SocialConversation.updated_at).label("at"))))
    u = (union_all(*parts) if len(parts) > 1 else parts[0]).subquery()
    total = db.scalar(select(func.count()).select_from(u)) or 0
    rows = db.execute(select(u.c.id, u.c.channel).order_by(u.c.at.desc(), u.c.id)
                      .offset(params.offset).limit(params.page_size)).all()
    chat_ids = [r.id for r in rows if r.channel == "chat"]
    mail_ids = [r.id for r in rows if r.channel == "email"]
    chats = {i["id"]: {**i, "channel": "chat"} for i in chat_inbox._items(db, list(db.scalars(
        select(ChatConversation).where(ChatConversation.id.in_(chat_ids)))))} if chat_ids else {}
    mails = {i["id"]: i for i in _thread_items(db, list(db.scalars(
        select(EmailThread).where(EmailThread.id.in_(mail_ids)))))} if mail_ids else {}
    social_ids = [r.id for r in rows if r.channel == "social"]
    socials = {i["id"]: i for i in social.items(db, list(db.scalars(
        select(SocialConversation).where(SocialConversation.id.in_(social_ids)))))} if social_ids else {}
    by_kind = {"chat": chats, "email": mails, "social": socials}
    items = [by_kind[r.channel].get(r.id) for r in rows]
    by_channel = {}
    if chat_ok:
        by_channel["chat"], by_channel["email"] = chat_inbox.counts(db, ctx), email_counts(db, ctx)
    if social_ok:
        by_channel["social"] = social.counts(db, ctx, COUNTED)
    counts = by_channel[channel] if channel != "all" else {
        k: sum(v.get(k, 0) for v in by_channel.values()) for k in COUNTED}
    return {"items": [i for i in items if i], "total": total, "page": params.page, "page_size": params.page_size,
            "counts": counts, "channel_counts": {k: v.get("open", 0) for k, v in by_channel.items()}}


# ------------------------------------------------------------------ one thread


def _thread(db: Session, ctx, thread_id: str) -> EmailThread:
    t = db.get(EmailThread, thread_id)
    if t is None or t.application_id != ctx.application_id:
        raise NotFound("Conversation not found")
    return ensure_visible(db, ctx, t, "Conversation")


def _message_out(m: EmailThreadMessage, users: dict) -> dict:
    u = users.get(m.author_id) if m.author_id else None
    full = m.body_full if m.body_full and m.body_full.strip() != (m.body or "").strip() else None
    return {"id": m.id, "direction": m.direction, "from_email": m.from_email, "from_name": m.from_name,
            "to_email": m.to_email, "subject": m.subject, "body": m.body, "body_full": full,
            "created_at": m.created_at.isoformat(), "author": {"id": u.id, "full_name": u.full_name} if u else None}


def _senders(db: Session, ctx) -> list[EmailSender]:
    return list(db.scalars(select(EmailSender).where(EmailSender.application_id == ctx.application_id,
                                                     EmailSender.status == "verified")
                           .order_by(EmailSender.is_default.desc(), EmailSender.created_at)))


def detail(db: Session, ctx, thread_id: str) -> dict:
    from app.services.crm.one_off_email import blocked_reason

    ctx.require(Perm.CHAT_READ)
    t = _thread(db, ctx, thread_id)
    rows = list(db.scalars(select(EmailThreadMessage).where(EmailThreadMessage.thread_id == t.id)
                           .order_by(EmailThreadMessage.created_at, EmailThreadMessage.id).limit(500)))
    uids = {m.author_id for m in rows if m.author_id}
    users = {u.id: u for u in db.scalars(select(User).where(User.id.in_(uids)))} if uids else {}
    contact = db.get(Contact, t.contact_id) if t.contact_id else None
    owner = db.get(User, contact.owner_id) if contact and contact.owner_id else None
    blocked = blocked_reason(db, ctx.application_id, contact) if contact else (
        "NO_CONTACT", "This sender isn't a contact yet, so you can't reply from the inbox.")
    senders = _senders(db, ctx)
    default_sender = t.sender_id if any(s.id == t.sender_id for s in senders) else (senders[0].id if senders else None)
    via = None
    if t.outreach_mailbox_id:
        # A reply to cold outreach: answered from the customer's own mailbox, never the shared sending.
        from app.models.outreach import OutreachMailbox

        mb = db.get(OutreachMailbox, t.outreach_mailbox_id)
        senders = [mb] if mb is not None else []
        default_sender = mb.id if mb is not None else None
        via = "outreach_mailbox"
        blocked = None if mb is not None else ("MAILBOX_MISSING", "The mailbox for this conversation was removed.")
        if mb is not None and mb.status == "error":
            blocked = ("MAILBOX_ERROR", f"The mailbox {mb.email} can't sign in. Fix it under Prospects → Mailboxes.")
    return {**_thread_items(db, [t])[0], "messages": [_message_out(m, users) for m in rows],
            "contact": {"id": contact.id, "name": contact.full_name, "email": contact.email, "phone": contact.phone,
                        "company": contact.company, "lifecycle_stage": contact.lifecycle_stage,
                        "lead_score": contact.lead_score,
                        "owner": {"id": owner.id, "full_name": owner.full_name} if owner else None}
            if contact else None,
            "senders": [{"id": s.id, "from_name": s.from_name, "from_email": getattr(s, "from_email", None)
                         or getattr(s, "email", None)} for s in senders],
            "default_sender_id": default_sender, "via": via,
            "blocked": {"code": blocked[0], "message": blocked[1]} if blocked else None,
            "can_reply": ctx.has(Perm.CHAT_REPLY) and ctx.has(Perm.CRM_WRITE)}


def reply(db: Session, ctx, thread_id: str, body: str, sender_id: str | None = None) -> dict:
    """Answer by email from the inbox: sent like a one-off CRM email, threaded under the lead's last message."""
    from app.services.crm import one_off_email

    ctx.require(Perm.CHAT_REPLY)
    t = _thread(db, ctx, thread_id)
    if not (body or "").strip():
        raise ValidationFailed("Write a reply", code="EMPTY_EMAIL")
    if t.outreach_mailbox_id:
        return _reply_from_mailbox(db, ctx, t, body)
    if not t.contact_id:
        raise ValidationFailed("This sender isn't a contact yet, so you can't reply from the inbox.",
                               code="NO_CONTACT")
    sender_id = sender_id or t.sender_id
    sender = db.get(EmailSender, sender_id) if sender_id else None
    if sender is None or sender.application_id != ctx.application_id or sender.status != "verified":
        senders = _senders(db, ctx)
        if sender_id and t.sender_id != sender_id:
            raise ValidationFailed("Choose a verified sender", code="SENDER_NOT_VERIFIED")
        if not senders:
            raise ValidationFailed("Add and verify an email sender first", code="SENDER_NOT_VERIFIED")
        sender = senders[0]
    refs = [m for m in db.scalars(select(EmailThreadMessage.message_id_header).where(
        EmailThreadMessage.thread_id == t.id, EmailThreadMessage.message_id_header.is_not(None))
        .order_by(EmailThreadMessage.created_at))]
    last_in = db.scalar(select(EmailThreadMessage.message_id_header).where(
        EmailThreadMessage.thread_id == t.id, EmailThreadMessage.direction == "in",
        EmailThreadMessage.message_id_header.is_not(None)).order_by(EmailThreadMessage.created_at.desc()).limit(1))
    subject = t.subject if t.subject.lower().startswith("re:") else f"Re: {t.subject}"
    sent = one_off_email.send(db, ctx, t.contact_id, sender_id=sender.id, subject=subject, body=body.strip(),
                              in_reply_to=last_in, references=refs, thread_id=t.id)
    now = utcnow()
    m = EmailThreadMessage(organization_id=t.organization_id, application_id=t.application_id, thread_id=t.id,
                           direction="out", from_email=sender.from_email, from_name=sender.from_name,
                           to_email=sent.get("to"), subject=sent.get("subject"), body=body.strip()[:20_000],
                           email_message_id=sent["message_id"], author_id=ctx.user.id if ctx.user else None,
                           created_at=now)
    db.add(m)
    t.sender_id = sender.id
    t.last_message_at, t.last_message_preview = now, " ".join(body.split())[:200]
    t.unread, t.updated_at = 0, now
    if t.assignee_id is None and ctx.user:
        t.assignee_id = ctx.user.id
    db.flush()
    return _message_out(m, {ctx.user.id: ctx.user} if ctx.user else {})


def _reply_from_mailbox(db: Session, ctx, t: EmailThread, body: str) -> dict:
    """Cold outreach replies are answered through the same mailbox of the customer's (SMTP), threaded."""
    from app.services.outreach.replies import send_inbox_reply

    ctx.require(Perm.CRM_WRITE)
    sent = send_inbox_reply(db, t, body, ctx.user)
    now = utcnow()
    m = EmailThreadMessage(organization_id=t.organization_id, application_id=t.application_id, thread_id=t.id,
                           direction="out", from_email=sent["from_email"], from_name=sent["from_name"],
                           to_email=sent["to"], subject=sent["subject"], body=body.strip()[:20_000],
                           message_id_header=sent["message_id"], author_id=ctx.user.id if ctx.user else None,
                           created_at=now)
    db.add(m)
    t.last_message_at, t.last_message_preview = now, " ".join(body.split())[:200]
    t.unread, t.updated_at = 0, now
    if t.assignee_id is None and ctx.user:
        t.assignee_id = ctx.user.id
    db.flush()
    return _message_out(m, {ctx.user.id: ctx.user} if ctx.user else {})


def assign(db: Session, ctx, thread_id: str, user_id: str | None) -> EmailThread:
    ctx.require(Perm.CHAT_REPLY)
    t = _thread(db, ctx, thread_id)
    if user_id:
        if member_context(db, ctx.organization_id, ctx.application_id, user_id) is None:
            raise ValidationFailed("That person can't open this application", code="NOT_A_MEMBER")
        t.assignee_id = user_id
        if ctx.user and user_id != ctx.user.id:
            name = ((ctx.user.full_name or "").split(" ")[0] or "A team member")
            notify(db, user_id, type_="email_thread_assigned", title=f"{name} assigned you an email conversation"[:160],
                   body=t.last_message_preview, link=f"/apps/{t.application_id}/chat/inbox?e={t.id}",
                   organization_id=t.organization_id, application_id=t.application_id)
    else:
        t.assignee_id = None
    t.updated_at = utcnow()
    return t


def set_status(db: Session, ctx, thread_id: str, status: str) -> EmailThread:
    ctx.require(Perm.CHAT_REPLY)
    t = _thread(db, ctx, thread_id)
    if status not in ("open", "closed"):
        raise ValidationFailed("Unknown status")
    t.status = status
    t.closed_at = utcnow() if status == "closed" else None
    if status == "closed":
        t.unread = 0
    t.updated_at = utcnow()
    return t


def mark_read(db: Session, ctx, thread_id: str) -> None:
    ctx.require(Perm.CHAT_READ)
    t = _thread(db, ctx, thread_id)
    t.unread = 0
