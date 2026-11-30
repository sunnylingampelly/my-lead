"""Celery task for prospecting: scheduled searches and website research for companies waiting in the queue."""
from app.workers.celery_app import celery_app


@celery_app.task(name="app.tasks.prospects.prospects_tick")
def prospects_tick() -> dict:
    from app.services.prospects.engine import tick

    return tick()
