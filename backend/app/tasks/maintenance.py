"""Periodic housekeeping, scheduled by Celery Beat."""
from datetime import timedelta

from sqlalchemy import delete, or_, select, update

from app.core.database import session_scope
from app.core.logging import get_logger
from app.models import EmailVerification, Import, ImportRow, PasswordReset, UserSession
from app.utils.time import utcnow
from app.workers.celery_app import celery_app

log = get_logger(__name__)


@celery_app.task(name="app.tasks.maintenance.purge_expired_auth_records")
def purge_expired_auth_records() -> dict:
    """Data retention: drop expired/used one-time tokens, long-dead sessions and old connector records."""
    now = utcnow()
    cutoff = now - timedelta(days=30)
    with session_scope() as db:
        v = db.execute(delete(EmailVerification).where(
            or_(EmailVerification.expires_at < now, EmailVerification.used_at.is_not(None)))).rowcount
        p = db.execute(delete(PasswordReset).where(
            or_(PasswordReset.expires_at < now, PasswordReset.used_at.is_not(None)))).rowcount
        s = db.execute(delete(UserSession).where(
            or_(UserSession.expires_at < cutoff, UserSession.revoked_at < cutoff))).rowcount
        from app.services.connector.oauth import purge_old_records

        c = purge_old_records(db)  # the Claude connector's codes, ended connections and unused clients
    log.info("purged_auth_records", verifications=v, resets=p, sessions=s, connector=c)
    return {"verifications": v, "resets": p, "sessions": s, "connector": c}


@celery_app.task(name="app.tasks.maintenance.purge_old_support_tickets")
def purge_old_support_tickets() -> dict:
    """Data retention: resolved and closed support tickets, with their files, after SUPPORT_TICKET_RETENTION_DAYS."""
    from app.services import support_tickets

    with session_scope() as db:
        n = support_tickets.purge_closed(db)
    log.info("purged_support_tickets", tickets=n)
    return {"tickets": n}


@celery_app.task(name="app.tasks.maintenance.send_client_reports")
def send_client_reports() -> dict:
    """Agencies: email every client report that is due (services/agency/reports.py)."""
    from app.services.agency import reports

    with session_scope() as db:
        n = reports.send_due(db)
    if n:
        log.info("client_reports_sent", reports=n)
    return {"reports": n}


@celery_app.task(name="app.tasks.maintenance.recheck_agency_domains")
def recheck_agency_domains() -> dict:
    """White label: check the DNS of agencies' custom domains (services/agency/domains.py)."""
    from app.services.agency import domains

    with session_scope() as db:
        n = domains.recheck_due(db)
    return {"checked": n}


@celery_app.task(name="app.tasks.maintenance.purge_archived_clients")
def purge_archived_clients() -> dict:
    """Agencies: delete clients archived 90 days ago, reminding owners and admins a week before
    (services/agency/lifecycle.py)."""
    from app.services.agency import lifecycle

    with session_scope() as db:
        return lifecycle.purge_archived(db)


@celery_app.task(name="app.tasks.maintenance.reward_referrals")
def reward_referrals() -> dict:
    """Referrals: credit both wallets once a qualifying top-up has been held for REFERRAL_HOLD_DAYS
    (services/referrals.py)."""
    from app.services import referrals

    with session_scope() as db:
        return referrals.reward_due(db)


@celery_app.task(name="app.tasks.maintenance.sync_site_assistant_knowledge")
def sync_site_assistant_knowledge() -> dict | None:
    """Keep the leadorbit.si assistant's built-in knowledge (products, live plans and prices) current."""
    from app.services import platform_assistant

    with session_scope() as db:
        return platform_assistant.sync_if_present(db)


@celery_app.task(name="app.tasks.maintenance.purge_import_row_data")
def purge_import_row_data(retention_days: int = 30) -> dict:
    """Data minimisation: raw values kept for failed import rows are cleared after the retention
    window. Outcomes and reasons stay for reporting."""
    cutoff = utcnow() - timedelta(days=retention_days)
    with session_scope() as db:
        ids = select(Import.id).where(Import.completed_at < cutoff)
        n = db.execute(update(ImportRow).where(ImportRow.import_id.in_(ids), ImportRow.raw.is_not(None))
                       .values(raw=None)).rowcount
    log.info("purged_import_row_data", rows=n)
    return {"rows": n}
