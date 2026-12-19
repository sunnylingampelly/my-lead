"""Background delivery of platform emails (verification, password reset, invitations).

The task receives already-rendered content so it never needs to load tokens from the database:
only token hashes are stored, so the raw link exists solely in this task payload.
"""
from app.core.config import settings
from app.core.logging import get_logger
from app.providers.email.base import OutboundEmail, TransientProviderError
from app.providers.email.factory import get_system_email_provider
from app.workers.celery_app import celery_app

log = get_logger(__name__)


@celery_app.task(
    name="app.tasks.system_email.send_system_email",
    bind=True,
    autoretry_for=(TransientProviderError,),
    retry_backoff=True,
    retry_backoff_max=600,
    retry_jitter=True,
    max_retries=6,
)
def send_system_email(self, *, kind: str, to_email: str, to_name: str | None, subject: str, html: str, text: str,
                      idempotency_key: str | None = None, invitation_id: str | None = None,
                      reply_to: str | None = None, from_name: str | None = None) -> dict:
    provider = get_system_email_provider()
    try:
        result = _send(provider, kind, to_email, to_name, subject, html, text, idempotency_key, reply_to, from_name)
    except TransientProviderError as exc:
        if invitation_id and self.request.retries >= self.max_retries:
            _record_invitation(invitation_id, "failed", str(exc)[:120])
        elif invitation_id and self.request.retries == 0:
            _record_invitation(invitation_id, "queued", f"Retrying: {str(exc)[:100]}")
        raise
    if invitation_id:
        simulated = result.provider == "simulation"
        _record_invitation(invitation_id, "simulated" if simulated else "sent" if result.accepted else "failed",
                           None if result.accepted else (result.error_code or "not_accepted"))
    # Never log the recipient address or content; the kind and provider id are enough to trace.
    log.info("system_email_dispatched", kind=kind, provider=result.provider, accepted=result.accepted,
             provider_message_id=result.provider_message_id, error_code=result.error_code)
    return {"accepted": result.accepted, "provider_message_id": result.provider_message_id}


def _record_invitation(invitation_id: str, status: str, error: str | None) -> None:
    """Shows the admin on the Team page whether the invitation email went out."""
    from app.core.database import SessionLocal
    from app.models import Invitation
    from app.utils.time import utcnow

    try:
        with SessionLocal() as db:
            inv = db.get(Invitation, invitation_id)
            if inv is None:
                return
            inv.email_status, inv.email_error = status, error
            if status in ("sent", "simulated"):
                inv.email_sent_at = utcnow()
            db.commit()
    except Exception:  # bookkeeping only: never fail or retry the email because of it
        log.exception("invitation_email_status_failed")


def _send(provider, kind, to_email, to_name, subject, html, text, idempotency_key, reply_to=None, from_name=None):
    return provider.send(
        OutboundEmail(
            to_email=to_email,
            to_name=to_name,
            subject=subject,
            html=html,
            text=text,
            from_email=settings.SYSTEM_EMAIL_FROM_ADDRESS,
            from_name=(from_name or settings.SYSTEM_EMAIL_FROM_NAME)[:80],
            reply_to=reply_to or settings.SYSTEM_EMAIL_REPLY_TO,
            tags=(f"system:{kind}",),
            idempotency_key=idempotency_key,
        )
    )
