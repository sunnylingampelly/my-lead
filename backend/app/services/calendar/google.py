"""Google OAuth 2.0 and Calendar API v3 over plain HTTPS (httpx); no Google SDK.

Endpoints (developers.google.com/identity/protocols/oauth2/web-server, developers.google.com/calendar/api/v3):
* authorize: https://accounts.google.com/o/oauth2/v2/auth (access_type=offline + prompt=consent for a refresh
  token; PKCE S256 code_challenge)
* token / refresh: https://oauth2.googleapis.com/token (form). A revoked or expired refresh token answers 400
  {"error": "invalid_grant"}.
* revoke: https://oauth2.googleapis.com/revoke (form `token`)
* free/busy: POST /calendar/v3/freeBusy {"timeMin", "timeMax", "items": [{"id"}]}
* calendars: GET /calendar/v3/users/me/calendarList?minAccessRole=writer
* events: POST/PATCH/DELETE /calendar/v3/calendars/{calendarId}/events[/{eventId}]?sendUpdates=none

Errors: `GoogleUnavailable` (network, 5xx, 429: worth retrying), `GoogleAuthError` (the token was refused: 401, or
invalid_grant on refresh), `GoogleError` (anything else, with the HTTP status). Tests install an
httpx.MockTransport in `transport`, so nothing here ever reaches the network from the suite."""
import base64
import hashlib
from datetime import datetime
from urllib.parse import quote, urlencode

import httpx

from app.core.config import settings

AUTHORIZE_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
API = "https://www.googleapis.com/calendar/v3"

SCOPE_EVENTS = "https://www.googleapis.com/auth/calendar.events"
SCOPE_FREEBUSY = "https://www.googleapis.com/auth/calendar.freebusy"
SCOPE_CALENDAR_LIST = "https://www.googleapis.com/auth/calendar.calendarlist.readonly"
# The smallest set that does the job:
# * calendar.events: create, move and cancel the booking's event (not calendar settings or sharing; narrower than
#   the full `calendar` scope).
# * calendar.freebusy: only free/busy blocks, never event titles, guests or descriptions (narrower than
#   calendar.readonly, which would expose every event's details).
# * calendar.calendarlist.readonly: the names of the host's calendars, for "add new bookings to" (optional: without
#   it events go to the primary calendar).
# * openid + email: which Google account was connected, shown on the Account page.
SCOPES = ("openid", "email", SCOPE_EVENTS, SCOPE_FREEBUSY, SCOPE_CALENDAR_LIST)
REQUIRED_SCOPES = (SCOPE_EVENTS, SCOPE_FREEBUSY)

transport: httpx.BaseTransport | None = None  # tests install httpx.MockTransport here


class GoogleError(Exception):
    def __init__(self, message: str, status: int = 0, reason: str | None = None):
        super().__init__(message)
        self.status = status
        self.reason = reason


class GoogleUnavailable(GoogleError):
    """Network failure, timeout, 5xx or rate limited: try again later."""


class GoogleAuthError(GoogleError):
    """The access token or the grant was refused."""


def configured() -> bool:
    return bool(settings.GOOGLE_OAUTH_CLIENT_ID and settings.GOOGLE_OAUTH_CLIENT_SECRET)


def redirect_uri() -> str:
    return (f"{settings.BACKEND_PUBLIC_URL.rstrip('/')}{settings.API_V1_PREFIX}"
            "/integrations/google-calendar/oauth/callback")


def pkce_challenge(verifier: str) -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()


def authorize_url(state: str, code_verifier: str) -> str:
    return AUTHORIZE_URL + "?" + urlencode({
        "client_id": settings.GOOGLE_OAUTH_CLIENT_ID, "redirect_uri": redirect_uri(), "response_type": "code",
        "scope": " ".join(SCOPES), "access_type": "offline", "prompt": "consent", "state": state,
        "code_challenge": pkce_challenge(code_verifier), "code_challenge_method": "S256"})


def _client() -> httpx.Client:
    t = settings.GOOGLE_API_TIMEOUT_SECONDS
    return httpx.Client(timeout=httpx.Timeout(t, connect=min(t, 5.0)), transport=transport)


def _error(r: httpx.Response) -> GoogleError:
    try:
        data = r.json()
    except ValueError:
        data = {}
    err = data.get("error") if isinstance(data, dict) else None
    if isinstance(err, dict):  # Calendar API: {"error": {"code", "message", "errors": [{"reason"}]}}
        reasons = [e.get("reason") for e in err.get("errors") or [] if isinstance(e, dict)]
        reason, message = (reasons[0] if reasons else err.get("status")), str(err.get("message") or "")
    else:  # OAuth endpoints: {"error": "invalid_grant", "error_description": "..."}
        reason, message = err, str((data or {}).get("error_description") or "")
    message = (message or f"HTTP {r.status_code}")[:200]
    if r.status_code >= 500 or r.status_code == 429 or reason in ("rateLimitExceeded", "userRateLimitExceeded"):
        return GoogleUnavailable(message, r.status_code, reason)
    if r.status_code == 401 or reason == "invalid_grant":
        return GoogleAuthError(message, r.status_code, reason)
    return GoogleError(message, r.status_code, reason)


def _send(method: str, url: str, **kw) -> httpx.Response:
    try:
        with _client() as c:
            r = c.request(method, url, **kw)
    except httpx.HTTPError as exc:
        raise GoogleUnavailable(f"{type(exc).__name__}: {str(exc)[:150]}") from exc
    if r.status_code >= 400:
        raise _error(r)
    return r


def _json(r: httpx.Response) -> dict:
    if r.status_code == 204 or not r.content:
        return {}
    try:
        data = r.json()
    except ValueError as exc:
        raise GoogleUnavailable("Google sent a response that isn't JSON", r.status_code) from exc
    return data if isinstance(data, dict) else {}


# ------------------------------------------------------------------ OAuth


def exchange_code(code: str, code_verifier: str) -> dict:
    return _json(_send("POST", TOKEN_URL, data={
        "code": code, "client_id": settings.GOOGLE_OAUTH_CLIENT_ID,
        "client_secret": settings.GOOGLE_OAUTH_CLIENT_SECRET, "redirect_uri": redirect_uri(),
        "grant_type": "authorization_code", "code_verifier": code_verifier}))


def refresh(refresh_token: str) -> dict:
    return _json(_send("POST", TOKEN_URL, data={
        "refresh_token": refresh_token, "client_id": settings.GOOGLE_OAUTH_CLIENT_ID,
        "client_secret": settings.GOOGLE_OAUTH_CLIENT_SECRET, "grant_type": "refresh_token"}))


def revoke(token: str) -> None:
    try:
        _send("POST", REVOKE_URL, data={"token": token})
    except GoogleError as exc:
        if exc.status != 400:  # 400 = already revoked or expired: nothing left to revoke
            raise


# ------------------------------------------------------------------ Calendar API


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _rfc3339(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def free_busy(token: str, calendar_ids: list[str], start: datetime, end: datetime) -> dict[str, dict]:
    """{calendar id: {"busy": [{"start", "end"}], "errors": [...]}}"""
    data = _json(_send("POST", f"{API}/freeBusy", headers=_auth(token), json={
        "timeMin": _rfc3339(start), "timeMax": _rfc3339(end), "items": [{"id": c} for c in calendar_ids]}))
    return data.get("calendars") or {}


def calendar_list(token: str) -> list[dict]:
    out, page = [], None
    for _ in range(10):
        params = {"minAccessRole": "writer", "maxResults": 250}
        if page:
            params["pageToken"] = page
        data = _json(_send("GET", f"{API}/users/me/calendarList", headers=_auth(token), params=params))
        out.extend(data.get("items") or [])
        page = data.get("nextPageToken")
        if not page:
            break
    return out


def _event_url(calendar_id: str, event_id: str | None = None) -> str:
    u = f"{API}/calendars/{quote(calendar_id, safe='')}/events"
    return f"{u}/{quote(event_id, safe='')}" if event_id else u


def insert_event(token: str, calendar_id: str, body: dict) -> dict:
    # conferenceDataVersion=1: Google honours conferenceData.createRequest (a Meet link for the event).
    return _json(_send("POST", _event_url(calendar_id), headers=_auth(token),
                       params={"sendUpdates": "none", "conferenceDataVersion": 1}, json=body))


def patch_event(token: str, calendar_id: str, event_id: str, body: dict) -> dict:
    return _json(_send("PATCH", _event_url(calendar_id, event_id), headers=_auth(token),
                       params={"sendUpdates": "none", "conferenceDataVersion": 1}, json=body))


def delete_event(token: str, calendar_id: str, event_id: str) -> None:
    try:
        _send("DELETE", _event_url(calendar_id, event_id), headers=_auth(token), params={"sendUpdates": "none"})
    except GoogleError as exc:
        if exc.status not in (404, 410):  # already gone
            raise
