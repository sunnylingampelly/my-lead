"""Celery tasks for WhatsApp: broadcasts and Meta webhook processing."""
from sqlalchemy import select
from sqlalchemy.exc import OperationalError

from app.core.config import settings
from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.models.whatsapp import WaCampaign
from app.workers.celery_app import celery_app

log = get_logger(__name__)


def _continue_later(campaign_id: str, status: str) -> None:
    if status.startswith("retry:") and not settings.CELERY_TASK_ALWAYS_EAGER:
        continue_whatsapp_campaign.apply_async(args=[campaign_id], countdown=min(int(status.split(":")[1]), 3600))


@celery_app.task(name="app.tasks.whatsapp.launch_whatsapp_campaign", autoretry_for=(OperationalError,),
                 retry_backoff=True, max_retries=5)
def launch_whatsapp_campaign(campaign_id: str) -> str:
    from app.services.whatsapp.campaigns import launch

    status = launch(campaign_id)
    _continue_later(campaign_id, status)
    return status


@celery_app.task(name="app.tasks.whatsapp.continue_whatsapp_campaign", autoretry_for=(OperationalError,),
                 retry_backoff=True, max_retries=5)
def continue_whatsapp_campaign(campaign_id: str) -> str:
    from app.services.whatsapp.campaigns import send

    status = send(campaign_id, max_wait_seconds=60 if settings.CELERY_TASK_ALWAYS_EAGER and
                  settings.ENVIRONMENT != "test" else 0)
    _continue_later(campaign_id, status)
    return status


@celery_app.task(name="app.tasks.whatsapp.dispatch_due_whatsapp_campaigns")
def dispatch_due_whatsapp_campaigns() -> int:
    from app.services.whatsapp.campaigns import dispatch_due

    return dispatch_due()


@celery_app.task(name="app.tasks.whatsapp.resume_whatsapp_campaigns")
def resume_whatsapp_campaigns() -> int:
    """After a restart, pick up campaigns that were mid-send."""
    from app.workers.dispatch import dispatch

    with SessionLocal() as db:
        rows = db.execute(select(WaCampaign.id, WaCampaign.status).where(
            WaCampaign.status.in_(("queued", "sending")))).all()
    for cid, status in rows:
        dispatch(launch_whatsapp_campaign if status == "queued" else continue_whatsapp_campaign, cid)
    return len(rows)


@celery_app.task(name="app.tasks.whatsapp.process_meta_webhook", autoretry_for=(OperationalError,),
                 retry_backoff=True, max_retries=5)
def process_meta_webhook(webhook_event_id: str) -> str:
    from app.services.whatsapp.webhooks import process

    return process(webhook_event_id)
