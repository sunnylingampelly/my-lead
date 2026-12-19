"""Per-application privacy settings: the privacy notice shown on forms, booking pages and chat lead capture, the
grievance contact, the deadline for data-principal requests, and the retention policy. Plus the readiness checklist.
"""
import re
import secrets
from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.permissions import Perm
from app.models.forms import LeadForm
from app.models.privacy import PrivacyRequest, PrivacySettings
from app.services import audit_service
from app.services import consent_ledger as ledger
from app.services.agency import brand as brand_links
from app.utils.time import utcnow

# DPDP Rules 2025, rule 14(3): grievances answered "within a reasonable period not exceeding ninety days". The Rules
# set no separate period for access, correction or erasure requests, so the same outer limit is the default and the
# maximum; a shorter target can be set.
MAX_DUE_DAYS = 90
RETENTION_NOTICE_HOURS = 48  # DPDP Rules 2025, rule 8(2)


def get(db: Session, application_id: str) -> PrivacySettings | None:
    return db.get(PrivacySettings, application_id)


def get_or_create(db: Session, organization_id: str, application_id: str) -> PrivacySettings:
    s = db.get(PrivacySettings, application_id)
    if s is not None:
        return s
    s = PrivacySettings(application_id=application_id, organization_id=organization_id,
                        public_key=secrets.token_urlsafe(12)[:16], notice_version="1", request_due_days=MAX_DUE_DAYS,
                        retention_enabled=False, retention_months=24)
    try:
        with db.begin_nested():
            db.add(s)
            db.flush()
    except IntegrityError:
        # Another request created it at the same moment (the Privacy tab loads settings and the readiness checklist
        # together). A plain read can't see that row inside this transaction's snapshot; a locking read can.
        s = db.scalar(select(PrivacySettings).where(PrivacySettings.application_id == application_id)
                      .with_for_update(read=True).execution_options(populate_existing=True))
    return s


def by_public_key(db: Session, key: str) -> PrivacySettings | None:
    return db.scalar(select(PrivacySettings).where(PrivacySettings.public_key == (key or "")[:24]))


def manage_url(s: PrivacySettings) -> str:
    return f"{brand_links.frontend_base(s.organization_id)}/privacy/{s.public_key}"


def public_notice(db: Session, application_id: str) -> dict | None:
    """What public pages show: the short notice, the link to the full notice and the Manage my data page."""
    s = get(db, application_id)
    if s is None or not (s.notice_url or s.notice_text):
        return None
    return {"url": s.notice_url, "text": s.notice_text, "version": s.notice_version, "manage_url": manage_url(s)}


def out(s: PrivacySettings) -> dict:
    return {"application_id": s.application_id, "public_key": s.public_key, "manage_url": manage_url(s),
            "notice_url": s.notice_url, "notice_text": s.notice_text, "notice_version": s.notice_version,
            "contact_name": s.contact_name, "contact_email": s.contact_email,
            "request_due_days": s.request_due_days, "max_due_days": MAX_DUE_DAYS,
            "retention_enabled": s.retention_enabled, "retention_months": s.retention_months,
            "retention_notice_hours": RETENTION_NOTICE_HOURS, "updated_at": s.updated_at}


def _next_version(v: str) -> str:
    m = re.fullmatch(r"(.*?)(\d+)", v or "")
    return f"{m.group(1)}{int(m.group(2)) + 1}" if m else f"{v or '1'}.1"


def update(db: Session, ctx, data) -> PrivacySettings:
    ctx.require(Perm.PRIVACY_MANAGE)
    s = get_or_create(db, ctx.organization_id, ctx.application_id)
    changes = data.model_dump(exclude_unset=True)
    before = (s.notice_url, s.notice_text)
    requested_version = changes.pop("notice_version", None)
    for k, v in changes.items():
        setattr(s, k, v.strip() if isinstance(v, str) else v)
        if isinstance(v, str) and not v.strip():
            setattr(s, k, None)
    if requested_version and requested_version.strip() and requested_version.strip() != s.notice_version:
        s.notice_version = requested_version.strip()
    elif (s.notice_url, s.notice_text) != before and any(before):
        # The notice changed but its version didn't: a new version, so consent records show which wording applied.
        s.notice_version = _next_version(s.notice_version)
    s.request_due_days = max(1, min(MAX_DUE_DAYS, int(s.request_due_days or MAX_DUE_DAYS)))
    s.updated_by_id = ctx.user.id
    s.updated_at = utcnow()
    ledger.forget_notice_cache(db)
    audit_service.record(db, "privacy.settings_updated", actor_user_id=ctx.user.id,
                         organization_id=ctx.organization_id, application_id=ctx.application_id,
                         target_type="application", target_id=ctx.application_id,
                         summary="Updated privacy notice and DPDP settings",
                         meta={"fields": sorted(changes), "notice_version": s.notice_version})
    return s


def readiness(db: Session, ctx) -> dict:
    """A short checklist. Items with done=None are for the team to confirm (we can't check them)."""
    s = get_or_create(db, ctx.organization_id, ctx.application_id)
    app_id = ctx.application_id
    implied = 0
    for d in db.scalars(select(LeadForm.published).where(LeadForm.application_id == app_id,
                                                         LeadForm.status == "published")):
        if d and (d.get("settings") or {}).get("subscribe_on_submit"):
            implied += 1
    overdue = db.scalar(select(func.count()).select_from(PrivacyRequest).where(
        PrivacyRequest.application_id == app_id, PrivacyRequest.status.in_(("open", "in_progress")),
        PrivacyRequest.due_at < utcnow())) or 0
    open_n = db.scalar(select(func.count()).select_from(PrivacyRequest).where(
        PrivacyRequest.application_id == app_id, PrivacyRequest.status.in_(("open", "in_progress")))) or 0
    from app.models import Contact
    from app.services.dpdp import breaches

    late_breaches = breaches.overdue_count(db, app_id)
    minors_waiting = db.scalar(select(func.count()).select_from(Contact).where(
        Contact.application_id == app_id, Contact.is_minor.is_(True), Contact.guardian_consent_at.is_(None))) or 0
    items = [
        {"key": "notice", "label": "Publish a privacy notice and add it here",
         "detail": "An itemised description of the personal data you collect, why, and how people can withdraw "
                   "consent, use their rights and complain to the Data Protection Board (Rule 3).",
         "done": bool(s.notice_url and s.notice_text)},
        {"key": "contact", "label": "Name a person who answers privacy questions",
         "detail": "Shown on the Manage my data page (Rule 9).", "done": bool(s.contact_email)},
        {"key": "consent", "label": "Ask for consent with unticked checkboxes, one per purpose",
         "detail": (f"{implied} published form(s) subscribe people just for submitting. Use consent checkboxes "
                    "instead.") if implied else "Forms use purpose-specific consent checkboxes.",
         "done": implied == 0},
        {"key": "manage_page", "label": "Link to your Manage my data page from your privacy notice",
         "detail": "People use it to see, download and correct their data, withdraw consent, ask for erasure and "
                   "raise grievances (Rule 14).", "done": None},
        {"key": "requests", "label": "Answer privacy requests on time",
         "detail": f"{open_n} open, {overdue} overdue. Lead Orbit reminds your privacy team 14 and 3 days before "
                   "each is due.", "done": overdue == 0},
        {"key": "retention", "label": "Decide how long you keep inactive leads",
         "detail": "Optional: erase inactive leads automatically after a period, with 48 hours' notice.",
         "done": bool(s.retention_enabled)},
        {"key": "dpa", "label": "Sign a data processing agreement with Lead Orbit",
         "detail": "Download the template and have it reviewed by your lawyer.", "done": None},
        {"key": "breach", "label": "Have a breach plan",
         "detail": (f"{late_breaches} breach report(s) to the Board are past the 72 hours. " if late_breaches else "")
         + "Record any breach in the breach register below: tell affected people and the Data Protection Board "
           "without delay, and send the Board a detailed report within 72 hours (Rule 7).",
         "done": False if late_breaches else None},
        {"key": "children", "label": "Don't collect children's data without verifiable parental consent",
         "detail": "Anyone under 18 is a child under the DPDP Act (section 9, Rule 10). Add the Age check field to "
                   "forms young people fill in: under-18s get no marketing until a parent confirms by email."
                   + (f" {minors_waiting} contact(s) are waiting for a parent's consent." if minors_waiting else ""),
         "done": None},
        {"key": "logs", "label": "Keep processing logs for at least one year",
         "detail": "Rule 8(3). Lead Orbit keeps the audit log (who did what, when) and the consent history, and "
                   "never deletes them automatically. Erased contacts keep a consent history without their "
                   "identity.", "done": True},
    ]
    return {"items": items, "settings": out(s)}


def due_at(db: Session, organization_id: str, application_id: str):
    s = get_or_create(db, organization_id, application_id)
    return utcnow() + timedelta(days=max(1, min(MAX_DUE_DAYS, s.request_due_days or MAX_DUE_DAYS)))
