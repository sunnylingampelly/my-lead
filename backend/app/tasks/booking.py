"""Booking page emails: the visitor's confirmation / cancellation, and the 24-hour and 1-hour reminders (beat)."""
from sqlalchemy.exc import OperationalError

from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.workers.celery_app import celery_app

log = get_logger(__name__)


@celery_app.task(name="app.tasks.booking.send_booking_email", autoretry_for=(OperationalError,),
                 retry_backoff=True, max_retries=3)
def send_booking_email(booking_id: str, kind: str) -> bool:
    from app.services.booking import emails

    with SessionLocal() as db:
        return emails.send(db, booking_id, kind)


@celery_app.task(name="app.tasks.booking.booking_reminders")
def booking_reminders() -> int:
    from app.services.booking import emails

    with SessionLocal() as db:
        due = emails.due_reminders(db)
        for booking_id, kind in due:
            emails.send(db, booking_id, kind)
    return len(due)
