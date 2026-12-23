"""Outreach for the API: mailboxes (connect, test, caps, warm-up), sequences (steps, schedule, launch with the
compliance acknowledgement), adding prospects with an eligibility report, the review queue, enrollments and stats.

Rules enforced here and again at send time (sender.py): Pro only; cold email leaves only from the customer's own
mailboxes; do-not-contact, suppression and one live sequence per address; guessed addresses only when the sequence
allows them; a footer with the sender's postal address before launch. No open tracking (pixels hurt cold email
deliverability), so stats count sends, replies, bounces and unsubscribes.
"""
import hashlib
import re

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.crypto import decrypt_str, encrypt_str
from app.core.errors import Conflict, NotFound, ValidationFailed
from app.core.permissions import Perm
from app.models import User
from app.models.outreach import (
    LIVE_STATUSES,
    OutreachAcknowledgement,
    OutreachEnrollment,
    OutreachMailbox,
    OutreachMessage,
    OutreachReply,
    OutreachSequence,
)
from app.models.prospects import ProspectCompany, ProspectPerson
from app.schemas.outreach import (
    AddProspects,
    EnrollmentUpdate,
    MailboxCreate,
    MailboxTest,
    MailboxUpdate,
    SequenceCreate,
    SequenceUpdate,
)
from app.services import audit_service
from app.services.outreach import dnc, render, schedule, transport
from app.services.outreach.presets import PRESETS, explain
from app.services.tenancy import AppContext
from app.utils.time import utcnow

ACK_VERSION = "2026-12"
ACK_STATEMENT = ("I will email only business addresses, for legitimate business-to-business purposes; I will honour "
                 "every opt-out immediately; and I will comply with India's Digital Personal Data Protection Act, "
                 "2023 and the anti-spam laws of each recipient's country.")
LEGAL_NOTE = ("Cold email to individuals (rather than to people in their business role) may need legal review in "
              "some countries. Lead Orbit sends only from your own mailboxes, adds an unsubscribe link to every "
              "email and keeps your do-not-contact list.")
NO_TRACKING_NOTE = ("Opens aren't tracked: tracking pixels hurt the deliverability of cold email. Replies, bounces "
                    "and unsubscribes are counted.")
MAX_ADD = 5000


def _audit(db: Session, ctx: AppContext, action: str, kind: str, rid: str | None, summary: str) -> None:
    audit_service.record(db, action, actor_user_id=ctx.user.id if ctx.user else None,
                         organization_id=ctx.organization_id, application_id=ctx.application_id,
                         target_type=kind, target_id=rid, summary=summary[:255])


def _gate(db: Session, ctx: AppContext) -> None:
    from app.services.billing import plans

    plans.require_feature(db, ctx.organization_id, "prospects")


def plan_limits(db: Session, organization_id: str) -> dict | None:
    """Starter's cold outbound allowance and what's left (None on Pro: no caps)."""
    from app.services.billing import plans
    from app.services.prospects.engine import month_room

    caps = {k: plans.limit(db, organization_id, k) for k in
            ("outreach_mailboxes", "outreach_sequences", "outreach_emails_per_day", "prospects_per_month")}
    if all(v is None for v in caps.values()):
        return None
    return {"mailboxes": caps["outreach_mailboxes"], "sequences": caps["outreach_sequences"],
            "emails_per_day": caps["outreach_emails_per_day"], "emails_left_today": org_room_today(db, organization_id),
            "prospects_per_month": caps["prospects_per_month"], "prospects_left": month_room(db, organization_id)}


def check_mailbox_limit(db: Session, organization_id: str) -> None:
    """Before connecting one more mailbox (Starter: 1)."""
    from app.services.billing import plans

    used = db.scalar(select(func.count(OutreachMailbox.id)).where(
        OutreachMailbox.organization_id == organization_id)) or 0
    plans.check_limit(db, organization_id, "outreach_mailboxes", used)


def check_sequence_limit(db: Session, s: OutreachSequence) -> None:
    """Before (re)starting a sequence: how many may run at once (Starter: 1)."""
    from app.services.billing import plans

    used = db.scalar(select(func.count(OutreachSequence.id)).where(
        OutreachSequence.organization_id == s.organization_id, OutreachSequence.status == "active",
        OutreachSequence.id != s.id)) or 0
    plans.check_limit(db, s.organization_id, "outreach_sequences", used)


def org_room_today(db: Session, organization_id: str, now=None) -> int | None:
    """Cold emails the plan still allows in the last 24 hours across the organization; None = no plan cap."""
    from datetime import timedelta

    from app.services.billing import plans

    cap = plans.limit(db, organization_id, "outreach_emails_per_day")
    if cap is None:
        return None
    since = (now or utcnow()) - timedelta(hours=24)
    used = db.scalar(select(func.count(OutreachMessage.id)).where(
        OutreachMessage.organization_id == organization_id,
        OutreachMessage.status.in_(("queued", "sending", "sent", "bounced")),
        or_(OutreachMessage.sent_at >= since,
            OutreachMessage.sent_at.is_(None) & (OutreachMessage.created_at >= since)))) or 0
    return max(cap - used, 0)


# ------------------------------------------------------------------ meta


def acknowledgement(db: Session, application_id: str) -> OutreachAcknowledgement | None:
    return db.scalar(select(OutreachAcknowledgement).where(OutreachAcknowledgement.application_id == application_id))


def meta(db: Session, ctx: AppContext) -> dict:
    from app.services.billing import plans
    from app.services.outreach.ai import llm

    ctx.require(Perm.OUTREACH_READ)
    ack = acknowledgement(db, ctx.application_id)
    who = db.get(User, ack.user_id) if ack and ack.user_id else None
    from app.core.config import settings

    return {
        "enabled": plans.has_feature(db, ctx.organization_id, "prospects"),
        "presets": [{"key": k, **v} for k, v in PRESETS.items()],
        "variables": [{"key": k, "label": v} for k, v in render.VARIABLES.items()],
        "limits": {"default_daily_cap": settings.OUTREACH_DEFAULT_DAILY_CAP,
                   "max_daily_cap": settings.OUTREACH_MAX_DAILY_CAP, "warmup_start": settings.OUTREACH_WARMUP_START,
                   "warmup_step": settings.OUTREACH_WARMUP_STEP,
                   "min_delay_seconds": settings.OUTREACH_MIN_DELAY_SECONDS,
                   "max_delay_seconds": settings.OUTREACH_MAX_DELAY_SECONDS},
        "acknowledgement": {"accepted": ack is not None, "accepted_at": ack.accepted_at if ack else None,
                            "by": who.full_name if who else None, "version": ack.version if ack else None},
        "statement": ACK_STATEMENT, "legal_note": LEGAL_NOTE, "tracking_note": NO_TRACKING_NOTE,
        "ai_simulated": not llm.configured(),
        "plan_limits": plan_limits(db, ctx.organization_id),
        "oauth": oauth_meta(),
        "skip_reasons": dnc.REASONS,
    }


def oauth_meta() -> dict:
    from app.services.outreach import oauth_api
    from app.services.outreach.channels import inbound_ready

    return {"microsoft": {"available": oauth_api.microsoft_configured(),
                          "admin_consent_url": oauth_api.admin_consent_url()},
            "google": {"available": oauth_api.google_configured()},
            "inbound_ready": inbound_ready()}


# ------------------------------------------------------------------ mailboxes


def config(mb: OutreachMailbox) -> transport.MailboxConfig:
    return transport.MailboxConfig(email=mb.email, username=mb.username, password=decrypt_str(mb.password_enc),
                                   smtp_host=mb.smtp_host, smtp_port=mb.smtp_port, smtp_security=mb.smtp_security,
                                   imap_host=mb.imap_host, imap_port=mb.imap_port, imap_security=mb.imap_security)


def sent_24h(db: Session, mailbox_ids: list[str], now=None) -> dict[str, int]:
    from datetime import timedelta

    if not mailbox_ids:
        return {}
    since = (now or utcnow()) - timedelta(hours=24)
    rows = db.execute(select(OutreachMessage.mailbox_id, func.count()).where(
        OutreachMessage.mailbox_id.in_(mailbox_ids), OutreachMessage.status.in_(("queued", "sending", "sent", "bounced")),
        or_(OutreachMessage.sent_at >= since, OutreachMessage.sent_at.is_(None) & (OutreachMessage.created_at >= since)))
        .group_by(OutreachMessage.mailbox_id)).all()
    return {k: int(v) for k, v in rows}


def default_from_name(email: str) -> str:
    local = email.split("@")[0].replace(".", " ").replace("_", " ").replace("-", " ")
    return " ".join(w.capitalize() for w in local.split()) or email


def reply_tracking(mb: OutreachMailbox) -> str:
    """mailbox: Lead Orbit reads the mailbox; inbound: replies come through the inbound domain (send-only Gmail);
    missing: a send-only mailbox while the platform has no inbound domain (it can't send)."""
    from app.services.outreach.channels import inbound_ready, reads_replies

    if reads_replies(mb):
        return "mailbox"
    return "inbound" if inbound_ready() else "missing"


def mailbox_out(mb: OutreachMailbox, sent: int = 0) -> dict:
    now = utcnow()
    oauth_mb = mb.auth_type in ("google", "microsoft")
    return {"id": mb.id, "email": mb.email, "from_name": mb.from_name, "provider": mb.provider,
            "auth_type": mb.auth_type, "account": mb.oauth_account if oauth_mb else None,
            "connected_at": mb.oauth_connected_at if oauth_mb else None,
            "needs_reconnect": bool(oauth_mb and mb.status == "error" and mb.paused_reason in ("auth", "imap")),
            "reply_tracking": reply_tracking(mb), "forward_replies": bool(mb.forward_replies),
            "smtp_host": mb.smtp_host, "smtp_port": mb.smtp_port, "smtp_security": mb.smtp_security,
            "imap_host": mb.imap_host, "imap_port": mb.imap_port, "imap_security": mb.imap_security,
            "username": mb.username, "has_password": bool(mb.password_enc),
            "has_oauth": bool(mb.oauth_refresh_enc), "daily_cap": mb.daily_cap,
            "cap_today": schedule.daily_cap(mb, now), "sent_24h": sent, "warmup": mb.warmup,
            "warmup_started_at": mb.warmup_started_at, "min_delay_seconds": mb.min_delay_seconds,
            "max_delay_seconds": mb.max_delay_seconds, "signature": mb.signature, "footer": mb.footer,
            "status": mb.status, "paused_reason": mb.paused_reason, "last_error": mb.last_error,
            "last_tested_at": mb.last_tested_at, "last_sent_at": mb.last_sent_at, "last_checked_at": mb.last_checked_at,
            "created_at": mb.created_at}


def mailbox_dns(db: Session, ctx: AppContext, mailbox_id: str, selector: str | None = None,
                force: bool = False) -> dict:
    """Domain health of a mailbox: SPF, DKIM, DMARC and MX for the domain it sends from."""
    from app.services.outreach import dns

    mb = _mailbox(db, ctx, mailbox_id)
    sel = (selector or "").strip().lower() or None
    if sel and not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,62}", sel):
        raise ValidationFailed("Enter a DKIM selector like 'google' or 'selector1'.", code="INVALID_SELECTOR")
    return {"mailbox_id": mb.id, **dns.check(mb.email, mb.provider, mb.auth_type, mb.smtp_host, sel, force)}


def _mailbox(db: Session, ctx: AppContext, mailbox_id: str) -> OutreachMailbox:
    mb = db.get(OutreachMailbox, mailbox_id)
    if mb is None or mb.application_id != ctx.application_id:
        raise NotFound("Mailbox not found")
    return mb


def list_mailboxes(db: Session, ctx: AppContext) -> list[dict]:
    ctx.require(Perm.OUTREACH_READ)
    rows = list(db.scalars(select(OutreachMailbox).where(OutreachMailbox.application_id == ctx.application_id)
                           .order_by(OutreachMailbox.created_at)))
    sent = sent_24h(db, [m.id for m in rows])
    return [mailbox_out(m, sent.get(m.id, 0)) for m in rows]


def run_test(cfg: transport.MailboxConfig, provider: str) -> dict:
    """Check SMTP sign-in and IMAP sign-in separately, with an explanation for each failure."""
    out: dict = {}
    for proto, fn in (("smtp", transport.smtp_check), ("imap", transport.imap_check)):
        try:
            fn(cfg)
            out[proto] = {"ok": True, "kind": None, "error": None, "detail": None}
        except transport.TransportError as exc:
            out[proto] = {"ok": False, "kind": exc.kind, "error": explain(exc.kind, provider, proto),
                          "detail": exc.detail or None}
    out["ok"] = out["smtp"]["ok"] and out["imap"]["ok"]
    return out


def _cfg_from(body: MailboxTest) -> transport.MailboxConfig:
    return transport.MailboxConfig(email=str(body.email).lower(), username=(body.username or str(body.email)).strip(),
                                   password=body.password, smtp_host=body.smtp_host, smtp_port=body.smtp_port,
                                   smtp_security=body.smtp_security, imap_host=body.imap_host,
                                   imap_port=body.imap_port, imap_security=body.imap_security)


def test_settings(db: Session, ctx: AppContext, body: MailboxTest) -> dict:
    ctx.require(Perm.SETTINGS_WRITE)
    _gate(db, ctx)
    return run_test(_cfg_from(body), body.provider)


def create_mailbox(db: Session, ctx: AppContext, body: MailboxCreate) -> OutreachMailbox:
    ctx.require(Perm.SETTINGS_WRITE)
    _gate(db, ctx)
    email = str(body.email).lower()
    if db.scalar(select(OutreachMailbox.id).where(OutreachMailbox.application_id == ctx.application_id,
                                                  OutreachMailbox.email == email)):
        raise Conflict("This mailbox is already connected", code="MAILBOX_EXISTS")
    check_mailbox_limit(db, ctx.organization_id)
    cfg = _cfg_from(body)
    now = utcnow()
    result = None
    if not body.skip_test:
        result = run_test(cfg, body.provider)
        if not result["ok"]:
            raise ValidationFailed("The connection test failed. Fix the settings and try again.",
                                   code="MAILBOX_TEST_FAILED", details=result)
    mb = OutreachMailbox(organization_id=ctx.organization_id, application_id=ctx.application_id, email=email,
                         from_name=body.from_name.strip(), provider=body.provider, smtp_host=body.smtp_host,
                         smtp_port=body.smtp_port, smtp_security=body.smtp_security, imap_host=body.imap_host,
                         imap_port=body.imap_port, imap_security=body.imap_security, username=cfg.username,
                         password_enc=encrypt_str(body.password), daily_cap=body.daily_cap, warmup=body.warmup,
                         warmup_started_at=now if body.warmup else None, min_delay_seconds=body.min_delay_seconds,
                         max_delay_seconds=body.max_delay_seconds, signature=(body.signature or "").strip() or None,
                         footer=(body.footer or "").strip() or None, status="active",
                         last_tested_at=now if result else None, created_by_id=ctx.user.id if ctx.user else None)
    db.add(mb)
    db.flush()
    _audit(db, ctx, "outreach_mailbox.connected", "outreach_mailbox", mb.id, f"Connected mailbox {email}")
    return mb


def update_mailbox(db: Session, ctx: AppContext, mailbox_id: str, body: MailboxUpdate) -> tuple[OutreachMailbox, dict | None]:
    ctx.require(Perm.SETTINGS_WRITE)
    _gate(db, ctx)
    mb = _mailbox(db, ctx, mailbox_id)
    data = body.model_dump(exclude_unset=True)
    server_keys = ("smtp_host", "smtp_port", "smtp_security", "imap_host", "imap_port", "imap_security", "username",
                   "password")
    changed_server = any(data.get(k) is not None for k in server_keys)
    signed_in = mb.auth_type in ("google", "microsoft")
    if signed_in and (changed_server or data.get("provider") is not None):
        raise ValidationFailed("This mailbox is signed in with Microsoft or Google: it has no server settings or "
                               "password. Reconnect it to change the account.", code="OAUTH_MAILBOX")
    if data.get("forward_replies") is not None:
        mb.forward_replies = data["forward_replies"]
    for k in ("from_name", "provider", "daily_cap", "min_delay_seconds", "max_delay_seconds", *server_keys[:-1]):
        if data.get(k) is not None:
            setattr(mb, k, data[k].strip() if isinstance(data[k], str) else data[k])
    if data.get("password"):
        mb.password_enc = encrypt_str(data["password"])
    for k in ("signature", "footer"):
        if k in data:
            setattr(mb, k, (data[k] or "").strip() or None)
    if mb.max_delay_seconds < mb.min_delay_seconds:
        raise ValidationFailed("The longest gap must be at least the shortest gap", code="INVALID_DELAYS")
    if data.get("warmup") is not None:
        mb.warmup = data["warmup"]
        if mb.warmup and mb.warmup_started_at is None:
            mb.warmup_started_at = utcnow()
    result = None
    if changed_server:
        result = run_test(config(mb), mb.provider)
        mb.last_tested_at = utcnow()
        if not result["ok"]:
            raise ValidationFailed("The connection test failed. Fix the settings and try again.",
                                   code="MAILBOX_TEST_FAILED", details=result)
        if mb.status == "error":
            mb.status, mb.paused_reason, mb.last_error = "active", None, None
    if data.get("status") == "paused":
        mb.status, mb.paused_reason = "paused", "manual"
    elif data.get("status") == "active" and mb.status != "active":
        if signed_in and mb.status == "error":
            from app.services.outreach import channels

            result = channels.test(db, mb)
            mb.last_tested_at = utcnow()
            if not result["smtp"]["ok"]:
                raise ValidationFailed(result["smtp"]["error"] or "Reconnect this mailbox", code="RECONNECT_REQUIRED",
                                       details=result)
        mb.status, mb.paused_reason, mb.last_error = "active", None, None
    return mb, result


def test_mailbox(db: Session, ctx: AppContext, mailbox_id: str) -> dict:
    ctx.require(Perm.SETTINGS_WRITE)
    _gate(db, ctx)
    mb = _mailbox(db, ctx, mailbox_id)
    from app.services.outreach import channels

    result = channels.test(db, mb)
    mb.last_tested_at = utcnow()
    if result["ok"] and mb.status == "error":
        mb.status, mb.paused_reason, mb.last_error = "active", None, None
    elif not result["ok"]:
        failed = result["smtp"] if not result["smtp"]["ok"] else result["imap"]
        mb.last_error = (failed["error"] or "")[:500]
    return result


def delete_mailbox(db: Session, ctx: AppContext, mailbox_id: str) -> str | None:
    """Remove a mailbox; a signed-in one gives its access back (revoked at Google). Returns a note for the person."""
    from app.services.outreach import oauth

    ctx.require(Perm.SETTINGS_WRITE)
    mb = _mailbox(db, ctx, mailbox_id)
    note = oauth.disconnect(db, mb) if mb.auth_type in ("google", "microsoft") else None
    for s in db.scalars(select(OutreachSequence).where(OutreachSequence.application_id == ctx.application_id)):
        if mb.id in (s.mailbox_ids or []):
            s.mailbox_ids = [x for x in s.mailbox_ids if x != mb.id]
    how = {"google": " (signed in with Google)", "microsoft": " (signed in with Microsoft)"}.get(mb.auth_type, "")
    _audit(db, ctx, "outreach_mailbox.deleted" if not how else "outreach_mailbox.disconnected", "outreach_mailbox",
           mb.id, f"Removed mailbox {mb.email}{how}")
    db.delete(mb)
    return note


# ------------------------------------------------------------------ sequences


def _counts(db: Session, sequence_ids: list[str]) -> dict[str, dict[str, int]]:
    out: dict[str, dict[str, int]] = {}
    if not sequence_ids:
        return out
    for sid, st, n in db.execute(select(OutreachEnrollment.sequence_id, OutreachEnrollment.status, func.count())
                                 .where(OutreachEnrollment.sequence_id.in_(sequence_ids))
                                 .group_by(OutreachEnrollment.sequence_id, OutreachEnrollment.status)):
        out.setdefault(sid, {})[st] = int(n)
    return out


def stats(db: Session, s: OutreachSequence, counts: dict[str, int] | None = None) -> dict:
    counts = counts if counts is not None else _counts(db, [s.id]).get(s.id, {})
    sent = db.scalar(select(func.count()).select_from(OutreachMessage).where(
        OutreachMessage.sequence_id == s.id, OutreachMessage.status.in_(("sent", "bounced")))) or 0
    contacted = db.scalar(select(func.count(func.distinct(OutreachMessage.enrollment_id))).where(
        OutreachMessage.sequence_id == s.id, OutreachMessage.status.in_(("sent", "bounced")))) or 0
    interested = db.scalar(select(func.count()).select_from(OutreachEnrollment).where(
        OutreachEnrollment.sequence_id == s.id, OutreachEnrollment.reply_class == "interested")) or 0
    replied = counts.get("replied", 0)
    return {"enrolled": sum(counts.values()), "by_status": counts, "sent": sent, "contacted": contacted,
            "replied": replied, "interested": interested, "bounced": counts.get("bounced", 0),
            "unsubscribed": counts.get("unsubscribed", 0), "pending_approval": counts.get("pending_approval", 0),
            "needs_attention": counts.get("needs_attention", 0),
            "reply_rate": round(replied / contacted, 4) if contacted else 0.0, "opens": None}


def sequence_out(db: Session, s: OutreachSequence, counts: dict[str, int] | None = None) -> dict:
    return {"id": s.id, "name": s.name, "status": s.status, "steps": s.steps or [], "mailbox_ids": s.mailbox_ids or [],
            "timezone": s.timezone, "send_days": s.send_days or [], "window_start": s.window_start,
            "window_end": s.window_end, "window_label": schedule.window_label(s), "include_guessed": s.include_guessed,
            "review_first": s.review_first, "ai_classify": s.ai_classify, "footer": s.footer,
            "launched_at": s.launched_at, "created_at": s.created_at, "updated_at": s.updated_at,
            "stats": stats(db, s, counts)}


def _sequence(db: Session, ctx: AppContext, sequence_id: str, lock: bool = False) -> OutreachSequence:
    q = select(OutreachSequence).where(OutreachSequence.id == sequence_id)
    s = db.scalar(q.with_for_update() if lock else q)
    if s is None or s.application_id != ctx.application_id:
        raise NotFound("Sequence not found")
    return s


def list_sequences(db: Session, ctx: AppContext) -> list[dict]:
    ctx.require(Perm.OUTREACH_READ)
    rows = list(db.scalars(select(OutreachSequence).where(OutreachSequence.application_id == ctx.application_id)
                           .order_by(OutreachSequence.created_at.desc())))
    counts = _counts(db, [s.id for s in rows])
    return [sequence_out(db, s, counts.get(s.id, {})) for s in rows]


def get_sequence(db: Session, ctx: AppContext, sequence_id: str) -> dict:
    ctx.require(Perm.OUTREACH_READ)
    return sequence_out(db, _sequence(db, ctx, sequence_id))


def _apply_settings(db: Session, ctx: AppContext, s: OutreachSequence, data: dict) -> None:
    if data.get("steps") is not None:
        steps = []
        for i, st in enumerate(data["steps"]):
            issues = render.template_issues(st["subject"], st["body"])
            subject_b = " ".join((st.get("subject_b") or "").split())
            if not issues and subject_b:
                issues = render.template_issues(subject_b, st["body"])
            if issues:
                raise ValidationFailed(f"Step {i + 1}: {issues[0]}", code="TEMPLATE_INVALID", details={"step": i})
            row = {"subject": " ".join(st["subject"].split()), "body": st["body"].replace("\r\n", "\n").strip(),
                   "delay_days": 0 if i == 0 else int(st["delay_days"])}
            if subject_b and subject_b != row["subject"]:
                row["subject_b"] = subject_b  # A/B test of the subject line
            steps.append(row)
        s.steps = steps
    if data.get("mailbox_ids") is not None:
        ids = list(dict.fromkeys(data["mailbox_ids"]))
        found = set(db.scalars(select(OutreachMailbox.id).where(OutreachMailbox.application_id == ctx.application_id,
                                                                OutreachMailbox.id.in_(ids)))) if ids else set()
        if len(found) != len(ids):
            raise ValidationFailed("Choose mailboxes connected to this application", code="INVALID_MAILBOX")
        s.mailbox_ids = ids
    if data.get("timezone") is not None:
        if not schedule.valid_zone(data["timezone"]):
            raise ValidationFailed("Choose a valid time zone", code="INVALID_TIMEZONE")
        s.timezone = data["timezone"]
    for k in ("send_days", "window_start", "window_end", "include_guessed", "review_first", "ai_classify", "name"):
        if data.get(k) is not None:
            setattr(s, k, data[k].strip() if isinstance(data[k], str) and k == "name" else data[k])
    if "footer" in data:
        s.footer = (data["footer"] or "").strip() or None
    if s.window_start >= s.window_end:
        raise ValidationFailed("The send window must end after it starts", code="INVALID_WINDOW")


def create_sequence(db: Session, ctx: AppContext, body: SequenceCreate) -> OutreachSequence:
    ctx.require(Perm.OUTREACH_WRITE)
    _gate(db, ctx)
    s = OutreachSequence(organization_id=ctx.organization_id, application_id=ctx.application_id,
                         name=body.name.strip(), status="draft", steps=[], mailbox_ids=[],
                         timezone=(ctx.application.timezone if ctx.application and ctx.application.timezone
                                   and schedule.valid_zone(ctx.application.timezone) else "Asia/Kolkata"),
                         send_days=[0, 1, 2, 3, 4], window_start="09:30", window_end="18:30",
                         created_by_id=ctx.user.id if ctx.user else None)
    _apply_settings(db, ctx, s, body.model_dump(exclude_unset=True, exclude={"name"}))
    db.add(s)
    db.flush()
    _audit(db, ctx, "outreach_sequence.created", "outreach_sequence", s.id, f"Created sequence {s.name}")
    return s


def update_sequence(db: Session, ctx: AppContext, sequence_id: str, body: SequenceUpdate) -> OutreachSequence:
    ctx.require(Perm.OUTREACH_WRITE)
    _gate(db, ctx)
    s = _sequence(db, ctx, sequence_id)
    data = body.model_dump(exclude_unset=True)
    if data.get("steps") is not None and s.status != "draft" and len(data["steps"]) < len(s.steps or []):
        sent_max = db.scalar(select(func.max(OutreachMessage.step)).where(OutreachMessage.sequence_id == s.id))
        if sent_max is not None and sent_max >= len(data["steps"]):
            raise ValidationFailed("Steps that were already sent can't be removed", code="STEP_IN_USE")
    _apply_settings(db, ctx, s, data)
    if s.status == "active":
        _launch_checks(db, s)
        rearm_waiting(db, s)
    return s


def delete_sequence(db: Session, ctx: AppContext, sequence_id: str) -> None:
    ctx.require(Perm.OUTREACH_WRITE)
    s = _sequence(db, ctx, sequence_id)
    if s.status == "active":
        raise ValidationFailed("Pause the sequence before deleting it", code="SEQUENCE_ACTIVE")
    _audit(db, ctx, "outreach_sequence.deleted", "outreach_sequence", s.id, f"Deleted sequence {s.name}")
    db.delete(s)


def _footer(s: OutreachSequence, mb: OutreachMailbox | None) -> str | None:
    return s.footer or (mb.footer if mb else None)


def _launch_checks(db: Session, s: OutreachSequence) -> list[OutreachMailbox]:
    steps = s.steps or []
    if not steps:
        raise ValidationFailed("Add at least one step", code="NO_STEPS")
    if not (steps[0].get("subject") or "").strip():
        raise ValidationFailed("Step 1 needs a subject", code="NO_SUBJECT")
    mbs = list(db.scalars(select(OutreachMailbox).where(OutreachMailbox.id.in_(s.mailbox_ids or []))))
    if not mbs:
        raise ValidationFailed("Choose at least one mailbox to send from", code="NO_MAILBOX")
    from app.services.outreach.channels import inbound_ready

    blind = [m.email for m in mbs if m.auth_type == "google" and not inbound_ready()]
    if blind:
        from app.services.outreach.presets import NO_INBOUND

        raise ValidationFailed(f"{NO_INBOUND} ({', '.join(blind)})", code="NO_INBOUND")
    missing = [m.email for m in mbs if not _footer(s, m)]
    if missing:
        raise ValidationFailed("Add your postal address (the footer) to the sequence or to every mailbox: "
                               + ", ".join(missing), code="NO_FOOTER")
    return mbs


def launch(db: Session, ctx: AppContext, sequence_id: str, acknowledge: bool, ip: str | None) -> OutreachSequence:
    ctx.require(Perm.OUTREACH_WRITE)
    ctx.require(Perm.OUTREACH_LAUNCH)
    _gate(db, ctx)
    s = _sequence(db, ctx, sequence_id, lock=True)
    if s.status == "active":
        return s
    _launch_checks(db, s)
    if acknowledgement(db, ctx.application_id) is None:
        if not acknowledge:
            raise ValidationFailed("Confirm the cold email statement before the first launch", code="ACK_REQUIRED",
                                   details={"statement": ACK_STATEMENT, "legal_note": LEGAL_NOTE})
        db.add(OutreachAcknowledgement(organization_id=ctx.organization_id, application_id=ctx.application_id,
                                       user_id=ctx.user.id if ctx.user else None, statement=ACK_STATEMENT,
                                       version=ACK_VERSION, ip_address=(ip or "")[:64] or None, accepted_at=utcnow()))
        try:
            db.flush()
        except IntegrityError:
            db.rollback()
            s = _sequence(db, ctx, sequence_id, lock=True)
        else:
            _audit(db, ctx, "outreach.compliance_acknowledged", "application", ctx.application_id,
                   f"Accepted the cold email statement (version {ACK_VERSION})")
    check_sequence_limit(db, s)
    s.status = "active"
    s.launched_at = s.launched_at or utcnow()
    s.launched_by_id = ctx.user.id if ctx.user else None
    rearm_waiting(db, s)
    _audit(db, ctx, "outreach_sequence.launched", "outreach_sequence", s.id, f"Launched sequence {s.name}")
    return s


def set_status(db: Session, ctx: AppContext, sequence_id: str, status: str) -> OutreachSequence:
    ctx.require(Perm.OUTREACH_WRITE)
    s = _sequence(db, ctx, sequence_id, lock=True)
    if status == "paused":
        if s.status == "active":
            s.status = "paused"
    elif status == "active":
        if s.status == "draft":
            raise ValidationFailed("Launch the sequence first", code="NOT_LAUNCHED")
        if getattr(ctx, "hold", None):  # a paused agency client starts nothing (tenancy.LAUNCH_PERMS)
            ctx.require(Perm.OUTREACH_LAUNCH)
        _gate(db, ctx)
        _launch_checks(db, s)
        check_sequence_limit(db, s)
        s.status = "active"
        rearm_waiting(db, s)
    return s


# ------------------------------------------------------------------ enrollments: values, rendering, arming


def first_name(p: ProspectPerson | None) -> str:
    if p is None:
        return ""
    if p.first_name:
        return p.first_name.strip()
    if p.full_name:
        return p.full_name.split()[0]
    return ""


def values(db: Session, e: OutreachEnrollment, mb: OutreachMailbox | None) -> dict[str, str]:
    p = db.get(ProspectPerson, e.person_id)
    c = db.get(ProspectCompany, e.company_id)
    return {"first_name": first_name(p), "last_name": (p.last_name or "") if p else "",
            "company": c.name if c else "", "city": (c.city or "") if c else "",
            "website": (c.domain or c.website or "") if c else "", "title": (p.title or "") if p else "",
            "sender_name": mb.from_name if mb else "", "personal_line": e.personal_line or ""}


def step_variant(s: OutreachSequence, e: OutreachEnrollment, step: int) -> str | None:
    """"A" or "B" when this step's subject is A/B tested and not edited for this person. The same person always
    gets the same variant, and people split about half and half."""
    steps = s.steps or []
    if step >= len(steps) or not (steps[step].get("subject_b") or "").strip():
        return None
    if ((e.overrides or {}).get(str(step)) or {}).get("subject") is not None:
        return None
    digest = hashlib.sha256(f"{s.id}:{e.id}:{step}".encode()).digest()
    return "B" if digest[0] & 1 else "A"


def _subject_of(s: OutreachSequence, e: OutreachEnrollment, step: int) -> str:
    ov = (e.overrides or {}).get(str(step)) or {}
    if ov.get("subject") is not None:
        return ov["subject"]
    st = (s.steps or [])[step]
    return (st.get("subject_b") if step_variant(s, e, step) == "B" else st.get("subject")) or ""


def step_template(s: OutreachSequence, e: OutreachEnrollment, step: int) -> tuple[str, str]:
    st = (s.steps or [])[step]
    ov = (e.overrides or {}).get(str(step)) or {}
    subject = _subject_of(s, e, step)
    body = ov.get("body") if ov.get("body") is not None else st.get("body") or ""
    if step > 0 and not subject.strip():
        first = _subject_of(s, e, 0) if s.steps else ""
        subject = first if first.lower().startswith("re:") else f"Re: {first}"
    return subject, body


def preview_mailbox(db: Session, s: OutreachSequence, e: OutreachEnrollment) -> OutreachMailbox | None:
    if e.mailbox_id:
        mb = db.get(OutreachMailbox, e.mailbox_id)
        if mb is not None:
            return mb
    ids = s.mailbox_ids or []
    return db.get(OutreachMailbox, ids[0]) if ids else None


def rendered(db: Session, s: OutreachSequence, e: OutreachEnrollment, step: int) -> dict:
    mb = preview_mailbox(db, s, e)
    subject_t, body_t = step_template(s, e, step)
    d = render.draft(subject_t, body_t, values(db, e, mb))
    unsub = render.unsubscribe_url(e.id)
    return {"step": step, "subject": d.subject, "body": d.text, "missing": d.missing,
            "text": render.compose_text(d.text, mb.signature if mb else None, _footer(s, mb), unsub),
            "from": {"email": mb.email, "name": mb.from_name} if mb else None, "to": e.email,
            "delay_days": (s.steps or [])[step].get("delay_days", 0)}


def missing_now(db: Session, s: OutreachSequence, e: OutreachEnrollment) -> list[str]:
    if e.current_step >= len(s.steps or []):
        return []
    mb = preview_mailbox(db, s, e)
    subject_t, body_t = step_template(s, e, e.current_step)
    return render.draft(subject_t, body_t, values(db, e, mb)).missing


def arm(db: Session, s: OutreachSequence, e: OutreachEnrollment, now=None) -> None:
    """Decide what a waiting enrollment does next once its sequence is active: needs attention (a variable without
    a value), waits for review (step 1), or is scheduled."""
    now = now or utcnow()
    if e.status not in ("queued", "pending_approval", "needs_attention", "active"):
        return
    if s.status != "active":
        if e.status != "needs_attention":
            e.status = "queued"
        return
    if e.current_step >= len(s.steps or []):
        dnc.release(e, "completed")
        return
    missing = missing_now(db, s, e)
    if missing:
        e.status = "needs_attention"
        e.attention = ("No value for " + ", ".join("{{" + m + "}}" for m in missing)
                       + ". Add a fallback like {{" + missing[0] + "|there}}, or fill it in.")[:300]
        e.next_send_at = None
        return
    e.attention = None
    if s.review_first and e.current_step == 0 and e.approved_at is None:
        e.status, e.next_send_at = "pending_approval", None
        return
    e.status = "active"
    if e.next_send_at is None:
        e.next_send_at = schedule.next_window_start(s, now)


def rearm_waiting(db: Session, s: OutreachSequence) -> None:
    for e in db.scalars(select(OutreachEnrollment).where(
            OutreachEnrollment.sequence_id == s.id,
            OutreachEnrollment.status.in_(("queued", "pending_approval", "needs_attention")))):
        arm(db, s, e)


# ------------------------------------------------------------------ adding prospects


def _people_for(db: Session, ctx: AppContext, body: AddProspects) -> list[tuple[ProspectPerson, ProspectCompany]]:
    from app.services.prospects.service import best_email

    out: list[tuple[ProspectPerson, ProspectCompany]] = []
    companies: dict[str, ProspectCompany] = {}
    cids = list(dict.fromkeys(body.company_ids))
    if body.search_id:
        cids += list(db.scalars(select(ProspectCompany.id).where(
            ProspectCompany.application_id == ctx.application_id, ProspectCompany.search_id == body.search_id)
            .limit(MAX_ADD)))
    if cids:
        for c in db.scalars(select(ProspectCompany).where(ProspectCompany.application_id == ctx.application_id,
                                                          ProspectCompany.id.in_(list(dict.fromkeys(cids))))):
            companies[c.id] = c
        by_company: dict[str, list[ProspectPerson]] = {}
        for p in db.scalars(select(ProspectPerson).where(ProspectPerson.company_id.in_(list(companies)))
                            .order_by(ProspectPerson.created_at)):
            by_company.setdefault(p.company_id, []).append(p)
        for cid, c in companies.items():
            ppl = by_company.get(cid, [])
            if body.all_people:
                chosen = [p for p in ppl if p.email] or ppl[:1]
            else:
                b = best_email(ppl)
                chosen = [b] if b else ppl[:1]
            if not chosen:
                out.append((None, c))  # type: ignore[arg-type]  # a company with nobody: reported as no email
            out += [(p, c) for p in chosen]
    if body.person_ids:
        for p in db.scalars(select(ProspectPerson).where(ProspectPerson.application_id == ctx.application_id,
                                                         ProspectPerson.id.in_(list(dict.fromkeys(body.person_ids))))):
            c = companies.get(p.company_id) or db.get(ProspectCompany, p.company_id)
            out.append((p, c))
    return out[:MAX_ADD]


def add_prospects(db: Session, ctx: AppContext, sequence_id: str, body: AddProspects) -> dict:
    """Add prospects to a sequence: one address per person, deduplicated, with how many were skipped and why."""
    ctx.require(Perm.OUTREACH_WRITE)
    _gate(db, ctx)
    s = _sequence(db, ctx, sequence_id)
    if s.status == "completed":
        raise ValidationFailed("This sequence has finished", code="SEQUENCE_COMPLETED")
    pairs = _people_for(db, ctx, body)
    skipped: dict[str, int] = {}
    added: list[OutreachEnrollment] = []
    seen: set[str] = set()
    in_seq = set(db.scalars(select(OutreachEnrollment.email_key).where(OutreachEnrollment.sequence_id == s.id)))
    live_elsewhere = set(db.scalars(select(OutreachEnrollment.live_key).where(
        OutreachEnrollment.application_id == ctx.application_id, OutreachEnrollment.live_key.is_not(None),
        OutreachEnrollment.sequence_id != s.id)))
    now = utcnow()

    def skip(reason: str) -> None:
        skipped[reason] = skipped.get(reason, 0) + 1

    for p, c in pairs:
        if p is None:
            skip("no_email")
            continue
        reason = dnc.person_reason(db, p, c, s.include_guessed)
        if reason:
            skip(reason)
            continue
        key = p.email.strip().lower()
        if key in seen or key in in_seq:
            skip("in_sequence")
            continue
        if key in live_elsewhere:
            skip("in_other_sequence")
            continue
        seen.add(key)
        if body.dry_run:
            added.append(None)  # type: ignore[arg-type]
            continue
        e = OutreachEnrollment(organization_id=ctx.organization_id, application_id=ctx.application_id,
                               sequence_id=s.id, person_id=p.id, company_id=c.id, email=p.email.strip(),
                               email_key=key, live_key=key, status="queued", current_step=0,
                               personal_line_status="none", added_by_id=ctx.user.id if ctx.user else None)
        try:
            with db.begin_nested():
                db.add(e)
                db.flush()
        except IntegrityError:
            skip("in_other_sequence")
            continue
        arm(db, s, e, now)
        added.append(e)
    attention = sum(1 for e in added if e is not None and e.status == "needs_attention")
    if not body.dry_run and added:
        _audit(db, ctx, "outreach_sequence.prospects_added", "outreach_sequence", s.id,
               f"Added {len(added)} prospects to sequence {s.name}")
    return {"added": len(added), "skipped": skipped, "skipped_total": sum(skipped.values()),
            "needs_attention": attention, "dry_run": body.dry_run,
            "reasons": {k: dnc.REASONS[k] for k in skipped}}


# ------------------------------------------------------------------ enrollments


def enrollment_out(e: OutreachEnrollment, p: ProspectPerson | None, c: ProspectCompany | None,
                   mb: OutreachMailbox | None) -> dict:
    return {"id": e.id, "sequence_id": e.sequence_id, "email": e.email, "status": e.status,
            "name": (p.full_name if p else None), "title": p.title if p else None,
            "company": {"id": c.id, "name": c.name, "domain": c.domain} if c else None, "person_id": e.person_id,
            "current_step": e.current_step, "next_send_at": e.next_send_at, "last_sent_at": e.last_sent_at,
            "mailbox": {"id": mb.id, "email": mb.email} if mb else None, "personal_line": e.personal_line,
            "personal_line_status": e.personal_line_status, "attention": e.attention, "stop_reason": e.stop_reason,
            "replied_at": e.replied_at, "reply_class": e.reply_class, "contact_id": e.contact_id,
            "approved_at": e.approved_at, "guessed": bool(p and dnc.is_guess(p)), "created_at": e.created_at}


def _outs(db: Session, rows: list[OutreachEnrollment]) -> list[dict]:
    pids = {e.person_id for e in rows}
    cids = {e.company_id for e in rows}
    mids = {e.mailbox_id for e in rows if e.mailbox_id}
    people = {p.id: p for p in db.scalars(select(ProspectPerson).where(ProspectPerson.id.in_(pids)))} if pids else {}
    comps = {c.id: c for c in db.scalars(select(ProspectCompany).where(ProspectCompany.id.in_(cids)))} if cids else {}
    mbs = {m.id: m for m in db.scalars(select(OutreachMailbox).where(OutreachMailbox.id.in_(mids)))} if mids else {}
    return [enrollment_out(e, people.get(e.person_id), comps.get(e.company_id), mbs.get(e.mailbox_id)) for e in rows]


def list_enrollments(db: Session, ctx: AppContext, sequence_id: str, *, status: str | None, q: str | None, page: int,
                     page_size: int) -> dict:
    ctx.require(Perm.OUTREACH_READ)
    s = _sequence(db, ctx, sequence_id)
    stmt = select(OutreachEnrollment).where(OutreachEnrollment.sequence_id == s.id)
    if status:
        stmt = stmt.where(OutreachEnrollment.status == status)
    if q and q.strip():
        like = f"%{q.strip()[:80]}%"
        stmt = stmt.where(OutreachEnrollment.email.ilike(like))
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = list(db.scalars(stmt.order_by(OutreachEnrollment.created_at.desc(), OutreachEnrollment.id)
                           .offset((page - 1) * page_size).limit(page_size)))
    return {"items": _outs(db, rows), "total": total, "page": page, "page_size": page_size}


def _enrollment(db: Session, ctx: AppContext, enrollment_id: str, lock: bool = False) -> OutreachEnrollment:
    q = select(OutreachEnrollment).where(OutreachEnrollment.id == enrollment_id)
    e = db.scalar(q.with_for_update() if lock else q)
    if e is None or e.application_id != ctx.application_id:
        raise NotFound("Prospect not found in this sequence")
    return e


def get_enrollment(db: Session, ctx: AppContext, enrollment_id: str) -> dict:
    ctx.require(Perm.OUTREACH_READ)
    e = _enrollment(db, ctx, enrollment_id)
    s = db.get(OutreachSequence, e.sequence_id)
    out = _outs(db, [e])[0]
    out["steps"] = [rendered(db, s, e, i) for i in range(len(s.steps or []))]
    out["messages"] = [{"id": m.id, "step": m.step, "subject": m.subject, "status": m.status, "error": m.error,
                        "sent_at": m.sent_at, "to": m.to_email}
                       for m in db.scalars(select(OutreachMessage).where(OutreachMessage.enrollment_id == e.id)
                                           .order_by(OutreachMessage.step))]
    out["replies"] = [{"id": r.id, "kind": r.kind, "classification": r.classification, "subject": r.subject,
                       "body": (r.body or "")[:2000], "received_at": r.received_at, "thread_id": r.thread_id}
                      for r in db.scalars(select(OutreachReply).where(OutreachReply.enrollment_id == e.id)
                                          .order_by(OutreachReply.received_at))]
    return out


def update_enrollment(db: Session, ctx: AppContext, enrollment_id: str, body: EnrollmentUpdate) -> OutreachEnrollment:
    ctx.require(Perm.OUTREACH_WRITE)
    e = _enrollment(db, ctx, enrollment_id, lock=True)
    data = body.model_dump(exclude_unset=True)
    if "personal_line" in data:
        e.personal_line = " ".join((data["personal_line"] or "").split()) or None
        e.personal_line_status = "ready" if e.personal_line else "none"
    if "subject" in data or "body" in data:
        if e.current_step > 0:
            raise ValidationFailed("Step 1 was already sent", code="ALREADY_SENT")
        issues = render.template_issues(data.get("subject"), data.get("body"))
        if issues:
            raise ValidationFailed(issues[0], code="TEMPLATE_INVALID")
        ov = dict(e.overrides or {})
        cur = dict(ov.get("0") or {})
        for k in ("subject", "body"):
            if k in data:
                cur[k] = data[k] if data[k] is None else data[k].replace("\r\n", "\n").strip()
        ov["0"] = cur
        e.overrides = ov
    s = db.get(OutreachSequence, e.sequence_id)
    if e.status in ("queued", "pending_approval", "needs_attention"):
        arm(db, s, e)
    return e


def approve(db: Session, ctx: AppContext, enrollment_id: str) -> OutreachEnrollment:
    ctx.require(Perm.OUTREACH_WRITE)
    _gate(db, ctx)
    e = _enrollment(db, ctx, enrollment_id, lock=True)
    s = db.get(OutreachSequence, e.sequence_id)
    _approve(db, ctx, s, e)
    return e


def _approve(db: Session, ctx: AppContext, s: OutreachSequence, e: OutreachEnrollment) -> bool:
    if e.status not in ("pending_approval", "queued", "needs_attention"):
        return False
    missing = missing_now(db, s, e)
    if missing:
        raise ValidationFailed("Fill in " + ", ".join("{{" + m + "}}" for m in missing) + " first",
                               code="MISSING_VARIABLES", details={"missing": missing})
    e.approved_at, e.approved_by_id = utcnow(), ctx.user.id if ctx.user else None
    arm(db, s, e)
    return True


def approve_all(db: Session, ctx: AppContext, sequence_id: str, ids: list[str] | None) -> dict:
    ctx.require(Perm.OUTREACH_WRITE)
    _gate(db, ctx)
    s = _sequence(db, ctx, sequence_id)
    q = select(OutreachEnrollment).where(OutreachEnrollment.sequence_id == s.id,
                                         OutreachEnrollment.status == "pending_approval")
    if ids is not None:
        q = q.where(OutreachEnrollment.id.in_(ids))
    approved, skipped = 0, 0
    for e in db.scalars(q.with_for_update()):
        try:
            approved += 1 if _approve(db, ctx, s, e) else 0
        except ValidationFailed:
            skipped += 1
    return {"approved": approved, "needs_attention": skipped}


def stop(db: Session, ctx: AppContext, enrollment_id: str, reason: str) -> OutreachEnrollment:
    ctx.require(Perm.OUTREACH_WRITE)
    e = _enrollment(db, ctx, enrollment_id, lock=True)
    if e.status in LIVE_STATUSES:
        who = (ctx.user.full_name if ctx.user else None) or "a team member"
        dnc.release(e, "stopped", f"{reason} by {who}")
    return e


def remove(db: Session, ctx: AppContext, enrollment_id: str) -> None:
    ctx.require(Perm.OUTREACH_WRITE)
    e = _enrollment(db, ctx, enrollment_id, lock=True)
    if db.scalar(select(OutreachMessage.id).where(OutreachMessage.enrollment_id == e.id,
                                                  OutreachMessage.status.in_(("sending", "sent", "bounced"))).limit(1)):
        raise ValidationFailed("Emails were already sent to this prospect: stop them instead", code="ALREADY_SENT")
    db.delete(e)


def resume_enrollment(db: Session, ctx: AppContext, enrollment_id: str) -> OutreachEnrollment:
    """Try again after a send problem or a missing value."""
    ctx.require(Perm.OUTREACH_WRITE)
    _gate(db, ctx)
    e = _enrollment(db, ctx, enrollment_id, lock=True)
    if e.status not in ("needs_attention", "failed"):
        return e
    if dnc.send_blocker(db, e):
        raise ValidationFailed("This address is on the do-not-contact or suppression list", code="EXCLUDED")
    db.execute(OutreachMessage.__table__.delete().where(OutreachMessage.enrollment_id == e.id,
                                                        OutreachMessage.step == e.current_step,
                                                        OutreachMessage.status == "failed"))
    e.live_key = e.email_key
    e.status, e.next_send_at, e.stop_reason = "queued", None, None
    try:
        db.flush()
    except IntegrityError as exc:
        raise ValidationFailed("This address is already in another active sequence", code="IN_OTHER_SEQUENCE") from exc
    arm(db, db.get(OutreachSequence, e.sequence_id), e)
    return e


def approvals(db: Session, ctx: AppContext, sequence_id: str, limit: int = 50) -> dict:
    ctx.require(Perm.OUTREACH_READ)
    s = _sequence(db, ctx, sequence_id)
    q = select(OutreachEnrollment).where(OutreachEnrollment.sequence_id == s.id,
                                         OutreachEnrollment.status.in_(("pending_approval", "needs_attention")))
    total = db.scalar(select(func.count()).select_from(q.subquery())) or 0
    rows = list(db.scalars(q.order_by(OutreachEnrollment.created_at, OutreachEnrollment.id).limit(limit)))
    items = _outs(db, rows)
    for item, e in zip(items, rows, strict=True):
        item["preview"] = rendered(db, s, e, e.current_step) if e.current_step < len(s.steps or []) else None
    return {"items": items, "total": total}


def preview(db: Session, ctx: AppContext, sequence_id: str, enrollment_id: str | None) -> dict:
    """Every step rendered for a real enrolled prospect (the given one, else the first), or sample values."""
    ctx.require(Perm.OUTREACH_READ)
    s = _sequence(db, ctx, sequence_id)
    e = None
    if enrollment_id:
        e = _enrollment(db, ctx, enrollment_id)
        if e.sequence_id != s.id:
            raise NotFound("Prospect not found in this sequence")
    else:
        e = db.scalar(select(OutreachEnrollment).where(OutreachEnrollment.sequence_id == s.id)
                      .order_by(OutreachEnrollment.created_at).limit(1))
    if e is not None:
        return {"enrollment": _outs(db, [e])[0], "steps": [rendered(db, s, e, i) for i in range(len(s.steps or []))]}
    mb = db.get(OutreachMailbox, (s.mailbox_ids or [None])[0]) if s.mailbox_ids else None
    sample = {"first_name": "Asha", "last_name": "Rao", "company": "Acme Dental", "city": "Pune",
              "website": "acmedental.example", "title": "Founder", "sender_name": mb.from_name if mb else "You",
              "personal_line": "Noticed Acme Dental is hiring a front-desk coordinator, usually a sign things are "
                               "growing."}
    steps = []
    for i, st in enumerate(s.steps or []):
        subj = st.get("subject") or ""
        if i > 0 and not subj.strip():
            first = (s.steps or [{}])[0].get("subject") or ""
            subj = f"Re: {first}"
        d = render.draft(subj, st.get("body") or "", sample)
        steps.append({"step": i, "subject": d.subject, "body": d.text, "missing": d.missing,
                      "text": render.compose_text(d.text, mb.signature if mb else None, _footer(s, mb),
                                                  render.unsubscribe_url(None)),
                      "from": {"email": mb.email, "name": mb.from_name} if mb else None, "to": "asha@acmedental.example",
                      "delay_days": st.get("delay_days", 0)})
    return {"enrollment": None, "steps": steps, "sample": True}


def request_personal_lines(db: Session, ctx: AppContext, sequence_id: str, enrollment_ids: list[str] | None) -> int:
    ctx.require(Perm.OUTREACH_WRITE)
    _gate(db, ctx)
    s = _sequence(db, ctx, sequence_id)
    q = select(OutreachEnrollment).where(OutreachEnrollment.sequence_id == s.id,
                                         OutreachEnrollment.status.in_(LIVE_STATUSES),
                                         OutreachEnrollment.current_step == 0)
    if enrollment_ids:
        q = q.where(OutreachEnrollment.id.in_(enrollment_ids))
    else:
        q = q.where(OutreachEnrollment.personal_line_status.in_(("none", "failed")))
    n = 0
    for e in db.scalars(q.limit(500)):
        e.personal_line_status = "pending"
        n += 1
    return n


def company_status(db: Session, application_id: str, company_ids: list[str]) -> dict[str, dict]:
    """The latest outreach state per prospect company, for the results table."""
    if not company_ids:
        return {}
    rows = db.execute(select(OutreachEnrollment.company_id, OutreachEnrollment.status, OutreachSequence.name,
                             OutreachEnrollment.updated_at)
                      .join(OutreachSequence, OutreachSequence.id == OutreachEnrollment.sequence_id)
                      .where(OutreachEnrollment.application_id == application_id,
                             OutreachEnrollment.company_id.in_(company_ids))
                      .order_by(OutreachEnrollment.updated_at)).all()
    out: dict[str, dict] = {}
    for cid, st, name, _ in rows:
        out[cid] = {"status": st, "sequence": name}
    return out
