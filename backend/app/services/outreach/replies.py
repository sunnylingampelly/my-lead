"""Reading replies and bounces from the customer's mailboxes (every few minutes, queue "prospects"): over IMAP
(app-password mailboxes) or Microsoft Graph ("Sign in with Microsoft"). "Sign in with Google" mailboxes are send
only: their emails carry a Reply-To on the platform's inbound email domain, and replies arrive through the inbound
webhooks (process_inbound(), called from inbox/inbound.py), go through the same handling below, and a copy is
forwarded to the mailbox's Gmail address. All three routes share one classifier (process_parsed()).

Only mail that answers our outreach is kept: a message is matched by In-Reply-To / References to a Message-ID we
sent, or (fallback) by its sender being an address enrolled in a live sequence on that mailbox; bounces by the
failed recipient. Everything else in the mailbox is skipped and never stored.

* Bounce (DSN / mailer-daemon): the enrollment ends, the address goes on do-not-contact (the domain too when it
  doesn't exist), and the mailbox is paused when its bounce rate is too high.
* Auto-reply / out-of-office: recorded, not a reply; the next step waits a few more days.
* Reply: every live enrollment for the address stops; the reply is classified (keyword rules, or the metered AI
  when the sequence turns it on); "unsubscribe" requests go on do-not-contact; others put the prospect in the CRM
  (source "Prospecting", no marketing consent), open a thread in the unified inbox (answered from the same
  mailbox), fire the "Prospect replied" automation trigger and notify the sequence owner.
"""
import re
from datetime import timedelta
from email.message import EmailMessage
from email.utils import formataddr, formatdate

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.logging import get_logger
from app.models.inbox import EmailThread, EmailThreadMessage
from app.models.outreach import (
    LIVE_STATUSES,
    OutreachEnrollment,
    OutreachMailbox,
    OutreachMessage,
    OutreachReply,
    OutreachSequence,
)
from app.services.agency import brand as brand_links
from app.services.inbox.inbound import SUBJECT_PREFIX
from app.services.inbox.parsing import Parsed, classify, from_mime, strip_quoted
from app.services.notification_service import notify
from app.services.outreach import ai, channels, dnc, sender, transport
from app.services.outreach.presets import explain
from app.utils.time import as_utc, utcnow

log = get_logger(__name__)
POLL_EVERY = timedelta(minutes=5)
FAILED_RCPT_RE = re.compile(r"(?:final|original)-recipient:\s*(?:rfc822;)?\s*<?([^\s<>;]+@[^\s<>;]+)>?", re.I)
ADDR_RE = re.compile(r"[\w.+'-]+@[\w-]+(?:\.[\w-]+)+")


# ------------------------------------------------------------------ polling


def due_mailboxes(db: Session, now) -> list[str]:
    rows = db.scalars(select(OutreachMailbox).where(OutreachMailbox.status.in_(("active", "paused")),
                                                    OutreachMailbox.auth_type.in_(("password", "microsoft")))).all()
    return [m.id for m in rows if m.last_checked_at is None or as_utc(m.last_checked_at) <= now - POLL_EVERY
            + timedelta(seconds=30)]


def poll_all(now=None) -> dict:
    """Queue a read of every mailbox that is due (one task per mailbox, so a slow server holds up nobody else)."""
    from app.core.database import SessionLocal
    from app.tasks.outreach import poll_outreach_mailbox
    from app.workers.dispatch import dispatch

    now = now or utcnow()
    with SessionLocal() as db:
        ids = due_mailboxes(db, now)
        if ids:  # claimed: the next scan in five minutes doesn't queue them again
            db.execute(OutreachMailbox.__table__.update().where(OutreachMailbox.id.in_(ids))
                       .values(last_checked_at=now))
            db.commit()
    for mid in ids:
        dispatch(poll_outreach_mailbox, mid)
    return {"mailboxes": len(ids)}


def poll_mailbox(db: Session, mailbox_id: str, now=None) -> int:
    """Read new inbox messages of one mailbox (commits). Returns how many matched our outreach."""
    now = now or utcnow()
    mb = db.scalar(select(OutreachMailbox).where(OutreachMailbox.id == mailbox_id).with_for_update(skip_locked=True))
    if mb is None or not channels.reads_replies(mb):
        return 0
    try:
        items, mark = channels.fetch(db, mb, now)
    except transport.TransportError as exc:
        if exc.kind == "revoked":
            db.commit()  # the mailbox was paused and its owners told
            mb = db.get(OutreachMailbox, mailbox_id)
        mb.last_checked_at = now
        msg = explain(exc.kind, mb.provider, "imap", auth_type=mb.auth_type)
        if exc.kind in ("auth", "app_password", "auth_disabled", "imap_disabled", "scope", "consent"):
            sender.pause_mailbox(db, mb, "imap", msg)
        else:
            mb.last_error = msg[:500]
        db.commit()
        return 0
    db.commit()  # a refreshed access token
    matched = 0
    for item in items:
        try:
            if process_parsed(db, mb, item.uid_key, item.parsed, now):
                matched += 1
            db.commit()
        except Exception:  # noqa: BLE001 - one bad message must not block the mailbox
            db.rollback()
            log.exception("outreach_reply_failed", mailbox_id=mailbox_id, uid=item.uid_key)
        mb = db.get(OutreachMailbox, mailbox_id)
    for k, v in mark.items():
        setattr(mb, k, v)
    mb.last_checked_at = now
    db.commit()
    return matched


# ------------------------------------------------------------------ matching


def _ids(values: list[str]) -> list[str]:
    out: list[str] = []
    for v in values:
        v = v.strip().strip("<>")
        if v:
            out += [f"<{v}>", v]
    return out


def match_sent(db: Session, mb: OutreachMailbox, p: Parsed) -> OutreachMessage | None:
    refs = _ids([*p.in_reply_to, *reversed(p.references)])
    if not refs:
        return None
    return db.scalar(select(OutreachMessage).where(OutreachMessage.application_id == mb.application_id,
                                                   OutreachMessage.message_id_header.in_(refs))
                     .order_by(OutreachMessage.created_at.desc()).limit(1))


def _enrollment_by_from(db: Session, mb: OutreachMailbox, address: str) -> OutreachEnrollment | None:
    if not address:
        return None
    return db.scalar(select(OutreachEnrollment).where(
        OutreachEnrollment.application_id == mb.application_id, OutreachEnrollment.email_key == address.lower(),
        OutreachEnrollment.mailbox_id == mb.id, OutreachEnrollment.last_sent_at.is_not(None))
        .order_by(OutreachEnrollment.last_sent_at.desc()).limit(1))


def failed_recipients(p: Parsed) -> list[str]:
    found: list[str] = []
    for v in (p.headers.get("x-failed-recipients") or "").split(","):
        if "@" in v:
            found.append(v.strip().strip("<>").lower())
    found += [m.lower() for m in FAILED_RCPT_RE.findall(p.text or "")]
    return list(dict.fromkeys(found))


def _bounce_enrollment(db: Session, mb: OutreachMailbox, p: Parsed) -> tuple[OutreachEnrollment | None, OutreachMessage | None]:
    m = match_sent(db, mb, p)
    if m is not None:
        return db.get(OutreachEnrollment, m.enrollment_id), m
    cands = failed_recipients(p) or [a.lower() for a in ADDR_RE.findall(p.text or "")][:30]
    for addr in cands:
        if addr == mb.email:
            continue
        e = _enrollment_by_from(db, mb, addr)
        if e is not None:
            last = db.scalar(select(OutreachMessage).where(OutreachMessage.enrollment_id == e.id,
                                                           OutreachMessage.status == "sent")
                             .order_by(OutreachMessage.step.desc()).limit(1))
            return e, last
    return None, None


# ------------------------------------------------------------------ processing


def process_raw(db: Session, mb: OutreachMailbox, uid_key: str, raw: bytes, now=None) -> bool:
    """Classify and apply one raw message read from the mailbox. True when it concerned our outreach."""
    return process_parsed(db, mb, uid_key, from_mime(raw), now)


def process_parsed(db: Session, mb: OutreachMailbox, uid_key: str, p: Parsed, now=None,
                   sent: OutreachMessage | None = None) -> bool:
    """Classify and apply one message (from IMAP, Graph or the inbound route). `sent` is the email it answers when
    that is already known (the signed Reply-To token). True when it concerned our outreach."""
    now = now or utcnow()
    if db.scalar(select(OutreachReply.id).where(OutreachReply.mailbox_id == mb.id, OutreachReply.uid_key == uid_key)):
        return False
    if p.from_email == mb.email:
        return False  # our own copy
    kind = classify(p)
    if kind == "spam":
        return False
    if kind == "bounce":
        e, m = (db.get(OutreachEnrollment, sent.enrollment_id), sent) if sent is not None else (
            _bounce_enrollment(db, mb, p))
        if e is None:
            return False
        _record(db, mb, uid_key, e, m, "bounce", None, p, None, now)
        if m is not None and m.status == "sent":
            m.status, m.bounced_at = "bounced", now
            m.error = ("Bounced: " + " ".join((p.subject or "").split()))[:500]
        if e.status not in ("bounced", "unsubscribed"):
            sender.bounce(db, e, "Bounced", domain_gone=sender._domain_gone(p.text))
        sender.check_bounce_rate(db, mb)
        return True
    m = sent or match_sent(db, mb, p)
    e = db.get(OutreachEnrollment, m.enrollment_id) if m is not None else _enrollment_by_from(db, mb, p.from_email)
    if e is None:
        return False  # not about our outreach: the customer's other mail stays private
    body = (p.extracted or "").strip() or strip_quoted(p.text or "")
    if kind == "auto_reply":
        _record(db, mb, uid_key, e, m, "auto_reply", "out_of_office", p, body, now)
        if e.status == "active" and e.next_send_at is not None:
            later = now + timedelta(days=settings.OUTREACH_OOO_DELAY_DAYS)
            if as_utc(e.next_send_at) < later:
                e.next_send_at = later
        return True
    s = db.get(OutreachSequence, e.sequence_id)
    label = ai.classify(db, e, p.subject, body, use_ai=bool(s and s.ai_classify))
    if label == "out_of_office":  # a human-looking absence note without the headers
        _record(db, mb, uid_key, e, m, "auto_reply", label, p, body, now)
        return True
    r = _record(db, mb, uid_key, e, m, "reply", label, p, body, now)
    replied(db, mb, e, m, r, p, body, label, now)
    return True


def _record(db: Session, mb: OutreachMailbox, uid_key: str, e: OutreachEnrollment | None, m: OutreachMessage | None,
            kind: str, label: str | None, p: Parsed, body: str | None, now) -> OutreachReply:
    r = OutreachReply(organization_id=mb.organization_id, application_id=mb.application_id, mailbox_id=mb.id,
                      uid_key=uid_key, enrollment_id=e.id if e else None, message_id=m.id if m else None, kind=kind,
                      classification=label, from_email=p.from_email[:320] or None, subject=p.subject[:500] or None,
                      body=(body or p.text or "")[:20_000], message_id_header=p.message_id[:500] or None,
                      received_at=now)
    with db.begin_nested():
        db.add(r)
        db.flush()
    return r


def replied(db: Session, mb: OutreachMailbox, e: OutreachEnrollment, m: OutreachMessage | None, r: OutreachReply,
            p: Parsed, body: str, label: str, now) -> None:
    first = e.replied_at is None
    e.replied_at = e.replied_at or now
    e.reply_class = label
    if label == "unsubscribe":
        unsubscribe(db, e, "Asked not to be emailed (reply)")
    else:
        if e.status in LIVE_STATUSES or e.status in ("completed", "failed", "stopped"):
            dnc.release(e, "replied", "Replied")
        sender.stop_others(db, e, "replied", "Replied to another sequence")
    if label not in ("unsubscribe", "not_interested"):
        _promote(db, e)
    t = inbox_thread(db, mb, e, m, p, body, now)
    r.thread_id = t.id
    if first and e.contact_id and label != "unsubscribe":
        from app.services.crm.common import record_event

        record_event(db, e.organization_id, e.application_id, "prospect_replied", contact_id=e.contact_id,
                     data={"sequence_id": e.sequence_id, "classification": label, "thread_id": t.id})
    _notify(db, e, t, body, label)


def unsubscribe(db: Session, e: OutreachEnrollment, reason: str) -> None:
    """Opt-out: this address is never emailed again by any sequence (do-not-contact and the email suppression
    list)."""
    if e.status != "unsubscribed":
        dnc.release(e, "unsubscribed", reason)
    dnc.add_dnc(db, e.organization_id, e.application_id, e.email_key, "email", "Unsubscribed (outreach)")
    dnc.suppress_email(db, e.organization_id, e.application_id, e.email_key, "unsubscribed", "Outreach unsubscribe")
    sender.stop_others(db, e, "unsubscribed", "Unsubscribed from another sequence")


def _owner_ctx(db: Session, e: OutreachEnrollment):
    """Act as the person who created the sequence (or an owner) to use the normal promote path."""
    from app.core.errors import Forbidden, NotFound
    from app.models import User
    from app.services.tenancy import resolve_app_context

    s = db.get(OutreachSequence, e.sequence_id)
    for uid in sender.owners(db, e.organization_id, [s.created_by_id if s else None, e.added_by_id]):
        user = db.get(User, uid)
        if user is None:
            continue
        try:
            return resolve_app_context(db, user, e.application_id)
        except (NotFound, Forbidden):  # not a member any more: try the next owner
            continue
    return None


def _promote(db: Session, e: OutreachEnrollment) -> None:
    from app.services.prospects.service import promote_person

    if e.contact_id:
        return
    ctx = _owner_ctx(db, e)
    if ctx is None:
        return
    try:
        with db.begin_nested():
            e.contact_id = promote_person(db, ctx, e.person_id)
    except Exception:  # noqa: BLE001 - the reply is still recorded and shown in the inbox
        log.exception("outreach_promote_failed", enrollment_id=e.id)


def inbox_thread(db: Session, mb: OutreachMailbox, e: OutreachEnrollment, m: OutreachMessage | None, p: Parsed,
                 body: str, now) -> EmailThread:
    """The reply in the unified inbox, threaded with what we sent; answers go out from the same mailbox."""
    t = None
    tid = db.scalar(select(OutreachReply.thread_id).where(OutreachReply.enrollment_id == e.id,
                                                          OutreachReply.thread_id.is_not(None))
                    .order_by(OutreachReply.received_at.desc()).limit(1))
    if tid:
        t = db.get(EmailThread, tid)
    sent = list(db.scalars(select(OutreachMessage).where(OutreachMessage.enrollment_id == e.id,
                                                         OutreachMessage.status.in_(("sent", "bounced")))
                           .order_by(OutreachMessage.step)))
    if t is None:
        s = db.get(OutreachSequence, e.sequence_id)
        subject = SUBJECT_PREFIX.sub("", p.subject or (m.subject if m else "") or "").strip() or "(no subject)"
        t = EmailThread(organization_id=e.organization_id, application_id=e.application_id, contact_id=e.contact_id,
                        subject=subject[:255], from_email=p.from_email[:320] or e.email, from_name=p.from_name[:200]
                        or None, status="open", assignee_id=s.created_by_id if s else None, unread=0,
                        outreach_mailbox_id=mb.id)
        db.add(t)
        db.flush()
        for x in sent:  # what we sent, for context
            db.add(EmailThreadMessage(organization_id=e.organization_id, application_id=e.application_id,
                                      thread_id=t.id, direction="out", from_email=mb.email, from_name=mb.from_name,
                                      to_email=x.to_email, subject=x.subject, body=(x.body_text or "")[:20_000],
                                      message_id_header=x.message_id_header, created_at=x.sent_at or x.created_at))
    elif t.contact_id is None and e.contact_id:
        t.contact_id = e.contact_id
    db.add(EmailThreadMessage(organization_id=e.organization_id, application_id=e.application_id, thread_id=t.id,
                              direction="in", from_email=p.from_email[:320] or None, from_name=p.from_name[:200] or None,
                              to_email=mb.email, subject=p.subject[:500] or None, body=body[:20_000],
                              body_full=(p.text or "")[:1_000_000] or None, message_id_header=p.message_id[:500] or None,
                              created_at=now))
    t.status, t.closed_at = "open", None
    t.unread = (t.unread or 0) + 1
    t.last_message_at, t.last_message_preview = now, " ".join(body.split())[:200] or None
    t.updated_at = now
    db.flush()
    return t


# ------------------------------------------------------------------ the inbound route (send-only Gmail mailboxes)


def process_inbound(db: Session, row, p: Parsed, sent: OutreachMessage) -> str:
    """A reply to an outreach email, routed back through the inbound domain by its signed Reply-To token (does not
    commit). Returns the inbound row's new status."""
    mb = db.get(OutreachMailbox, sent.mailbox_id) if sent.mailbox_id else None
    row.organization_id, row.application_id, row.matched_by = sent.organization_id, sent.application_id, "outreach"
    row.kind = classify(p)
    if mb is None or mb.application_id != sent.application_id:
        return _inbound_done(row, "ignored", "The mailbox this outreach email was sent from was removed")
    uid_key = f"in:{row.id}"
    matched = process_parsed(db, mb, uid_key, p, utcnow(), sent=sent)
    r = db.scalar(select(OutreachReply).where(OutreachReply.mailbox_id == mb.id, OutreachReply.uid_key == uid_key))
    if not matched or r is None:
        return _inbound_done(row, "ignored", "Not a reply to this outreach email")
    row.thread_id = r.thread_id
    e = db.get(OutreachEnrollment, sent.enrollment_id)
    row.contact_id = e.contact_id if e is not None else None
    if r.kind == "reply":
        forward_copy(db, mb, r, p)
        return _inbound_done(row, "replied")
    return _inbound_done(row, "ignored", "Automatic reply (out of office)" if r.kind == "auto_reply" else "Bounce")


def _inbound_done(row, status: str, error: str | None = None) -> str:
    row.status, row.error, row.processed_at = status, (error or None) and error[:500], utcnow()
    return status


def forward_copy(db: Session, mb: OutreachMailbox, r: OutreachReply, p: Parsed) -> bool:
    """Email a copy of a reply to the (send-only) mailbox's own address, so the person sees it in Gmail too. Sent with
    the platform's email (mail to our own customer), Reply-To the prospect: replying in Gmail answers them."""
    from html import escape

    from app.services.mail_templates import RenderedEmail, _layout, branded, product_name
    from app.services.notifications import enqueue_system_email

    if mb.auth_type != "google" or not mb.forward_replies:
        return False
    with branded(mb.organization_id):
        name = p.from_name or p.from_email or "a prospect"
        who = f"{p.from_name} <{p.from_email}>" if p.from_name and p.from_email else name
        subject = f"Reply from {name}: {p.subject or '(no subject)'}"[:250]
        link = f"{brand_links.frontend_base(mb.organization_id)}/apps/{mb.application_id}/chat/inbox" + (
            f"?e={r.thread_id}" if r.thread_id else "")
        text_body = (p.text or r.body or "").strip()[:20_000]
        intro = (f"{who} replied to your outreach email. Reply to this email to answer them from your Gmail, or answer "
                 f"from {product_name()}'s inbox (then their next replies are tracked too).")
        html = _layout(f"Reply from {name}"[:120],
                       f'<p>{escape(intro)}</p><p style="white-space:pre-wrap">{escape(text_body)}</p>',
                       f"Open in {product_name()}", link)
        text = f"{intro}\n\n{text_body}\n\nOpen in {product_name()}: {link}"
        return enqueue_system_email("outreach_reply_forward", mb.email, mb.from_name,
                                    RenderedEmail(subject=subject, html=html, text=text),
                                    idempotency_key=f"outreach-forward:{r.id}", reply_to=p.from_email or None)


def _notify(db: Session, e: OutreachEnrollment, t: EmailThread, body: str, label: str) -> None:
    s = db.get(OutreachSequence, e.sequence_id)
    who = e.email
    word = {"interested": "is interested", "not_interested": "isn't interested",
            "unsubscribe": "asked to unsubscribe"}.get(label, "replied")
    users = [s.created_by_id] if s and s.created_by_id else sender.owners(db, e.organization_id)
    for uid in users:
        notify(db, uid, type_="email_reply", level="info", title=f"{who} {word} ({s.name if s else 'outreach'})"[:160],
               body=" ".join(body.split())[:500], link=f"/apps/{e.application_id}/chat/inbox?e={t.id}",
               organization_id=e.organization_id, application_id=e.application_id)


# ------------------------------------------------------------------ replying from the inbox


def send_inbox_reply(db: Session, t: EmailThread, body: str, user) -> dict:
    """Answer an outreach reply from the unified inbox, through the same mailbox, threaded (commits nothing)."""
    from app.core.errors import ValidationFailed
    from app.services.inbox.inbound import reply_address

    mb = db.get(OutreachMailbox, t.outreach_mailbox_id)
    if mb is None or mb.application_id != t.application_id:
        raise ValidationFailed("The mailbox for this conversation was removed", code="MAILBOX_MISSING")
    if mb.status == "error":
        raise ValidationFailed(f"The mailbox {mb.email} can't sign in. Fix it under Prospects → Mailboxes.",
                               code="MAILBOX_ERROR")
    last_in = db.scalar(select(EmailThreadMessage).where(EmailThreadMessage.thread_id == t.id,
                                                         EmailThreadMessage.direction == "in")
                        .order_by(EmailThreadMessage.created_at.desc()).limit(1))
    to = (last_in.from_email if last_in else None) or t.from_email
    if not to:
        raise ValidationFailed("No address to reply to", code="NO_RECIPIENT")
    refs = [x for x in db.scalars(select(EmailThreadMessage.message_id_header).where(
        EmailThreadMessage.thread_id == t.id, EmailThreadMessage.message_id_header.is_not(None))
        .order_by(EmailThreadMessage.created_at)) if x]
    refs = [r if r.startswith("<") else f"<{r}>" for r in refs]
    subject = t.subject if t.subject.lower().startswith("re:") else f"Re: {t.subject}"
    msg = EmailMessage()
    msg["From"] = formataddr((mb.from_name, mb.email))
    msg["To"] = to
    msg["Subject"] = subject
    msg["Date"] = formatdate()
    msg_id = transport.make_message_id(mb.email.split("@")[-1])
    msg["Message-ID"] = msg_id
    if refs:
        msg["In-Reply-To"] = refs[-1]
        msg["References"] = " ".join(refs[-20:])
    if mb.auth_type == "google":  # keep the conversation coming back through Lead Orbit
        last_sent = db.scalar(select(OutreachReply.message_id).where(
            OutreachReply.thread_id == t.id, OutreachReply.message_id.is_not(None))
            .order_by(OutreachReply.received_at.desc()).limit(1))
        token_to = reply_address(last_sent) if last_sent else None
        if token_to:
            msg["Reply-To"] = formataddr((mb.from_name, token_to))
    text = body.strip() + (f"\n\n{mb.signature.strip()}" if mb.signature else "")
    msg.set_content(text)
    try:
        channels.send(db, mb, msg)
    except transport.TransportError as exc:
        raise ValidationFailed(explain(exc.kind, mb.provider, "smtp", auth_type=mb.auth_type),
                               code="SEND_FAILED") from exc
    return {"to": to, "subject": subject, "message_id": msg_id, "from_email": mb.email, "from_name": mb.from_name}

