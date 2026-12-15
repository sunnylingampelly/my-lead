"""Lead Orbit Meet settings for one application, and the rules for clinics.

Stored in ApplicationSettings.extra["meet"]:
* recording     - whether the host may record (audio, with everyone's consent) for AI notes. Default on.
* registration  - a line shown to guests in the room, e.g. a doctor's medical council registration number.

Clinic rules (the application's industry is "Clinic / healthcare"):
* US clinics: recording and AI notes are always off. Recordings and notes of a patient call are health information,
  and every vendor that touches them would need a Business Associate Agreement (HIPAA); OpenRouter has none.
* Other clinics (India's Telemedicine Practice Guidelines): AI notes are labelled a draft for the doctor to review,
  the AI is told never to advise or prescribe, and the doctor's registration can be shown to the patient."""
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import ValidationFailed
from app.core.permissions import Perm
from app.models import Application, ApplicationSettings, Organization
from app.models.onboarding import ApplicationOnboarding

MAX_REGISTRATION = 160


def _settings_row(db: Session, application_id: str) -> ApplicationSettings | None:
    return db.scalar(select(ApplicationSettings).where(ApplicationSettings.application_id == application_id))


def _is_clinic(db: Session, organization_id: str, application_id: str) -> bool:
    from app.services.onboarding.packs import industry_key

    ob = db.scalar(select(ApplicationOnboarding.industry).where(ApplicationOnboarding.application_id == application_id))
    if ob:
        return industry_key(ob) == "clinic"
    org = db.get(Organization, organization_id)
    return industry_key(org.industry if org else None) == "clinic"


def _is_us(db: Session, organization_id: str, application_id: str) -> bool:
    app = db.get(Application, application_id)
    org = db.get(Organization, organization_id)
    return "US" in {(app.default_country if app else None) or "", (org.country if org else None) or ""}


def rules(db: Session, organization_id: str, application_id: str) -> dict:
    s = _settings_row(db, application_id)
    meet = dict(((s.extra or {}) if s else {}).get("meet") or {})
    clinic = _is_clinic(db, organization_id, application_id)
    us_clinic = clinic and _is_us(db, organization_id, application_id)
    from app.services.billing import plans

    pro = plans.has_feature(db, organization_id, "meet_ai_notes")
    return {
        "recording": bool(meet.get("recording", True)) and not us_clinic and pro,
        "recording_needs_pro": not pro,  # Starter: recording and AI notes are part of Pro
        "recording_locked": us_clinic,  # can't be turned on (HIPAA)
        "clinic": clinic,
        "draft_notes": clinic,
        "registration": meet.get("registration") or None,
    }


def for_meeting(db: Session, m) -> dict:
    return rules(db, m.organization_id, m.application_id)


def get_settings(db: Session, ctx) -> dict:
    ctx.require(Perm.BOOKINGS_READ)
    return rules(db, ctx.organization_id, ctx.application_id)


def update_settings(db: Session, ctx, *, recording: bool | None, registration: str | None) -> dict:
    ctx.require(Perm.SETTINGS_WRITE)
    current = rules(db, ctx.organization_id, ctx.application_id)
    if recording and current["recording_locked"]:
        raise ValidationFailed("Recording is turned off for US clinics: recordings of patient calls are health "
                               "information, which needs a HIPAA agreement Lead Orbit can't offer yet.",
                               code="RECORDING_NOT_ALLOWED")
    if recording and current["recording_needs_pro"]:
        from app.services.billing import plans

        plans.require_feature(db, ctx.organization_id, "meet_ai_notes")
    s = _settings_row(db, ctx.application_id)
    if s is None:
        s = ApplicationSettings(organization_id=ctx.organization_id, application_id=ctx.application_id, extra={})
        db.add(s)
    extra = dict(s.extra or {})
    meet = dict(extra.get("meet") or {})
    if recording is not None:
        meet["recording"] = bool(recording)
    if registration is not None:
        meet["registration"] = registration.strip()[:MAX_REGISTRATION] or None
    extra["meet"] = meet
    s.extra = extra
    db.flush()
    return rules(db, ctx.organization_id, ctx.application_id)
