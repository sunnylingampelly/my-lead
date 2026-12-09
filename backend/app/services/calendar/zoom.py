"""Zoom OAuth 2.0 and Meetings API over plain HTTPS (httpx); no SDK. Each host connects their own Zoom account
(a user-managed OAuth app: ZOOM_CLIENT_ID / ZOOM_CLIENT_SECRET, redirect URI
BACKEND_PUBLIC_URL/api/v1/integrations/zoom/oauth/callback), and every booking on a Zoom page gets its own meeting.

The OAuth part has the same interface as google.py / microsoft.py (connections.py handles all three); Zoom is not a
calendar, so it is kept out of busy times and calendar events (connections.PROVIDERS).

Endpoints (developers.zoom.us/docs/integrations/oauth, developers.zoom.us/docs/api/meetings):
* authorize: https://zoom.us/oauth/authorize (PKCE S256); token / refresh / revoke: https://zoom.us/oauth/{token,
  revoke} with HTTP Basic client auth. Refresh tokens rotate on every refresh; a revoked grant is refused there.
* POST /v2/users/me/meetings (a scheduled meeting), PATCH / DELETE /v2/meetings/{id}, GET /v2/users/me (email).

Errors are google.py's classes, like microsoft.py."""
import base64
import hashlib
from datetime import datetime
from urllib.parse import urlencode

import httpx

from app.core.config import settings
from app.services.calendar.google import GoogleAuthError, GoogleError, GoogleUnavailable

OAUTH = "https://zoom.us/oauth"
API = "https://api.zoom.us/v2"
# Granular scopes (apps created since 2024) and the classic ones; either lets us manage the host's meetings.
SCOPE_ALTERNATIVES = ("meeting:write:meeting", "meeting:write")
REQUIRED_SCOPES = ()
SCOPE_CALENDAR_LIST = "-"

transport: httpx.BaseTransport | None = None  # tests install httpx.MockTransport here


def configured() -> bool:
    return bool(settings.ZOOM_CLIENT_ID and settings.ZOOM_CLIENT_SECRET)


def redirect_uri() -> str:
    return f"{settings.BACKEND_PUBLIC_URL.rstrip('/')}{settings.API_V1_PREFIX}/integrations/zoom/oauth/callback"


def pkce_challenge(verifier: str) -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()


def authorize_url(state: str, code_verifier: str) -> str:
    return f"{OAUTH}/authorize?" + urlencode({
        "response_type": "code", "client_id": settings.ZOOM_CLIENT_ID, "redirect_uri": redirect_uri(),
        "state": state, "code_challenge": pkce_challenge(code_verifier), "code_challenge_method": "S256"})


def scopes_ok(granted: set[str]) -> bool:
    return any(s in granted for s in SCOPE_ALTERNATIVES)


def _client() -> httpx.Client:
    return httpx.Client(timeout=httpx.Timeout(10.0, connect=5.0), transport=transport)


def _basic() -> dict:
    raw = f"{settings.ZOOM_CLIENT_ID}:{settings.ZOOM_CLIENT_SECRET}".encode()
    return {"Authorization": "Basic " + base64.b64encode(raw).decode()}


def _error(r: httpx.Response, *, token_call: bool) -> GoogleError:
    reason, message = None, f"Zoom answered {r.status_code}"
    try:
        data = r.json()
        reason = str(data.get("error") or data.get("code") or "") or None
        message = str(data.get("reason") or data.get("message") or data.get("error_description") or message)[:300]
    except ValueError:
        pass
    if r.status_code >= 500 or r.status_code == 429:
        return GoogleUnavailable(message, r.status_code, reason)
    if token_call and r.status_code in (400, 401):
        return GoogleAuthError(message, r.status_code, "invalid_grant")  # the grant is gone (revoked / expired)
    if r.status_code == 401:
        return GoogleAuthError(message, r.status_code, reason)
    return GoogleError(message, r.status_code, reason)


def _send(method: str, url: str, *, token_call: bool = False, **kw) -> httpx.Response:
    try:
        with _client() as c:
            r = c.request(method, url, **kw)
    except httpx.HTTPError as exc:
        raise GoogleUnavailable(f"{type(exc).__name__}: {str(exc)[:150]}") from exc
    if r.status_code >= 400:
        raise _error(r, token_call=token_call)
    return r


def _json(r: httpx.Response) -> dict:
    if r.status_code == 204 or not r.content:
        return {}
    try:
        data = r.json()
    except ValueError as exc:
        raise GoogleUnavailable("Zoom sent a response that isn't JSON", r.status_code) from exc
    return data if isinstance(data, dict) else {}


# ------------------------------------------------------------------ OAuth


def exchange_code(code: str, code_verifier: str) -> dict:
    tok = _json(_send("POST", f"{OAUTH}/token", headers=_basic(), data={
        "grant_type": "authorization_code", "code": code, "redirect_uri": redirect_uri(),
        "code_verifier": code_verifier}))
    if tok.get("access_token"):
        try:  # Zoom has no id_token: ask who this is (shown on the Account page)
            me = _json(_send("GET", f"{API}/users/me", headers=_auth(tok["access_token"])))
            tok["email"] = me.get("email")
        except GoogleError:
            pass
    return tok


def refresh(refresh_token: str) -> dict:
    return _json(_send("POST", f"{OAUTH}/token", token_call=True, headers=_basic(),
                       data={"grant_type": "refresh_token", "refresh_token": refresh_token}))


def revoke(token: str) -> None:
    try:
        _send("POST", f"{OAUTH}/revoke", headers=_basic(), data={"token": token})
    except GoogleError as exc:
        if exc.status not in (400, 401):  # already revoked
            raise


# ------------------------------------------------------------------ meetings


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _when(start: datetime) -> str:
    return start.strftime("%Y-%m-%dT%H:%M:%SZ")


def create_meeting(token: str, topic: str, start: datetime, minutes: int, agenda: str) -> dict:
    """{"id", "join_url", ...}"""
    return _json(_send("POST", f"{API}/users/me/meetings", headers=_auth(token), json={
        "topic": topic[:200], "type": 2, "start_time": _when(start), "duration": minutes, "timezone": "UTC",
        "agenda": agenda[:2000], "settings": {"join_before_host": False, "waiting_room": True,
                                              "meeting_authentication": False}}))


def update_meeting(token: str, meeting_id: str, start: datetime, minutes: int) -> None:
    _send("PATCH", f"{API}/meetings/{meeting_id}", headers=_auth(token),
          json={"start_time": _when(start), "duration": minutes, "timezone": "UTC"})


def delete_meeting(token: str, meeting_id: str) -> None:
    try:
        _send("DELETE", f"{API}/meetings/{meeting_id}", headers=_auth(token))
    except GoogleError as exc:
        if exc.status != 404:  # already gone
            raise
