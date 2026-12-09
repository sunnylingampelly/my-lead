"""Sending cold email from the customer's own mailboxes (never the shared sending).

tick() (every minute, queue "prospects"): for each active sequence inside its send window, picks due enrollments
(SELECT ... FOR UPDATE SKIP LOCKED), chooses a mailbox (the one already used for this prospect, so follow-ups stay
in the same thread; otherwise rotation: the least used active mailbox that is under today's cap and past its random
spacing), writes the ledger row (unique per enrollment and step) and queues send_message().

send_message() locks the ledger row and re-checks everything right before sending: sequence and mailbox still
active, do-not-contact, suppression, earlier replies / unsubscribes / bounces, missing variables. A row is sent at
most once: it moves to "sending" (committed) before the SMTP call and is never retried after that point. Problems
before sign-in (server down, wrong password) are safe to retry later; a refused recipient is a hard bounce.

Auto-pause: a mailbox whose sign-in fails, or whose bounce rate over its last 50 sends goes above
OUTREACH_BOUNCE_PAUSE_RATE, is paused and its owners are notified.
"""
import random
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.logging import get_logger
from app.models import OrganizationMember
from app.models.outreach import OutreachEnrollment, OutreachMailbox, OutreachMessage, OutreachSequence
from app.services.notification_service import notify
from app.services.outreach import channels, dnc, render, schedule, transport
from app.services.outreach.presets import explain
from app.utils.time import as_utc, utcnow

log = get_logger(__name__)
RETRY_AFTER = timedelta(minutes=30)
WAIT_AFTER = timedelta(minutes=15)
BOUNCE_WINDOW = 50
STOP_STATUS = {"dnc": "stopped", "excluded": "stopped", "suppressed": "unsubscribed", "contacted": "stopped"}


# ------------------------------------------------------------------ owners and auto-pause


def owners(db: Session, organization_id: str, extra: list[str | None] = ()) -> list[str]:
    ids = list(db.scalars(select(OrganizationMember.user_id).where(
        OrganizationMember.organization_id == organization_id, OrganizationMember.role_key.in_(("owner", "admin")))))
    return list(dict.fromkeys([x for x in [*extra, *ids] if x]))


def pause_mailbox(db: Session, mb: OutreachMailbox, reason: str, message: str) -> None:
    if mb.status != "active":
        mb.last_error = message[:500]
        return
    mb.status = "error" if reason in ("auth", "imap") else "paused"
    mb.paused_reason, mb.last_error = reason, message[:500]
    title = {"bounces": f"Mailbox {mb.email} paused: too many bounces",
             "auth": f"Mailbox {mb.email} can't sign in",
             "imap": f"Mailbox {mb.email}: replies can't be read"}.get(reason, f"Mailbox {mb.email} paused")
    for uid in owners(db, mb.organization_id, [mb.created_by_id]):
        notify(db, uid, type_="outreach_mailbox_paused", level="warning", title=title[:160], body=message[:500],
               link=f"/apps/{mb.application_id}/prospects?tab=mailboxes", organization_id=mb.organization_id,
               application_id=mb.application_id)
    log.warning("outreach_mailbox_paused", mailbox_id=mb.id, reason=reason)


def check_bounce_rate(db: Session, mb: OutreachMailbox) -> None:
    rows = list(db.scalars(select(OutreachMessage.status).where(
        OutreachMessage.mailbox_id == mb.id, OutreachMessage.status.in_(("sent", "bounced")))
        .order_by(OutreachMessage.sent_at.desc()).limit(BOUNCE_WINDOW)))
    bounced = sum(1 for s in rows if s == "bounced")
    # Small samples: 3 bounces always pause; from 10 sends, any rate above the limit does.
    if bounced >= 3 or (len(rows) >= 10 and bounced / len(rows) > settings.OUTREACH_BOUNCE_PAUSE_RATE):
        pause_mailbox(db, mb, "bounces", f"{bounced} of the last {len(rows)} emails bounced. Check your list, then "
                                         "resume the mailbox. Bounced addresses are on do-not-contact.")


# ------------------------------------------------------------------ the tick


def _usable(mb: OutreachMailbox, sent: dict[str, int], now) -> bool:
    if mb.status != "active":
        return False
    if mb.auth_type == "google" and not channels.inbound_ready():
        return False  # replies to a send-only Gmail could never be seen
    if mb.next_send_at is not None and as_utc(mb.next_send_at) > now:
        return False
    return sent.get(mb.id, 0) < schedule.daily_cap(mb, now)


def pick_mailbox(e: OutreachEnrollment, mbs: list[OutreachMailbox], sent: dict[str, int], now) -> OutreachMailbox | None:
    """Follow-ups wait for the mailbox that sent step 1 (same thread); first emails rotate across the sequence's
    mailboxes, least used first."""
    by_id = {m.id: m for m in mbs}
    if e.mailbox_id and e.current_step > 0 and e.mailbox_id in by_id:
        mb = by_id[e.mailbox_id]
        return mb if _usable(mb, sent, now) else None
    usable = [m for m in mbs if _usable(m, sent, now)]
    if not usable:
        return None
    return min(usable, key=lambda m: (sent.get(m.id, 0), as_utc(m.last_sent_at).timestamp() if m.last_sent_at else 0))


def plan(db: Session, now=None, rng: random.Random | None = None) -> list[str]:
    """Claim due sends (commits). Returns the ledger row ids to send."""
    from app.services.billing import plans
    from app.services.outreach.service import org_room_today, sent_24h

    now = now or utcnow()
    out: list[str] = []
    room: dict[str, int | None] = {}  # per organization: the plan's cold emails a day still free
    seqs = list(db.scalars(select(OutreachSequence).where(OutreachSequence.status == "active")))
    for s in seqs:
        if not schedule.in_window(s, now) or not s.mailbox_ids:
            continue
        if not plans.has_feature(db, s.organization_id, "prospects"):
            continue  # downgraded to Starter: nothing is sent until Pro again
        due = list(db.scalars(select(OutreachEnrollment).where(
            OutreachEnrollment.sequence_id == s.id, OutreachEnrollment.status == "active",
            OutreachEnrollment.next_send_at.is_not(None), OutreachEnrollment.next_send_at <= now)
            .order_by(OutreachEnrollment.next_send_at, OutreachEnrollment.id)
            .limit(settings.OUTREACH_SEND_BATCH).with_for_update(skip_locked=True)))
        if not due:
            db.commit()
            continue
        mbs = list(db.scalars(select(OutreachMailbox).where(OutreachMailbox.id.in_(s.mailbox_ids))
                              .with_for_update(skip_locked=True)))
        sent = sent_24h(db, [m.id for m in mbs], now)
        if s.organization_id not in room:
            room[s.organization_id] = org_room_today(db, s.organization_id, now)
        for e in due:
            if room[s.organization_id] is not None and room[s.organization_id] <= 0:
                break  # the plan's daily cold emails are used up: these wait for tomorrow
            if e.current_step >= len(s.steps or []):
                dnc.release(e, "completed")
                continue
            mb = pick_mailbox(e, mbs, sent, now)
            if mb is None:
                continue
            m = OutreachMessage(organization_id=e.organization_id, application_id=e.application_id,
                                enrollment_id=e.id, sequence_id=s.id, step=e.current_step, mailbox_id=mb.id,
                                to_email=e.email, status="queued", created_at=now)
            try:
                with db.begin_nested():
                    db.add(m)
                    db.flush()
            except IntegrityError:
                log.warning("outreach_step_already_claimed", enrollment_id=e.id, step=e.current_step)
                e.next_send_at = None  # the existing row decides what happens next
                continue
            e.mailbox_id, e.next_send_at = mb.id, None
            mb.next_send_at = now + timedelta(seconds=schedule.spacing_seconds(mb, rng))
            sent[mb.id] = sent.get(mb.id, 0) + 1
            if room[s.organization_id] is not None:
                room[s.organization_id] -= 1
            out.append(m.id)
        db.commit()
    return out


def tick(now=None) -> dict:
    from app.core.database import SessionLocal
    from app.tasks.outreach import send_outreach_message
    from app.workers.dispatch import dispatch

    with SessionLocal() as db:
        ids = plan(db, now)
    for mid in ids:
        dispatch(send_outreach_message, mid)
    return {"queued": len(ids)}


# ------------------------------------------------------------------ one send


def _message_id_domain(mb: OutreachMailbox) -> str:
    return mb.email.split("@")[-1]


def _gmail_thread(db: Session, e: OutreachEnrollment) -> str | None:
    return db.scalar(select(OutreachMessage.provider_thread_id).where(
        OutreachMessage.enrollment_id == e.id, OutreachMessage.status == "sent",
        OutreachMessage.provider_thread_id.is_not(None)).order_by(OutreachMessage.step).limit(1))


def _thread_refs(db: Session, e: OutreachEnrollment) -> list[str]:
    return [x for x in db.scalars(select(OutreachMessage.message_id_header).where(
        OutreachMessage.enrollment_id == e.id, OutreachMessage.status.in_(("sent",)),
        OutreachMessage.message_id_header.is_not(None)).order_by(OutreachMessage.step)) if x]


def _drop(db: Session, m: OutreachMessage, e: OutreachEnrollment | None, retry_at=None) -> None:
    """Give the claim back (nothing was sent): the step can be claimed again later."""
    db.delete(m)
    if e is not None and e.status == "active":
        e.next_send_at = retry_at or (utcnow() + WAIT_AFTER)


def send_message(db: Session, message_id: str, now=None) -> str:
    """Send one ledger row (commits). Returns what happened."""
    from app.services.billing import plans
    from app.services.inbox.inbound import reply_address
    from app.services.outreach import oauth
    from app.services.outreach.presets import NO_INBOUND
    from app.services.outreach.service import _footer, missing_now, step_template, step_variant, values

    now = now or utcnow()
    m = db.scalar(select(OutreachMessage).where(OutreachMessage.id == message_id).with_for_update())
    if m is None or m.status != "queued":
        db.rollback()
        return "skipped"
    e = db.scalar(select(OutreachEnrollment).where(OutreachEnrollment.id == m.enrollment_id).with_for_update())
    s = db.get(OutreachSequence, m.sequence_id)
    mb = db.get(OutreachMailbox, m.mailbox_id) if m.mailbox_id else None
    if e is None or s is None or e.status != "active" or e.current_step != m.step:
        m.status, m.error = "failed", "Cancelled: the prospect is no longer in an active state"
        db.commit()
        return "cancelled"
    if s.status != "active" or mb is None or mb.status != "active" or not plans.has_feature(
            db, s.organization_id, "prospects"):
        _drop(db, m, e)
        db.commit()
        return "waiting"
    blocker = dnc.send_blocker(db, e)
    if blocker:
        m.status, m.error = "failed", f"Not sent: {dnc.REASONS[blocker]}"
        dnc.release(e, STOP_STATUS.get(blocker, "stopped"), dnc.REASONS[blocker])
        db.commit()
        return "blocked"
    missing = missing_now(db, s, e)
    if missing:
        _drop(db, m, None)
        e.status, e.next_send_at = "needs_attention", None
        e.attention = ("No value for " + ", ".join("{{" + x + "}}" for x in missing))[:300]
        db.commit()
        return "needs_attention"
    footer = _footer(s, mb)
    if not footer:
        _drop(db, m, None)
        e.status, e.next_send_at = "needs_attention", None
        e.attention = "Add your postal address (footer) to the sequence or the mailbox"
        db.commit()
        return "needs_attention"

    reply_to = None
    if mb.auth_type == "google":
        # Lead Orbit can't read a send-only Gmail: replies come back through the inbound email domain.
        reply_to = reply_address(m.id) if channels.inbound_ready() else None
        if not reply_to:
            _drop(db, m, e, retry_at=now + RETRY_AFTER)
            mb.last_error = NO_INBOUND[:500]
            db.commit()
            return "waiting"
    if mb.auth_type in ("google", "microsoft"):
        try:  # a fresh access token now, so the send itself rarely has to refresh (and a rotated token is kept)
            oauth.access_token(db, mb)
        except oauth.MailboxRevoked:
            _drop(db, m, e, retry_at=now + RETRY_AFTER)
            db.commit()
            return "mailbox_error"
        except oauth.OAuthError as exc:
            db.rollback()
            return _failed(db, m.id, transport.TransportError(exc.kind, exc.detail, "login"), now)

    subject_t, body_t = step_template(s, e, m.step)
    m.variant = step_variant(s, e, m.step)
    d = render.draft(subject_t, body_t, values(db, e, mb))
    refs = _thread_refs(db, e) if m.step > 0 else []
    thread = _gmail_thread(db, e) if m.step > 0 and mb.auth_type == "google" else None
    msg_id = transport.make_message_id(_message_id_domain(mb))
    msg = render.build_message(from_email=mb.email, from_name=mb.from_name, to_email=e.email, subject=d.subject,
                               body=d.text, signature=mb.signature, footer=footer, enrollment_id=e.id,
                               message_id=msg_id, in_reply_to=refs[-1] if refs else None, references=refs,
                               reply_to=reply_to)
    m.status, m.subject, m.body_text, m.message_id_header = "sending", d.subject[:500], d.text, msg_id
    db.commit()  # point of no return: from here this row is never sent again

    try:
        mb = db.get(OutreachMailbox, m.mailbox_id)
        result = channels.send(db, mb, msg, thread_id=thread)
    except transport.TransportError as exc:
        return _failed(db, m.id, exc, now)
    m = db.get(OutreachMessage, m.id)
    e = db.scalar(select(OutreachEnrollment).where(OutreachEnrollment.id == m.enrollment_id).with_for_update())
    s = db.get(OutreachSequence, m.sequence_id)
    mb = db.get(OutreachMailbox, m.mailbox_id)
    m.status, m.sent_at = "sent", now
    if result.message_id:
        m.message_id_header = result.message_id[:255]
    if result.thread_id:
        m.provider_thread_id = result.thread_id[:255]
    mb.last_sent_at = now
    if e is not None:
        e.last_sent_at = now
        e.current_step = m.step + 1
        if e.status == "active":
            if e.current_step >= len(s.steps or []):
                dnc.release(e, "completed")
            else:
                e.next_send_at = schedule.follow_up_at(s, now, (s.steps[e.current_step] or {}).get("delay_days", 3))
    db.commit()
    return "sent"


def _failed(db: Session, message_id: str, exc: transport.TransportError, now) -> str:
    # A revoked grant already paused the mailbox (and notified): keep that before going back to the row.
    if exc.kind == "revoked":
        db.commit()
    else:
        db.rollback()
    m = db.scalar(select(OutreachMessage).where(OutreachMessage.id == message_id).with_for_update())
    e = db.scalar(select(OutreachEnrollment).where(OutreachEnrollment.id == m.enrollment_id).with_for_update())
    mb = db.get(OutreachMailbox, m.mailbox_id) if m.mailbox_id else None
    provider = mb.provider if mb else "custom"
    text = explain(exc.kind, provider, "smtp", auth_type=mb.auth_type if mb else None)
    log.info("outreach_send_failed", message_id=m.id, kind=exc.kind, stage=exc.stage)
    if exc.kind == "rejected":
        m.status, m.error, m.bounced_at = "bounced", f"Refused by the recipient's server: {exc.detail}"[:500], now
        if e is not None:
            bounce(db, e, f"Refused at send: {exc.detail}"[:200], domain_gone=_domain_gone(exc.detail))
        if mb is not None:
            check_bounce_rate(db, mb)
        db.commit()
        return "bounced"
    if exc.stage == "login" and exc.kind in ("connect", "tls", "blocked", "other", "limit"):
        # Nothing was handed over: try again later.
        _drop(db, m, e, retry_at=now + RETRY_AFTER)
        if mb is not None:
            mb.last_error = text[:500]
        db.commit()
        return "retry"
    if exc.kind in ("auth", "app_password", "auth_disabled", "sender", "revoked", "consent", "scope"):
        if exc.stage == "login":
            _drop(db, m, e, retry_at=now + RETRY_AFTER)
        else:
            m.status, m.error = "failed", text[:500]
            if e is not None:
                e.status, e.attention = "needs_attention", f"Sending failed: {text}"[:300]
        if mb is not None:
            pause_mailbox(db, mb, "auth", text)
        db.commit()
        return "mailbox_error"
    # Failed while sending: it may or may not have gone out, so it is never retried automatically.
    m.status, m.error = "failed", f"{text} ({exc.detail})"[:500]
    if e is not None:
        e.status, e.next_send_at = "needs_attention", None
        e.attention = "Sending failed part-way. Check the mailbox's Sent folder, then retry or stop."[:300]
    db.commit()
    return "failed"


DOMAIN_GONE = ("domain not found", "host or domain name not found", "no such domain", "nxdomain",
               "domain does not exist", "unrouteable address", "no mx", "name or service not known",
               "unrouteable domain")


def _domain_gone(text: str | None) -> bool:
    low = (text or "").lower()
    return any(x in low for x in DOMAIN_GONE)


def bounce(db: Session, e: OutreachEnrollment, reason: str, domain_gone: bool = False) -> None:
    """A hard bounce: the enrollment ends and the address (or, when the domain doesn't exist, the domain) goes on
    do-not-contact. Every other live enrollment for the address stops too."""
    dnc.release(e, "bounced", reason)
    dnc.add_dnc(db, e.organization_id, e.application_id, e.email_key, "email", "Bounced (outreach)")
    if domain_gone and settings.OUTREACH_DNC_DOMAIN_ON_DOMAIN_BOUNCE:
        dnc.add_dnc(db, e.organization_id, e.application_id, e.email_key.split("@")[-1], "domain",
                    "Domain doesn't receive email (outreach bounce)")
    stop_others(db, e, "bounced", "The address bounced in another sequence")


def stop_others(db: Session, e: OutreachEnrollment, status: str, reason: str) -> None:
    for other in db.scalars(select(OutreachEnrollment).where(
            OutreachEnrollment.application_id == e.application_id, OutreachEnrollment.email_key == e.email_key,
            OutreachEnrollment.id != e.id, OutreachEnrollment.live_key.is_not(None))):
        dnc.release(other, status if status != "replied" else "stopped", reason)


# ------------------------------------------------------------------ personal lines (AI, metered)


def personal_lines(sequence_id: str) -> dict:
    from app.core.database import SessionLocal
    from app.core.errors import ValidationFailed
    from app.services.ai_team import llm
    from app.services.outreach import ai
    from app.services.outreach.service import arm

    done = failed = 0
    with SessionLocal() as db:
        s = db.get(OutreachSequence, sequence_id)
        if s is None:
            return {"done": 0, "failed": 0}
        ids = list(db.scalars(select(OutreachEnrollment.id).where(
            OutreachEnrollment.sequence_id == s.id, OutreachEnrollment.personal_line_status == "pending")))
        for eid in ids:
            e = db.scalar(select(OutreachEnrollment).where(OutreachEnrollment.id == eid).with_for_update())
            if e is None or e.personal_line_status != "pending":
                db.rollback()
                continue
            try:
                line, _sim = ai.personal_line(db, e)
            except (ValidationFailed, llm.LlmError) as exc:
                e.personal_line_status = "failed"
                e.attention = (e.attention or f"Personal line: {exc}")[:300]
                db.commit()
                failed += 1
                if isinstance(exc, ValidationFailed):  # the wallet ran out: the rest would fail too
                    db.execute(OutreachEnrollment.__table__.update().where(
                        OutreachEnrollment.sequence_id == s.id, OutreachEnrollment.personal_line_status == "pending")
                        .values(personal_line_status="failed"))
                    db.commit()
                    break
                continue
            e.personal_line, e.personal_line_status = line, "ready"
            if e.status in ("queued", "pending_approval", "needs_attention"):
                arm(db, s, e)
            db.commit()
            done += 1
    return {"done": done, "failed": failed}
