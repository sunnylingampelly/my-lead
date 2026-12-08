"""Reply detection: route replies to email we sent back to Lead Orbit, match them to the message they answer and
put real replies in the unified inbox.

Routing
* Every customer email we send (campaigns, workflow email steps, one-off CRM email, form auto-replies) gets a
  Reply-To of r+<token>@INBOUND_EMAIL_DOMAIN when that setting is on. The token is the email_messages id plus an
  HMAC (lower-case hex, so it survives mail systems that change the case of addresses) and cannot be forged.
* Replies are also matched by In-Reply-To / References against the provider message ids we stored at send time
  (SES ids are the local part of the Message-ID it writes; Brevo and SMTP return the Message-ID itself).

Processing (process(), idempotent; runs in the worker after the webhook stored the email)
* Auto-replies / out-of-office, bounces and spam are recorded and ignored: they are not replies, don't stop
  sequences and don't alert anyone.
* A real reply: the email we sent gets replied_at; the contact's thread in the inbox gets the message (quoted
  history and signature trimmed for display, the full text kept) and is reopened; the contact's timeline gets an
  "Email reply" activity; the thread's assignee (or the contact's owner, or the owners and admins) is alerted;
  workflows with "stop on reply" skip the contact's remaining email steps (automation/engine.py), and workflows
  triggered by "Email reply received" pick the reply up on their next scan.
"""
import hashlib
import hmac
import re
import uuid

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.logging import get_logger
from app.models import Contact, CrmActivity, OrganizationMember
from app.models.email import EmailCampaign, EmailMessage
from app.models.inbox import EmailThread, EmailThreadMessage, InboundEmail
from app.services.inbox.parsing import Parsed, classify, strip_quoted
from app.services.notification_service import notify
from app.services.visibility import member_can_see
from app.utils.time import utcnow

log = get_logger(__name__)
TOKEN_RE = re.compile(r"(?:^|[^a-z0-9])r\+([0-9a-f]{32})([0-9a-f]{16})@", re.I)
SUBJECT_PREFIX = re.compile(r"^\s*((re|fw|fwd|aw|sv|antw|wg)\s*(\[\d+\])?\s*:\s*)+", re.I)
MAX_RAW = 2_000_000


# ------------------------------------------------------------------ reply addresses


def _mac(raw: bytes) -> bytes:
    key = hashlib.sha256(f"email-reply:{settings.SECRET_KEY}".encode()).digest()
    return hmac.new(key, raw, hashlib.sha256).digest()[:8]


def reply_token(message_id: str) -> str:
    raw = uuid.UUID(message_id).bytes
    return raw.hex() + _mac(raw).hex()


def reply_address(message_id: str | None) -> str | None:
    """The Reply-To for one sent email, or None when reply routing is off."""
    domain = (settings.INBOUND_EMAIL_DOMAIN or "").strip().lower().lstrip("@")
    if not domain or not message_id:
        return None
    return f"r+{reply_token(message_id)}@{domain}"


def reply_to_for(message_id: str | None, fallback: str | None) -> str | None:
    return reply_address(message_id) or fallback


def read_token(address: str) -> str | None:
    """The email_messages id in a reply address, or None when there is none or its signature is wrong."""
    m = TOKEN_RE.search(address or "")
    if not m:
        return None
    raw, sig = bytes.fromhex(m.group(1).lower()), bytes.fromhex(m.group(2).lower())
    return str(uuid.UUID(bytes=raw)) if hmac.compare_digest(sig, _mac(raw)) else None


# ------------------------------------------------------------------ intake


def store(db: Session, provider: str, event_id: str, parsed: Parsed, raw: str | None) -> InboundEmail | None:
    """Record one inbound email (commits). None when the provider already delivered it."""
    event_id = (event_id or parsed.message_id or hashlib.sha256((raw or "").encode()).hexdigest())[:255]
    if db.scalar(select(InboundEmail.id).where(InboundEmail.provider == provider,
                                               InboundEmail.provider_event_id == event_id)):
        return None
    row = InboundEmail(provider=provider, provider_event_id=event_id, status="received",
                       from_email=parsed.from_email[:320] or None, from_name=parsed.from_name[:200] or None,
                       recipients=parsed.recipients[:20], subject=parsed.subject[:500] or None,
                       message_id_header=parsed.message_id[:500] or None, parsed=parsed.to_dict(),
                       raw=(raw or "")[:MAX_RAW] or None)
    db.add(row)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return None
    return row


def queue(inbound_id: str) -> None:
    from app.tasks.email import process_inbound_email
    from app.workers.dispatch import dispatch

    dispatch(process_inbound_email, inbound_id)


# ------------------------------------------------------------------ matching


def _ref_candidates(ids: list[str]) -> set[str]:
    out: set[str] = set()
    for i in ids:
        i = i.strip().strip("<>")
        if not i:
            continue
        out |= {i, f"<{i}>"}
        if "@" in i:
            out.add(i.split("@", 1)[0])
    return out


def match(db: Session, p: Parsed) -> tuple[EmailMessage | None, str | None]:
    """(the email of ours this answers, how it was matched)."""
    for addr in p.recipients:
        mid = read_token(addr)
        if mid:
            m = db.get(EmailMessage, mid)
            if m is not None:
                return m, "token"
    refs = [*p.in_reply_to, *reversed(p.references)]
    cands = _ref_candidates(refs)
    if cands:
        rows = list(db.scalars(select(EmailMessage).where(EmailMessage.provider_message_id.in_(list(cands)))
                               .order_by(EmailMessage.created_at.desc()).limit(5)))
        if rows:
            return rows[0], "in_reply_to"
    return None, None


def _outreach_sent(db: Session, p: Parsed):
    """The outreach email a signed Reply-To token in the recipients points at (the same token format: the id is an
    outreach_messages id instead of an email_messages id)."""
    from app.models.outreach import OutreachMessage

    for addr in p.recipients:
        mid = read_token(addr)
        if mid and db.get(EmailMessage, mid) is None:
            om = db.get(OutreachMessage, mid)
            if om is not None:
                return om
    return None


def _contact_for(db: Session, m: EmailMessage) -> Contact | None:
    if m.contact_id:
        c = db.get(Contact, m.contact_id)
        if c is not None:
            return c
    # One-off and auto-reply messages aren't linked to the contact row: find it by the address we wrote to.
    return db.scalar(select(Contact).where(Contact.application_id == m.application_id,
                                           func.lower(Contact.email) == (m.to_email or "").lower())
                     .order_by(Contact.created_at).limit(1))


def norm_subject(s: str | None) -> str:
    return SUBJECT_PREFIX.sub("", s or "").strip().lower()[:255]


def _thread_for(db: Session, m: EmailMessage, contact: Contact | None, p: Parsed) -> EmailThread:
    tid = db.scalar(select(EmailThreadMessage.thread_id).where(EmailThreadMessage.email_message_id == m.id)
                    .order_by(EmailThreadMessage.created_at.desc()).limit(1))
    t = db.get(EmailThread, tid) if tid else None
    if t is None:
        q = select(EmailThread).where(EmailThread.application_id == m.application_id)
        q = q.where(EmailThread.contact_id == contact.id) if contact else q.where(
            EmailThread.contact_id.is_(None), EmailThread.from_email == p.from_email)
        subject = norm_subject(p.subject)
        for cand in db.scalars(q.order_by(EmailThread.last_message_at.desc()).limit(20)):
            if norm_subject(cand.subject) == subject:
                t = cand
                break
    if t is None:
        campaign = db.get(EmailCampaign, m.campaign_id)
        t = EmailThread(organization_id=m.organization_id, application_id=m.application_id,
                        contact_id=contact.id if contact else None,
                        subject=(SUBJECT_PREFIX.sub("", p.subject or "").strip() or "(no subject)")[:255],
                        from_email=p.from_email[:320] or None, from_name=p.from_name[:200] or None, status="open",
                        assignee_id=contact.owner_id if contact else None,
                        sender_id=campaign.sender_id if campaign else None, unread=0)
        db.add(t)
        db.flush()
    return t


# ------------------------------------------------------------------ processing


def _done(row: InboundEmail, status: str, error: str | None = None) -> str:
    row.status, row.error, row.processed_at = status, (error or None) and error[:500], utcnow()
    return status


def process(db: Session, inbound_id: str) -> str:
    """Classify, match and apply one stored inbound email (does not commit). Safe to run twice."""
    row = db.get(InboundEmail, inbound_id)
    if row is None:
        return "missing"
    if row.status != "received":
        return row.status
    p = Parsed.from_dict(row.parsed)
    sent = _outreach_sent(db, p)
    if sent is not None:  # a reply to cold email from a send-only (Gmail sign-in) mailbox: Outreach handles it
        from app.services.outreach.replies import process_inbound

        return process_inbound(db, row, p, sent)
    row.kind = classify(p)
    m, how = match(db, p)
    if m is None:
        return _done(row, "unmatched", "Not a reply to an email sent from Lead Orbit")
    row.organization_id, row.application_id, row.email_message_id, row.matched_by = (
        m.organization_id, m.application_id, m.id, how)
    contact = _contact_for(db, m)
    row.contact_id = contact.id if contact else None
    if row.kind != "reply":
        return _done(row, "ignored", {"auto_reply": "Automatic reply (out of office)", "bounce": "Bounce",
                                      "spam": "Marked as spam by the mail server"}[row.kind])
    if p.message_id and db.scalar(select(InboundEmail.id).where(
            InboundEmail.application_id == m.application_id, InboundEmail.message_id_header == row.message_id_header,
            InboundEmail.status == "replied", InboundEmail.id != row.id)):
        return _done(row, "duplicate", "Already received through another route")

    now = utcnow()
    body_full = p.text.strip()
    body = (p.extracted or "").strip() or strip_quoted(body_full)
    t = _thread_for(db, m, contact, p)
    msg = EmailThreadMessage(organization_id=m.organization_id, application_id=m.application_id, thread_id=t.id,
                             direction="in", from_email=p.from_email[:320] or None, from_name=p.from_name[:200] or None,
                             to_email=(m.to_email or "")[:320] or None, subject=p.subject[:500] or None,
                             body=body[:20_000], body_full=body_full[:1_000_000] or None,
                             message_id_header=p.message_id[:500] or None, email_message_id=m.id, inbound_id=row.id,
                             created_at=now)
    db.add(msg)
    was_closed = t.status == "closed"
    t.status, t.closed_at = "open", None
    t.unread = (t.unread or 0) + 1
    t.last_message_at, t.last_message_preview = now, " ".join(body.split())[:200] or None
    t.from_email, t.from_name = p.from_email[:320] or t.from_email, p.from_name[:200] or t.from_name
    t.updated_at = now
    row.thread_id = t.id
    if m.replied_at is None:
        m.replied_at = now
    if contact is not None:
        db.add(CrmActivity(organization_id=m.organization_id, application_id=m.application_id, type="email",
                           subject=f"Email reply: {p.subject or '(no subject)'}"[:200], body=body[:20_000],
                           contact_id=contact.id, company_id=contact.company_id, occurred_at=now,
                           meta={"direction": "in", "reply": True, "from": p.from_email, "thread_id": t.id,
                                 "inbound_id": row.id, "email_message_id": m.id}))
    db.flush()
    _alert(db, t, contact, body, reopened=was_closed)
    log.info("email_reply_received", application_id=m.application_id, thread_id=t.id, matched_by=how)
    return _done(row, "replied")


def _alert(db: Session, t: EmailThread, contact: Contact | None, body: str, reopened: bool) -> None:
    who = (contact.full_name if contact else None) or t.from_name or t.from_email or "A contact"
    users = [t.assignee_id] if t.assignee_id else [contact.owner_id] if contact and contact.owner_id else []
    if not users:
        users = list(db.scalars(select(OrganizationMember.user_id).where(
            OrganizationMember.organization_id == t.organization_id,
            OrganizationMember.role_key.in_(("owner", "admin")))))
    for uid in dict.fromkeys(u for u in users if u):
        if not member_can_see(db, t.organization_id, t.application_id, uid, t):
            continue
        notify(db, uid, type_="email_reply", level="info", title=f"{who} replied to your email"[:160],
               body=(f"{t.subject}: " + " ".join(body.split()))[:500], link=f"/apps/{t.application_id}/chat/inbox?e={t.id}",
               organization_id=t.organization_id, application_id=t.application_id)


def replied_since(db: Session, application_id: str, contact_id: str | None, since) -> bool:
    """Whether the contact sent a real email reply at or after `since` (used by stop-on-reply)."""
    if not contact_id:
        return False
    return db.scalar(select(InboundEmail.id).where(
        InboundEmail.application_id == application_id, InboundEmail.contact_id == contact_id,
        InboundEmail.status == "replied", InboundEmail.received_at >= since).limit(1)) is not None
