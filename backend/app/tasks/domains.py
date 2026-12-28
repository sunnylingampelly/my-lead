"""Celery tasks for domains bought in Lead Orbit."""
from app.core.database import SessionLocal
from app.workers.celery_app import celery_app


@celery_app.task(name="app.tasks.domains.renew_domains")
def renew_domains() -> int:
    """Hourly: settle unclear purchases and renewals, send expiry reminders, auto-renew from the wallet."""
    from app.services.domains import service

    with SessionLocal() as db:
        return service.renew_due(db)


@celery_app.task(name="app.tasks.domains.check_site_domains")
def check_site_domains() -> int:
    """Hourly: verify domains connected to websites from elsewhere (TXT token + where they point)."""
    from app.services.sites import service

    with SessionLocal() as db:
        return service.check_domains(db)
