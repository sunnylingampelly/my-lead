"""Microsoft identity platform (OAuth 2.0) and Microsoft Graph calendar API over plain HTTPS (httpx); no SDK.

The same interface as `google.py`, so connections / busy / events work with either provider:
`configured`, `redirect_uri`, `authorize_url`, `exchange_code`, `refresh`, `revoke`, `free_busy`, `calendar_list`,
`insert_event`, `patch_event`, `delete_event`, taking and returning Google-shaped dicts. Errors are google.py's
classes (`GoogleUnavailable`, `GoogleAuthError`, `GoogleError`): the rest of the calendar code handles one set.

Endpoints (learn.microsoft.com/graph, learn.microsoft.com/entra/identity-platform):
* authorize / token: https://login.microsoftonline.com/{tenant}/oauth2/v2.0/{authorize,token} (PKCE S256;
  offline_access gives a refresh token, which Microsoft rotates on refresh). A revoked grant answers 400
  {"error": "invalid_grant"}.
* busy: GET /me/calendarView (or /me/calendars/{id}/calendarView) with Prefer: outlook.timezone="UTC"; only
  events shown as busy / tentative / out of office count. Only start, end and status are read, never titles.
* calendars: GET /me/calendars
* events: POST /me/events (or /me/calendars/{id}/events) with a transactionId (a retried create returns the same
  event), PATCH / DELETE /me/events/{id}. Teams meetings: isOnlineMeeting + onlineMeetingProvider=teamsForBusiness
  (work or school accounts); the join link comes back in onlineMeeting.joinUrl.

The visitor is not added as an attendee: Outlook would email them its own invitation on top of Lead Orbit's
confirmation. Their name, email and phone are in the event's notes instead.

Scopes: Calendars.ReadWrite (busy times, the calendar list and the booking events: Graph has no narrower scope
that can write events), User.Read + openid + email (which account was connected), offline_access."""
import base64
import hashlib
from datetime import UTC, datetime
from urllib.parse import quote, urlencode

import httpx

from app.core.config import settings
from app.services.calendar.google import GoogleAuthError, GoogleError, GoogleUnavailable

GRAPH = "https://graph.microsoft.com/v1.0"
SCOPE_CALENDARS = "Calendars.ReadWrite"
SCOPES = ("openid", "email", "offline_access", "User.Read", SCOPE_CALENDARS)
REQUIRED_SCOPES = (SCOPE_CALENDARS,)
SCOPE_CALENDAR_LIST = SCOPE_CALENDARS
BUSY_STATES = {"busy", "tentative", "oof"}

transport: httpx.BaseTransport | None = None  # tests install httpx.MockTransport here


def configured() -> bool:
    return bool(settings.MICROSOFT_OAUTH_CLIENT_ID and settings.MICROSOFT_OAUTH_CLIENT_SECRET)


def _login(path: str) -> str:
    return f"https://login.microsoftonline.com/{settings.MICROSOFT_OAUTH_TENANT or 'common'}/oauth2/v2.0/{path}"


def redirect_uri() -> str:
    return (f"{settings.BACKEND_PUBLIC_URL.rstrip('/')}{settings.API_V1_PREFIX}"
            "/integrations/microsoft-calendar/oauth/callback")


def pkce_challenge(verifier: str) -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()


def authorize_url(state: str, code_verifier: str) -> str:
    return _login("authorize") + "?" + urlencode({
        "client_id": settings.MICROSOFT_OAUTH_CLIENT_ID, "response_type": "code", "redirect_uri": redirect_uri(),
        "response_mode": "query", "scope": " ".join(SCOPES), "state": state, "prompt": "select_account",
        "code_challenge": pkce_challenge(code_verifier), "code_challenge_method": "S256"})


def granted_scopes(scope: str | None) -> set[str]:
    """Microsoft lists Graph scopes with or without the https://graph.microsoft.com/ prefix."""
    return {s.rsplit("/", 1)[-1] for s in str(scope or "").split()}


def _client() -> httpx.Client:
    return httpx.Client(timeout=httpx.Timeout(10.0, connect=5.0), transport=transport)


def _error(r: httpx.Response) -> GoogleError:
    reason, message = None, f"Microsoft answered {r.status_code}"
    try:
        data = r.json()
        err = data.get("error")
        if isinstance(err, dict):  # Graph: {"error": {"code", "message"}}
            reason, message = err.get("code"), str(err.get("message") or message)[:300]
        elif isinstance(err, str):  # token endpoint: {"error", "error_description"}
            reason, message = err, str(data.get("error_description") or err)[:300]
    except ValueError:
        pass
    if r.status_code >= 500 or r.status_code == 429:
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
        raise GoogleUnavailable("Microsoft sent a response that isn't JSON", r.status_code) from exc
    return data if isinstance(data, dict) else {}


# ------------------------------------------------------------------ OAuth


def exchange_code(code: str, code_verifier: str) -> dict:
    return _json(_send("POST", _login("token"), data={
        "client_id": settings.MICROSOFT_OAUTH_CLIENT_ID, "client_secret": settings.MICROSOFT_OAUTH_CLIENT_SECRET,
        "code": code, "redirect_uri": redirect_uri(), "grant_type": "authorization_code",
        "code_verifier": code_verifier, "scope": " ".join(SCOPES)}))


def refresh(refresh_token: str) -> dict:
    return _json(_send("POST", _login("token"), data={
        "client_id": settings.MICROSOFT_OAUTH_CLIENT_ID, "client_secret": settings.MICROSOFT_OAUTH_CLIENT_SECRET,
        "refresh_token": refresh_token, "grant_type": "refresh_token", "scope": " ".join(SCOPES)}))


def revoke(token: str) -> None:
    """Microsoft has no endpoint to revoke one app's refresh token: forgetting it is all we can do (the person can
    remove Lead Orbit at myapps.microsoft.com / account.live.com)."""


# ------------------------------------------------------------------ Calendar


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}", "Prefer": 'outlook.timezone="UTC"'}


def _cal(calendar_id: str | None) -> str:
    return f"{GRAPH}/me" if not calendar_id or calendar_id == "primary" \
        else f"{GRAPH}/me/calendars/{quote(calendar_id, safe='')}"


def _utc(dt: datetime) -> str:
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S")


def _iso(v: dict | None) -> str | None:
    """Graph's {"dateTime": "2026-12-10T04:30:00.0000000", "timeZone": "UTC"} as an RFC 3339 UTC string."""
    s = str((v or {}).get("dateTime") or "")
    if not s:
        return None
    head, _, frac = s.partition(".")
    return f"{head}Z"


def free_busy(token: str, calendar_ids: list[str], start: datetime, end: datetime) -> dict[str, dict]:
    """{calendar id: {"busy": [{"start", "end"}]}} like Google's FreeBusy (a calendar that fails gets "errors")."""
    out: dict[str, dict] = {}
    for cid in calendar_ids:
        busy: list[dict] = []
        url = f"{_cal(cid)}/calendarView?" + urlencode({
            "startDateTime": _utc(start) + "Z", "endDateTime": _utc(end) + "Z",
            "$select": "start,end,showAs,isCancelled", "$top": 250})
        try:
            for _ in range(20):
                data = _json(_send("GET", url, headers=_auth(token)))
                for ev in data.get("value") or []:
                    if ev.get("isCancelled") or str(ev.get("showAs") or "busy") not in BUSY_STATES:
                        continue
                    s, e = _iso(ev.get("start")), _iso(ev.get("end"))
                    if s and e:
                        busy.append({"start": s, "end": e})
                url = data.get("@odata.nextLink")
                if not url:
                    break
            out[cid] = {"busy": busy}
        except GoogleError as exc:
            if isinstance(exc, GoogleUnavailable | GoogleAuthError):
                raise
            out[cid] = {"errors": [{"reason": exc.reason or str(exc.status)}]}
    return out


def calendar_list(token: str) -> list[dict]:
    """Google calendarList-shaped items: {"id", "summary", "primary", "accessRole"}."""
    items = _json(_send("GET", f"{GRAPH}/me/calendars?$select=id,name,canEdit,isDefaultCalendar&$top=100",
                        headers=_auth(token))).get("value") or []
    return [{"id": it.get("id"), "summary": it.get("name"), "primary": bool(it.get("isDefaultCalendar")),
             "accessRole": "writer" if it.get("canEdit") else "reader"} for it in items if it.get("id")]


def _event(body: dict) -> dict:
    """A Google-shaped event body as a Graph event."""
    out: dict = {}
    if "summary" in body:
        out["subject"] = body["summary"]
    if "description" in body:
        notes = body["description"]
        guests = ", ".join(f"{a.get('displayName') or ''} <{a['email']}>".strip()
                           for a in body.get("attendees") or [] if a.get("email"))
        out["body"] = {"contentType": "text", "content": notes + (f"\n\nGuest: {guests}" if guests else "")}
    if "location" in body:
        out["location"] = {"displayName": body["location"]}
    for k in ("start", "end"):
        if k in body:
            out[k] = {"dateTime": body[k]["dateTime"].removesuffix("Z"), "timeZone": "UTC"}
    if (body.get("conferenceData") or {}).get("createRequest"):
        out["isOnlineMeeting"], out["onlineMeetingProvider"] = True, "teamsForBusiness"
    if body.get("status") == "confirmed":
        out["showAs"] = "busy"
    return out


def insert_event(token: str, calendar_id: str, body: dict) -> dict:
    ev = {**_event(body), "transactionId": body.get("id"), "isReminderOn": True}
    return _json(_send("POST", f"{_cal(calendar_id)}/events", headers=_auth(token), json=ev))


def patch_event(token: str, calendar_id: str, event_id: str, body: dict) -> dict:
    return _json(_send("PATCH", f"{GRAPH}/me/events/{quote(event_id, safe='')}", headers=_auth(token),
                       json=_event(body)))


def delete_event(token: str, calendar_id: str, event_id: str) -> None:
    try:
        _send("DELETE", f"{GRAPH}/me/events/{quote(event_id, safe='')}", headers=_auth(token))
    except GoogleError as exc:
        if exc.status not in (404, 410):  # already gone
            raise
