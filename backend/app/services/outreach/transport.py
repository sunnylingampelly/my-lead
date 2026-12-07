"""The only place Outreach touches the network: SMTP (send, login check) and IMAP (login check, new messages) on the
customer's own mailbox, with the standard library. Tests monkeypatch these functions, so no test ever opens a real
connection or sends real email.

Errors become TransportError(kind, detail), where kind is one of:
  auth            wrong username / password
  app_password    the provider wants an app password (Gmail "Application-specific password required")
  auth_disabled   SMTP AUTH is switched off for the mailbox (Microsoft 365 "SmtpClientAuthentication is disabled")
  imap_disabled   IMAP access is switched off for the mailbox
  connect         host unreachable, wrong port or timed out
  tls             the TLS handshake failed (often SSL on a STARTTLS port or the other way round)
  blocked         the host is not on the public internet
  rejected        the recipient was refused (a hard bounce at send time)
  sender          the From address was refused (not this mailbox's address)
  other           anything else
"""
import email.utils
import imaplib
import ipaddress
import re
import smtplib
import socket
import ssl
from dataclasses import dataclass, field
from email.message import EmailMessage

from app.core.config import settings

SMTP_PORTS = (465, 587, 25, 2525)
IMAP_PORTS = (993, 143)
MAX_FETCH_BYTES = 1_000_000


@dataclass
class MailboxConfig:
    email: str
    username: str
    password: str
    smtp_host: str
    smtp_port: int
    smtp_security: str  # ssl|starttls
    imap_host: str
    imap_port: int
    imap_security: str  # ssl|starttls


class TransportError(Exception):
    def __init__(self, kind: str, detail: str = "", stage: str = "login"):
        super().__init__(f"{kind}: {detail}")
        self.kind = kind
        self.detail = (detail or "")[:400]
        # "login": nothing was handed to the server (safe to try again later); "send": it failed while sending
        self.stage = stage


@dataclass
class FetchResult:
    uidvalidity: int
    last_uid: int
    messages: list[tuple[int, bytes]] = field(default_factory=list)  # (uid, raw RFC 822 bytes)


def _timeout() -> float:
    return float(settings.OUTREACH_NETWORK_TIMEOUT_SECONDS)


def _check_host(host: str) -> None:
    """Mail servers must be on the public internet (no internal addresses through a customer's settings)."""
    try:
        infos = socket.getaddrinfo(host, None)
    except (socket.gaierror, UnicodeError) as exc:
        raise TransportError("connect", f"Can't find the server {host}") from exc
    for info in infos:
        ip = ipaddress.ip_address(info[4][0].split("%")[0])
        if (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved
                or ip.is_unspecified):
            raise TransportError("blocked", f"{host} isn't on the public internet")


def _text(value) -> str:
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    if isinstance(value, (list, tuple)):
        return " ".join(_text(v) for v in value)
    return str(value or "")


def _auth_kind(text: str) -> str:
    low = text.lower()
    if "smtpclientauthentication is disabled" in low or "5.7.139" in low or "basic authentication is disabled" in low:
        return "auth_disabled"
    if "application-specific password" in low or "app password" in low or "5.7.9" in low:
        return "app_password"
    if "imap access is disabled" in low or "imap is disabled" in low or "imap not enabled" in low:
        return "imap_disabled"
    return "auth"


# ------------------------------------------------------------------ SMTP


def _smtp(cfg: MailboxConfig) -> smtplib.SMTP:
    _check_host(cfg.smtp_host)
    ctx = ssl.create_default_context()
    try:
        if cfg.smtp_security == "ssl":
            s: smtplib.SMTP = smtplib.SMTP_SSL(cfg.smtp_host, cfg.smtp_port, timeout=_timeout(), context=ctx)
        else:
            s = smtplib.SMTP(cfg.smtp_host, cfg.smtp_port, timeout=_timeout())
            s.ehlo()
            s.starttls(context=ctx)
            s.ehlo()
    except ssl.SSLError as exc:
        raise TransportError("tls", str(exc)) from exc
    except smtplib.SMTPNotSupportedError as exc:
        raise TransportError("tls", "The server doesn't offer STARTTLS on this port") from exc
    except (OSError, smtplib.SMTPException) as exc:
        raise TransportError("connect", f"{type(exc).__name__}: {exc}") from exc
    try:
        s.login(cfg.username, cfg.password)
    except smtplib.SMTPAuthenticationError as exc:
        _quit(s)
        raise TransportError(_auth_kind(_text(exc.smtp_error)), _text(exc.smtp_error)) from exc
    except smtplib.SMTPNotSupportedError as exc:
        _quit(s)
        raise TransportError("auth_disabled", "The server doesn't accept SMTP AUTH") from exc
    except (OSError, smtplib.SMTPException) as exc:
        _quit(s)
        raise TransportError("connect", f"{type(exc).__name__}: {exc}") from exc
    return s


def _quit(s: smtplib.SMTP) -> None:
    try:
        s.quit()
    except Exception:  # noqa: BLE001, S110 - closing a connection that may already be gone
        pass


def smtp_check(cfg: MailboxConfig) -> None:
    """Connect and log in over SMTP. Raises TransportError."""
    _quit(_smtp(cfg))


def send(cfg: MailboxConfig, msg: EmailMessage) -> None:
    """Send one message through the mailbox. Raises TransportError (kind "rejected" for a refused recipient)."""
    s = _smtp(cfg)
    try:
        s.send_message(msg)
    except smtplib.SMTPRecipientsRefused as exc:
        detail = "; ".join(f"{k}: {v[0]} {_text(v[1])}" for k, v in exc.recipients.items())
        raise TransportError("rejected", detail, "send") from exc
    except smtplib.SMTPSenderRefused as exc:
        raise TransportError("sender", _text(exc.smtp_error), "send") from exc
    except smtplib.SMTPDataError as exc:
        raise TransportError("rejected" if 500 <= exc.smtp_code < 600 else "other", _text(exc.smtp_error), "send") from exc
    except (OSError, smtplib.SMTPException) as exc:
        raise TransportError("connect", f"{type(exc).__name__}: {exc}", "send") from exc
    finally:
        _quit(s)


def make_message_id(domain: str) -> str:
    return email.utils.make_msgid(domain=(domain or "mail.local").strip().lower()[:200])


# ------------------------------------------------------------------ IMAP


def _imap(cfg: MailboxConfig) -> imaplib.IMAP4:
    _check_host(cfg.imap_host)
    ctx = ssl.create_default_context()
    try:
        if cfg.imap_security == "ssl":
            m: imaplib.IMAP4 = imaplib.IMAP4_SSL(cfg.imap_host, cfg.imap_port, ssl_context=ctx, timeout=_timeout())
        else:
            m = imaplib.IMAP4(cfg.imap_host, cfg.imap_port, timeout=_timeout())
            m.starttls(ssl_context=ctx)
    except ssl.SSLError as exc:
        raise TransportError("tls", str(exc)) from exc
    except (OSError, imaplib.IMAP4.error) as exc:
        raise TransportError("connect", f"{type(exc).__name__}: {exc}") from exc
    try:
        m.login(cfg.username, cfg.password)
    except imaplib.IMAP4.error as exc:
        _logout(m)
        raise TransportError(_auth_kind(str(exc)), str(exc)) from exc
    except OSError as exc:
        _logout(m)
        raise TransportError("connect", f"{type(exc).__name__}: {exc}") from exc
    return m


def _logout(m: imaplib.IMAP4) -> None:
    try:
        m.logout()
    except Exception:  # noqa: BLE001, S110 - closing a connection that may already be gone
        pass


def imap_check(cfg: MailboxConfig) -> None:
    """Connect, log in and open INBOX over IMAP. Raises TransportError."""
    m = _imap(cfg)
    try:
        typ, _ = m.select("INBOX", readonly=True)
        if typ != "OK":
            raise TransportError("other", "Couldn't open INBOX")
    except imaplib.IMAP4.error as exc:
        raise TransportError("other", str(exc)) from exc
    finally:
        _logout(m)


_STATUS_RE = re.compile(r"UIDVALIDITY (\d+)|UIDNEXT (\d+)")


def fetch_new(cfg: MailboxConfig, uidvalidity: int | None, last_uid: int | None, limit: int = 100) -> FetchResult:
    """Messages in INBOX after `last_uid` (read-only: nothing is marked as read). The first time, or when the
    mailbox's UIDVALIDITY changed, only sets the starting point: older mail is never read."""
    m = _imap(cfg)
    try:
        typ, data = m.status("INBOX", "(UIDVALIDITY UIDNEXT)")
        if typ != "OK":
            raise TransportError("other", "Couldn't read INBOX status")
        found = {"v": None, "n": None}
        for a, b in _STATUS_RE.findall(_text(data)):
            if a:
                found["v"] = int(a)
            if b:
                found["n"] = int(b)
        validity, uidnext = found["v"] or 0, found["n"] or 1
        if last_uid is None or uidvalidity != validity:
            return FetchResult(validity, max(0, uidnext - 1), [])
        if uidnext - 1 <= last_uid:
            return FetchResult(validity, last_uid, [])
        m.select("INBOX", readonly=True)
        typ, data = m.uid("search", None, f"UID {last_uid + 1}:*")
        uids = sorted(int(u) for u in _text(data).split() if u.isdigit() and int(u) > last_uid)[:limit]
        out: list[tuple[int, bytes]] = []
        for uid in uids:
            typ, parts = m.uid("fetch", str(uid), f"(BODY.PEEK[]<0.{MAX_FETCH_BYTES}>)")
            raw = next((p[1] for p in parts or [] if isinstance(p, tuple) and len(p) > 1), None)
            if typ == "OK" and isinstance(raw, bytes):
                out.append((uid, raw))
        return FetchResult(validity, uids[-1] if uids else last_uid, out)
    except imaplib.IMAP4.error as exc:
        raise TransportError("other", str(exc)) from exc
    except OSError as exc:
        raise TransportError("connect", f"{type(exc).__name__}: {exc}") from exc
    finally:
        _logout(m)
