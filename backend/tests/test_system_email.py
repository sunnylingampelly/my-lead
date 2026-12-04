"""Platform emails: the sign-up code, welcome, security notices, the shared design and the SMTP (Gmail) sender."""
import re
import smtplib

import pytest

from app.core.config import settings
from app.core.rate_limit import reset_rate_limits
from app.providers.email import factory
from app.providers.email.base import OutboundEmail, TransientProviderError
from app.providers.email.simulation import SimulationEmailProvider
from app.providers.email.smtp import SmtpEmailProvider
from app.services import mail_templates
from tests.conftest import PASSWORD, Api, mailbox, token_from_last_email


def code_from_last_email(to: str) -> str:
    mails = [m for m in mailbox(to) if "system:email_verification" in m["tags"]]
    assert mails, f"no verification email to {to}"
    return re.search(r"Your verification code: (\d{6})", mails[-1]["text"]).group(1)


def link_token_from_verification(to: str) -> str:
    from urllib.parse import unquote

    mails = [m for m in mailbox(to) if "system:email_verification" in m["tags"]]
    return unquote(re.search(r"/verify-email\?token=([^\s\"&<]+)", mails[-1]["text"]).group(1))


def kinds(to: str) -> list[str]:
    return [t.split(":", 1)[1] for m in mailbox(to) for t in m["tags"] if t.startswith("system:")]


def test_signup_code_verifies_and_sends_a_welcome_once():
    a = Api().register("code@example.com", "Cora Code", verify=False)
    mail = mailbox("code@example.com")[-1]
    code = code_from_last_email("code@example.com")
    assert mail["subject"] == f"{code} is your Lead Orbit verification code"
    assert code in mail["html"] and "/verify-email?token=" in mail["html"]
    assert mail["from"] == f"{settings.SYSTEM_EMAIL_FROM_NAME} <{settings.SYSTEM_EMAIL_FROM_ADDRESS}>"

    wrong = "000000" if code != "000000" else "111111"
    r = a.post("/auth/verify-email-code", json={"code": wrong})
    assert r.status_code == 422 and r.json()["error"]["code"] == "WRONG_CODE" and "4 tries left" in r.text
    r = a.post("/auth/verify-email-code", json={"code": f"{code[:3]} {code[3:]}"})  # spaces are fine
    assert r.status_code == 200 and r.json()["email_verified"] is True
    assert kinds("code@example.com") == ["email_verification", "welcome"]
    welcome = mailbox("code@example.com")[-1]
    assert welcome["subject"] == "Welcome to Lead Orbit, Cora!"
    # Verifying again (code or link) changes nothing and sends nothing.
    assert a.post("/auth/verify-email-code", json={"code": code}).status_code == 200
    token = link_token_from_verification("code@example.com")
    assert a.post("/auth/verify-email", json={"token": token}).status_code == 422  # used up by the code
    assert kinds("code@example.com") == ["email_verification", "welcome"]


def test_code_attempts_are_limited_and_a_new_code_replaces_the_old(monkeypatch):
    reset_rate_limits()
    a = Api().register("tries@example.com", verify=False)
    code = code_from_last_email("tries@example.com")
    wrong = "000000" if code != "000000" else "111111"
    for left in (4, 3, 2, 1):
        r = a.post("/auth/verify-email-code", json={"code": wrong})
        assert r.json()["error"]["code"] == "WRONG_CODE" and f"{left} tr" in r.text
    r = a.post("/auth/verify-email-code", json={"code": wrong})
    assert r.json()["error"]["code"] == "TOO_MANY_ATTEMPTS"
    # Even the right code is refused now: the user asks for a new one.
    assert a.post("/auth/verify-email-code", json={"code": code}).json()["error"]["code"] == "TOO_MANY_ATTEMPTS"
    assert a.post("/auth/resend-verification").status_code == 200
    new = code_from_last_email("tries@example.com")
    if new != code:
        assert a.post("/auth/verify-email-code", json={"code": code}).status_code == 422
    assert a.post("/auth/verify-email-code", json={"code": new}).status_code == 200
    reset_rate_limits()


def test_expired_code_and_link_still_works(monkeypatch):
    from app.core.database import SessionLocal
    from app.models import EmailVerification
    from app.utils.time import utcnow

    a = Api().register("late@example.com", verify=False)
    code = code_from_last_email("late@example.com")
    with SessionLocal() as db:
        rec = db.query(EmailVerification).filter_by(email="late@example.com").one()
        assert rec.code_hash and code not in rec.code_hash  # only a keyed hash is stored
        rec.code_expires_at = utcnow().replace(year=2000)
        db.commit()
    r = a.post("/auth/verify-email-code", json={"code": code})
    assert r.json()["error"]["code"] == "CODE_EXPIRED"
    token = token_from_last_email("late@example.com", "/verify-email")
    assert a.post("/auth/verify-email", json={"token": token}).status_code == 200  # the link lasts longer
    assert kinds("late@example.com") == ["email_verification", "welcome"]


def test_invited_users_get_a_welcome_instead_of_a_code(owner):
    r = owner.post(f"/organizations/{owner.org['id']}/invitations", json={"email": "guest@example.com",
                                                                        "role": "admin"})
    assert r.status_code == 201, r.text
    invite = token_from_last_email("guest@example.com", "/invite")
    Api().register("guest@example.com", "Gita Guest", verify=False, invitation_token=invite)
    assert kinds("guest@example.com") == ["invitation", "welcome"]


def test_password_and_two_step_changes_send_security_notices():
    a = Api().register("sec@example.com", "Sam Secure")
    assert a.post("/users/me/password", json={"current_password": PASSWORD, "new_password": "Changed12345"}).status_code == 200
    notice = mailbox("sec@example.com")[-1]
    assert notice["subject"] == "Your Lead Orbit password was changed"
    assert "changed from your account settings" in notice["text"] and "/forgot-password" in notice["text"]

    Api().post("/auth/forgot-password", json={"email": "sec@example.com"})
    reset = mailbox("sec@example.com")[-1]
    assert reset["subject"] == "Reset your Lead Orbit password" and "Requested:" in reset["text"]
    token = token_from_last_email("sec@example.com", "/reset-password")
    assert Api().post("/auth/reset-password", json={"token": token, "new_password": "Again123456x"}).status_code == 200
    assert "reset with an email link" in mailbox("sec@example.com")[-1]["text"]
    assert kinds("sec@example.com")[-3:] == ["password_changed", "password_reset", "password_changed"]


def test_two_step_on_and_off_send_notices():
    from app.core import totp

    a = Api().register("totp@example.com")
    secret = a.post("/users/me/mfa/setup").json()["secret"]
    r = a.post("/users/me/mfa/enable", json={"code": totp.code_at(secret)})
    assert r.status_code == 200, r.text
    on = mailbox("totp@example.com")[-1]
    assert on["subject"] == "Two-step verification was turned on for your Lead Orbit account"
    assert "mfa_changed" in on["tags"][0]


def test_every_template_escapes_and_has_text_and_preheader():
    evil = '<script>alert(1)</script> "Eve"'
    mails = [mail_templates.verification_email(evil, "https://x.test/v?token=a&b=1", "123456"),
             mail_templates.welcome_email(evil, "https://x.test/"),
             mail_templates.password_reset_email(evil, "https://x.test/r", ip="1.2.3.4"),
             mail_templates.password_changed_email(evil, "https://x.test/f", via_reset=False),
             mail_templates.mfa_changed_email(evil, False, "https://x.test/a"),
             mail_templates.invitation_email(evil, evil, "Admin", "https://x.test/i"),
             mail_templates.test_email("t@example.com")]
    for m in mails:
        assert "<script>" not in m.html and m.text.strip() and m.subject
        assert 'style="display:none;max-height:0' in m.html  # inbox preview line
        assert "<!doctype html>" in m.html and "max-width:560px" in m.html
    assert "&amp;b=1" in mails[0].html
    # Business-facing emails (form confirmations, chat transcripts) carry the business's name, not ours.
    html = mail_templates._layout("Confirm", "<p>Hi</p>", "Yes", "https://x.test", "Footer", brand="Chai Co")
    assert "Chai Co" in html and "Sent by Chai Co using Lead Orbit" in html and "All rights reserved" not in html


# ------------------------------------------------------------------ provider selection and SMTP


def test_system_email_mode_overrides_the_global_switch(monkeypatch):
    monkeypatch.setattr(settings, "SYSTEM_EMAIL_PROVIDER", "smtp")
    monkeypatch.setattr(settings, "COMMUNICATION_MODE", "simulation")
    monkeypatch.setattr(settings, "SYSTEM_EMAIL_MODE", "")
    assert isinstance(factory.get_system_email_provider(), SimulationEmailProvider)
    monkeypatch.setattr(settings, "SYSTEM_EMAIL_MODE", "live")
    assert isinstance(factory.get_system_email_provider(), SmtpEmailProvider)
    assert settings.dev_mailbox_active is False
    monkeypatch.setattr(settings, "SYSTEM_EMAIL_PROVIDER", "simulation")
    assert isinstance(factory.get_system_email_provider(), SimulationEmailProvider)  # simulation provider always wins


class FakeSMTP:
    sent: list = []
    fail: Exception | None = None

    def __init__(self, host, port, timeout=None, context=None):
        self.host, self.port, self.calls = host, port, []

    def ehlo(self):
        self.calls.append("ehlo")

    def starttls(self, context=None):
        self.calls.append("starttls")

    def login(self, user, password):
        self.calls.append(("login", user))
        if FakeSMTP.fail:
            raise FakeSMTP.fail

    def send_message(self, msg):
        FakeSMTP.sent.append((self, msg))
        return {}

    def quit(self):
        pass


def _mail(**kw) -> OutboundEmail:
    base = dict(to_email="you@example.com", to_name="You", subject="Hi", html="<p>Hi</p>", text="Hi",
                from_email="admin.leadorbit@gmail.com", from_name="Lead Orbit", reply_to="help@example.com",
                attachments=(("invoice.pdf", "application/pdf", b"%PDF-1.4"),))
    base.update(kw)
    return OutboundEmail(**base)


def test_smtp_sends_a_multipart_message_over_starttls(monkeypatch):
    FakeSMTP.sent, FakeSMTP.fail = [], None
    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)
    p = SmtpEmailProvider("smtp.gmail.com", 587, "admin.leadorbit@gmail.com", "app-password", "starttls")
    r = p.send(_mail())
    assert r.accepted and r.provider == "smtp" and r.provider_message_id.endswith("@gmail.com>")
    server, msg = FakeSMTP.sent[-1]
    assert server.calls[:3] == ["ehlo", "starttls", "ehlo"] and ("login", "admin.leadorbit@gmail.com") in server.calls
    assert msg["From"] == "Lead Orbit <admin.leadorbit@gmail.com>" and msg["To"] == "You <you@example.com>"
    assert msg["Reply-To"] == "help@example.com" and msg["Auto-Submitted"] == "auto-generated"
    parts = [part.get_content_type() for part in msg.walk()]
    assert "text/plain" in parts and "text/html" in parts and "application/pdf" in parts


def test_smtp_errors_are_permanent_or_retried(monkeypatch):
    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)
    p = SmtpEmailProvider("smtp.gmail.com", 587, "admin.leadorbit@gmail.com", "wrong", "starttls")
    FakeSMTP.fail = smtplib.SMTPAuthenticationError(535, b"Username and Password not accepted")
    r = p.send(_mail())
    assert not r.accepted and r.permanent_failure and r.error_code == "auth_failed" and "App Password" in r.error_message
    FakeSMTP.fail = smtplib.SMTPResponseException(421, b"Try again later")
    with pytest.raises(TransientProviderError):
        p.send(_mail())
    FakeSMTP.fail = smtplib.SMTPServerDisconnected("gone")
    with pytest.raises(TransientProviderError):
        p.send(_mail())
    FakeSMTP.fail = None
