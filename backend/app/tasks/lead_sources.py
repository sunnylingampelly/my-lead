"""Celery task for lead sources: pull leads from IndiaMART for sources with a Lead Manager CRM key."""
from app.workers.celery_app import celery_app


@celery_app.task(name="app.tasks.lead_sources.indiamart_pull_tick")
def indiamart_pull_tick() -> dict:
    from app.services.lead_sources.indiamart import tick

    return tick()
