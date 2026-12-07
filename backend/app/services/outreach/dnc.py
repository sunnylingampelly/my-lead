"""Who may be emailed: do-not-contact (prospecting exclusions), the application's email suppression list and CRM
contacts who unsubscribed or bounced, invalid or guessed addresses, and one live sequence per address. Checked when
prospects are added and again right before every send. Also adds addresses (and domains) to do-not-contact after
unsubscribes and bounces, without a request context (background jobs)."""
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.models import Contact, SuppressionEntry
from app.models.outreach import LIVE_STATUSES, OutreachEnrollment
from app.models.prospects import ProspectCompany, ProspectExclusion, ProspectFact, ProspectPerson
from app.services.prospects.engine import excluded
from app.utils.contact_normalize import identifier_hash, mask_email
from app.utils.time import utcnow

INVALID_STATUSES = ("invalid", "invalid_syntax", "no_mx", "disposable")
GUESS_STATUSES = ("pattern_guess", "guess")
# Once someone replied, unsubscribed or bounced, no sequence emails them again.
FINAL_STATUSES = ("replied", "unsubscribed", "bounced")

REASONS = {
    "no_email": "No email address",
    "invalid": "Email is invalid, disposable or its domain has no mail server",
    "guessed": "Email is a pattern guess (turn on “Include guessed emails” to add these)",
    "dnc": "On the do-not-contact list",
    "excluded": "Excluded from prospects",
    "suppressed": "Unsubscribed, bounced or suppressed in your audience",
    "in_sequence": "Already in this sequence",
    "in_other_sequence": "Already in another active sequence",
    "contacted": "Replied, unsubscribed or bounced in an earlier sequence",
}


def is_guess(p: ProspectPerson) -> bool:
    return p.email_status in GUESS_STATUSES or p.email_source == "pattern"


def suppressed(db: Session, application_id: str, email: str) -> bool:
    """The application's email suppression list, or a CRM contact with this address who unsubscribed / bounced."""
    key = email.strip().lower()
    if db.scalar(select(SuppressionEntry.id).where(
            SuppressionEntry.application_id == application_id, SuppressionEntry.channel == "email",
            SuppressionEntry.value_hash == identifier_hash(key)).limit(1)):
        return True
    return db.scalar(select(Contact.id).where(
        Contact.application_id == application_id, func.lower(Contact.email) == key,
        or_(Contact.email_unsubscribed_at.is_not(None), Contact.status.in_(("unsubscribed", "bounced", "blocked"))))
        .limit(1)) is not None


def prior_final(db: Session, application_id: str, email_key: str, exclude_id: str | None = None) -> bool:
    q = select(OutreachEnrollment.id).where(OutreachEnrollment.application_id == application_id,
                                            OutreachEnrollment.email_key == email_key,
                                            OutreachEnrollment.status.in_(FINAL_STATUSES))
    if exclude_id:
        q = q.where(OutreachEnrollment.id != exclude_id)
    return db.scalar(q.limit(1)) is not None


def person_reason(db: Session, p: ProspectPerson, c: ProspectCompany, include_guessed: bool) -> str | None:
    """Why this person can't be added (a REASONS key), ignoring sequence membership."""
    if not p.email or "@" not in p.email:
        return "no_email"
    if p.email_status in INVALID_STATUSES:
        return "invalid"
    if is_guess(p) and not include_guessed:
        return "guessed"
    if excluded(db, p.application_id, domain=c.domain, email=p.email):
        return "dnc"
    if p.status == "excluded" or c.status == "excluded":
        return "excluded"
    if suppressed(db, p.application_id, p.email):
        return "suppressed"
    if prior_final(db, p.application_id, p.email.strip().lower()):
        return "contacted"
    return None


def send_blocker(db: Session, e: OutreachEnrollment) -> str | None:
    """Re-checked right before every send: a REASONS key that stops the enrollment, or None."""
    p = db.get(ProspectPerson, e.person_id)
    c = db.get(ProspectCompany, e.company_id)
    if p is None or c is None:
        return "excluded"
    if excluded(db, e.application_id, domain=c.domain, email=e.email):
        return "dnc"
    if p.status == "excluded" or c.status == "excluded":
        return "excluded"
    if suppressed(db, e.application_id, e.email):
        return "suppressed"
    if prior_final(db, e.application_id, e.email_key, exclude_id=e.id):
        return "contacted"
    return None


def add_dnc(db: Session, organization_id: str, application_id: str, value: str, kind: str, reason: str) -> None:
    """Add an address or a domain to the prospecting do-not-contact list (no request context needed)."""
    v = value.strip().lower()
    if not v or db.scalar(select(ProspectExclusion.id).where(
            ProspectExclusion.application_id == application_id, ProspectExclusion.kind == kind,
            ProspectExclusion.value == v)):
        return
    db.add(ProspectExclusion(organization_id=organization_id, application_id=application_id, kind=kind, value=v,
                             reason=reason[:200], created_at=utcnow()))
    db.flush()
    if kind == "email":
        for p in db.scalars(select(ProspectPerson).where(ProspectPerson.application_id == application_id,
                                                         ProspectPerson.email == v, ProspectPerson.status == "new")):
            p.status = "excluded"
        db.execute(ProspectFact.__table__.delete().where(ProspectFact.application_id == application_id,
                                                         ProspectFact.kind == "email", ProspectFact.value == v))
    else:
        for c in db.scalars(select(ProspectCompany).where(ProspectCompany.application_id == application_id,
                                                          or_(ProspectCompany.domain == v,
                                                              ProspectCompany.domain.like(f"%.{v}")))):
            c.status, c.fit_score = "excluded", 0


def suppress_email(db: Session, organization_id: str, application_id: str, email: str, reason: str,
                   source: str) -> None:
    """Also keep the address off the application's email suppression list (campaigns and one-off email honour it)."""
    key = email.strip().lower()
    h = identifier_hash(key)
    db.flush()
    if db.scalar(select(SuppressionEntry.id).where(SuppressionEntry.application_id == application_id,
                                                   SuppressionEntry.channel == "email",
                                                   SuppressionEntry.value_hash == h)):
        return
    db.add(SuppressionEntry(organization_id=organization_id, application_id=application_id, channel="email",
                            value_hash=h, value_masked=mask_email(key)[:120], reason=reason, source=source[:120]))


def release(e: OutreachEnrollment, status: str, reason: str | None = None) -> None:
    """Move an enrollment to a final status: it no longer holds the address."""
    e.status = status
    if reason:
        e.stop_reason = reason[:200]
    e.next_send_at = None
    if status not in LIVE_STATUSES:
        e.live_key = None
