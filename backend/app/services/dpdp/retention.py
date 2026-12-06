"""Retention policy for inactive leads (optional, off by default; per application).

A contact with no activity (contacts.last_activity_at, else created_at) for the configured number of months and no
open deal is erased (app.services.privacy, which keeps the consent ledger pseudonymised). At least 48 hours before,
the person is told by email that their data will be erased unless they get in touch or use their rights (DPDP Rules
2025, rule 8(2)). Rule 8 and the Third Schedule make erasure after inactivity mandatory only for some large
e-commerce, gaming and social media fiduciaries; here it is an optional policy any customer can switch on.

Any new activity after the notice (a form, booking, chat, reply, or verifying on the Manage my data page) cancels it.
"""
from datetime import datetime, timedelta
from html import escape

from sqlalchemy import and_, delete, exists, func, or_, select
from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.models import Application, Contact, Deal, DealContact, Organization
from app.models.privacy import PrivacySettings, RetentionNotice
from app.services import mail_templates as mt
from app.services.dpdp import settings as psettings
from app.utils.time import utcnow

log = get_logger(__name__)
BATCH = 500
NOTICE = timedelta(hours=psettings.RETENTION_NOTICE_HOURS)


def _last_active(c: Contact) -> datetime | None:
    return c.last_activity_at or c.created_at


def _has_open_deal(db: Session, contact_id: str):
    return or_(
        exists().where(Deal.contact_id == contact_id, Deal.status == "open"),
        exists().where(DealContact.contact_id == contact_id, DealContact.deal_id == Deal.id, Deal.status == "open"),
    )


def notice_email(business: str, first_name: str | None, when: datetime, manage_url: str) -> mt.RenderedEmail:
    title = "Your data will be erased"
    date = when.strftime("%d %b %Y, %H:%M UTC")
    body = (mt.p(f"Hi {escape(first_name or 'there')},")
            + mt.p(f"<strong>{escape(business)}</strong> keeps personal data only while it's needed. We haven't heard "
                   f"from you in a while, so your details will be erased on or after <strong>{escape(date)}</strong>.")
            + mt.p("If you'd like us to keep them, reply to the business, get in touch through their website, or open "
                   "the Manage my data page below. Otherwise you don't need to do anything."))
    return mt.RenderedEmail(
        subject=f"{business}: your data will be erased after {when:%d %b %Y}"[:200],
        html=mt.render(title=title, body_html=body, preheader=f"Erasure on or after {date}",
                       cta=("Manage my data", manage_url), brand=business),
        text=f"Hi {first_name or 'there'},\n\n{business} will erase your details on or after {date} because we "
             f"haven't heard from you in a while. To keep them, get in touch or open {manage_url}.")


def run(db: Session, now: datetime | None = None) -> dict:
    """One pass over every application with retention on. Commits as it goes. Returns counts and the notice emails
    to send (kind, to, name, email) after the commit."""
    from app.services import privacy

    now = now or utcnow()
    counts = {"notified": 0, "erased": 0, "cancelled": 0}
    emails: list[tuple] = []
    for s in list(db.scalars(select(PrivacySettings).where(PrivacySettings.retention_enabled.is_(True)))):
        app = db.get(Application, s.application_id)
        if app is None or app.deleted_at is not None:
            continue
        org = db.get(Organization, s.organization_id)
        business = (app.settings.business_name if app.settings and app.settings.business_name else None) or \
            (org.name if org else app.name)
        cutoff = now - timedelta(days=30 * max(1, s.retention_months))
        # 1) Due notices: erase, unless the person came back or a deal opened.
        for n in list(db.scalars(select(RetentionNotice).where(RetentionNotice.application_id == app.id,
                                                               RetentionNotice.erase_after <= now).limit(BATCH))):
            c = db.scalar(select(Contact).where(Contact.id == n.contact_id, Contact.application_id == app.id))
            came_back = c is not None and _last_active(c) and n.activity_at and _last_active(c) > n.activity_at
            open_deal = c is not None and db.scalar(select(_has_open_deal(db, c.id)))
            if c is None or came_back or open_deal or _last_active(c) >= cutoff:
                db.delete(n)
                counts["cancelled"] += 1
                db.commit()
                continue
            privacy.erase_as_system(db, app.organization_id, app.id, c.id,
                                    f"Erased an inactive contact (retention policy: {s.retention_months} months)")
            db.commit()
            counts["erased"] += 1
        # 2) New candidates: notify (48 hours ahead).
        activity = func.coalesce(Contact.last_activity_at, Contact.created_at)
        q = (select(Contact).where(Contact.application_id == app.id, activity < cutoff,
                                   ~exists().where(RetentionNotice.contact_id == Contact.id),
                                   ~exists().where(and_(Deal.contact_id == Contact.id, Deal.status == "open")),
                                   ~exists().where(and_(DealContact.contact_id == Contact.id,
                                                        DealContact.deal_id == Deal.id, Deal.status == "open")))
             .order_by(activity).limit(BATCH))
        for c in list(db.scalars(q)):
            erase_after = now + NOTICE
            db.add(RetentionNotice(organization_id=app.organization_id, application_id=app.id, contact_id=c.id,
                                   notified_at=now, erase_after=erase_after, activity_at=_last_active(c),
                                   delivered=bool(c.email)))
            if c.email:
                emails.append(("retention_notice", c.email, c.full_name or None,
                               notice_email(business, c.first_name, erase_after, psettings.manage_url(s))))
            counts["notified"] += 1
        db.commit()
    # Notices for contacts erased some other way are dropped.
    db.execute(delete(RetentionNotice).where(~exists().where(Contact.id == RetentionNotice.contact_id))
               .execution_options(synchronize_session=False))
    db.commit()
    if any(counts.values()):
        log.info("retention_run", **counts)
    return {**counts, "emails": emails}
