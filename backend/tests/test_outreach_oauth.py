""""Sign in with Microsoft" (Microsoft Graph: send + read replies) and "Sign in with Google" (Gmail API, send only,
replies through the inbound domain) for Outreach mailboxes.

Microsoft and Google are a fake behind httpx.MockTransport (services/outreach/oauth_api.transport); SMTP/IMAP are
replaced by FakeMail. No test opens a network connection or sends real email."""
import base64
import email
import email.policy
import json
from datetime import timedelta
from urllib.parse import parse_qs, urlparse

import httpx
import jwt
import pytest
from sqlalchemy import select

from app.core.config import settings
from app.core.database import SessionLocal
from app.models import AuditLog, Notification
from app.models.inbox import EmailThread
from app.models.outreach import OutreachEnrollment, OutreachMailbox, OutreachMessage
from app.models.prospects import ProspectCompany
from app.services.outreach import oauth_api, replies
from app.utils.time import utcnow
from tests.conftest import Api, mailbox
from tests.test_outreach import add_prospect, enroll, launch, mail, run_tick, sequence, window_now  # noqa: F401

MS_CB = "/api/v1/integrations/outreach/microsoft/oauth/callback"
G_CB = "/api/v1/integrations/outreach/google/oauth/callback"
DOMAIN = "reply.leadorbit.test"
SECRET = "inbound-secret"
FOOTER = "Acme Pvt Ltd, 12 MG Road, Pune 411001"
MS_SCOPE = "https://graph.microsoft.com/Mail.Read https://graph.microsoft.com/Mail.Send https://graph.microsoft.com/User.Read openid email offline_access"


class FakeProviders:
    """Just enough of Microsoft identity + Graph and Google OAuth + Gmail."""

    def __init__(self):
        self.n = 0
        self.codes: dict[str, tuple[str, str, str]] = {}  # code -> (provider, challenge, account)
        self.refresh: dict[str, str] = {}  # refresh token -> account
        self.access: dict[str, str] = {}  # access token -> account
        self.revoked = False
        self.consent_required = False
        self.revoke_calls: list[str] = []
        self.graph_sent: list[httpx.Request] = []
        self.gmail_sent: list[dict] = []
        self.inbox: list[dict] = []
        self.ms_scope = MS_SCOPE
        self.calls: list[str] = []

    def code(self, provider: str, url: str, account: str) -> str:
        q = parse_qs(urlparse(url).query)
        assert q["code_challenge_method"] == ["S256"]
        self.n += 1
        c = f"code-{self.n}"
        self.codes[c] = (provider, q["code_challenge"][0], account)
        return c

    def _tokens(self, account: str, scope: str, idt: dict) -> httpx.Response:
        self.n += 1
        rt = f"rt-{self.n}"
        self.refresh[rt] = account
        self.access[f"at-{self.n}"] = account
        return httpx.Response(200, json={"access_token": f"at-{self.n}", "refresh_token": rt, "expires_in": 3600,
                                         "scope": scope, "id_token": jwt.encode(idt, "k" * 32)})

    def __call__(self, req: httpx.Request) -> httpx.Response:
        url = req.url
        self.calls.append(f"{req.method} {url.host}{url.path}")
        if url.host == "login.microsoftonline.com" or url.host == "oauth2.googleapis.com":
            if url.path == "/revoke":
                self.revoke_calls.append(parse_qs(req.content.decode())["token"][0])
                return httpx.Response(200)
            form = parse_qs(req.content.decode())
            provider = "microsoft" if url.host == "login.microsoftonline.com" else "google"
            if form["grant_type"][0] == "authorization_code":
                prov, challenge, account = self.codes.pop(form["code"][0])
                assert prov == provider and oauth_api.pkce_challenge(form["code_verifier"][0]) == challenge
                if provider == "microsoft":
                    return self._tokens(account, self.ms_scope, {"email": account, "tid": "tenant-1", "oid": "o1"})
                return self._tokens(account, " ".join(oauth_api.G_SCOPES), {"email": account, "sub": "g1"})
            if self.consent_required:
                return httpx.Response(400, json={"error": "invalid_grant", "error_codes": [65001],
                                                 "error_description": "AADSTS65001: The user or administrator has "
                                                                      "not consented to use the application."})
            if self.revoked or form["refresh_token"][0] not in self.refresh:
                return httpx.Response(400, json={"error": "invalid_grant", "error_description": "revoked"})
            account = self.refresh[form["refresh_token"][0]]
            scope = self.ms_scope if provider == "microsoft" else " ".join(oauth_api.G_SCOPES)
            return self._tokens(account, scope, {"email": account})
        token = req.headers.get("authorization", "")
        assert token.startswith("Bearer at-"), token
        if url.host == "graph.microsoft.com":
            p = url.path.removeprefix("/v1.0")
            if p == "/me":
                return httpx.Response(200, json={"id": "o1", "mail": self.account_for(token), "displayName": "Sam Sales"})
            if p == "/me/mailFolders/inbox":
                return httpx.Response(200, json={"id": "inbox"})
            if p == "/me/sendMail":
                assert req.headers["content-type"] == "text/plain"
                self.graph_sent.append(req)
                return httpx.Response(202)
            if p == "/me/mailFolders/sentitems/messages":
                f = url.params.get("$filter") or ""
                mid = f.split("'")[1] if "'" in f else None
                return httpx.Response(200, json={"value": [{"internetMessageId": mid}] if mid else []})
            if p == "/me/mailFolders/inbox/messages":
                since = (url.params.get("$filter") or "").split(" ge ")[-1]
                rows = sorted((m for m in self.inbox if m["receivedDateTime"] >= since),
                              key=lambda m: m["receivedDateTime"])
                return httpx.Response(200, json={"value": rows})
        if url.host == "openidconnect.googleapis.com":
            return httpx.Response(200, json={"email": self.account_for(token), "email_verified": True, "sub": "g1"})
        if url.host == "gmail.googleapis.com" and url.path.endswith("/messages/send"):
            body = json.loads(req.content)
            self.gmail_sent.append(body)
            return httpx.Response(200, json={"id": f"m{len(self.gmail_sent)}", "threadId": body.get("threadId") or "t1"})
        raise AssertionError(f"unexpected call {req.method} {url}")

    def account_for(self, token: str) -> str:
        return self.access.get(token.removeprefix("Bearer "), "sales@acme.example")

    def mime(self, i: int = -1) -> email.message.Message:
        raw = base64.b64decode(self.graph_sent[i].content)
        return email.message_from_bytes(raw, policy=email.policy.default)

    def gmail_mime(self, i: int = -1) -> email.message.Message:
        raw = base64.urlsafe_b64decode(self.gmail_sent[i]["raw"])
        return email.message_from_bytes(raw, policy=email.policy.default)


@pytest.fixture
def fake(monkeypatch):
    f = FakeProviders()
    monkeypatch.setattr(oauth_api, "transport", httpx.MockTransport(f))
    monkeypatch.setattr(settings, "MICROSOFT_OAUTH_CLIENT_ID", "ms-client")
    monkeypatch.setattr(settings, "MICROSOFT_OAUTH_CLIENT_SECRET", "ms-secret")
    monkeypatch.setattr(settings, "MICROSOFT_OAUTH_TENANT", "common")
    monkeypatch.setattr(settings, "GOOGLE_OAUTH_CLIENT_ID", "g-client.apps.googleusercontent.com")
    monkeypatch.setattr(settings, "GOOGLE_OAUTH_CLIENT_SECRET", "g-secret")
    monkeypatch.setattr(settings, "INBOUND_EMAIL_DOMAIN", DOMAIN)
    monkeypatch.setattr(settings, "INBOUND_EMAIL_WEBHOOK_SECRET", SECRET)
    monkeypatch.setattr(settings, "INBOUND_EMAIL_SNS_TOPIC_ARN", None)
    return f


@pytest.fixture
def oa(owner, mail):  # noqa: F811
    owner.app_id = owner.app["id"]
    owner.o = f"/apps/{owner.app_id}/outreach"
    owner.mail = mail
    return owner


def start(a: Api, provider: str, mailbox_id: str | None = None) -> str:
    r = a.post(f"{a.o}/mailboxes/oauth/{provider}/start", json={"mailbox_id": mailbox_id})
    assert r.status_code == 200, r.text
    return r.json()["url"]


def callback(client, provider: str, url: str, code: str | None, **extra) -> dict:
    state = parse_qs(urlparse(url).query)["state"][0]
    r = client.get(MS_CB if provider == "microsoft" else G_CB,
                   params={"state": state, **({"code": code} if code else {}), **extra}, follow_redirects=False)
    assert r.status_code == 302, r.text
    loc = urlparse(r.headers["location"])
    assert r.headers["location"].startswith(settings.FRONTEND_URL.rstrip("/"))
    return {"path": loc.path, **{k: v[0] for k, v in parse_qs(loc.query).items()}}


def connect(a: Api, fake: FakeProviders, provider: str, account: str = "sales@acme.example") -> dict:
    url = start(a, provider)
    res = callback(a.client, provider, url, fake.code(provider, url, account))
    assert res["mailbox_oauth"] == "connected", res
    return next(m for m in a.get(f"{a.o}/mailboxes").json() if m["email"] == account)


def prospects(a: Api, sid: str, n: int = 1) -> None:
    for i in range(n):
        add_prospect(a, f"Clinic{i}", f"asha@clinic{i}.example")
    with SessionLocal() as db:
        cids = list(db.scalars(select(ProspectCompany.id).where(ProspectCompany.application_id == a.app_id)))
    assert enroll(a, sid, company_ids=cids)["added"] == n


def _expire(mailbox_id: str) -> None:
    with SessionLocal() as db:
        db.get(OutreachMailbox, mailbox_id).oauth_expires_at = utcnow() - timedelta(minutes=1)
        db.commit()


# ------------------------------------------------------------------ connect


def test_meta_shows_availability_and_start_refused_when_not_configured(oa, monkeypatch):
    monkeypatch.setattr(settings, "MICROSOFT_OAUTH_CLIENT_ID", None)
    monkeypatch.setattr(settings, "GOOGLE_OAUTH_CLIENT_ID", None)
    meta = oa.get(f"{oa.o}/meta").json()
    assert meta["oauth"]["microsoft"]["available"] is False and meta["oauth"]["google"]["available"] is False
    r = oa.post(f"{oa.o}/mailboxes/oauth/microsoft/start", json={})
    assert r.status_code == 422 and r.json()["error"]["code"] == "OAUTH_NOT_CONFIGURED"


def test_microsoft_connect_pkce_least_privilege_from_address_and_no_tokens_in_api(oa, fake):
    url = start(oa, "microsoft")
    q = parse_qs(urlparse(url).query)
    assert urlparse(url).path == "/common/oauth2/v2.0/authorize"
    assert set(q["scope"][0].split()) == {"openid", "email", "offline_access", "User.Read", "Mail.Send", "Mail.Read"}
    assert q["redirect_uri"][0].endswith(MS_CB) and q["code_challenge_method"] == ["S256"]
    res = callback(oa.client, "microsoft", url, fake.code("microsoft", url, "Sales@Acme.example"))
    assert res["mailbox_oauth"] == "connected" and res["path"] == f"/apps/{oa.app_id}/prospects"
    assert res["tab"] == "mailboxes"
    listed = oa.get(f"{oa.o}/mailboxes")
    mb = listed.json()[0]
    assert mb["email"] == "sales@acme.example" and mb["auth_type"] == "microsoft" and mb["provider"] == "outlook"
    assert mb["reply_tracking"] == "mailbox" and mb["has_password"] is False and mb["has_oauth"] is True
    assert "rt-" not in listed.text and "at-" not in listed.text and "oauth_refresh" not in listed.text
    with SessionLocal() as db:
        row = db.get(OutreachMailbox, mb["id"])
        # Encrypted at rest: the stored value decrypts to the token but isn't the token itself. (Fernet output is
        # random base64, so it can contain "rt-" by chance; compare with the whole token instead.)
        from app.core.crypto import decrypt_str

        token = decrypt_str(row.oauth_refresh_enc)
        assert token.startswith("rt-") and token not in row.oauth_refresh_enc
        assert row.oauth_tenant == "tenant-1" and row.smtp_host is None and row.password_enc is None
        assert db.scalar(select(AuditLog.id).where(AuditLog.action == "outreach_mailbox.connected"))
    t = oa.post(f"{oa.o}/mailboxes/{mb['id']}/test").json()
    assert t["ok"] is True and t["smtp"]["ok"] and t["imap"]["ok"]
    # Server settings can't be set on a signed-in mailbox (no spoofing another server or address).
    r = oa.patch(f"{oa.o}/mailboxes/{mb['id']}", json={"smtp_host": "smtp.evil.example"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "OAUTH_MAILBOX"


def test_state_is_single_use_and_bound_to_the_browser(oa, fake):
    url = start(oa, "microsoft")
    other = Api()  # another browser: no cookie
    assert callback(other.client, "microsoft", url, fake.code("microsoft", url, "a@acme.example"))[
        "mailbox_oauth"] == "invalid_state"
    url = start(oa, "microsoft")
    code = fake.code("microsoft", url, "a@acme.example")
    assert callback(oa.client, "microsoft", url, code)["mailbox_oauth"] == "connected"
    assert callback(oa.client, "microsoft", url, code)["mailbox_oauth"] == "invalid_state"  # replayed
    r = oa.client.get(MS_CB, params={"state": "forged", "code": "x"}, follow_redirects=False)
    assert r.status_code == 302 and "invalid_state" in r.headers["location"]


def test_admin_consent_is_explained(oa, fake):
    url = start(oa, "microsoft")
    res = callback(oa.client, "microsoft", url, None, error="consent_required",
                   error_description="AADSTS65001: The user or administrator has not consented")
    assert res["mailbox_oauth"] == "admin_consent"
    consent = oa.get(f"{oa.o}/meta").json()["oauth"]["microsoft"]["admin_consent_url"]
    assert consent.startswith("https://login.microsoftonline.com/organizations/adminconsent?client_id=ms-client")
    # The administrator approves through that link: Microsoft comes back without a state.
    r = oa.client.get(MS_CB, params={"admin_consent": "True", "tenant": "t1"}, follow_redirects=False)
    assert "admin_consented" in r.headers["location"]


def test_missing_permission_is_refused(oa, fake):
    fake.ms_scope = "https://graph.microsoft.com/User.Read openid"  # Mail.Send / Mail.Read unticked
    url = start(oa, "microsoft")
    assert callback(oa.client, "microsoft", url, fake.code("microsoft", url, "a@acme.example"))[
        "mailbox_oauth"] == "missing_scopes"
    assert oa.get(f"{oa.o}/mailboxes").json() == []


def test_google_requests_only_send_scope(oa, fake):
    url = start(oa, "google")
    q = parse_qs(urlparse(url).query)
    scopes = set(q["scope"][0].split())
    assert scopes == {"openid", "email", "https://www.googleapis.com/auth/gmail.send"}
    assert not scopes & set(oauth_api.G_RESTRICTED)
    assert "include_granted_scopes" not in q and q["access_type"] == ["offline"]
    assert q["redirect_uri"][0].endswith(G_CB)


def test_reconnect_must_be_the_same_account(oa, fake):
    mb = connect(oa, fake, "google")
    url = start(oa, "google", mb["id"])
    res = callback(oa.client, "google", url, fake.code("google", url, "someone@else.example"))
    assert res["mailbox_oauth"] == "wrong_account"
    url = start(oa, "google", mb["id"])
    assert callback(oa.client, "google", url, fake.code("google", url, "sales@acme.example"))[
        "mailbox_oauth"] == "reconnected"


def test_tenant_isolation(oa, fake):
    mb = connect(oa, fake, "microsoft")
    other = Api().register("mallory@example.com", "Mallory")
    other.org = other.create_org("Other")
    other.app = other.create_app(other.org["id"])
    o = f"/apps/{other.app['id']}/outreach"
    assert other.get(f"{o}/mailboxes").json() == []
    assert other.patch(f"{o}/mailboxes/{mb['id']}", json={"from_name": "x"}).status_code == 404
    assert other.post(f"{o}/mailboxes/oauth/microsoft/start", json={"mailbox_id": mb["id"]}).status_code == 422
    assert other.get(f"{oa.o}/mailboxes").status_code in (403, 404)


# ------------------------------------------------------------------ Microsoft Graph: send and replies


def test_graph_sends_our_mime_and_reads_replies(oa, fake):
    mb = connect(oa, fake, "microsoft")
    s = sequence(oa, [mb["id"]], footer=FOOTER)
    launch(oa, s["id"])
    prospects(oa, s["id"])
    now = window_now(s["id"])
    assert len(run_tick(now)) == 1
    msg = fake.mime()
    assert msg["From"].addresses[0].addr_spec == "sales@acme.example"
    assert "/public/outreach/unsubscribe/" in msg["List-Unsubscribe"]
    assert msg["List-Unsubscribe-Post"] == "List-Unsubscribe=One-Click" and msg["Message-ID"]
    assert msg.get_body(("plain",)) is not None and msg.get_body(("html",)) is not None
    assert oa.mail.sent == []  # nothing over SMTP

    # The first read only sets the starting point; then a reply to our Message-ID is handled like IMAP's.
    assert replies.poll_mailbox(SessionLocal(), mb["id"], now) == 0
    with SessionLocal() as db:
        since = db.get(OutreachMailbox, mb["id"]).poll_cursor["since"]
    fake.inbox.append({"id": "AAMk1", "internetMessageId": "<r1@clinic0.example>", "receivedDateTime": since,
                       "subject": "Re: Quick question", "from": {"emailAddress": {"address": "asha@clinic0.example",
                                                                                  "name": "Asha Rao"}},
                       "toRecipients": [{"emailAddress": {"address": "sales@acme.example"}}],
                       "body": {"contentType": "text", "content": "Yes, interested. Call me tomorrow."},
                       "internetMessageHeaders": [{"name": "In-Reply-To", "value": msg["Message-ID"]}]})
    fake.inbox.append({"id": "AAMk2", "internetMessageId": "<x@other.example>", "receivedDateTime": since,
                       "subject": "Lunch?", "from": {"emailAddress": {"address": "friend@other.example"}},
                       "body": {"contentType": "text", "content": "private"}, "internetMessageHeaders": []})
    with SessionLocal() as db:
        assert replies.poll_mailbox(db, mb["id"], now + timedelta(hours=2)) == 1
    with SessionLocal() as db:
        assert replies.poll_mailbox(db, mb["id"], now + timedelta(hours=3)) == 0  # seen already
        e = db.scalar(select(OutreachEnrollment).where(OutreachEnrollment.sequence_id == s["id"]))
        assert e.status == "replied" and e.reply_class == "interested" and e.contact_id
        t = db.scalar(select(EmailThread).where(EmailThread.outreach_mailbox_id == mb["id"]))
        assert t is not None
    # Answering from the inbox goes out through Graph too.
    before = len(fake.graph_sent)
    r = oa.post(f"/apps/{oa.app_id}/chat/inbox/email/{t.id}/messages", json={"body": "Great, talk tomorrow."})
    assert r.status_code == 201, r.text
    assert len(fake.graph_sent) == before + 1 and fake.mime()["In-Reply-To"]


def test_revoked_grant_pauses_the_mailbox_and_tells_the_owner_once(oa, fake):
    mb = connect(oa, fake, "microsoft")
    s = sequence(oa, [mb["id"]], footer=FOOTER)
    launch(oa, s["id"])
    prospects(oa, s["id"], 2)
    now = window_now(s["id"])
    _expire(mb["id"])
    fake.revoked = True
    run_tick(now)
    run_tick(now + timedelta(minutes=40))
    assert fake.graph_sent == []
    listed = oa.get(f"{oa.o}/mailboxes").json()[0]
    assert listed["status"] == "error" and listed["needs_reconnect"] is True
    assert "Reconnect your Microsoft mailbox" in listed["last_error"]
    with SessionLocal() as db:
        notes = list(db.scalars(select(Notification).where(Notification.type == "outreach_mailbox_paused")))
        assert len(notes) == 1
        assert db.scalar(select(OutreachMessage.id).where(OutreachMessage.sequence_id == s["id"])) is None
    # Resuming without reconnecting is refused; reconnecting brings it back.
    r = oa.patch(f"{oa.o}/mailboxes/{mb['id']}", json={"status": "active"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "RECONNECT_REQUIRED"
    fake.revoked = False
    url = start(oa, "microsoft", mb["id"])
    assert callback(oa.client, "microsoft", url, fake.code("microsoft", url, "sales@acme.example"))[
        "mailbox_oauth"] == "reconnected"
    assert oa.get(f"{oa.o}/mailboxes").json()[0]["status"] == "active"


def test_consent_withdrawn_by_the_organisation(oa, fake):
    mb = connect(oa, fake, "microsoft")
    _expire(mb["id"])
    fake.consent_required = True
    t = oa.post(f"{oa.o}/mailboxes/{mb['id']}/test").json()
    assert t["ok"] is False and "administrator" in t["smtp"]["error"]
    assert oa.get(f"{oa.o}/mailboxes").json()[0]["status"] == "error"


# ------------------------------------------------------------------ Gmail: send only, replies through inbound


def _inbound(raw: str) -> httpx.Response:
    return Api().client.post("/api/v1/webhooks/email/inbound", content=json.dumps({"raw": raw}),
                             headers={"Content-Type": "application/json", "X-Inbound-Secret": SECRET})


def test_gmail_sends_with_reply_to_and_inbound_reply_runs_the_outreach_flow(oa, fake):
    mb = connect(oa, fake, "google")
    assert mb["auth_type"] == "google" and mb["reply_tracking"] == "inbound" and mb["forward_replies"] is True
    t = oa.post(f"{oa.o}/mailboxes/{mb['id']}/test").json()
    assert t["ok"] is True
    s = sequence(oa, [mb["id"]], footer=FOOTER)
    launch(oa, s["id"])
    prospects(oa, s["id"])
    now = window_now(s["id"])
    assert len(run_tick(now)) == 1
    msg = fake.gmail_mime()
    reply_to = msg["Reply-To"].addresses[0].addr_spec
    assert reply_to.startswith("r+") and reply_to.endswith(f"@{DOMAIN}")
    assert msg["From"].addresses[0].addr_spec == "sales@acme.example"
    assert f"mailto:{reply_to}" in msg["List-Unsubscribe"]
    assert "gmail.googleapis.com/gmail/v1/users/me/messages/send" in " ".join(fake.calls)

    raw = (f"From: Asha Rao <asha@clinic0.example>\r\nTo: {reply_to}\r\nSubject: Re: {msg['Subject']}\r\n"
           f"Message-ID: <rep1@clinic0.example>\r\nIn-Reply-To: {msg['Message-ID']}\r\n\r\n"
           "Sounds good, interested. Send details.\r\n")
    assert _inbound(raw).status_code == 200
    with SessionLocal() as db:
        e = db.scalar(select(OutreachEnrollment).where(OutreachEnrollment.sequence_id == s["id"]))
        assert e.status == "replied" and e.reply_class == "interested" and e.contact_id
        assert db.scalar(select(EmailThread).where(EmailThread.outreach_mailbox_id == mb["id"])) is not None
    copies = mailbox("sales@acme.example")
    assert len(copies) == 1 and copies[0]["reply_to"] == "asha@clinic0.example"
    assert copies[0]["subject"].startswith("Reply from Asha Rao:")
    # The follow-up never goes out.
    assert run_tick(now + timedelta(days=4)) == []


def test_unsubscribe_reply_through_inbound_goes_on_do_not_contact(oa, fake):
    mb = connect(oa, fake, "google")
    oa.patch(f"{oa.o}/mailboxes/{mb['id']}", json={"forward_replies": False})
    s = sequence(oa, [mb["id"]], footer=FOOTER)
    launch(oa, s["id"])
    prospects(oa, s["id"])
    run_tick(window_now(s["id"]))
    reply_to = fake.gmail_mime()["Reply-To"].addresses[0].addr_spec
    raw = (f"From: asha@clinic0.example\r\nTo: {reply_to}\r\nSubject: unsubscribe\r\nMessage-ID: <u1@x>\r\n\r\n"
           "Please remove me, unsubscribe.\r\n")
    assert _inbound(raw).status_code == 200
    with SessionLocal() as db:
        e = db.scalar(select(OutreachEnrollment).where(OutreachEnrollment.sequence_id == s["id"]))
        assert e.status == "unsubscribed"
    assert mailbox("sales@acme.example") == []  # forwarding turned off


def test_gmail_needs_the_inbound_domain(oa, fake, monkeypatch):
    mb = connect(oa, fake, "google")
    monkeypatch.setattr(settings, "INBOUND_EMAIL_DOMAIN", "")
    assert oa.get(f"{oa.o}/mailboxes").json()[0]["reply_tracking"] == "missing"
    s = sequence(oa, [mb["id"]], footer=FOOTER)
    r = oa.post(f"{oa.o}/sequences/{s['id']}/launch", json={"acknowledge": True})
    assert r.status_code == 422 and r.json()["error"]["code"] == "NO_INBOUND"
    assert "inbound email domain" in r.json()["error"]["message"]


def test_disconnect_revokes_at_google(oa, fake):
    mb = connect(oa, fake, "google")
    assert oa.delete(f"{oa.o}/mailboxes/{mb['id']}").status_code == 204
    assert len(fake.revoke_calls) == 1 and fake.revoke_calls[0].startswith("rt-")
    with SessionLocal() as db:
        assert db.scalar(select(AuditLog.id).where(AuditLog.action == "outreach_mailbox.disconnected"))
