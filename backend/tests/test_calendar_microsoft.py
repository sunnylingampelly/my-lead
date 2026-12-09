"""Outlook / Microsoft 365 calendar sync for booking pages: connecting (signed state, PKCE, Calendars.ReadWrite,
tokens encrypted and rotated), one calendar per person, busy times from calendarView (free and cancelled events
ignored), the booking's event created / moved / deleted through Graph (no attendee invite from Outlook), Teams links
on Teams pages, and the Teams page rule (every host on Outlook).

Microsoft is a fake behind httpx.MockTransport: nothing here reaches the network."""
import json
from urllib.parse import parse_qs, urlparse

import httpx
import jwt
import pytest

from app.core.config import settings
from app.core.crypto import decrypt_str
from app.services.calendar import google, microsoft
from tests.conftest import mailbox
from tests.test_booking_pages import _book, _day, _ist, _page, _slots
from tests.test_calendar_sync import FakeGoogle, _booking, _conn
from tests.test_calendar_sync import _connect as _connect_google

CALLBACK = "/api/v1/integrations/microsoft-calendar/oauth/callback"


class FakeMicrosoft:
    def __init__(self):
        self.challenges: dict[str, str] = {}
        self.n = 0
        self.grant_revoked = False
        self.busy: list[dict] = []
        self.events: dict[str, dict] = {}
        self.by_txn: dict[str, str] = {}
        self.requests: list[httpx.Request] = []
        self.scope = "openid email offline_access https://graph.microsoft.com/User.Read " \
                     "https://graph.microsoft.com/Calendars.ReadWrite"

    def issue_code(self, auth_url: str) -> str:
        q = parse_qs(urlparse(auth_url).query)
        assert q["code_challenge_method"] == ["S256"]
        self.n += 1
        code = f"mcode-{self.n}"
        self.challenges[code] = q["code_challenge"][0]
        return code

    def count(self, method: str, prefix: str = "/v1.0/me/events") -> int:
        return sum(1 for r in self.requests if r.method == method and r.url.path.startswith(prefix))

    def __call__(self, request: httpx.Request) -> httpx.Response:
        url = request.url
        if url.host == "login.microsoftonline.com":
            assert url.path.endswith("/oauth2/v2.0/token")
            form = parse_qs(request.content.decode())
            self.n += 1
            if form["grant_type"][0] == "authorization_code":
                code = form["code"][0]
                if code not in self.challenges or \
                        microsoft.pkce_challenge(form["code_verifier"][0]) != self.challenges.pop(code):
                    return httpx.Response(400, json={"error": "invalid_grant"})
            elif self.grant_revoked:
                return httpx.Response(400, json={"error": "invalid_grant", "error_description": "AADSTS70000"})
            return httpx.Response(200, json={
                "access_token": f"mat-{self.n}", "refresh_token": f"mrt-{self.n}", "expires_in": 3600,
                "scope": self.scope, "id_token": jwt.encode({"preferred_username": "olivia@contoso.com"}, "k" * 32)})
        assert url.host == "graph.microsoft.com", url
        assert request.headers["authorization"].startswith("Bearer mat-")
        self.requests.append(request)
        path = url.path.removeprefix("/v1.0")
        if path.endswith("/calendarView"):
            assert request.headers["prefer"] == 'outlook.timezone="UTC"'
            return httpx.Response(200, json={"value": self.busy})
        if path == "/me/calendars":
            return httpx.Response(200, json={"value": [
                {"id": "AAMk-default", "name": "Calendar", "canEdit": True, "isDefaultCalendar": True},
                {"id": "AAMk-visits", "name": "Site visits", "canEdit": True}]})
        if request.method == "POST" and path.endswith("/events"):
            body = json.loads(request.content)
            txn = body["transactionId"]
            if txn not in self.by_txn:
                eid = f"AAMkEvent{len(self.by_txn) + 1}"
                self.by_txn[txn] = eid
                ev = {**body, "id": eid}
                if body.get("isOnlineMeeting"):
                    ev["onlineMeeting"] = {"joinUrl": f"https://teams.microsoft.com/l/meetup-join/{eid}"}
                self.events[eid] = ev
            return httpx.Response(201, json=self.events[self.by_txn[txn]])
        eid = path.removeprefix("/me/events/")
        if eid not in self.events:
            return httpx.Response(404, json={"error": {"code": "ErrorItemNotFound", "message": "Not found"}})
        if request.method == "PATCH":
            self.events[eid].update(json.loads(request.content))
            return httpx.Response(200, json=self.events[eid])
        del self.events[eid]
        return httpx.Response(204)


@pytest.fixture
def ms(monkeypatch):
    m = FakeMicrosoft()
    monkeypatch.setattr(microsoft, "transport", httpx.MockTransport(m))
    monkeypatch.setattr(settings, "MICROSOFT_OAUTH_CLIENT_ID", "ms-client-id")
    monkeypatch.setattr(settings, "MICROSOFT_OAUTH_CLIENT_SECRET", "ms-secret")
    monkeypatch.setattr(settings, "GOOGLE_OAUTH_CLIENT_ID", None)
    return m


@pytest.fixture
def bk(owner):
    a = owner
    a.app_id = a.app["id"]
    a.b = f"/apps/{a.app_id}/bookings"
    return a


def _start(a) -> str:
    r = a.post("/users/me/calendar/microsoft/connect")
    assert r.status_code == 200, r.text
    return r.json()["url"]


def _callback(client, url: str, code: str | None) -> str:
    state = parse_qs(urlparse(url).query)["state"][0]
    r = client.get(CALLBACK, params={"state": state, **({"code": code} if code else {})}, follow_redirects=False)
    assert r.status_code == 302, r.text
    return parse_qs(urlparse(r.headers["location"]).query)["calendar"][0]


def _connect(a, m: FakeMicrosoft) -> None:
    url = _start(a)
    assert _callback(a.client, url, m.issue_code(url)) == "connected"


def test_connect_outlook(bk, ms):
    s = bk.get("/users/me/calendar").json()
    assert s["configured"] and s["providers"] == {"google": False, "microsoft": True}
    url = _start(bk)
    q = parse_qs(urlparse(url).query)
    assert url.startswith("https://login.microsoftonline.com/common/oauth2/v2.0/authorize")
    assert q["redirect_uri"][0] == f"{settings.BACKEND_PUBLIC_URL.rstrip('/')}{CALLBACK}"
    assert set(q["scope"][0].split()) == {"openid", "email", "offline_access", "User.Read", "Calendars.ReadWrite"}
    st = jwt.decode(q["state"][0], settings.SECRET_KEY, algorithms=["HS256"])
    assert st["p"] == "microsoft"
    # A Google callback can't finish a Microsoft attempt.
    r = bk.client.get("/api/v1/integrations/google-calendar/oauth/callback",
                      params={"state": q["state"][0], "code": "x"}, follow_redirects=False)
    assert "invalid_state" in r.headers["location"]

    url = _start(bk)
    assert _callback(bk.client, url, ms.issue_code(url)) == "connected"
    c = _conn(bk.user["id"])
    assert c.provider == "microsoft" and c.account_email == "olivia@contoso.com"
    assert decrypt_str(c.refresh_token_encrypted).startswith("mrt-") and "mrt-" not in c.refresh_token_encrypted
    s = bk.get("/users/me/calendar").json()
    assert s["provider"] == "microsoft" and s["connected"] and s["can_list_calendars"]
    cals = bk.get("/users/me/calendar/calendars").json()
    assert [x["name"] for x in cals] == ["Primary calendar", "Site visits"]

    # Missing Calendars.ReadWrite: refused.
    ms.scope = "openid email offline_access User.Read"
    url = _start(bk)
    assert _callback(bk.client, url, ms.issue_code(url)) == "missing_scopes"

    assert bk.delete("/users/me/calendar").status_code == 204
    assert _conn(bk.user["id"]) is None


def test_one_calendar_per_person(bk, ms, monkeypatch):
    g = FakeGoogle()
    monkeypatch.setattr(google, "transport", httpx.MockTransport(g))
    monkeypatch.setattr(settings, "GOOGLE_OAUTH_CLIENT_ID", "client-id.apps.googleusercontent.com")
    monkeypatch.setattr(settings, "GOOGLE_OAUTH_CLIENT_SECRET", "client-secret")
    _connect_google(bk, g)
    r = bk.post("/users/me/calendar/microsoft/connect")
    assert r.status_code == 422 and r.json()["error"]["code"] == "OTHER_CALENDAR_CONNECTED"
    assert bk.delete("/users/me/calendar").status_code == 204
    _connect(bk, ms)
    assert bk.get("/users/me/calendar").json()["provider"] == "microsoft"


def test_outlook_busy_times_remove_slots(bk, ms):
    page = _page(bk)
    day = _day()
    _connect(bk, ms)
    ms.busy = [
        {"start": {"dateTime": _ist(day, "10:00")[:-1] + ".0000000", "timeZone": "UTC"},
         "end": {"dateTime": _ist(day, "11:00")[:-1] + ".0000000", "timeZone": "UTC"}, "showAs": "busy"},
        {"start": {"dateTime": _ist(day, "09:00")[:-1], "timeZone": "UTC"},
         "end": {"dateTime": _ist(day, "09:30")[:-1], "timeZone": "UTC"}, "showAs": "free"},
        {"start": {"dateTime": _ist(day, "11:00")[:-1], "timeZone": "UTC"},
         "end": {"dateTime": _ist(day, "11:30")[:-1], "timeZone": "UTC"}, "showAs": "busy", "isCancelled": True},
    ]
    after = _slots(bk, page, day)
    assert _ist(day, "10:00") not in after and _ist(day, "10:30") not in after
    assert _ist(day, "09:00") in after and _ist(day, "11:00") in after


def test_outlook_event_lifecycle_with_teams(bk, ms):
    page = _page(bk)
    r = bk.patch(f"{bk.b}/pages/{page['id']}", json={"location_type": "teams"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "MEET_NEEDS_CALENDAR"
    _connect(bk, ms)
    page = _page(bk, name="Consultation", location_type="teams")
    meta = bk.get(f"{bk.b}/meta").json()
    assert meta["meeting_providers"] == {"google_meet": False, "teams": True, "zoom": False}
    assert meta["hosts"][0]["calendar_provider"] == "microsoft"
    day = _day()
    r = _book(bk, page, _ist(day, "10:00"))
    assert r.status_code == 200, r.text
    bid = r.json()["booking"]["id"]
    ref = _booking(bid).external_refs
    [ev] = ms.events.values()
    assert ref["google"]["event_id"] == ev["id"] and ev["isOnlineMeeting"] is True
    assert ev["onlineMeetingProvider"] == "teamsForBusiness"
    assert "attendees" not in ev and "ravi@example.com" in ev["body"]["content"]  # Outlook sends no invite
    assert ev["start"] == {"dateTime": _ist(day, "10:00")[:-1], "timeZone": "UTC"}
    url = ref["meeting"]["url"]
    assert ref["meeting"]["provider"] == "teams" and url.startswith("https://teams.microsoft.com/")
    last = mailbox("ravi@example.com")[-1]
    assert last["subject"].startswith("Your Microsoft Teams link") and url in last["text"]

    # Reschedule: the same event moves (PATCH) and keeps its Teams link; cancel deletes it.
    token = _booking(bid).manage_token
    r = bk.client.post(f"/api/v1/public/booking/manage/{token}/reschedule",
                       json={"start": _ist(day, "11:00"), "timezone": "Asia/Kolkata"})
    new_id = r.json()["booking"]["id"]
    assert ms.count("PATCH") == 1 and len(ms.events) == 1
    assert next(iter(ms.events.values()))["start"]["dateTime"] == _ist(day, "11:00")[:-1]
    assert _booking(new_id).external_refs["meeting"]["url"] == url
    r = bk.client.post(f"/api/v1/public/booking/manage/{_booking(new_id).manage_token}/cancel", json={})
    assert r.status_code == 200 and ms.events == {}


def test_revoked_outlook_grant(bk, ms):
    page = _page(bk)
    _connect(bk, ms)
    ms.grant_revoked = True
    with __import__("app.core.database", fromlist=["SessionLocal"]).SessionLocal() as db:
        from datetime import UTC, datetime, timedelta

        from app.models.calendar import CalendarConnection
        c = db.query(CalendarConnection).filter_by(user_id=bk.user["id"]).one()
        c.access_token_expires_at = datetime.now(UTC) - timedelta(minutes=1)
        db.commit()
    assert _slots(bk, page, _day())  # falls back to Lead Orbit's own bookings
    c = _conn(bk.user["id"])
    assert c.status == "revoked" and c.refresh_token_encrypted is None
    assert bk.get("/users/me/calendar").json()["status"] == "revoked"
