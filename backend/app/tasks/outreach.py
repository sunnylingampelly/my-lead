"""Celery tasks for Outreach (queue "prospects"): the sending tick, one send, reading replies and bounces over IMAP,
and AI personal lines. Cold email goes only through the customer's own mailboxes (services/outreach)."""
from app.workers.celery_app import celery_app


@celery_app.task(name="app.tasks.outreach.outreach_tick")
def outreach_tick() -> dict:
    from app.services.outreach.sender import tick

    return tick()


@celery_app.task(name="app.tasks.outreach.send_outreach_message", soft_time_limit=120, time_limit=150)
def send_outreach_message(message_id: str) -> str:
    from app.core.database import SessionLocal
    from app.services.outreach.sender import send_message

    with SessionLocal() as db:
        return send_message(db, message_id)


@celery_app.task(name="app.tasks.outreach.poll_outreach_mailboxes", soft_time_limit=600, time_limit=660)
def poll_outreach_mailboxes() -> dict:
    from app.services.outreach.replies import poll_all

    return poll_all()


@celery_app.task(name="app.tasks.outreach.personal_lines_task", soft_time_limit=900, time_limit=960)
def personal_lines_task(sequence_id: str) -> dict:
    from app.services.outreach.sender import personal_lines

    return personal_lines(sequence_id)


@celery_app.task(name="app.tasks.outreach.poll_outreach_mailbox", soft_time_limit=300, time_limit=330)
def poll_outreach_mailbox(mailbox_id: str) -> int:
    from app.core.database import SessionLocal
    from app.services.outreach.replies import poll_mailbox

    with SessionLocal() as db:
        return poll_mailbox(db, mailbox_id)
