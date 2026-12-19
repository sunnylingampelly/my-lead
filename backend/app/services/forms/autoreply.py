"""Form auto-reply: an acknowledgement emailed to the person who submitted a lead form.

* Sent as the customer's own email: from the application's verified sender, through the same provider as
  campaigns (simulation unless the platform is live), never through platform system email.
* Charged like any other email. Each form has a hidden campaign (status "automation", type "transactional")
  whose messages are counted and charged by wallet.settle_usage(), exactly like workflow email steps.
* Once per submission: the message id is derived from the submission id, so a retried task, a resubmitted form
  or a second confirmation click can never create (or send) a second message.
* Only for a submission with a valid email address that is not spam, and only after double opt-in
  confirmation when the submission is waiting for it. The suppression list (bounces, complaints,
  unsubscribes) and bounced/blocked contacts are respected; marketing consent is not required, because
  this is a reply to the person's own request.
* The template is plain text with merge fields ({{first_name}}, {{form_name}}...). Values are substituted
  into the text first and the result is HTML-escaped as a whole, so nothing a visitor types becomes markup.
"""
import re
import uuid
from html import escape

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.models import ApplicationSettings, Contact, Organization, SuppressionEntry
from app.models.email import EmailCampaign, EmailMessage, EmailSender
from app.models.forms import LeadForm, LeadFormSubmission
from app.providers.email.base import OutboundEmail, TransientProviderError
from app.schemas.forms import AUTOREPLY_FIELDS
from app.services.email import events, render
from app.utils.contact_normalize import InvalidValue, identifier_hash, normalize_email
from app.utils.time import utcnow

log = get_logger(__name__)
_NS = uuid.UUID("6d1f6a0e-58a4-4c39-9a52-0f3b7c2d9e11")  # fixed: ids derived from it must never change
SAMPLE = {"first_name": "Asha", "last_name": "Rao", "full_name": "Asha Rao", "email": "asha@example.com",
          "phone": "+919876543210", "company": "Acme"}


def message_id(submission_id: str) -> str:
    return str(uuid.uuid5(_NS, f"form-autoreply-message:{submission_id}"))


def campaign_id(form_id: str) -> str:
    return str(uuid.uuid5(_NS, f"form-autoreply-campaign:{form_id}"))


def settings_of(defn: dict | None) -> dict:
    return ((defn or {}).get("settings") or {}).get("autoreply") or {}


# ------------------------------------------------------------------ content


def merge_values(form: LeadForm, defn: dict, sub: LeadFormSubmission | None, contact: Contact | None) -> dict:
    """Merge values: the contact's details, overridden by what this person typed into the form."""
    vals = {k: "" for k in AUTOREPLY_FIELDS}
    if contact is not None:
        cv = render.contact_values(contact)
        vals.update({k: cv.get(k, "") for k in vals if k != "form_name"})
    answers = (sub.values if sub else None) or {}
    for f in defn.get("fields") or []:
        v = answers.get(f.get("id"))
        if v is None or isinstance(v, (list, bool, dict)):
            continue
        m = f.get("map_to") or {}
        key = m.get("key") if m.get("kind") == "standard" else None
        key = key or (f.get("type") if f.get("type") in ("first_name", "last_name", "email", "phone") else None)
        if key in vals and key != "form_name":
            vals[key] = str(v).strip()[:200]
    if vals["first_name"] or vals["last_name"]:
        vals["full_name"] = " ".join(x for x in (vals["first_name"], vals["last_name"]) if x)
    vals["form_name"] = ((defn.get("title") or "").strip() or form.name)[:200]
    return vals


def _one_line(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def render_reply(ar: dict, vals: dict, business_name: str | None, business_address: str | None
                 ) -> tuple[str, str, str]:
    """(subject, html, text). Merge values go into the plain text, which is then escaped as a whole."""
    subject = _one_line(render.substitute(ar.get("subject") or "", vals, escape=False))[:200]
    body = render.substitute(ar.get("body") or "", vals, escape=False).replace("\r\n", "\n").strip()
    paras = [p.strip("\n") for p in re.split(r"\n\s*\n", body) if p.strip()]
    p_style = "margin:0 0 14px;font-family:Arial,Helvetica,sans-serif;font-size:15px;line-height:23px;color:#1f2937"
    html_body = "".join(f'<p style="{p_style}">{escape(p).replace(chr(10), "<br>")}</p>' for p in paras)
    name = (business_name or "").strip()
    addr = [line.strip() for line in (business_address or "").splitlines() if line.strip()]
    footer_lines = [escape(name)] if name else []
    footer_lines += [escape(a) for a in addr]
    why = f"You received this email because you submitted the form “{vals.get('form_name') or 'on our website'}”."
    footer = "<br>".join(footer_lines + [escape(why)])
    html = ('<!doctype html><html><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1"></head>'
            '<body style="margin:0;padding:0;background:#ffffff">'
            '<div style="max-width:600px;margin:0 auto;padding:24px 20px">'
            f'{html_body}'
            '<p style="margin:28px 0 0;padding-top:14px;border-top:1px solid #e5e7eb;font-family:Arial,Helvetica,'
            f'sans-serif;font-size:12px;line-height:18px;color:#6b7280">{footer}</p>'
            '</div></body></html>')
    text = body + "\n\n--\n" + "\n".join(([name] if name else []) + addr + [why])
    return subject, html, text


def preview(form_name: str, ar: dict, business_name: str | None, business_address: str | None) -> dict:
    vals = {**{k: "" for k in AUTOREPLY_FIELDS}, **SAMPLE, "form_name": form_name}
    subject, html, text = render_reply(ar, vals, business_name, business_address)
    return {"subject": subject, "html": html, "text": text}


# ------------------------------------------------------------------ sending


def _campaign(db: Session, form: LeadForm, sender: EmailSender, pname: str) -> EmailCampaign:
    """The form's hidden auto-reply campaign: holds the sender and is what usage is charged against."""
    cid = campaign_id(form.id)
    c = db.get(EmailCampaign, cid)
    if c is None:
        c = EmailCampaign(id=cid, organization_id=form.organization_id, application_id=form.application_id,
                          name="Form auto-reply", campaign_type="transactional", status="automation", audience={},
                          links=[], excluded={}, track_opens=False, track_clicks=False, launched_at=utcnow(),
                          created_by_id=form.created_by_id)
        try:
            with db.begin_nested():
                db.add(c)
                db.flush()
        except IntegrityError:
            c = db.get(EmailCampaign, cid)
    c.name = f"Form auto-reply: {form.name}"[:160]
    c.sender_id, c.from_name, c.from_email, c.reply_to = sender.id, sender.from_name, sender.from_email, sender.reply_to
    c.provider = pname
    return c


def _skip(reason: str, outcome: str, **kw) -> str:
    log.info("form_autoreply_skipped", reason=reason, **kw)
    return outcome


def send(db: Session, submission_id: str) -> str:
    """Send the auto-reply for one submission (commits). Returns what happened, e.g. "sent", "already",
    "disabled", "spam", "no_email", "no_sender", "skipped", "failed"."""
    from app.services.billing import wallet
    from app.services.email.engine import apply_simulated, provider_for, simulated_outcome
    from app.services.forms.service import confirm_sender

    sub = db.get(LeadFormSubmission, submission_id)
    form = db.get(LeadForm, sub.form_id) if sub else None
    if sub is None or form is None or not form.published:
        return "missing"
    ar = settings_of(form.published)
    if not ar.get("enabled"):
        return "disabled"
    if sub.status == "spam" or sub.spam_reason:
        return _skip("spam", "spam", submission_id=sub.id, form_id=form.id)
    if sub.status == "pending_confirmation":
        return _skip("awaiting_double_opt_in", "pending", submission_id=sub.id, form_id=form.id)
    if db.get(EmailMessage, message_id(sub.id)) is not None:
        return "already"
    contact = db.get(Contact, sub.contact_id) if sub.contact_id else None
    vals = merge_values(form, form.published, sub, contact)
    try:
        to = normalize_email(vals["email"]) if vals["email"] else None
    except InvalidValue:
        to = None
    if not to:
        return _skip("no_valid_email", "no_email", submission_id=sub.id, form_id=form.id)
    sender = confirm_sender(db, form.application_id, ar.get("sender_id"))
    if sender is None:
        log.warning("form_autoreply_skipped", reason="no_verified_sender", submission_id=sub.id, form_id=form.id,
                    application_id=form.application_id)
        return "no_sender"
    app_settings = db.scalar(select(ApplicationSettings).where(ApplicationSettings.application_id == form.application_id))
    provider, pname = provider_for(app_settings)
    c = _campaign(db, form, sender, pname)

    # Claim the message (its id is derived from the submission) before calling the provider: at most once.
    m = None
    for cid in ([contact.id, None] if contact is not None else [None]):
        m = EmailMessage(id=message_id(sub.id), organization_id=form.organization_id,
                         application_id=form.application_id, campaign_id=c.id, contact_id=cid, to_email=to,
                         status="sending", attempts=0, open_count=0, click_count=0)
        try:
            with db.begin_nested():
                db.add(m)
                db.flush()
            break
        except IntegrityError:
            m = None
            if db.get(EmailMessage, message_id(sub.id)) is not None:
                return "already"
            # Otherwise the contact already has an auto-reply from this form (an earlier submission): this one is
            # stored without the contact link, which is unique per campaign.
    if m is None:
        return "already"
    db.commit()

    org = db.get(Organization, form.organization_id)
    business_name = (app_settings.business_name if app_settings and app_settings.business_name else
                     (org.name if org else None))
    reason = None
    suppressed = db.scalar(select(SuppressionEntry.id).where(
        SuppressionEntry.application_id == form.application_id, SuppressionEntry.channel == "email",
        SuppressionEntry.value_hash == identifier_hash(to)).limit(1))
    if suppressed:
        reason = "Address is on the suppression list"
    elif contact is not None and contact.email == to and contact.status in ("bounced", "blocked"):
        reason = f"Contact is {contact.status}"
    elif not wallet.can_spend(db, form.organization_id, form.application_id):
        # Name the real cause: the wallet as a whole, or only this workspace's "stop" budget.
        reason = ("This workspace's monthly budget is used up" if wallet.can_spend(db, form.organization_id)
                  else "Not enough wallet credit")
    if reason:
        m.status, m.error_code, m.error_message = "skipped", "ineligible", reason
        db.commit()
        return _skip(reason, "skipped", submission_id=sub.id, form_id=form.id)

    subject, html, text = render_reply(ar, vals, business_name, app_settings.business_address if app_settings else None)
    m.attempts, m.provider = 1, pname
    outcome = simulated_outcome(to) if pname == "simulation" else None
    if outcome == "reject":
        m.status, m.error_code, m.error_message = "failed", "rejected", "Rejected by provider (simulated)"
        events.apply(db, m, "failed", provider=pname, provider_event_id=f"{m.id}:failed")
        db.commit()
        return "failed"
    from app.services.inbox.inbound import reply_to_for

    try:
        res = provider.send(OutboundEmail(
            to_email=to, to_name=vals.get("full_name") or None, subject=subject or "Thank you", html=html, text=text,
            from_email=sender.from_email, from_name=sender.from_name, reply_to=reply_to_for(m.id, sender.reply_to),
            tags=("form_autoreply", f"campaign:{c.id}"), idempotency_key=m.id))
    except TransientProviderError as exc:
        m.status, m.error_code, m.error_message = "failed", "transient", str(exc)[:500]
        db.commit()
        log.warning("form_autoreply_failed", submission_id=sub.id, error=str(exc)[:200])
        return "failed"
    except Exception as exc:  # noqa: BLE001 - never retry blindly: the outcome is unknown
        log.exception("form_autoreply_error", submission_id=sub.id)
        m.status, m.error_code, m.error_message = "failed", "internal_error", type(exc).__name__
        db.commit()
        return "failed"
    if not res.accepted:
        m.status, m.error_code, m.error_message = "failed", res.error_code, res.error_message
        events.apply(db, m, "failed", provider=pname, provider_event_id=f"{m.id}:failed",
                     meta={"error_code": res.error_code})
        db.commit()
        return "failed"
    m.provider_message_id = res.provider_message_id
    events.apply(db, m, "accepted", provider=pname, provider_event_id=f"{m.id}:accepted")
    if pname == "simulation":
        apply_simulated(db, m, pname, outcome)
    db.commit()
    log.info("form_autoreply_sent", submission_id=sub.id, form_id=form.id, provider=pname)
    return "sent"
