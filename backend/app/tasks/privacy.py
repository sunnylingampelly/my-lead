"""DPDP retention policy, scheduled by Celery Beat (see app.services.dpdp.retention)."""
from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.services.notifications import enqueue_system_email
from app.workers.celery_app import celery_app

log = get_logger(__name__)


@celery_app.task(name="app.tasks.privacy.retention_tick")
def retention_tick() -> dict:
    from app.services.dpdp import retention

    with SessionLocal() as db:
        out = retention.run(db)
    for kind, to, name, email in out.pop("emails"):
        enqueue_system_email(kind, to, name, email)
    return out


@celery_app.task(name="app.tasks.privacy.deadlines_tick")
def deadlines_tick() -> dict:
    """Privacy request reminders (14 and 3 days before due, overdue) and 72-hour breach report alerts."""
    from app.services.dpdp import breaches
    from app.services.dpdp import requests as preq

    with SessionLocal() as db:
        out = {"requests": preq.remind(db), "breaches": breaches.remind(db)}
        db.commit()  # alert emails go out after the commit (email_alerts)
    return out
