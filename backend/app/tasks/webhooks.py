"""Celery tasks for outbound webhooks (first delivery of new events, the retry sweep) and Google Sheets
feeds (rows appended per event)."""
from app.workers.celery_app import celery_app


@celery_app.task(name="app.tasks.webhooks.deliver_webhook_events")
def deliver_webhook_events(events: list[dict]) -> int:
    from app.services.developers.webhooks import deliver_events

    return deliver_events(events)


@celery_app.task(name="app.tasks.webhooks.retry_webhook_deliveries")
def retry_webhook_deliveries() -> int:
    from app.services.developers.webhooks import retry_due

    return retry_due()


def _sheets_retryable():
    from app.services.calendar.google import GoogleUnavailable

    return (GoogleUnavailable,)


@celery_app.task(name="app.tasks.webhooks.append_sheet_rows", autoretry_for=_sheets_retryable(), retry_backoff=30,
                 retry_backoff_max=1800, retry_jitter=True, max_retries=6)
def append_sheet_rows(feed_id: str, events: list[dict]) -> int:
    from app.core.database import SessionLocal
    from app.services.integrations import sheets

    with SessionLocal() as db:
        return sheets.append(db, feed_id, events)
