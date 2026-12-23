"""Client reports (docs/AGENCY_MODEL.md 6.3): a weekly or monthly report per client workspace, emailed to the
client's logins (and any extra addresses) and readable through a share link that needs no login.

* A report covers the last full week (Monday to Sunday) or the last full month, in the workspace's time zone, and
  compares it with the period before.
* Sections: leads (by source and by form), first-response time, chat conversations, bookings and show-ups, AI
  calls, email results, deals won, and cost per lead from ad spend the agency enters.
* The share link carries a token derived from the report and its expiry (HMAC with SECRET_KEY): the database keeps
  only its hash, links can be shown again while valid, and revoking or renewing makes every older link stop working.
  Links expire after 90 days.
* The email and the page carry the agency's name (its brand on white label), never another client's data: every
  figure is filtered by the workspace.
"""
import hashlib
import hmac
import statistics
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import NotFound, ValidationFailed
from app.core.logging import get_logger
from app.core.permissions import Perm, Role
from app.core.security import hash_token
from app.models import Application, ApplicationMember, Contact, OrganizationMember, User
from app.models.agency import ClientReport
from app.models.booking import Booking
from app.models.forms import LeadForm, LeadFormSubmission
from app.services import audit_service, mail_templates
from app.services.agency import brand as brand_svc
from app.utils.time import utcnow

log = get_logger(__name__)

SECTIONS = {"leads": "Leads", "response": "Response time", "conversations": "Conversations", "bookings": "Bookings",
            "calls": "AI calls", "email": "Email", "deals": "Deals won", "ad_spend": "Cost per lead"}
SHARE_DAYS = 90
MAX_EXTRA_EMAILS = 10


# ------------------------------------------------------------------ periods


def _tz(app: Application) -> ZoneInfo:
    try:
        return ZoneInfo(app.timezone or "UTC")
    except Exception:  # noqa: BLE001
        return ZoneInfo("UTC")


def available() -> dict[str, str]:
    """The sections a report can have now: AI calls only while they are switched on (VOICE_ENABLED)."""
    return {k: v for k, v in SECTIONS.items() if k != "calls" or settings.VOICE_ENABLED}

def last_period(frequency: str, today: date) -> tuple[date, date]:
    """The last full week (Mon-Sun) or month before `today`."""
    if frequency == "weekly":
        end = today - timedelta(days=today.weekday() + 1)
        return end - timedelta(days=6), end
    end = today.replace(day=1) - timedelta(days=1)
    return end.replace(day=1), end


def _previous(frequency: str, start: date) -> tuple[date, date]:
    return last_period(frequency, start)


def next_run(frequency: str, now: datetime, tz: ZoneInfo) -> datetime:
    """09:00 local on the next Monday (weekly) or the next 1st of the month (monthly)."""
    local = now.astimezone(tz)
    if frequency == "weekly":
        d = local.date() + timedelta(days=7 - local.weekday())
    else:
        d = (local.date().replace(day=1) + timedelta(days=32)).replace(day=1)
    return datetime(d.year, d.month, d.day, 9, 0, tzinfo=tz).astimezone(UTC)


def _bounds(start: date, end: date, tz: ZoneInfo) -> tuple[datetime, datetime]:
    lo = datetime(start.year, start.month, start.day, tzinfo=tz).astimezone(UTC)
    nxt = end + timedelta(days=1)
    return lo, datetime(nxt.year, nxt.month, nxt.day, tzinfo=tz).astimezone(UTC)


# ------------------------------------------------------------------ the figures


def _change(now: float | None, before: float | None) -> float | None:
    if not before or now is None:
        return None
    return round(100 * (now - before) / before, 1)


def _leads(db: Session, app_id: str, lo: datetime, hi: datetime) -> int:
    return db.scalar(select(func.count(Contact.id)).where(Contact.application_id == app_id,
                                                         Contact.created_at >= lo, Contact.created_at < hi)) or 0


def build(db: Session, app: Application, frequency: str, start: date, end: date, report: ClientReport | None = None
          ) -> dict:
    from app.services import analytics

    tz = _tz(app)
    lo, hi = _bounds(start, end, tz)
    p_start, p_end = _previous(frequency, start)
    p_lo, p_hi = _bounds(p_start, p_end, tz)
    app_id = app.id
    sections = [s for s in (report.sections if report and report.sections else list(SECTIONS)) if s in available()]
    minutes = analytics._offset_minutes(app.timezone)
    days, data = analytics._collect(db, app_id, start, end, minutes)
    t = {k: sum(data[d][k] for d in days) for k, _ in analytics.METRICS}

    leads = _leads(db, app_id, lo, hi)
    out: dict = {"workspace": app.name, "client_company": app.client_company, "frequency": frequency,
                 "start": start.isoformat(), "end": end.isoformat(), "timezone": app.timezone or "UTC",
                 "sections": [s for s in SECTIONS if s in sections]}
    if "leads" in sections:
        before = _leads(db, app_id, p_lo, p_hi)
        by_source = db.execute(select(func.coalesce(Contact.source, "Other"), func.count(Contact.id)).where(
            Contact.application_id == app_id, Contact.created_at >= lo, Contact.created_at < hi)
            .group_by(func.coalesce(Contact.source, "Other")).order_by(func.count(Contact.id).desc()).limit(8)).all()
        by_form = db.execute(select(LeadForm.name, func.count(LeadFormSubmission.id)).join(
            LeadForm, LeadForm.id == LeadFormSubmission.form_id).where(
            LeadFormSubmission.application_id == app_id, LeadFormSubmission.created_at >= lo,
            LeadFormSubmission.created_at < hi).group_by(LeadForm.name)
            .order_by(func.count(LeadFormSubmission.id).desc()).limit(8)).all()
        out["leads"] = {"total": leads, "previous": before, "change": _change(leads, before),
                        "by_source": [{"label": _source_label(s), "count": n} for s, n in by_source],
                        "by_form": [{"label": s, "count": n} for s, n in by_form]}
    if "response" in sections:
        rows = db.execute(select(Contact.created_at, Contact.first_response_at).where(
            Contact.application_id == app_id, Contact.created_at >= lo, Contact.created_at < hi)).all()
        waits = [(b - a).total_seconds() / 60 for a, b in rows if a and b and b >= a]
        out["response"] = {"median_minutes": round(statistics.median(waits)) if waits else None,
                           "responded": len(waits), "leads": len(rows)}
    if "conversations" in sections:
        out["conversations"] = {"chats": int(t["chat_conversations"]), "chat_leads": int(t["chat_leads"]),
                                "resolved_by_bot": int(t["chat_bot_resolved"])}
    if "bookings" in sections:
        rows = dict(db.execute(select(Booking.status, func.count(Booking.id)).where(
            Booking.application_id == app_id, Booking.start_at >= lo, Booking.start_at < hi)
            .group_by(Booking.status)).all())
        booked = db.scalar(select(func.count(Booking.id)).where(
            Booking.application_id == app_id, Booking.created_at >= lo, Booking.created_at < hi)) or 0
        out["bookings"] = {"booked": booked, "held": int(rows.get("completed", 0)),
                           "no_show": int(rows.get("no_show", 0)), "cancelled": int(rows.get("cancelled", 0))}
    if "calls" in sections:
        out["calls"] = {"calls": int(t["voice_calls"]), "answered": int(t["voice_answered"]),
                        "minutes": round(t["voice_minutes"], 1)}
    if "email" in sections:
        sent = t["email_delivered"] or 0
        out["email"] = {"sent": int(t["email_sent"]), "delivered": int(sent),
                        "open_rate": round(100 * t["email_opened"] / sent, 1) if sent else None,
                        "click_rate": round(100 * t["email_clicked"] / sent, 1) if sent else None}
    if "deals" in sections:
        ctx = SimpleNamespace(application_id=app_id, application=app)
        crm = analytics.crm_block(db, ctx, lo, hi, p_lo, p_hi)
        out["deals"] = {"won": crm["won"], "won_amount": crm["won_amount"], "currency": crm["currency"],
                        "created": crm["deals_created"], "win_rate": crm["win_rate"],
                        "change": crm["changes"].get("won_amount")}
    if "ad_spend" in sections and report is not None and report.ad_spend is not None:
        spend = Decimal(str(report.ad_spend))
        out["ad_spend"] = {"amount": float(spend), "currency": report.ad_spend_currency,
                           "cost_per_lead": float(round(spend / leads, 2)) if leads else None}
    return out


def _source_label(source: str) -> str:
    return (source or "Other").replace("_", " ").strip().capitalize() or "Other"


# ------------------------------------------------------------------ settings (agency side)


def _app_for(db: Session, ctx, application_id: str, manage: bool = False) -> Application:
    ctx.require(Perm.AGENCY_MANAGE if manage else Perm.AGENCY_READ)
    from app.services.billing import plans

    plans.require_feature(db, ctx.organization_id, "agency")
    app = db.get(Application, application_id)
    if app is None or app.organization_id != ctx.organization_id or app.deleted_at is not None:
        raise NotFound("Workspace not found")
    from app.services.agency.clients import _visible_apps

    if app.id not in {a.id for a in _visible_apps(db, ctx)}:
        raise NotFound("Workspace not found")
    return app


def _row(db: Session, app: Application) -> ClientReport | None:
    return db.scalar(select(ClientReport).where(ClientReport.application_id == app.id))


def _share_token(r: ClientReport) -> str | None:
    if r.share_expires_at is None:
        return None
    msg = f"client-report:{r.id}:{r.share_expires_at.replace(microsecond=0).isoformat()}".encode()
    return hmac.new(settings.SECRET_KEY.encode(), msg, hashlib.sha256).hexdigest()[:40]


def _new_share(r: ClientReport, now: datetime) -> None:
    """The token comes from the expiry, so each new link gets a later expiry than any link before it (revoking keeps
    the old expiry for this): a link renewed or revoked in the same second can never come back."""
    expires = (now + timedelta(days=SHARE_DAYS)).replace(microsecond=0)
    if r.share_expires_at is not None and expires <= r.share_expires_at:
        expires = r.share_expires_at.replace(microsecond=0) + timedelta(seconds=1)
    r.share_expires_at = expires
    r.share_token_hash = hash_token(_share_token(r))


def share_url(db: Session, r: ClientReport) -> str | None:
    token = _share_token(r)
    if not token or r.share_token_hash is None or r.share_expires_at <= utcnow():
        return None
    return f"{brand_svc.public_url(db, r.organization_id)}/r/{token}"


def _people(db: Session, app: Application) -> list[dict]:
    """Who can receive the report: the workspace's members and the organization's owners and admins."""
    rows = db.execute(select(User.id, User.full_name, User.email, OrganizationMember.role_key).join(
        OrganizationMember, OrganizationMember.user_id == User.id).where(
        OrganizationMember.organization_id == app.organization_id)).all()
    members = set(db.scalars(select(ApplicationMember.user_id).where(ApplicationMember.application_id == app.id)))
    return [{"id": uid, "name": name, "email": email, "client": role == Role.CLIENT.value}
            for uid, name, email, role in rows if uid in members or role in ("owner", "admin")]


def settings_out(db: Session, app: Application, r: ClientReport | None) -> dict:
    people = _people(db, app)
    default_recipients = [p["id"] for p in people if p["client"]]
    return {
        "application_id": app.id, "exists": r is not None,
        "enabled": r.enabled if r else False, "frequency": r.frequency if r else "monthly",
        "recipient_user_ids": r.recipient_user_ids if r else default_recipients,
        "extra_emails": r.extra_emails if r else [],
        "sections": [s for s in (r.sections if r and r.sections else list(SECTIONS)) if s in available()],
        "ad_spend": float(r.ad_spend) if r and r.ad_spend is not None else None,
        "ad_spend_currency": r.ad_spend_currency if r else None,
        "last_sent_at": r.last_sent_at.isoformat() if r and r.last_sent_at else None,
        "next_run_at": r.next_run_at.isoformat() if r and r.next_run_at and r.enabled else None,
        "share_url": share_url(db, r) if r else None,
        "share_expires_at": r.share_expires_at.isoformat() if r and r.share_expires_at and share_url(db, r) else None,
        "people": people, "all_sections": [{"key": k, "label": v} for k, v in available().items()],
    }


def get_settings(db: Session, ctx, application_id: str) -> dict:
    app = _app_for(db, ctx, application_id)
    r = _row(db, app)
    frequency = r.frequency if r else "monthly"
    start, end = last_period(frequency, utcnow().astimezone(_tz(app)).date())
    return {**settings_out(db, app, r), "preview": build(db, app, frequency, start, end, r)}


def update_settings(db: Session, ctx, application_id: str, data: dict) -> dict:
    app = _app_for(db, ctx, application_id, manage=True)
    r = _row(db, app)
    if r is None:
        r = ClientReport(organization_id=app.organization_id, application_id=app.id, created_by_id=ctx.user.id,
                         recipient_user_ids=[p["id"] for p in _people(db, app) if p["client"]], extra_emails=[],
                         sections=list(SECTIONS))
        db.add(r)
    if "frequency" in data and data["frequency"] is not None:
        if data["frequency"] not in ("weekly", "monthly"):
            raise ValidationFailed("Choose weekly or monthly", code="INVALID_FREQUENCY")
        r.frequency = data["frequency"]
    if data.get("recipient_user_ids") is not None:
        allowed = {p["id"] for p in _people(db, app)}
        ids = list(dict.fromkeys(data["recipient_user_ids"]))
        if set(ids) - allowed:
            raise ValidationFailed("Reports can only go to people with access to this workspace",
                                   code="INVALID_RECIPIENT")
        r.recipient_user_ids = ids
    if data.get("extra_emails") is not None:
        emails = list(dict.fromkeys(e.strip().lower() for e in data["extra_emails"] if e and e.strip()))
        if len(emails) > MAX_EXTRA_EMAILS:
            raise ValidationFailed(f"Up to {MAX_EXTRA_EMAILS} extra addresses", code="TOO_MANY_RECIPIENTS")
        r.extra_emails = emails
    if data.get("sections") is not None:
        sections = [s for s in data["sections"] if s in SECTIONS]
        if not sections:
            raise ValidationFailed("Choose at least one section", code="SECTIONS_REQUIRED")
        r.sections = sections
    if "ad_spend" in data:
        r.ad_spend = data["ad_spend"]
        from app.services.billing.wallet import get_wallet

        r.ad_spend_currency = (data.get("ad_spend_currency") or get_wallet(db, app.organization_id).currency
                               if data["ad_spend"] is not None else None)
    if data.get("enabled") is not None:
        r.enabled = bool(data["enabled"])
    r.next_run_at = next_run(r.frequency, utcnow(), _tz(app)) if r.enabled else None
    db.flush()
    audit_service.record(db, "agency.report_updated", actor_user_id=ctx.user.id, organization_id=app.organization_id,
                         application_id=app.id, target_type="client_report", target_id=r.id,
                         summary=f"Report settings for {app.name}",
                         meta={"enabled": r.enabled, "frequency": r.frequency, "sections": r.sections,
                               "recipients": len(r.recipient_user_ids) + len(r.extra_emails)})
    return settings_out(db, app, r)


def renew_share(db: Session, ctx, application_id: str) -> dict:
    """A new share link (90 days); older links stop working."""
    app = _app_for(db, ctx, application_id, manage=True)
    r = _row(db, app)
    if r is None:
        update_settings(db, ctx, application_id, {"enabled": False})
        r = _row(db, app)
    _new_share(r, utcnow())
    db.flush()
    audit_service.record(db, "agency.report_shared", actor_user_id=ctx.user.id, organization_id=app.organization_id,
                         application_id=app.id, target_type="client_report", target_id=r.id,
                         summary=f"New share link for {app.name}'s report")
    return settings_out(db, app, r)


def revoke_share(db: Session, ctx, application_id: str) -> dict:
    app = _app_for(db, ctx, application_id, manage=True)
    r = _row(db, app)
    if r is not None:
        r.share_token_hash = None  # the expiry stays, so the next link can't repeat this one (_new_share)
        audit_service.record(db, "agency.report_unshared", actor_user_id=ctx.user.id,
                             organization_id=app.organization_id, application_id=app.id,
                             target_type="client_report", target_id=r.id,
                             summary=f"Turned off the share link for {app.name}'s report")
    return settings_out(db, app, r)


# ------------------------------------------------------------------ the public page


def public_report(db: Session, token: str) -> dict:
    r = db.scalar(select(ClientReport).where(ClientReport.share_token_hash == hash_token(token or "")))
    if r is None or r.share_expires_at is None or r.share_expires_at <= utcnow():
        raise NotFound("This report link has expired or was turned off")
    app = db.get(Application, r.application_id)
    if app is None or app.deleted_at is not None:
        raise NotFound("This report link has expired or was turned off")
    start, end = last_period(r.frequency, utcnow().astimezone(_tz(app)).date())
    return {**build(db, app, r.frequency, start, end, r), "from": _from(db, app.organization_id)}


def _from(db: Session, organization_id: str) -> dict:
    b = brand_svc.brand_for(db, organization_id)
    if b is not None:
        return {"name": b.name, "logo_url": b.logo_url, "color": b.primary_color, "support_email": b.support_email,
                "white_label": True}
    return {"name": brand_svc.display_name(db, organization_id), "logo_url": None, "color": None,
            "support_email": None, "white_label": False}


# ------------------------------------------------------------------ sending


def _fmt_period(data: dict) -> str:
    s, e = date.fromisoformat(data["start"]), date.fromisoformat(data["end"])
    return f"{s:%B %Y}" if data["frequency"] == "monthly" else f"{s:%d %b} – {e:%d %b %Y}"


def render_email(db: Session, app: Application, data: dict, url: str | None):
    from html import escape

    sender = brand_svc.display_name(db, app.organization_id)
    period = _fmt_period(data)
    rows: list[tuple[str, str]] = []
    if "leads" in data:
        ch = data["leads"]["change"]
        rows.append(("New leads", f"{data['leads']['total']}" + (f" ({ch:+.0f}% vs before)" if ch is not None else "")))
    if "response" in data and data["response"]["median_minutes"] is not None:
        rows.append(("Median first reply", f"{data['response']['median_minutes']} min"))
    if "conversations" in data:
        rows.append(("Chat conversations", str(data["conversations"]["chats"])))
    if "bookings" in data:
        rows.append(("Appointments booked", str(data["bookings"]["booked"])))
    if "calls" in data:
        rows.append(("AI calls answered", f"{data['calls']['answered']} of {data['calls']['calls']}"))
    if "email" in data and data["email"]["sent"]:
        rows.append(("Emails delivered", str(data["email"]["delivered"])))
    if "deals" in data:
        rows.append(("Deals won", f"{data['deals']['won']} ({data['deals']['currency']} {data['deals']['won_amount']:,.0f})"))
    if "ad_spend" in data and data["ad_spend"]["cost_per_lead"] is not None:
        rows.append(("Cost per lead", f"{data['ad_spend']['currency']} {data['ad_spend']['cost_per_lead']:,.2f}"))
    body = (mail_templates.p(f"Here is how <strong>{escape(app.name)}</strong> did in {escape(period)}.")
            + mail_templates.details_table(rows or [("New leads", "0")]))
    html = mail_templates.render(title=f"Your {data['frequency']} report", body_html=body,
                                 preheader=f"{app.name}: {period}", cta=("Open the full report", url) if url else None,
                                 brand=sender)
    text = "\n".join([f"{app.name}: {period}", *[f"{k}: {v}" for k, v in rows], url or ""])
    return mail_templates.RenderedEmail(subject=f"{app.name}: your {data['frequency']} report ({period})",
                                        html=html, text=text)


def send(db: Session, r: ClientReport, now: datetime | None = None) -> int:
    """Email the report for the last full period. Returns the number of recipients."""
    from app.services.notifications import enqueue_system_email

    now = now or utcnow()
    app = db.get(Application, r.application_id)
    if app is None or app.deleted_at is not None:
        r.enabled, r.next_run_at = False, None  # the workspace is gone: stop scheduling it
        return 0
    start, end = last_period(r.frequency, now.astimezone(_tz(app)).date())
    data = build(db, app, r.frequency, start, end, r)
    if share_url(db, r) is None:  # every report email carries a working link
        _new_share(r, now)
    allowed = {p["id"]: p for p in _people(db, app)}
    to = [(allowed[u]["email"], allowed[u]["name"]) for u in r.recipient_user_ids if u in allowed]
    to += [(e, None) for e in r.extra_emails]
    with mail_templates.branded(app.organization_id):  # the agency's name, colour and support address
        email = render_email(db, app, data, share_url(db, r))
        for addr, name in dict.fromkeys(to):
            enqueue_system_email("client_report", addr, name, email,
                                 idempotency_key=f"client-report:{r.id}:{data['start']}:{addr}")
    r.last_sent_at = now
    r.next_run_at = next_run(r.frequency, now, _tz(app))
    return len(set(to))


def send_now(db: Session, ctx, application_id: str) -> dict:
    app = _app_for(db, ctx, application_id, manage=True)
    r = _row(db, app)
    if r is None:
        raise ValidationFailed("Save the report settings first", code="REPORT_NOT_SET_UP")
    n = send(db, r)
    if not r.enabled:
        r.next_run_at = None
    audit_service.record(db, "agency.report_sent", actor_user_id=ctx.user.id, organization_id=app.organization_id,
                         application_id=app.id, target_type="client_report", target_id=r.id,
                         summary=f"Sent {app.name}'s report to {n} recipients")
    return {"sent_to": n, **settings_out(db, app, r)}


def send_due(db: Session, now: datetime | None = None) -> int:
    """Celery beat: send every enabled report whose time has come (organizations still on the Agency plan)."""
    from app.services.billing import plans

    now = now or utcnow()
    sent = 0
    from app.models import Application

    archived = select(Application.id).where(Application.client_status == "archived")
    ids = list(db.scalars(select(ClientReport.id).where(ClientReport.enabled.is_(True),
                                                        ClientReport.next_run_at <= now,
                                                        ClientReport.application_id.not_in(archived))
                          .order_by(ClientReport.next_run_at).limit(200)))
    for rid in ids:
        r = db.get(ClientReport, rid)
        try:
            if not plans.has_feature(db, r.organization_id, "agency"):
                r.next_run_at = next_run(r.frequency, now, ZoneInfo("UTC"))
            elif send(db, r, now):
                sent += 1
            db.commit()
        except Exception:  # noqa: BLE001 - one broken report must not hold up the others
            db.rollback()
            log.exception("client_report_failed", report_id=rid)
            r = db.get(ClientReport, rid)
            if r is not None:  # try again in an hour, not on every beat
                r.next_run_at = now + timedelta(hours=1)
                db.commit()
    return sent
