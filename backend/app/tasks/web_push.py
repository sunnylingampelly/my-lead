"""Background delivery of web push notifications (see app.services.web_push)."""
from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.workers.celery_app import celery_app

log = get_logger(__name__)


@celery_app.task(name="app.tasks.web_push.send_web_push")
def send_web_push(*, user_id: str, payload: dict) -> dict:
    from app.services import web_push

    with SessionLocal() as db:
        r = web_push.deliver_to_user(db, user_id, payload)
    log.info("web_push_dispatched", type=payload.get("type"), sent=r.sent, removed=r.removed, failed=r.failed)
    return {"sent": r.sent, "removed": r.removed, "failed": r.failed}
