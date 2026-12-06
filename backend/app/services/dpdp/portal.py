"""The public "Manage my data" page (/privacy/<key>): no login. A person enters their email or phone, gets a one-time
code by email (platform system email) and can then see a summary of their data, download a copy (JSON), withdraw
consent per purpose (immediately), and ask for correction, erasure or nomination, or raise a grievance.

Privacy of the page itself:
* Starting always answers the same way, whether or not the person is on file (no enumeration). A verification row
  is created either way; one with no contact can never be verified.
* Only hashes of the code and the session token are stored. Codes expire after 15 minutes and allow 5 attempts;
  sessions last 30 minutes.
* Starts are rate limited per IP (API dependency) and per identifier (here), verifications per IP.
"""
import hashlib
import hmac
import secrets
from dataclasses import dataclass, field
from datetime import timedelta
from html import escape
from types import SimpleNamespace

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import NotFound, RateLimited, ValidationFailed
from app.core.rate_limit import hit_key
from app.models import Application, Contact, Organization
from app.models.booking import Booking
from app.models.privacy import PrivacyRequest, PrivacySettings, PrivacyVerification
from app.services import consent_ledger as ledger
from app.services import mail_templates as mt
from app.services.audience import consent as consent_svc
from app.services.consent_ledger import Evidence
from app.services.crm.common import system_ctx
from app.services.dpdp import requests as preq
from app.services.dpdp import settings as psettings
from app.utils.contact_normalize import InvalidValue, identifier_hash, mask_email, mask_phone, normalize_email, parse_phone
from app.utils.time import utcnow

CODE_TTL = timedelta(minutes=15)
SESSION_TTL = timedelta(minutes=30)
MAX_ATTEMPTS = 5
STARTS_PER_IDENTIFIER = 3  # per 10 minutes
PUBLIC_KINDS = ("correction", "erasure", "grievance", "nomination")
GENERIC = ("If we hold data linked to it, we've sent a 6-digit code to the email address we have on file. "
           "It expires in 15 minutes.")


def _key() -> bytes:
    return hashlib.sha256(f"privacy-portal:{settings.SECRET_KEY}".encode()).digest()


def _h(value: str) -> str:
    return hmac.new(_key(), value.encode(), hashlib.sha256).hexdigest()


def settings_for_key(db: Session, key: str) -> tuple[PrivacySettings, Application, Organization]:
    s = psettings.by_public_key(db, key)
    app = db.get(Application, s.application_id) if s else None
    if s is None or app is None or app.deleted_at is not None:
        raise NotFound("This page is not available")
    return s, app, db.get(Organization, s.organization_id)


def page_info(db: Session, key: str) -> dict:
    s, app, org = settings_for_key(db, key)
    business = (app.settings.business_name if app.settings and app.settings.business_name else None) or org.name
    return {"business": business, "notice_url": s.notice_url, "notice_text": s.notice_text,
            "notice_version": s.notice_version, "contact_name": s.contact_name, "contact_email": s.contact_email,
            "request_due_days": s.request_due_days,
            "purposes": [{"key": k, "label": ledger.PURPOSES[k]} for k in ledger.PUBLIC_PURPOSES],
            "request_kinds": [{"key": k, "label": preq.KINDS[k]} for k in PUBLIC_KINDS]}


def _find_contact(db: Session, app: Application, identifier: str) -> Contact | None:
    ident = (identifier or "").strip()[:320]
    conds = []
    if "@" in ident:
        try:
            email = normalize_email(ident)
        except InvalidValue:
            email = None
        if not email:
            raise ValidationFailed("Enter a valid email address or phone number", code="INVALID_IDENTIFIER")
        conds.append(Contact.email_hash == identifier_hash(email))
    else:
        try:
            p = parse_phone(ident, app.default_country or "IN")
        except InvalidValue:
            p = None
        if p is None:
            raise ValidationFailed("Enter a valid email address or phone number", code="INVALID_IDENTIFIER")
        conds.append(Contact.phone_hash == identifier_hash(p.e164))
    return db.scalar(select(Contact).where(Contact.application_id == app.id, or_(*conds))
                     .order_by(Contact.created_at).limit(1))


@dataclass
class StartOutcome:
    verification_id: str
    message: str = GENERIC
    email: tuple | None = None  # (to_email, to_name, RenderedEmail): sent by the API after commit
    extra: dict = field(default_factory=dict)


def start(db: Session, key: str, identifier: str, ip: str | None) -> StartOutcome:
    s, app, org = settings_for_key(db, key)
    contact = _find_contact(db, app, identifier)
    try:
        hit_key(f"privacy_start:{app.id}:{_h((identifier or '').strip().lower())}", STARTS_PER_IDENTIFIER, 600)
    except RateLimited:
        raise RateLimited("Too many codes requested for this address. Please wait 10 minutes and try again.") \
            from None
    code = f"{secrets.randbelow(1_000_000):06d}"
    v = PrivacyVerification(application_id=app.id, contact_id=contact.id if contact and contact.email else None,
                            code_hash="", attempts=0, expires_at=utcnow() + CODE_TTL, ip_hash=ledger.ip_hash(ip),
                            created_at=utcnow())
    db.add(v)
    db.flush()
    v.code_hash = _h(f"{v.id}:{code}")
    out = StartOutcome(v.id)
    if v.contact_id:
        business = (app.settings.business_name if app.settings and app.settings.business_name else None) or org.name
        url = f"{psettings.manage_url(s)}?v={v.id}&code={code}"
        out.email = (contact.email, contact.full_name or None, code_email(business, code, url, contact.first_name))
    return out


def code_email(business: str, code: str, url: str, first_name: str | None) -> mt.RenderedEmail:
    title = "Your code to manage your data"
    body = (mt.p(f"Hi {escape(first_name or 'there')},")
            + mt.p(f"Someone (hopefully you) asked to see or manage the personal data that <strong>{escape(business)}"
                   f"</strong> holds about you. Use this code on the Manage my data page:")
            + mt.code_box(code, "Expires in 15 minutes")
            + mt.p("If you didn't ask for this, ignore this email: nothing changes without the code."))
    return mt.RenderedEmail(
        subject=f"{code} is your code to manage your data with {business}"[:200],
        html=mt.render(title=title, body_html=body, preheader=f"Your code is {code}", cta=("Open Manage my data", url),
                       brand=business),
        text=f"Hi {first_name or 'there'},\n\nYour code to manage the data {business} holds about you: {code}\n"
             f"It expires in 15 minutes. Or open: {url}\n\nIf you didn't ask for this, ignore this email.")


def verify(db: Session, key: str, verification_id: str, code: str) -> dict:
    s, app, _ = settings_for_key(db, key)
    v = db.scalar(select(PrivacyVerification).where(PrivacyVerification.id == (verification_id or "")[:36],
                                                    PrivacyVerification.application_id == app.id).with_for_update())
    bad = ValidationFailed("That code is not valid or has expired. Request a new one.", code="INVALID_CODE")
    if v is None or v.verified_at is not None or v.expires_at < utcnow() or v.attempts >= MAX_ATTEMPTS:
        raise bad
    v.attempts += 1
    if not v.contact_id or not hmac.compare_digest(v.code_hash, _h(f"{v.id}:{(code or '').strip()}")):
        db.commit()  # count the attempt even though the request fails
        raise bad
    token = secrets.token_urlsafe(32)
    v.verified_at, v.session_hash, v.session_expires_at = utcnow(), _h(f"session:{token}"), utcnow() + SESSION_TTL
    # Exercising their rights counts as getting in touch: a pending retention erasure lapses (Rule 8(2)).
    c = db.get(Contact, v.contact_id)
    if c is not None:
        c.last_activity_at = utcnow()
    return {"session": token, "expires_in": int(SESSION_TTL.total_seconds())}


def session_contact(db: Session, key: str, token: str | None) -> tuple[PrivacySettings, Application, Contact]:
    s, app, _ = settings_for_key(db, key)
    expired = NotFound("Your session has ended. Verify your email again.", code="SESSION_EXPIRED")
    if not token:
        raise expired
    v = db.scalar(select(PrivacyVerification).where(PrivacyVerification.session_hash == _h(f"session:{token[:100]}"),
                                                    PrivacyVerification.application_id == app.id))
    if v is None or not v.session_expires_at or v.session_expires_at < utcnow() or not v.contact_id:
        raise expired
    c = db.scalar(select(Contact).where(Contact.id == v.contact_id, Contact.application_id == app.id))
    if c is None:
        raise expired
    return s, app, c


def _shim(db: Session, app: Application):
    return SimpleNamespace(application_id=app.id, organization_id=app.organization_id, application=app,
                           organization=db.get(Organization, app.organization_id))


def consent_state(db: Session, app_id: str, c: Contact) -> list[dict]:
    latest = ledger.latest_by_purpose(db, app_id, c.id)
    out = []
    for p in ledger.PUBLIC_PURPOSES:
        ch = ledger.PURPOSE_CHANNEL.get(p)
        ev = latest.get(p)
        if ch:
            given = bool(getattr(c, f"{ch}_consent")) and getattr(c, f"{ch}_unsubscribed_at") is None
            state = "given" if given else ("withdrawn" if getattr(c, f"{ch}_unsubscribed_at") else "not_given")
        else:
            state = "not_given" if ev is None else ("withdrawn" if ev.action == "withdrawn" else "given")
        out.append({"purpose": p, "label": ledger.PURPOSES[p], "state": state,
                    "since": ev.created_at if ev else None})
    return out


def summary(db: Session, key: str, token: str | None) -> dict:
    from app.services import privacy

    s, app, c = session_contact(db, key, token)
    data = privacy.collect(db, _shim(db, app), c)
    m = data["messages"]
    bookings = db.query(Booking).filter(Booking.application_id == app.id, Booking.contact_id == c.id).count()
    held = [("Emails sent to you", len(m["email"])), ("Calls", len(m["voice_calls"])),
            ("Chat conversations", len(m["chat_conversations"])), ("Form submissions", len(data["form_submissions"])),
            ("Bookings", bookings), ("Deals", len(data["crm"]["deals"])),
            ("Consent records", len(data["consent_ledger"]))]
    requests = [{"id": r.id, "kind": r.kind, "kind_label": preq.KINDS[r.kind], "status": r.status,
                 "created_at": r.created_at, "due_at": r.due_at}
                for r in db.scalars(select(PrivacyRequest).where(PrivacyRequest.application_id == app.id,
                                                                 PrivacyRequest.contact_id == c.id)
                                    .order_by(PrivacyRequest.created_at.desc()).limit(20))]
    p = data["profile"]
    profile = [(label, p.get(k)) for k, label in (
        ("first_name", "First name"), ("last_name", "Last name"), ("email", "Email"), ("phone", "Phone"),
        ("company", "Company"), ("city", "City"), ("state", "State"), ("country", "Country"), ("source", "Source"),
        ("created_at", "First recorded"))]
    return {"profile": [{"label": k, "value": v} for k, v in profile if v],
            "custom_fields": [{"label": f["label"], "value": f["value"]} for f in data["custom_fields"]
                              if f["value"] not in (None, "")],
            "held": [{"label": k, "count": n} for k, n in held], "consents": consent_state(db, app.id, c),
            "requests": requests}


def export(db: Session, key: str, token: str | None, ip: str | None) -> tuple[str, dict]:
    """The person's copy (JSON). Internal working notes and tasks of the business are left out."""
    from app.services import privacy

    s, app, c = session_contact(db, key, token)
    data = privacy.collect(db, _shim(db, app), c)
    data["crm"].pop("notes", None)
    data["crm"].pop("tasks", None)
    data.pop("automation", None)
    data["export"]["note"] = ("A copy of the personal data held about you. Internal working notes of the business "
                              "are not included; ask the business if you need them.")
    preq.create(db, organization_id=app.organization_id, application_id=app.id, contact=c, kind="access",
                message="Downloaded a copy on the Manage my data page", status="completed",
                subject_label=_label(c))
    return f"my-data-{utcnow():%Y%m%d}.json", data


def _label(c: Contact) -> str | None:
    return mask_email(c.email) if c.email else mask_phone(c.phone) if c.phone else None


def withdraw(db: Session, key: str, token: str | None, purpose: str, ip: str | None, user_agent: str | None) -> dict:
    s, app, c = session_contact(db, key, token)
    if purpose not in ledger.PUBLIC_PURPOSES:
        raise ValidationFailed("Unknown purpose", code="INVALID_PURPOSE")
    ctx = system_ctx(db, app.organization_id, app.id)
    info = Evidence(consent_text="Withdrew consent on the Manage my data page", ip=ip, user_agent=user_agent,
                    source_label="Manage my data page", actor_type="contact")
    ch = ledger.PURPOSE_CHANNEL.get(purpose)
    if ch:
        consent_svc.revoke(db, ctx, c, ch, method="privacy_portal", source="Manage my data page", ip=ip, info=info)
    else:
        ledger.record_for(db, c, purpose, "withdrawn", "privacy_portal", evidence=info)
    if purpose == "processing_for_service":
        # Without consent to use their details for the service, the business must stop and erase (Act s.6(6),
        # s.8(7)) unless a law requires keeping them: an erasure request for the team to complete.
        preq.create(db, organization_id=app.organization_id, application_id=app.id, contact=c, kind="erasure",
                    message="Withdrew consent to use their details to provide the service.", subject_label=_label(c))
    else:
        preq.create(db, organization_id=app.organization_id, application_id=app.id, contact=c, kind="withdrawal",
                    message=f"Withdrew consent: {ledger.PURPOSES[purpose]}", status="completed",
                    subject_label=_label(c))
    return {"consents": consent_state(db, app.id, c)}


def submit_request(db: Session, key: str, token: str | None, kind: str, message: str | None) -> dict:
    s, app, c = session_contact(db, key, token)
    if kind not in PUBLIC_KINDS:
        raise ValidationFailed("Unknown request type", code="INVALID_KIND")
    if kind in ("correction", "grievance", "nomination") and not (message or "").strip():
        raise ValidationFailed("Tell us what you'd like us to do", code="MESSAGE_REQUIRED")
    open_same = db.scalar(select(PrivacyRequest.id).where(
        PrivacyRequest.application_id == app.id, PrivacyRequest.contact_id == c.id, PrivacyRequest.kind == kind,
        PrivacyRequest.status.in_(preq.OPEN)))
    if open_same and kind == "erasure":
        r = db.get(PrivacyRequest, open_same)
    else:
        r = preq.create(db, organization_id=app.organization_id, application_id=app.id, contact=c, kind=kind,
                        message=message, subject_label=_label(c))
    return {"id": r.id, "kind": r.kind, "status": r.status, "due_at": r.due_at}
