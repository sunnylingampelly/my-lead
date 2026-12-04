"""SMTP provider for platform (system) emails, e.g. a Gmail or Google Workspace mailbox.

Gmail: SMTP_HOST=smtp.gmail.com, SMTP_PORT=587 (STARTTLS) or 465 (SSL), SMTP_USERNAME = the full address and
SMTP_PASSWORD = a 16-character Google *App Password* (Google Account -> Security -> 2-Step Verification ->
App passwords). The normal account password does not work. Gmail sends only from the signed-in address (or its
verified aliases), and a free Gmail account may send to about 500 recipients a day.

Only the standard library is used (smtplib + email.message)."""
import contextlib
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid

from app.providers.email.base import EmailProvider, OutboundEmail, SendResult, TransientProviderError

TIMEOUT = 20


class SmtpEmailProvider(EmailProvider):
    name = "smtp"

    def __init__(self, host: str, port: int, username: str | None, password: str | None, security: str = "starttls"):
        self.host, self.port, self.username, self.password = host, int(port), username, password
        self.security = security  # starttls | ssl | none

    def build(self, m: OutboundEmail) -> EmailMessage:
        msg = EmailMessage()
        msg["Subject"] = m.subject
        msg["From"] = formataddr((m.from_name, m.from_email))
        msg["To"] = formataddr((m.to_name, m.to_email)) if m.to_name else m.to_email
        if m.reply_to:
            msg["Reply-To"] = m.reply_to
        msg["Date"] = formatdate(localtime=False)
        domain = m.from_email.rsplit("@", 1)[-1] if "@" in m.from_email else None
        msg["Message-ID"] = make_msgid(domain=domain)
        # Transactional mail: ask auto-responders not to answer.
        msg["Auto-Submitted"] = "auto-generated"
        for k, v in (m.headers or {}).items():
            if k.lower() not in ("subject", "from", "to", "reply-to", "date", "message-id"):
                msg[k] = v
        msg.set_content(m.text or " ")
        msg.add_alternative(m.html, subtype="html")
        for filename, content_type, data in m.attachments:
            main, _, sub = (content_type or "application/octet-stream").partition("/")
            msg.add_attachment(data, maintype=main, subtype=sub or "octet-stream", filename=filename)
        return msg

    def _connect(self) -> smtplib.SMTP:
        context = ssl.create_default_context()
        if self.security == "ssl":
            server: smtplib.SMTP = smtplib.SMTP_SSL(self.host, self.port, timeout=TIMEOUT, context=context)
        else:
            server = smtplib.SMTP(self.host, self.port, timeout=TIMEOUT)
            server.ehlo()
            if self.security == "starttls":
                server.starttls(context=context)
                server.ehlo()
        if self.username:
            server.login(self.username, self.password or "")
        return server

    def send(self, message: OutboundEmail) -> SendResult:
        msg = self.build(message)
        try:
            server = self._connect()
            try:
                refused = server.send_message(msg)
            finally:
                with contextlib.suppress(Exception):  # the message was already handed over
                    server.quit()
        except smtplib.SMTPAuthenticationError as exc:
            return SendResult(accepted=False, provider=self.name, error_code="auth_failed", permanent_failure=True,
                              error_message=f"SMTP sign-in failed ({exc.smtp_code}). Check SMTP_USERNAME and the "
                                            "App Password.")
        except smtplib.SMTPRecipientsRefused:
            return SendResult(accepted=False, provider=self.name, error_code="recipient_refused",
                              permanent_failure=True, error_message="The mail server refused the recipient address.")
        except smtplib.SMTPSenderRefused as exc:
            if 400 <= exc.smtp_code < 500:
                raise TransientProviderError(f"sender temporarily refused ({exc.smtp_code})") from exc
            return SendResult(accepted=False, provider=self.name, error_code="sender_refused", permanent_failure=True,
                              error_message=f"The mail server refused the sender address ({exc.smtp_code}).")
        except smtplib.SMTPResponseException as exc:
            if 400 <= exc.smtp_code < 500:  # throttled / try later (Gmail 421, 450, 451, 452)
                raise TransientProviderError(f"SMTP {exc.smtp_code}") from exc
            return SendResult(accepted=False, provider=self.name, error_code=f"smtp_{exc.smtp_code}",
                              permanent_failure=True, error_message="The mail server rejected the message.")
        except (smtplib.SMTPServerDisconnected, smtplib.SMTPConnectError, TimeoutError, OSError) as exc:
            raise TransientProviderError(f"SMTP connection problem: {type(exc).__name__}") from exc
        if refused:
            return SendResult(accepted=False, provider=self.name, error_code="recipient_refused",
                              permanent_failure=True, error_message="The mail server refused the recipient address.")
        return SendResult(accepted=True, provider=self.name, provider_message_id=msg["Message-ID"])
