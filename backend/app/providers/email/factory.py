"""Resolve the provider used for platform (system) emails such as verification and invites."""
from app.core.config import settings
from app.providers.email.base import EmailProvider
from app.providers.email.simulation import SimulationEmailProvider


def get_system_email_provider() -> EmailProvider:
    # Simulation is the safety switch: nothing leaves the machine (SYSTEM_EMAIL_MODE overrides COMMUNICATION_MODE).
    if not settings.system_email_live:
        return SimulationEmailProvider()
    if settings.SYSTEM_EMAIL_PROVIDER == "smtp":
        from app.providers.email.smtp import SmtpEmailProvider

        return SmtpEmailProvider(settings.SMTP_HOST, settings.SMTP_PORT, settings.SMTP_USERNAME,
                                 settings.SMTP_PASSWORD, settings.SMTP_SECURITY)
    if settings.SYSTEM_EMAIL_PROVIDER == "brevo":
        from app.providers.email.brevo import BrevoEmailProvider

        return BrevoEmailProvider(settings.BREVO_API_KEY or "")
    if settings.SYSTEM_EMAIL_PROVIDER == "ses":
        from app.providers.email.ses import SesEmailProvider

        return SesEmailProvider(settings.AWS_REGION, settings.AWS_ACCESS_KEY_ID, settings.AWS_SECRET_ACCESS_KEY)
    raise ValueError(f"Unknown system email provider {settings.SYSTEM_EMAIL_PROVIDER}")
