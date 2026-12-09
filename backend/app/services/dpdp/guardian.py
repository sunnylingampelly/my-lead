"""Children's data (DPDP Act 2023 s.9, DPDP Rules 2025 rule 10): anyone under 18 is a child, and processing their
data needs verifiable consent from a parent or lawful guardian.

A contact is marked as a minor by the form "Age check" field (the person says they are under 18 and gives a parent's
email) or by staff on the contact page. Until a guardian confirms, the minor receives no marketing on any channel
(app.services.audience.query.eligibility_condition). The guardian gets an email with a signed link (no extra table:
HMAC with SECRET_KEY over contact id, guardian email and time) and confirms or declines on a short page. Both are
recorded in the consent ledger as purpose "guardian_consent".

Email verification of the guardian is the check here. For higher-risk processing (payments, sensitive data) a
business should verify the parent's identity too (for example DigiLocker); the readiness checklist says so.
"""
import base64
import hashlib
import hmac
import json
import time
from datetime import timedelta
from html import escape

from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import ValidationFailed
from app.core.permissions import Perm
from app.models import Application, Contact, Organization
from app.services import audit_service
from app.services import consent_ledger as ledger
from app.services import mail_templates as mt
from app.utils.time import utcnow

LINK_DAYS = 14
RESEND_AFTER = timedelta(hours=1)
PURPOSE = "guardian_consent"


def _mac(raw: str) -> str:
    return hmac.new(settings.SECRET_KEY.encode(), f"guardian.{raw}".encode(), hashlib.sha256).hexdigest()[:32]


def make_token(contact: Contact) -> str:
    payload = {"c": contact.id, "e": (contact.guardian_email or "").lower(), "t": int(time.time())}
    raw = base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode()).decode().rstrip("=")
    return f"{raw}.{_mac(raw)}"


def read_token(token: str) -> dict | None:
    try:
        raw, mac = str(token).rsplit(".", 1)
        if not hmac.compare_digest(_mac(raw), mac):
            return None
        data = json.loads(base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)))
    except (ValueError, TypeError):
        return None
    if not isinstance(data, dict) or time.time() - int(data.get("t") or 0) > LINK_DAYS * 86400:
        return None
    return data


def link(token: str) -> str:
    return f"{settings.BACKEND_PUBLIC_URL.rstrip('/')}/api/v1/public/guardian/{token}"


def business_name(db: Session, contact: Contact) -> str:
    app = db.get(Application, contact.application_id)
    org = db.get(Organization, contact.organization_id)
    if app is not None and app.settings and app.settings.business_name:
        return app.settings.business_name
    return (org.name if org else None) or (app.name if app else "Lead Orbit")


def request_email(business: str, child: str, url: str) -> mt.RenderedEmail:
    body = (mt.p("Hello,")
            + mt.p(f"<strong>{escape(child)}</strong> shared their details with <strong>{escape(business)}</strong> "
                   "and told us they are under 18. Indian law (the DPDP Act) needs a parent or guardian to agree "
                   "before a business uses a child's details.")
            + mt.p(f"If you are their parent or guardian, please confirm whether {escape(business)} may keep these "
                   "details and contact them about what they asked for. Until you confirm, they get no marketing "
                   f"messages. The link works for {LINK_DAYS} days.")
            + mt.p("If you don't know about this, you can ignore this email or choose \"I don't agree\"."))
    return mt.RenderedEmail(
        subject=f"{business}: please confirm consent for {child}"[:200],
        html=mt.render(title="Parent or guardian consent", body_html=body,
                       preheader=f"{business} needs a parent's consent", cta=("Review and respond", url),
                       brand=business),
        text=f"Hello,\n\n{child} shared their details with {business} and said they are under 18. If you are their "
             f"parent or guardian, please confirm whether {business} may keep them and contact them: {url}\n\n"
             "If you don't know about this, you can ignore this email.")


def _child_label(c: Contact) -> str:
    return (c.full_name or c.first_name or "Your child").strip()[:80]


def prepare_request(db: Session, c: Contact, *, force: bool = False) -> tuple | None:
    """Mark the request sent and return the email to send after commit (kind, to, name, email), or None."""
    if not c.is_minor or not c.guardian_email or c.guardian_consent_at is not None:
        return None
    now = utcnow()
    if not force and c.guardian_requested_at and now - c.guardian_requested_at < RESEND_AFTER:
        return None
    c.guardian_requested_at = now
    url = link(make_token(c))
    return ("guardian_consent", c.guardian_email, None, request_email(business_name(db, c), _child_label(c), url))


def apply_form_answer(db: Session, c: Contact, answer: dict) -> tuple | None:
    """The form Age check field. Self-declared "18 or older" never clears a minor flag set before."""
    if not answer.get("minor"):
        return None
    email = (answer.get("guardian_email") or "").strip().lower()[:320] or None
    changed = email and email != (c.guardian_email or "").lower()
    c.is_minor = True
    if changed and c.guardian_consent_at is None:
        c.guardian_email = email
    elif changed:
        return None  # a guardian already agreed; a different address from a public form does not replace them
    return prepare_request(db, c)


# ------------------------------------------------------------------ staff

def _contact(db: Session, ctx, contact_id: str) -> Contact:
    from app.services.audience.contacts import get_contact

    ctx.require(Perm.AUDIENCE_WRITE)
    return get_contact(db, ctx, contact_id)


def set_minor(db: Session, ctx, contact_id: str, is_minor: bool, guardian_email: str | None,
              send: bool) -> tuple[Contact, tuple | None]:
    from app.utils.contact_normalize import InvalidValue, normalize_email

    c = _contact(db, ctx, contact_id)
    email = None
    if guardian_email and guardian_email.strip():
        try:
            email = normalize_email(guardian_email)
        except InvalidValue as exc:
            raise ValidationFailed("Enter a valid email address for the parent or guardian",
                                   code="INVALID_GUARDIAN_EMAIL") from exc
    if email and c.email and email == c.email.lower():
        raise ValidationFailed("The parent or guardian needs their own email address", code="GUARDIAN_IS_CONTACT")
    was = (c.is_minor, c.guardian_email)
    c.is_minor = bool(is_minor)
    if email and email != (c.guardian_email or "").lower():
        c.guardian_email = email
        if c.guardian_consent_at is not None:
            c.guardian_consent_at = None  # a new guardian has to confirm again
            ledger.record_for(db, c, PURPOSE, "withdrawn", "staff", actor_user_id=ctx.user.id,
                              evidence=ledger.Evidence(source_label="Guardian changed by staff"))
    out = prepare_request(db, c, force=True) if (send and c.is_minor) else None
    if send and c.is_minor and out is None:
        raise ValidationFailed("Add the parent or guardian's email first" if not c.guardian_email else
                               "The guardian has already given consent", code="GUARDIAN_REQUEST_NOT_SENT")
    if was != (c.is_minor, c.guardian_email) or out:
        audit_service.record(db, "contact.minor_updated", actor_user_id=ctx.user.id,
                             organization_id=ctx.organization_id, application_id=ctx.application_id,
                             target_type="contact", target_id=c.id,
                             summary="Updated under-18 status" + (" and asked a guardian for consent" if out else ""),
                             meta={"is_minor": c.is_minor, "request_sent": bool(out)})
    c.updated_at = utcnow()
    return c, out


# ------------------------------------------------------------------ public page

def resolve(db: Session, token: str) -> Contact | None:
    data = read_token(token)
    if data is None:
        return None
    c = db.get(Contact, data.get("c"))
    if c is None or not c.guardian_email or c.guardian_email.lower() != data.get("e"):
        return None  # erased, or the guardian address changed since the link was sent
    return c


def respond(db: Session, token: str, agree: bool, ip: str | None, user_agent: str | None) -> str | None:
    """Returns the outcome ("agreed", "declined") or None for an invalid/expired link."""
    c = resolve(db, token)
    if c is None:
        return None
    business = business_name(db, c)
    text = (f"I am the parent or guardian of {_child_label(c)} and I agree that {business} may keep their details "
            "and contact them." if agree else
            f"I am the parent or guardian of {_child_label(c)} and I do not agree.")
    ev = ledger.Evidence(consent_text=text, source_label="Parent or guardian email link", ip=ip, user_agent=user_agent,
                         actor_type="guardian")
    if agree:
        if c.guardian_consent_at is None:
            c.guardian_consent_at = utcnow()
            ledger.record_for(db, c, PURPOSE, "given", "guardian_link", evidence=ev)
        return "agreed"
    c.guardian_consent_at = None
    ledger.record_for(db, c, PURPOSE, "withdrawn", "guardian_link", evidence=ev)
    # Without a guardian's consent the child's marketing consents are not valid: switch them off.
    for ch in ("email", "voice", "sms"):
        setattr(c, f"{ch}_consent", False)
    return "declined"


def page(db: Session, token: str, outcome: str | None = None) -> tuple[int, str]:
    c = resolve(db, token)
    if c is None:
        return 404, _html("Link expired", "<p>This link has expired or is no longer valid. Ask the business to send a "
                                          "new one.</p>")
    business, child = escape(business_name(db, c)), escape(_child_label(c))
    if outcome == "agreed":
        return 200, _html("Thank you", f"<p>Thank you. You agreed that <strong>{business}</strong> may keep "
                                       f"{child}'s details and contact them. You can change your mind at any time "
                                       "by opening this link again.</p>")
    if outcome == "declined":
        return 200, _html("Recorded", f"<p>Recorded: you do not agree. <strong>{business}</strong> won't send "
                                      f"{child} marketing messages. To have their details erased, contact "
                                      f"{business} directly.</p>")
    state = ("<p><em>You have already agreed. You can withdraw below.</em></p>" if c.guardian_consent_at else "")
    body = (f"<p><strong>{child}</strong> shared their details with <strong>{business}</strong> and said they are "
            "under 18. Indian law (the DPDP Act) needs a parent or guardian to agree before a business uses a "
            "child's details.</p>"
            f"<p>Are you their parent or guardian, and do you agree that {business} may keep these details and "
            "contact them about what they asked for?</p>" + state +
            '<form method="post"><button name="answer" value="agree" class="yes">I agree</button> '
            '<button name="answer" value="decline">I don\'t agree</button></form>')
    return 200, _html("Parent or guardian consent", body)


def _html(title: str, body: str) -> str:
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex">
<title>{escape(title)}</title><style>body{{font-family:system-ui,sans-serif;max-width:560px;margin:8vh auto;
padding:0 20px;color:#334155;line-height:1.55}}h1{{font-size:22px;color:#0f172a}}button{{font:inherit;padding:10px
18px;border-radius:8px;border:1px solid #cbd5e1;background:#fff;cursor:pointer;margin:4px 6px 0 0}}
button.yes{{background:#4f46e5;border-color:#4f46e5;color:#fff}}</style></head>
<body><main><h1>{escape(title)}</h1>{body}</main></body></html>"""
