"""Celery task for lead sources: pull leads from IndiaMART for sources with a Lead Manager CRM key."""
from app.workers.celery_app import celery_app


@celery_app.task(name="app.tasks.lead_sources.indiamart_pull_tick")
def indiamart_pull_tick() -> dict:
    from app.services.lead_sources.indiamart import tick

    return tick()


@celery_app.task(name="app.tasks.lead_sources.facebook_leads_poll")
def facebook_leads_poll() -> int:
    """Pick up Facebook & Instagram leads a webhook missed (every connected Page, every 15 minutes)."""
    from app.services.lead_sources.facebook import poll_due

    return poll_due()
