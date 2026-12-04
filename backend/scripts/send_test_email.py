"""Send one test email through the platform (system) email settings and print what happened.

    .venv/Scripts/python.exe scripts/send_test_email.py you@example.com

Uses SYSTEM_EMAIL_PROVIDER / SMTP_* / SYSTEM_EMAIL_FROM_* from backend/.env. In simulation the email is written
to the local dev mailbox instead (set SYSTEM_EMAIL_MODE=live to really send). Never prints the password."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import settings  # noqa: E402
from app.providers.email.base import OutboundEmail, TransientProviderError  # noqa: E402
from app.providers.email.factory import get_system_email_provider  # noqa: E402
from app.services.mail_templates import test_email  # noqa: E402


def main() -> int:
    if len(sys.argv) != 2 or "@" not in sys.argv[1]:
        print("Usage: python scripts/send_test_email.py you@example.com")
        return 2
    to = sys.argv[1].strip()
    provider = get_system_email_provider()
    print(f"Provider: {provider.name} (live: {settings.system_email_live})")
    print(f"From:     {settings.SYSTEM_EMAIL_FROM_NAME} <{settings.SYSTEM_EMAIL_FROM_ADDRESS}>")
    if provider.name == "smtp":
        print(f"SMTP:     {settings.SMTP_HOST}:{settings.SMTP_PORT} ({settings.SMTP_SECURITY}) as "
              f"{settings.SMTP_USERNAME or '(no username)'}; password {'set' if settings.SMTP_PASSWORD else 'MISSING'}")
    mail = test_email(to)
    try:
        r = provider.send(OutboundEmail(to_email=to, subject=mail.subject, html=mail.html, text=mail.text,
                                        from_email=settings.SYSTEM_EMAIL_FROM_ADDRESS,
                                        from_name=settings.SYSTEM_EMAIL_FROM_NAME,
                                        reply_to=settings.SYSTEM_EMAIL_REPLY_TO, tags=("system:test",)))
    except TransientProviderError as exc:
        print(f"Temporary problem, try again: {exc}")
        return 1
    if r.accepted:
        print(f"Sent. Message id: {r.provider_message_id}")
        return 0
    print(f"Not sent: {r.error_code}: {r.error_message}")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
