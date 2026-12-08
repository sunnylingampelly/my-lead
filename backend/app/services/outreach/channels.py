"""One interface for every kind of Outreach mailbox: send a message, test the connection, read new mail.

* password: SMTP to send, IMAP to read (transport.py)
* microsoft: Microsoft Graph: sendMail with our MIME message, inbox polling (oauth_api.py)
* google: the Gmail API, send only (gmail.send). Lead Orbit can't read the Gmail inbox: every email carries a
  Reply-To on the platform's inbound email domain, so replies come back through the inbound webhooks
  (inbox/inbound.py -> replies.process_inbound). Bounces go to the Gmail inbox, where Lead Orbit can't see them.

Errors are always transport.TransportError (OAuth errors are translated), so the sender's retry / pause rules apply
to every kind of mailbox. A revoked grant raises TransportError("revoked") after the mailbox was paused.
"""
import hashlib
from dataclasses import dataclass
from datetime import timedelta
from email.message import EmailMessage

from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.outreach import OutreachMailbox
from app.services.inbox.parsing import Parsed, from_generic, from_mime
from app.services.outreach import oauth, oauth_api, transport
from app.services.outreach.oauth_api import OAuthError
from app.services.outreach.presets import explain
from app.utils.time import utcnow


@dataclass
class SendResult:
    message_id: str | None = None  # the Message-ID recipients see, when the provider told us it differs
    thread_id: str | None = None  # Gmail thread


@dataclass
class Incoming:
    uid_key: str
    parsed: Parsed


def inbound_ready() -> bool:
    return bool((settings.INBOUND_EMAIL_DOMAIN or "").strip())


def reads_replies(mb: OutreachMailbox) -> bool:
    """Whether Lead Orbit reads this mailbox (else replies come through the inbound domain)."""
    return mb.auth_type in ("password", "microsoft")


def _translate(db: Session, mb: OutreachMailbox, fn, *args, **kwargs):
    try:
        return oauth.call(db, mb, fn, *args, **kwargs)
    except oauth.MailboxRevoked as exc:
        raise transport.TransportError(exc.kind, mb.last_error or "Access was revoked") from exc
    except OAuthError as exc:
        kind = "auth" if exc.kind == "expired_token" else exc.kind
        raise transport.TransportError(kind, exc.detail, exc.stage) from exc


# ------------------------------------------------------------------ send


def send(db: Session, mb: OutreachMailbox, msg: EmailMessage, thread_id: str | None = None) -> SendResult:
    """Send one message from the mailbox. Raises transport.TransportError."""
    if mb.auth_type == "password":
        from app.services.outreach.service import config

        transport.send(config(mb), msg)
        return SendResult()
    mime = msg.as_bytes()
    if mb.auth_type == "microsoft":
        _translate(db, mb, oauth_api.graph_send_mime, mime)
        our = str(msg["Message-ID"] or "")
        try:  # best effort: if Exchange gave the message another Message-ID, thread follow-ups on that one
            real = oauth.call(db, mb, oauth_api.graph_sent_message_id, our, str(msg["To"] or ""),
                              str(msg["Subject"] or ""))
        except (OAuthError, oauth.MailboxRevoked):
            real = None
        return SendResult(message_id=real if real and real != our else None)
    if mb.auth_type == "google":
        r = _translate(db, mb, oauth_api.gmail_send_raw, mime, thread_id)
        return SendResult(thread_id=str(r.get("threadId") or "") or None)
    raise transport.TransportError("other", f"Unknown mailbox type {mb.auth_type}")


# ------------------------------------------------------------------ test


def _ok() -> dict:
    return {"ok": True, "kind": None, "error": None, "detail": None}


def _fail(kind: str, provider: str, proto: str, detail: str | None, mb: OutreachMailbox | None = None) -> dict:
    return {"ok": False, "kind": kind, "error": explain(kind, provider, proto, auth_type=mb.auth_type if mb else None),
            "detail": detail or None}


def test(db: Session, mb: OutreachMailbox) -> dict:
    """{"ok", "smtp": sending, "imap": reading replies}, each {"ok", "kind", "error", "detail"}."""
    if mb.auth_type == "password":
        from app.services.outreach.service import config, run_test

        return run_test(config(mb), mb.provider)
    out: dict = {}
    try:
        if mb.auth_type == "microsoft":
            me = oauth.call(db, mb, oauth_api.graph_me)
            account = str(me.get("mail") or me.get("userPrincipalName") or "").lower()
        else:
            info = oauth.call(db, mb, oauth_api.google_userinfo)
            account = str(info.get("email") or "").lower()
    except oauth.MailboxRevoked as exc:
        f = _fail(exc.kind, mb.provider, "smtp", mb.last_error, mb)
        return {"ok": False, "smtp": f, "imap": f if mb.auth_type == "microsoft" else _inbound_status(mb)}
    except OAuthError as exc:
        f = _fail(exc.kind, mb.provider, "smtp", exc.detail, mb)
        return {"ok": False, "smtp": f, "imap": f if mb.auth_type == "microsoft" else _inbound_status(mb)}
    granted = set((mb.oauth_scopes or "").split())
    if account and account != mb.email:
        out["smtp"] = _fail("sender", mb.provider, "smtp", f"Signed in as {account}", mb)
    elif mb.auth_type == "microsoft" and "mail.send" not in granted or (
            mb.auth_type == "google" and oauth_api.GMAIL_SEND not in granted):
        out["smtp"] = _fail("scope", mb.provider, "smtp", None, mb)
    else:
        out["smtp"] = _ok()
    if mb.auth_type == "microsoft":
        try:
            oauth.call(db, mb, oauth_api.graph_inbox_check)
            out["imap"] = _ok()
        except (OAuthError, oauth.MailboxRevoked) as exc:
            kind = exc.kind
            out["imap"] = _fail(kind, mb.provider, "imap", getattr(exc, "detail", None), mb)
    else:
        out["imap"] = _inbound_status(mb)
    out["ok"] = out["smtp"]["ok"] and out["imap"]["ok"]
    return out


def _inbound_status(mb: OutreachMailbox) -> dict:
    if inbound_ready():
        return _ok()
    return {"ok": False, "kind": "no_inbound", "error": explain("no_inbound", mb.provider, "imap",
                                                                auth_type="google"), "detail": None}


# ------------------------------------------------------------------ read


def fetch(db: Session, mb: OutreachMailbox, now=None) -> tuple[list[Incoming], dict]:
    """(new mail in the mailbox's inbox since the last read, the new watermark as mailbox fields to set once they
    are processed). The first read only sets the starting point. Raises transport.TransportError."""
    now = now or utcnow()
    if mb.auth_type == "password":
        from app.services.outreach.service import config

        res = transport.fetch_new(config(mb), mb.imap_uidvalidity, mb.imap_last_uid)
        return ([Incoming(f"{res.uidvalidity}:{uid}", from_mime(raw)) for uid, raw in res.messages],
                {"imap_uidvalidity": res.uidvalidity, "imap_last_uid": res.last_uid})
    if mb.auth_type != "microsoft":
        return [], {}  # Gmail send-only: replies arrive through the inbound domain
    cur = mb.poll_cursor or {}
    since = cur.get("since")
    if not since:
        return [], {"poll_cursor": {"since": _iso(now - timedelta(seconds=5)), "ids": []}}
    seen = set(cur.get("ids") or [])
    rows = _translate(db, mb, oauth_api.graph_inbox_since, since, settings.OUTREACH_GRAPH_POLL_LIMIT)
    out: list[Incoming] = []
    last = since
    last_ids: set[str] = set(seen)
    for m in rows:
        gid = str(m.get("id") or "")
        received = str(m.get("receivedDateTime") or since)
        if received != last:
            last, last_ids = received, set()
        last_ids.add(gid)
        if not gid or gid in seen:
            continue
        out.append(Incoming("g:" + hashlib.sha256(gid.encode()).hexdigest()[:40], graph_parsed(m)))
    return out, {"poll_cursor": {"since": last, "ids": sorted(last_ids)[-200:]}}


def _iso(dt) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _addr(x: dict | None) -> tuple[str, str]:
    e = (x or {}).get("emailAddress") or {}
    return str(e.get("address") or ""), str(e.get("name") or "")


def graph_parsed(m: dict) -> Parsed:
    """A Graph message (with internetMessageHeaders and a text body) as the inbound parser's shape."""
    addr, name = _addr(m.get("from"))
    body = m.get("body") or {}
    content = str(body.get("content") or "")
    is_html = str(body.get("contentType") or "").lower() == "html"
    return from_generic({
        "from": addr, "from_name": name,
        "to": [_addr(x)[0] for x in m.get("toRecipients") or []],
        "cc": [_addr(x)[0] for x in m.get("ccRecipients") or []],
        "subject": m.get("subject") or "", "text": "" if is_html else content, "html": content if is_html else "",
        "headers": [h for h in m.get("internetMessageHeaders") or [] if isinstance(h, dict)],
        "message_id": m.get("internetMessageId") or "",
    })
