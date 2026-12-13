"""The consent ledger: an append-only record of every consent event per contact and purpose (DPDP Act 2023 s.6;
the burden of proving notice and consent lies with the Data Fiduciary, s.6(10)).

What is recorded: the purpose, the action (given / withdrawn / updated), where it happened (form, booking page,
chat, import, manual edit, API, unsubscribe link, suppression, Manage my data page...), the privacy-notice version
and the exact wording shown, a keyed hash of the IP address, a short user-agent summary, and who acted (the person,
a team member or the system).

The contact's boolean consent fields (email_consent, voice_consent, *_unsubscribed_at) stay the source for sending
decisions; app.services.audience.consent writes them and this ledger together. Purposes with no sending channel
(processing for the service, WhatsApp) live in the ledger only.

Erasure keeps the ledger: the contact reference is replaced by a keyed pseudonym, so evidence of consent and of
its withdrawal survives without identifying the person.
"""
import hashlib
import hmac
import re
from dataclasses import dataclass

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models import Contact
from app.models.privacy import ConsentEvent, PrivacySettings
from app.utils.time import utcnow

# purpose -> label shown to people (portal, contact page, form builder)
PURPOSES: dict[str, str] = {
    "marketing_email": "Marketing emails",
    "marketing_calls": "Marketing calls",
    "whatsapp": "WhatsApp messages",
    "processing_for_service": "Using my details to provide the service I asked for",
    "guardian_consent": "Parent or guardian consent (under 18)",
    "marketing_sms": "Marketing SMS",  # internal: SMS is not offered, kept for records made by the dormant module
}
# Purposes people can see and manage (SMS is not offered).
PUBLIC_PURPOSES = ("marketing_email", "marketing_calls", "whatsapp", "processing_for_service")
CHANNEL_PURPOSE = {"email": "marketing_email", "voice": "marketing_calls", "sms": "marketing_sms",
                   "whatsapp": "whatsapp"}
PURPOSE_CHANNEL = {v: k for k, v in CHANNEL_PURPOSE.items()}
ACTIONS = ("given", "withdrawn", "updated")
# Sources where the person themself acted.
CONTACT_SOURCES = {"form", "form_double_opt_in", "booking", "chat", "unsubscribe_link", "keyword",
                   "privacy_portal", "api_portal", "guardian_link"}
SYSTEM_SOURCES = {"complaint", "carrier", "retention", "erasure", "identifier_changed"}


@dataclass
class Evidence:
    """Optional details about how a consent event happened."""
    consent_text: str | None = None
    notice_version: str | None = None
    source_ref: str | None = None
    source_label: str | None = None
    ip: str | None = None
    user_agent: str | None = None
    actor_type: str | None = None


def _key() -> bytes:
    return hashlib.sha256(f"consent-ledger:{settings.SECRET_KEY}".encode()).digest()


def ip_hash(ip: str | None) -> str | None:
    return hmac.new(_key(), ip.encode(), hashlib.sha256).hexdigest() if ip else None


def pseudonym(contact_id: str) -> str:
    """A stable keyed reference for an erased contact (not reversible without the server key)."""
    return "erased:" + hmac.new(_key(), f"contact:{contact_id}".encode(), hashlib.sha256).hexdigest()[:48]


def ua_summary(ua: str | None) -> str | None:
    """'Chrome on Android' style summary; never the full string (it can fingerprint)."""
    if not ua:
        return None
    s = ua.lower()
    browser = next((name for key, name in (("edg/", "Edge"), ("opr/", "Opera"), ("samsungbrowser", "Samsung Internet"),
                                           ("firefox", "Firefox"), ("chrome", "Chrome"), ("safari", "Safari"))
                    if key in s), "Other browser")
    os_ = next((name for key, name in (("android", "Android"), ("iphone", "iOS"), ("ipad", "iPadOS"),
                                       ("windows", "Windows"), ("mac os", "macOS"), ("linux", "Linux"))
                if key in s), None)
    if re.search(r"bot|crawler|spider|curl|python|httpx|requests", s):
        browser, os_ = "Automated client", None
    return f"{browser} on {os_}" if os_ else browser


def current_notice_version(db: Session, application_id: str) -> str | None:
    cache = db.info.setdefault("_notice_versions", {})
    if application_id not in cache:
        cache[application_id] = db.scalar(select(PrivacySettings.notice_version).where(
            PrivacySettings.application_id == application_id))
    return cache[application_id]


def forget_notice_cache(db: Session) -> None:
    db.info.pop("_notice_versions", None)


def record(db: Session, *, organization_id: str, application_id: str, contact_id: str | None, purpose: str,
           action: str, source: str, actor_user_id: str | None = None, evidence: Evidence | None = None) -> ConsentEvent:
    """Append one event. Never raises for missing optional details."""
    ev = evidence or Evidence()
    actor = ev.actor_type or ("staff" if actor_user_id else "contact" if source in CONTACT_SOURCES else "system")
    row = ConsentEvent(
        organization_id=organization_id, application_id=application_id, contact_id=contact_id,
        purpose=purpose[:40], action=action, source=source[:30], source_ref=(ev.source_ref or None) and ev.source_ref[:64],
        source_label=(ev.source_label or None) and ev.source_label[:255],
        notice_version=ev.notice_version or current_notice_version(db, application_id),
        consent_text=(ev.consent_text or "").strip()[:4000] or None, ip_hash=ip_hash(ev.ip),
        user_agent=ua_summary(ev.user_agent), actor_type=actor, actor_user_id=actor_user_id, created_at=utcnow())
    db.add(row)
    return row


def record_for(db: Session, contact: Contact, purpose: str, action: str, source: str, *,
               actor_user_id: str | None = None, evidence: Evidence | None = None) -> ConsentEvent:
    return record(db, organization_id=contact.organization_id, application_id=contact.application_id,
                  contact_id=contact.id, purpose=purpose, action=action, source=source, actor_user_id=actor_user_id,
                  evidence=evidence)


def history(db: Session, application_id: str, contact_id: str, limit: int = 500) -> list[ConsentEvent]:
    db.flush()  # sessions don't autoflush: include events added in this transaction
    return list(db.scalars(select(ConsentEvent).where(
        ConsentEvent.application_id == application_id, ConsentEvent.contact_id == contact_id)
        .order_by(ConsentEvent.created_at.desc(), ConsentEvent.id).limit(limit)))


def latest_by_purpose(db: Session, application_id: str, contact_id: str) -> dict[str, ConsentEvent]:
    out: dict[str, ConsentEvent] = {}
    for ev in reversed(history(db, application_id, contact_id)):
        out[ev.purpose] = ev
    return out


def pseudonymise(db: Session, application_id: str, contact_id: str) -> int:
    """On erasure: keep the events, drop the link to the person."""
    return db.execute(update(ConsentEvent).where(
        ConsentEvent.application_id == application_id, ConsentEvent.contact_id == contact_id).values(
        contact_id=None, subject_ref=pseudonym(contact_id)).execution_options(synchronize_session=False)).rowcount
