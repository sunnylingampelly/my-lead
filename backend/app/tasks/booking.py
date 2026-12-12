"""Booking page emails: the visitor's confirmation / cancellation, and the 24-hour and 1-hour reminders (beat); and the
booking's event in the host's Google Calendar."""
from sqlalchemy.exc import OperationalError

from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.services.calendar.google import GoogleUnavailable
from app.workers.celery_app import celery_app

log = get_logger(__name__)


@celery_app.task(name="app.tasks.booking.send_booking_email", autoretry_for=(OperationalError,),
                 retry_backoff=True, max_retries=3)
def send_booking_email(booking_id: str, kind: str, minutes: int | None = None) -> bool:
    from app.services.booking import emails

    with SessionLocal() as db:
        return emails.send(db, booking_id, kind, minutes=minutes)


@celery_app.task(name="app.tasks.booking.sync_calendar_event", autoretry_for=(OperationalError, GoogleUnavailable),
                 retry_backoff=30, retry_backoff_max=1800, retry_jitter=True, max_retries=6)
def sync_calendar_event(booking_id: str) -> str:
    """Create, move or delete the booking's event in the host's Google Calendar (services/calendar/events.py)."""
    from app.services.calendar import events

    with SessionLocal() as db:
        return events.sync(db, booking_id)


@celery_app.task(name="app.tasks.booking.booking_reminders")
def booking_reminders() -> int:
    from app.services.booking import emails

    with SessionLocal() as db:
        due = emails.due_reminders(db)
        for booking_id, kind in due:
            emails.send(db, booking_id, kind)
    return len(due)


@celery_app.task(name="app.tasks.booking.meeting_sweep")
def meeting_sweep() -> dict:
    """Lead Orbit Meet: mark no-shows and record attendance (services/meetings/rooms.py)."""
    from app.services.meetings import rooms

    with SessionLocal() as db:
        out = rooms.sweep(db)
        out["audio_deleted"] = rooms.delete_old_audio(db)
        return out


@celery_app.task(name="app.tasks.booking.make_meeting_notes", autoretry_for=(OperationalError,), retry_backoff=True,
                 max_retries=3)
def make_meeting_notes(meeting_id: str) -> str:
    """Lead Orbit Meet: transcript and AI notes of a recorded call (services/meetings/notes.py)."""
    from app.services.meetings import notes

    with SessionLocal() as db:
        return notes.process(db, meeting_id)
