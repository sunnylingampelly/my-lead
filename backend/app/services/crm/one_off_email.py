"""One-off email from the CRM: a salesperson writes a single email to one contact (from the contact or deal page).

* Sent as the customer's own email, like form auto-replies: from one of the application's verified senders,
  through the application's email provider (simulation unless the platform is live), never platform email.
* Charged like any other email: each application has one hidden campaign (status "automation", type
  "transactional", not listed with campaigns) holding these messages, and wallet.settle_usage() charges its
  accepted messages. Messages aren't linked to the contact row (a campaign allows one message per contact);
  the contact and deal are recorded on a CRM activity of type "email", which shows on their timelines.
* Never to an address that unsubscribed, bounced, complained or is otherwise suppressed, or to a contact that
  is bounced or blocked: those are refused with a clear message before anything is stored or sent. Marketing
  consent is not required for a one-to-one email, but the footer still carries an unsubscribe link.
* The body is plain text (blank lines separate paragraphs, https:// links become clickable) with merge fields
  such as {{first_name}}; everything is HTML-escaped, so nothing typed becomes markup.
"""
import re
import uuid
from datetime import timedelta
from html import escape

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import ValidationFailed
from app.core.logging import get_logger
from app.core.permissions import Perm
from app.models import ApplicationSettings, Contact, CrmActivity, Deal, Organization, SuppressionEntry
from app.models.email import EmailCampaign, EmailMessage, EmailSender
from app.providers.email.base import OutboundEmail, TransientProviderError
from app.services.crm.common import audit, get_in_app, optional_in_app, touched
from app.utils.contact_normalize import identifier_hash
from app.utils.time import utcnow

log = get_logger(__name__)
_NS = uuid.UUID("0b6c1f9e-7d1a-4f0e-9a3c-5e2d8b4f6a17")  # fixed: ids derived from it must never change
MAX_PER_HOUR = 200  # per application: one-to-one email, not a bulk channel
_URL = re.compile(r"https?://[^\s<>\"']+[^\s<>\"'.,;:!?)\]]")


def campaign_id(application_id: str) -> str:
    return str(uuid.uuid5(_NS, f"crm-one-off-campaign:{application_id}"))


def verified_senders(db: Session, ctx) -> list[EmailSender]:
    ctx.require(Perm.CRM_READ)
    return list(db.scalars(select(EmailSender).where(EmailSender.application_id == ctx.application_id,
                                                     EmailSender.status == "verified")
                           .order_by(EmailSender.is_default.desc(), EmailSender.created_at)))


def _campaign(db: Session, ctx, sender: EmailSender, pname: str) -> EmailCampaign:
    cid = campaign_id(ctx.application_id)
    c = db.get(EmailCampaign, cid)
    if c is None:
        c = EmailCampaign(id=cid, organization_id=ctx.organization_id, application_id=ctx.application_id,
                          name="One-off emails from the CRM", campaign_type="transactional", status="automation",
                          audience={}, links=[], excluded={}, track_opens=False, track_clicks=False,
                          launched_at=utcnow(), created_by_id=ctx.user.id if ctx.user else None)
        db.add(c)
        db.flush()
    c.sender_id, c.from_name, c.from_email, c.reply_to = sender.id, sender.from_name, sender.from_email, sender.reply_to
    c.provider = pname
    return c


def body_html(body: str) -> str:
    """Plain text to simple HTML: escaped paragraphs and line breaks, with https:// links made clickable."""
    p_style = "margin:0 0 14px;font-family:Arial,Helvetica,sans-serif;font-size:15px;line-height:23px;color:#1f2937"
    paras = [p.strip("\n") for p in re.split(r"\n\s*\n", body.replace("\r\n", "\n").strip()) if p.strip()]

    def para(p: str) -> str:
        out = escape(p, quote=False)
        out = _URL.sub(lambda m: f'<a href="{m.group(0)}" style="color:#4f46e5">{m.group(0)}</a>', out)
        return out.replace("\n", "<br>")

    return ('<div style="max-width:600px;margin:0 auto;padding:24px 20px">'
            + "".join(f'<p style="{p_style}">{para(p)}</p>' for p in paras) + "</div>")


def blocked_reason(db: Session, application_id: str, contact: Contact) -> tuple[str, str] | None:
    """(code, message) when this contact must not be emailed, else None."""
    if not contact.email:
        return "NO_EMAIL", "This contact has no email address."
    if contact.email_unsubscribed_at is not None or contact.status == "unsubscribed":
        return "UNSUBSCRIBED", "This contact unsubscribed from email, so you can't email them from Lead Orbit."
    if db.scalar(select(SuppressionEntry.id).where(
            SuppressionEntry.application_id == application_id, SuppressionEntry.channel == "email",
            SuppressionEntry.value_hash == identifier_hash(contact.email)).limit(1)):
        return "SUPPRESSED", ("This address is on your suppression list (it bounced, complained or "
                              "unsubscribed), so it can't be emailed.")
    if contact.status in ("bounced", "blocked"):
        return "SUPPRESSED", f"This contact is {contact.status}, so it can't be emailed."
    return None


def send(db: Session, ctx, contact_id: str, *, sender_id: str, subject: str, body: str,
         deal_id: str | None = None, in_reply_to: str | None = None, references: list[str] | None = None,
         thread_id: str | None = None) -> dict:
    """Send one email to a contact now (commits). Returns {"message_id", "status",
    "activity_id"}. `in_reply_to` / `references` (Message-IDs without brackets) thread it as a reply, which the
    inbox uses when answering an email."""
    from app.services.billing import wallet
    from app.services.email import events, render
    from app.services.email.engine import apply_simulated, provider_for, simulated_outcome
    from app.services.inbox.inbound import reply_to_for

    ctx.require(Perm.CRM_WRITE)
    contact = get_in_app(db, ctx, Contact, contact_id, "Contact")
    deal = optional_in_app(db, ctx, Deal, deal_id, "Deal")
    blocked = blocked_reason(db, ctx.application_id, contact)
    if blocked:
        raise ValidationFailed(blocked[1], code=blocked[0])
    sender = db.scalar(select(EmailSender).where(EmailSender.id == sender_id,
                                                 EmailSender.application_id == ctx.application_id))
    if sender is None or sender.status != "verified":
        raise ValidationFailed("Choose a verified sender", code="SENDER_NOT_VERIFIED", details={"field": "sender_id"})
    if not subject.strip() or not body.strip():
        raise ValidationFailed("Add a subject and a message", code="EMPTY_EMAIL")
    from app.services.agency import budgets

    budgets.require(db, ctx.organization_id, ctx.application_id)
    if not wallet.can_spend(db, ctx.organization_id):
        raise ValidationFailed("Your wallet is empty. Add credit to send email.", code="INSUFFICIENT_BALANCE")
    cid = campaign_id(ctx.application_id)
    recent = db.scalar(select(func.count()).select_from(EmailMessage).where(
        EmailMessage.campaign_id == cid, EmailMessage.created_at >= utcnow() - timedelta(hours=1))) or 0
    if recent >= MAX_PER_HOUR:
        raise ValidationFailed("Too many one-off emails in the last hour. Use an email campaign for bulk sends.",
                               code="RATE_LIMITED")

    app_settings = db.scalar(select(ApplicationSettings).where(ApplicationSettings.application_id == ctx.application_id))
    provider, pname = provider_for(app_settings)
    c = _campaign(db, ctx, sender, pname)
    to = contact.email
    m = EmailMessage(organization_id=ctx.organization_id, application_id=ctx.application_id, campaign_id=c.id,
                     contact_id=None, to_email=to, status="sending", attempts=1, open_count=0, click_count=0,
                     provider=pname)
    db.add(m)
    db.flush()
    org = db.get(Organization, ctx.organization_id)
    business_name = (app_settings.business_name if app_settings and app_settings.business_name else
                     (org.name if org else None))
    r = render.render(subject=subject.strip()[:255], preheader=None, html=body_html(body), text=body.strip(),
                      values=render.contact_values(contact), message_id=m.id, links=[],
                      business_name=business_name, business_address=app_settings.business_address if app_settings
                      else None, track_opens=False, track_clicks=False, organization_id=ctx.organization_id)
    headers = dict(r.headers)
    if in_reply_to:
        headers["In-Reply-To"] = f"<{in_reply_to.strip('<>')}>"
        refs = [x.strip("<>") for x in (references or []) if x] or [in_reply_to.strip("<>")]
        headers["References"] = " ".join(f"<{x}>" for x in refs[-10:])
    outcome = simulated_outcome(to) if pname == "simulation" else None
    error = None
    try:
        if outcome == "reject":
            m.status, m.error_code, m.error_message = "failed", "rejected", "Rejected by provider (simulated)"
            events.apply(db, m, "failed", provider=pname, provider_event_id=f"{m.id}:failed")
        else:
            res = provider.send(OutboundEmail(
                to_email=to, to_name=contact.full_name or None, subject=r.subject or "(no subject)", html=r.html,
                text=r.text, from_email=sender.from_email, from_name=sender.from_name,
                reply_to=reply_to_for(m.id, sender.reply_to), headers=headers,
                tags=("crm_one_off", f"campaign:{c.id}"), idempotency_key=m.id))
            if res.accepted:
                m.provider_message_id = res.provider_message_id
                events.apply(db, m, "accepted", provider=pname, provider_event_id=f"{m.id}:accepted")
                if pname == "simulation":
                    apply_simulated(db, m, pname, outcome)
            else:
                m.status, m.error_code, m.error_message = "failed", res.error_code, res.error_message
                events.apply(db, m, "failed", provider=pname, provider_event_id=f"{m.id}:failed",
                             meta={"error_code": res.error_code})
    except TransientProviderError as exc:
        m.status, m.error_code, m.error_message = "failed", "transient", str(exc)[:500]
    except Exception as exc:  # noqa: BLE001 - never retry blindly: the outcome is unknown
        log.exception("crm_one_off_email_error", message_id=m.id)
        m.status, m.error_code, m.error_message = "failed", "internal_error", type(exc).__name__
    if m.status == "failed":
        error = m.error_message or "The email could not be sent"
        db.commit()
        raise ValidationFailed(f"The email could not be sent: {error}", code="SEND_FAILED")

    a = CrmActivity(organization_id=ctx.organization_id, application_id=ctx.application_id, type="email",
                    subject=f"Email: {r.subject}"[:200], body=body.strip()[:20_000],
                    actor_user_id=ctx.user.id if ctx.user else None, contact_id=contact.id,
                    deal_id=deal.id if deal else None, company_id=contact.company_id, occurred_at=utcnow(),
                    meta={"email_message_id": m.id, "to": to, "from": sender.from_email, "status": m.status,
                          "one_off": True, **({"thread_id": thread_id} if thread_id else {})})
    db.add(a)
    touched(db, contact=contact, deal=deal)
    audit(db, ctx, "crm_email.sent", "contact", contact.id, f"Emailed {to}", {"message_id": m.id})
    db.commit()
    log.info("crm_one_off_email_sent", message_id=m.id, application_id=ctx.application_id, provider=pname)
    return {"message_id": m.id, "status": m.status, "activity_id": a.id, "subject": r.subject, "to": to,
            "from_email": sender.from_email, "from_name": sender.from_name}
