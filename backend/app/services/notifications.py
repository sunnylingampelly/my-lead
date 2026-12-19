"""Queue platform emails. Call only after the database transaction committed."""
from app.core.logging import get_logger
from app.services.mail_templates import RenderedEmail

log = get_logger(__name__)


def enqueue_system_email(kind: str, to_email: str, to_name: str | None, email: RenderedEmail,
                         idempotency_key: str | None = None, invitation_id: str | None = None,
                         reply_to: str | None = None) -> bool:
    from app.services.mail_templates import current_brand
    from app.tasks.system_email import send_system_email

    # White label: the agency's name as the sender and its support address for replies (the address it is sent
    # from stays the platform's, which is authenticated for sending).
    agency = current_brand()
    extra = {}
    if agency is not None:
        extra["from_name"] = agency["name"]
        reply_to = reply_to or agency.get("support_email")
    if reply_to:
        extra["reply_to"] = reply_to
    try:
        send_system_email.apply_async(
            kwargs=dict(kind=kind, to_email=to_email, to_name=to_name, subject=email.subject, html=email.html,
                        text=email.text, idempotency_key=idempotency_key, invitation_id=invitation_id, **extra),
        )
        return True
    except Exception:
        # The user can request the email again; a broker outage must not fail the request.
        log.exception("system_email_enqueue_failed", kind=kind)
        return False
