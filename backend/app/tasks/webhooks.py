"""Celery tasks for outbound webhooks: first delivery of new events, and the retry sweep."""
from app.workers.celery_app import celery_app


@celery_app.task(name="app.tasks.webhooks.deliver_webhook_events")
def deliver_webhook_events(events: list[dict]) -> int:
    from app.services.developers.webhooks import deliver_events

    return deliver_events(events)


@celery_app.task(name="app.tasks.webhooks.retry_webhook_deliveries")
def retry_webhook_deliveries() -> int:
    from app.services.developers.webhooks import retry_due

    return retry_due()
