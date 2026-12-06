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
