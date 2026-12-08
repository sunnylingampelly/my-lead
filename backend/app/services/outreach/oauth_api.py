"""The only place OAuth mailboxes touch the network: Microsoft identity platform + Microsoft Graph, and Google OAuth +
the Gmail API, over plain HTTPS (httpx; no SDKs). Tests install an httpx.MockTransport in `transport`, so nothing
here reaches the network from the suite.

Microsoft (learn.microsoft.com/entra/identity-platform/v2-oauth2-auth-code-flow, learn.microsoft.com/graph):
* authorize / token: https://login.microsoftonline.com/{tenant}/oauth2/v2.0/{authorize,token} (PKCE S256; the
  refresh token is rotated on every refresh: always keep the newest)
* scopes (delegated, least privilege): openid email offline_access User.Read Mail.Send Mail.Read. Mail.Read is
  needed to see replies and bounces (Mail.ReadBasic has no body or headers); Mail.ReadWrite is never requested.
* send: POST /v1.0/me/sendMail with the whole MIME message base64-encoded and Content-Type: text/plain, so our own
  headers (List-Unsubscribe, List-Unsubscribe-Post, Message-ID, In-Reply-To, References) go out as built; a copy is
  saved to Sent Items. 202 Accepted.
* read: GET /v1.0/me/mailFolders/inbox/messages ($filter on receivedDateTime, internetMessageHeaders selected)
* admin consent: https://login.microsoftonline.com/organizations/adminconsent?client_id=... (one approval for a whole
  organisation whose policy blocks user consent: AADSTS65001 / AADSTS90094 "Need admin approval")

Google (developers.google.com/identity/protocols/oauth2/web-server, developers.google.com/gmail/api):
* the same OAuth client as Google Calendar; scopes openid email + https://www.googleapis.com/auth/gmail.send
  (sensitive). Never gmail.readonly / gmail.modify / gmail.metadata / https://mail.google.com/ (restricted:
  they need a paid security assessment). No include_granted_scopes: a mailbox grant never carries Calendar scopes.
* send: POST https://gmail.googleapis.com/gmail/v1/users/me/messages/send {"raw": base64url MIME, "threadId"?}
* who: GET https://openidconnect.googleapis.com/v1/userinfo (openid email; users.getProfile would need a read
  scope)
* revoke: https://oauth2.googleapis.com/revoke

Errors are OAuthError(kind, detail, stage) with the kinds of transport.TransportError plus:
  revoked   the grant was revoked or expired (invalid_grant): reconnect
  consent   the organisation requires an administrator to approve the app
  scope     a needed permission wasn't granted
  limit     the provider's sending limit / throttling: try later
"""
import base64
import hashlib
from urllib.parse import urlencode

import httpx

from app.core.config import settings

MS_LOGIN = "https://login.microsoftonline.com"
GRAPH = "https://graph.microsoft.com/v1.0"
GRAPH_PREFIX = "https://graph.microsoft.com/"
MS_SCOPES = ("openid", "email", "offline_access", "User.Read", "Mail.Send", "Mail.Read")
MS_REQUIRED = ("mail.send", "mail.read", "user.read")

G_AUTHORIZE = "https://accounts.google.com/o/oauth2/v2/auth"
G_TOKEN = "https://oauth2.googleapis.com/token"
G_REVOKE = "https://oauth2.googleapis.com/revoke"
G_USERINFO = "https://openidconnect.googleapis.com/v1/userinfo"
GMAIL = "https://gmail.googleapis.com/gmail/v1/users/me"
GMAIL_SEND = "https://www.googleapis.com/auth/gmail.send"
G_SCOPES = ("openid", "email", GMAIL_SEND)
# Restricted Gmail scopes: never requested (a test asserts it).
G_RESTRICTED = ("https://mail.google.com/", "https://www.googleapis.com/auth/gmail.readonly",
                "https://www.googleapis.com/auth/gmail.modify", "https://www.googleapis.com/auth/gmail.metadata",
                "https://www.googleapis.com/auth/gmail.insert", "https://www.googleapis.com/auth/gmail.compose")

ADMIN_CONSENT_CODES = ("AADSTS65001", "AADSTS90094", "AADSTS90008", "AADSTS65004", "AADSTS900941")

transport: httpx.BaseTransport | None = None  # tests install httpx.MockTransport here


class OAuthError(Exception):
    def __init__(self, kind: str, detail: str = "", stage: str = "login", status: int = 0):
        super().__init__(f"{kind}: {detail}")
        self.kind = kind
        self.detail = (detail or "")[:400]
        self.stage = stage  # "login": nothing was handed over (safe to retry); "send": it may have gone out
        self.status = status


def microsoft_configured() -> bool:
    return bool(settings.MICROSOFT_OAUTH_CLIENT_ID and settings.MICROSOFT_OAUTH_CLIENT_SECRET)


def google_configured() -> bool:
    return bool(settings.GOOGLE_OAUTH_CLIENT_ID and settings.GOOGLE_OAUTH_CLIENT_SECRET)


def configured(provider: str) -> bool:
    return microsoft_configured() if provider == "microsoft" else google_configured() if provider == "google" else False


def redirect_uri(provider: str) -> str:
    return (f"{settings.BACKEND_PUBLIC_URL.rstrip('/')}{settings.API_V1_PREFIX}"
            f"/integrations/outreach/{provider}/oauth/callback")


def pkce_challenge(verifier: str) -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()


def _tenant() -> str:
    return (settings.MICROSOFT_OAUTH_TENANT or "common").strip() or "common"


def admin_consent_url() -> str | None:
    if not microsoft_configured():
        return None
    tenant = _tenant() if _tenant() not in ("common", "consumers") else "organizations"
    return f"{MS_LOGIN}/{tenant}/adminconsent?" + urlencode({"client_id": settings.MICROSOFT_OAUTH_CLIENT_ID,
                                                              "redirect_uri": redirect_uri("microsoft")})


def authorize_url(provider: str, state: str, code_verifier: str, login_hint: str | None = None) -> str:
    if provider == "microsoft":
        q = {"client_id": settings.MICROSOFT_OAUTH_CLIENT_ID, "response_type": "code",
             "redirect_uri": redirect_uri("microsoft"), "response_mode": "query", "scope": " ".join(MS_SCOPES),
             "state": state, "code_challenge": pkce_challenge(code_verifier), "code_challenge_method": "S256",
             "prompt": "select_account"}
        if login_hint:
            q["login_hint"] = login_hint
        return f"{MS_LOGIN}/{_tenant()}/oauth2/v2.0/authorize?" + urlencode(q)
    q = {"client_id": settings.GOOGLE_OAUTH_CLIENT_ID, "redirect_uri": redirect_uri("google"), "response_type": "code",
         "scope": " ".join(G_SCOPES), "access_type": "offline", "prompt": "consent", "state": state,
         "code_challenge": pkce_challenge(code_verifier), "code_challenge_method": "S256"}
    if login_hint:
        q["login_hint"] = login_hint
    return G_AUTHORIZE + "?" + urlencode(q)


# ------------------------------------------------------------------ HTTP


def _client() -> httpx.Client:
    t = settings.OUTREACH_OAUTH_TIMEOUT_SECONDS
    return httpx.Client(timeout=httpx.Timeout(t, connect=min(t, 8.0)), transport=transport)


def _data(r: httpx.Response) -> dict:
    if r.status_code == 204 or not r.content:
        return {}
    try:
        d = r.json()
    except ValueError:
        return {}
    return d if isinstance(d, dict) else {}


def _token_error(provider: str, r: httpx.Response) -> OAuthError:
    d = _data(r)
    err = str(d.get("error") or "")
    desc = str(d.get("error_description") or "")[:300]
    codes = " ".join(str(c) for c in d.get("error_codes") or [])
    text = f"{err}: {desc} {codes}".strip()
    if provider == "microsoft" and any(c in desc or c in codes for c in ADMIN_CONSENT_CODES):
        return OAuthError("consent", text, status=r.status_code)
    if err == "invalid_grant" or err == "interaction_required":
        return OAuthError("revoked", text, status=r.status_code)
    if r.status_code >= 500 or r.status_code == 429:
        return OAuthError("connect", text or f"HTTP {r.status_code}", status=r.status_code)
    return OAuthError("other", text or f"HTTP {r.status_code}", status=r.status_code)


def _token(provider: str, form: dict) -> dict:
    url = f"{MS_LOGIN}/{_tenant()}/oauth2/v2.0/token" if provider == "microsoft" else G_TOKEN
    try:
        with _client() as c:
            r = c.post(url, data=form)
    except httpx.HTTPError as exc:
        raise OAuthError("connect", f"{type(exc).__name__}: {str(exc)[:150]}") from exc
    if r.status_code >= 400:
        raise _token_error(provider, r)
    d = _data(r)
    if not d.get("access_token"):
        raise OAuthError("other", "No access token in the answer")
    return d


def exchange_code(provider: str, code: str, code_verifier: str) -> dict:
    if provider == "microsoft":
        return _token("microsoft", {
            "client_id": settings.MICROSOFT_OAUTH_CLIENT_ID, "client_secret": settings.MICROSOFT_OAUTH_CLIENT_SECRET,
            "grant_type": "authorization_code", "code": code, "redirect_uri": redirect_uri("microsoft"),
            "code_verifier": code_verifier, "scope": " ".join(MS_SCOPES)})
    return _token("google", {
        "client_id": settings.GOOGLE_OAUTH_CLIENT_ID, "client_secret": settings.GOOGLE_OAUTH_CLIENT_SECRET,
        "grant_type": "authorization_code", "code": code, "redirect_uri": redirect_uri("google"),
        "code_verifier": code_verifier})


def refresh(provider: str, refresh_token: str) -> dict:
    if provider == "microsoft":
        return _token("microsoft", {
            "client_id": settings.MICROSOFT_OAUTH_CLIENT_ID, "client_secret": settings.MICROSOFT_OAUTH_CLIENT_SECRET,
            "grant_type": "refresh_token", "refresh_token": refresh_token, "scope": " ".join(MS_SCOPES)})
    return _token("google", {
        "client_id": settings.GOOGLE_OAUTH_CLIENT_ID, "client_secret": settings.GOOGLE_OAUTH_CLIENT_SECRET,
        "grant_type": "refresh_token", "refresh_token": refresh_token})


def revoke_google(token: str) -> None:
    """Best effort; 400 means it was already revoked or expired."""
    try:
        with _client() as c:
            r = c.post(G_REVOKE, data={"token": token})
    except httpx.HTTPError as exc:
        raise OAuthError("connect", f"{type(exc).__name__}: {str(exc)[:150]}") from exc
    if r.status_code >= 400 and r.status_code != 400:
        raise OAuthError("other", f"HTTP {r.status_code}", status=r.status_code)


def norm_scopes(raw: str | None) -> set[str]:
    """Granted scopes, lower-case, Graph's resource prefix removed ("https://graph.microsoft.com/Mail.Send")."""
    out = set()
    for s in (raw or "").split():
        s = s.strip()
        if s.lower().startswith(GRAPH_PREFIX):
            s = s[len(GRAPH_PREFIX):]
        out.add(s.lower() if not s.startswith("https://") else s)
    return out


# ------------------------------------------------------------------ API calls


def _api_error(provider: str, r: httpx.Response, stage: str) -> OAuthError:
    d = _data(r)
    err = d.get("error")
    if isinstance(err, dict):
        code = str(err.get("code") or err.get("status") or "")
        msg = str(err.get("message") or "")
        reasons = [str(e.get("reason")) for e in err.get("errors") or [] if isinstance(e, dict)]
        code = " ".join([code, *reasons]).strip()
    else:
        code, msg = str(err or ""), str(d.get("error_description") or "")
    text = f"{code}: {msg}".strip(": ")[:300] or f"HTTP {r.status_code}"
    low = f"{code} {msg}".lower()
    if r.status_code == 401:
        return OAuthError("expired_token", text, "login", r.status_code)
    if r.status_code == 429 or "ratelimit" in low or "dailylimit" in low or "exceededmessagelimit" in low \
            or "quotaexceeded" in low or "throttl" in low:
        return OAuthError("limit", text, "login", r.status_code)  # refused before sending
    if r.status_code >= 500:
        return OAuthError("connect", text, stage, r.status_code)
    if r.status_code == 403:
        if "sendas" in low or "send as" in low or "submissionblocked" in low:
            return OAuthError("sender", text, stage, r.status_code)
        if "mailboxnotenabled" in low or "mailboxnotfound" in low or "not enabled" in low or \
                "failedprecondition" in low:
            return OAuthError("auth_disabled", text, "login", r.status_code)
        return OAuthError("scope", text, "login", r.status_code)
    if r.status_code == 400 and ("recipient" in low or "invalid to" in low or "invalid to header" in low):
        return OAuthError("rejected", text, stage, r.status_code)
    if r.status_code == 400 and "failedprecondition" in low:
        return OAuthError("auth_disabled", text, "login", r.status_code)
    return OAuthError("other", text, stage, r.status_code)


def _call(provider: str, method: str, url: str, token: str, *, stage: str = "login", **kw) -> httpx.Response:
    headers = {"Authorization": f"Bearer {token}", **kw.pop("headers", {})}
    try:
        with _client() as c:
            r = c.request(method, url, headers=headers, **kw)
    except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
        raise OAuthError("connect", f"{type(exc).__name__}: {str(exc)[:150]}", "login") from exc
    except httpx.HTTPError as exc:  # timed out after the request went out: it may have been accepted
        raise OAuthError("connect", f"{type(exc).__name__}: {str(exc)[:150]}", stage) from exc
    if r.status_code >= 400:
        raise _api_error(provider, r, stage)
    return r


# Microsoft Graph


def graph_me(token: str) -> dict:
    return _data(_call("microsoft", "GET", f"{GRAPH}/me", token,
                       params={"$select": "id,mail,userPrincipalName,displayName"}))


def graph_inbox_check(token: str) -> None:
    _call("microsoft", "GET", f"{GRAPH}/me/mailFolders/inbox", token, params={"$select": "id"})


def graph_send_mime(token: str, mime: bytes) -> None:
    _call("microsoft", "POST", f"{GRAPH}/me/sendMail", token, stage="send",
          content=base64.b64encode(mime), headers={"Content-Type": "text/plain"})


def graph_sent_message_id(token: str, our_id: str, to_email: str, subject: str) -> str | None:
    """The Message-ID the sent copy really has (normally ours; if Exchange replaced it, the one recipients see).
    Best effort: None when the copy isn't in Sent Items yet."""
    sel = "internetMessageId,subject,toRecipients,sentDateTime"
    esc = our_id.replace("'", "''")
    r = _data(_call("microsoft", "GET", f"{GRAPH}/me/mailFolders/sentitems/messages", token,
                    params={"$filter": f"internetMessageId eq '{esc}'", "$select": sel, "$top": "1"}))
    if r.get("value"):
        return str(r["value"][0].get("internetMessageId") or our_id)
    r = _data(_call("microsoft", "GET", f"{GRAPH}/me/mailFolders/sentitems/messages", token,
                    params={"$orderby": "sentDateTime desc", "$select": sel, "$top": "10"}))
    for m in r.get("value") or []:
        tos = [str((x.get("emailAddress") or {}).get("address") or "").lower() for x in m.get("toRecipients") or []]
        if to_email.lower() in tos and (m.get("subject") or "").strip() == subject.strip():
            return str(m.get("internetMessageId") or "") or None
    return None


def graph_inbox_since(token: str, since: str, limit: int) -> list[dict]:
    """Inbox messages received at or after `since` (ISO 8601 UTC), oldest first, with headers and a text body."""
    sel = ("id,internetMessageId,receivedDateTime,subject,from,toRecipients,ccRecipients,body,"
           "internetMessageHeaders")
    url = f"{GRAPH}/me/mailFolders/inbox/messages"
    params: dict | None = {"$filter": f"receivedDateTime ge {since}", "$orderby": "receivedDateTime asc",
                           "$select": sel, "$top": str(min(50, limit))}
    out: list[dict] = []
    for _ in range(10):
        r = _data(_call("microsoft", "GET", url, token, params=params,
                        headers={"Prefer": 'outlook.body-content-type="text"'}))
        out.extend(m for m in r.get("value") or [] if isinstance(m, dict))
        nxt = r.get("@odata.nextLink")
        if not nxt or len(out) >= limit:
            break
        url, params = str(nxt), None
    return out[:limit]


# Gmail


def google_userinfo(token: str) -> dict:
    return _data(_call("google", "GET", G_USERINFO, token))


def gmail_send_raw(token: str, mime: bytes, thread_id: str | None = None) -> dict:
    body: dict = {"raw": base64.urlsafe_b64encode(mime).decode()}
    if thread_id:
        body["threadId"] = thread_id
    return _data(_call("google", "POST", f"{GMAIL}/messages/send", token, stage="send", json=body))
