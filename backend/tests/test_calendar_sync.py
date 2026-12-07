"""Google Calendar sync for booking pages: connecting (signed single-use state bound to the browser and login
session, PKCE, tokens encrypted at rest), busy times removing slots (cached briefly), falling back to Lead Orbit's
own bookings when Google is down, the booking's event created / moved / deleted with the booking, revoked grants
(marked and notified once), disconnect, and isolation between users and tenants.

Google is a fake behind httpx.MockTransport: nothing here reaches the network."""
import time
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlparse

import httpx
import jwt
import pytest
from sqlalchemy import select

from app.core.config import settings
from app.core.crypto import decrypt_str
from app.core.database import SessionLocal
from app.models import Notification
from app.models.booking import Booking
from app.models.calendar import CalendarConnection, CalendarOAuthState
from app.services.calendar import busy as calendar_busy
from app.services.calendar import events as calendar_events
from app.services.calendar import google
from tests.conftest import Api
from tests.test_booking_pages import _book, _day, _ist, _page, _slots

CALLBACK = "/api/v1/integrations/google-calendar/oauth/callback"
ALL_SCOPES = " ".join(google.SCOPES)


class FakeGoogle:
    """Just enough of Google's OAuth and Calendar APIs, with switches for failures."""

    def __init__(self):
        self.calls: list[tuple[str, str]] = []
        self.challenges: dict[str, str] = {}  # code -> PKCE challenge it was issued for
        self.codes: dict[str, str] = {}  # code -> account email
        self.refresh_tokens: dict[str, str] = {}  # refresh token -> access token prefix
        self.revoked_tokens: list[str] = []
        self.grant_revoked = False
        self.busy: list[dict] = []
        self.down = False
        self.events_fail = False
        self.scope = ALL_SCOPES
        self.events: dict[tuple[str, str], dict] = {}
        self.event_requests: list[httpx.Request] = []
        self.freebusy_tokens: list[str] = []
        self.n = 0

    def issue_code(self, auth_url: str, email: str = "olivia@gmail.com") -> str:
        q = parse_qs(urlparse(auth_url).query)
        assert q["code_challenge_method"] == ["S256"]
        self.n += 1
        code = f"code-{self.n}"
        self.challenges[code] = q["code_challenge"][0]
        self.codes[code] = email
        return code

    def count(self, kind: str) -> int:
        return sum(1 for k, _ in self.calls if k == kind)

    def __call__(self, request: httpx.Request) -> httpx.Response:
        url = request.url
        if url.host == "oauth2.googleapis.com" and url.path == "/token":
            form = parse_qs(request.content.decode())
            grant = form["grant_type"][0]
            self.calls.append((grant, ""))
            if grant == "authorization_code":
                code = form["code"][0]
                if code not in self.codes or google.pkce_challenge(form["code_verifier"][0]) != self.challenges[code]:
                    return httpx.Response(400, json={"error": "invalid_grant"})
                email = self.codes.pop(code)
                self.n += 1
                rt = f"rt-{self.n}"
                self.refresh_tokens[rt] = f"at-{self.n}"
                return httpx.Response(200, json={
                    "access_token": f"at-{self.n}-0", "expires_in": 3599, "refresh_token": rt, "scope": self.scope,
                    "token_type": "Bearer", "id_token": jwt.encode({"email": email, "sub": "1"}, "k" * 32)})
            rt = form["refresh_token"][0]
            if self.grant_revoked or rt not in self.refresh_tokens or rt in self.revoked_tokens:
                return httpx.Response(400, json={"error": "invalid_grant", "error_description": "Token has been "
                                                                                                 "expired or revoked."})
            self.n += 1
            return httpx.Response(200, json={"access_token": f"{self.refresh_tokens[rt]}-{self.n}",
                                             "expires_in": 3599})
        if url.host == "oauth2.googleapis.com" and url.path == "/revoke":
            self.calls.append(("revoke", ""))
            self.revoked_tokens.append(parse_qs(request.content.decode())["token"][0])
            return httpx.Response(200)
        assert url.host == "www.googleapis.com", url
        token = request.headers["authorization"].removeprefix("Bearer ")
        path = url.path.removeprefix("/calendar/v3")
        if path == "/freeBusy":
            self.calls.append(("freebusy", token))
            self.freebusy_tokens.append(token)
            if self.down:
                raise httpx.ConnectError("Google is down", request=request)
            import json

            ids = [i["id"] for i in json.loads(request.content)["items"]]
            return httpx.Response(200, json={"calendars": {i: {"busy": self.busy} for i in ids}})
        if path == "/users/me/calendarList":
            self.calls.append(("calendars", token))
            return httpx.Response(200, json={"items": [
                {"id": "olivia@gmail.com", "summary": "Olivia", "primary": True, "accessRole": "owner"},
                {"id": "work@group.calendar.google.com", "summary": "Site visits", "accessRole": "writer"},
                {"id": "holidays@group.v.calendar.google.com", "summary": "Holidays", "accessRole": "reader"}]})
        if path.startswith("/calendars/"):
            self.event_requests.append(request)
            parts = path.split("/")  # ['', 'calendars', cal, 'events', (id)]
            cal, eid = parts[2], parts[4] if len(parts) > 4 else None
            self.calls.append((f"event_{request.method.lower()}", token))
            assert url.params.get("sendUpdates") == "none"
            if self.events_fail:
                return httpx.Response(503, json={"error": {"code": 503, "message": "Backend Error"}})
            import json

            if request.method == "POST":
                body = json.loads(request.content)
                if (cal, body["id"]) in self.events:
                    return httpx.Response(409, json={"error": {"code": 409, "message": "duplicate",
                                                               "errors": [{"reason": "duplicate"}]}})
                self.events[(cal, body["id"])] = body
                return httpx.Response(200, json=body)
            if (cal, eid) not in self.events:
                return httpx.Response(404, json={"error": {"code": 404, "message": "Not Found"}})
            if request.method == "PATCH":
                self.events[(cal, eid)].update(json.loads(request.content))
                return httpx.Response(200, json=self.events[(cal, eid)])
            del self.events[(cal, eid)]
            return httpx.Response(204)
        raise AssertionError(f"unexpected Google call {request.method} {url}")


@pytest.fixture
def fake(monkeypatch):
    g = FakeGoogle()
    monkeypatch.setattr(google, "transport", httpx.MockTransport(g))
    monkeypatch.setattr(settings, "GOOGLE_OAUTH_CLIENT_ID", "client-id.apps.googleusercontent.com")
    monkeypatch.setattr(settings, "GOOGLE_OAUTH_CLIENT_SECRET", "client-secret")
    return g


@pytest.fixture
def bk(owner):
    a = owner
    a.app_id = a.app["id"]
    a.b = f"/apps/{a.app_id}/bookings"
    return a


def _start(a: Api) -> str:
    r = a.post("/users/me/calendar/google/connect")
    assert r.status_code == 200, r.text
    return r.json()["url"]


def _callback(client, url: str, code: str | None, **extra) -> str:
    state = parse_qs(urlparse(url).query)["state"][0]
    params = {"state": state, **({"code": code} if code else {}), **extra}
    r = client.get(CALLBACK, params=params, follow_redirects=False)
    assert r.status_code == 302, r.text
    return parse_qs(urlparse(r.headers["location"]).query)["calendar"][0]


def _connect(a: Api, fake: FakeGoogle, email: str = "olivia@gmail.com") -> None:
    url = _start(a)
    assert _callback(a.client, url, fake.issue_code(url, email)) == "connected"


def _conn(user_id: str) -> CalendarConnection | None:
    with SessionLocal() as db:
        return db.scalar(select(CalendarConnection).where(CalendarConnection.user_id == user_id))


def _expire_access_token(user_id: str) -> None:
    with SessionLocal() as db:
        c = db.scalar(select(CalendarConnection).where(CalendarConnection.user_id == user_id))
        c.access_token_expires_at = datetime.now(UTC) - timedelta(minutes=1)
        db.commit()


def _booking(booking_id: str) -> Booking:
    with SessionLocal() as db:
        return db.get(Booking, booking_id)


# ------------------------------------------------------------------ hidden without settings


def test_feature_hidden_when_google_not_configured(bk):
    r = bk.get("/users/me/calendar")
    assert r.status_code == 200 and r.json()["configured"] is False and r.json()["connected"] is False
    r = bk.post("/users/me/calendar/google/connect")
    assert r.status_code == 422 and r.json()["error"]["code"] == "CALENDAR_NOT_CONFIGURED"
    meta = bk.get(f"{bk.b}/meta").json()
    assert meta["calendar_sync"] is False and meta["hosts"][0]["calendar"] is None


# ------------------------------------------------------------------ connect


def test_connect_uses_pkce_minimal_scopes_and_encrypts_tokens(bk, fake):
    url = _start(bk)
    q = parse_qs(urlparse(url).query)
    assert url.startswith(google.AUTHORIZE_URL)
    assert q["redirect_uri"][0] == f"{settings.BACKEND_PUBLIC_URL.rstrip('/')}{CALLBACK}"
    assert set(q["scope"][0].split()) == {"openid", "email", google.SCOPE_EVENTS, google.SCOPE_FREEBUSY,
                                          google.SCOPE_CALENDAR_LIST}
    assert "https://www.googleapis.com/auth/calendar" not in q["scope"][0].split()  # never the full scope
    assert q["access_type"] == ["offline"] and q["prompt"] == ["consent"]
    # The state is signed and names the user; the verifier stays on the server, encrypted.
    st = jwt.decode(q["state"][0], settings.SECRET_KEY, algorithms=["HS256"])
    assert st["uid"] == bk.user["id"]
    with SessionLocal() as db:
        row = db.get(CalendarOAuthState, st["n"])
        assert google.pkce_challenge(decrypt_str(row.code_verifier_encrypted)) == q["code_challenge"][0]

    assert _callback(bk.client, url, fake.issue_code(url)) == "connected"
    c = _conn(bk.user["id"])
    assert c.status == "connected" and c.account_email == "olivia@gmail.com"
    assert c.refresh_token_encrypted and "rt-" not in c.refresh_token_encrypted
    assert c.access_token_encrypted and "at-" not in c.access_token_encrypted
    assert decrypt_str(c.refresh_token_encrypted).startswith("rt-")
    s = bk.get("/users/me/calendar").json()
    assert s["connected"] and s["account_email"] == "olivia@gmail.com" and s["check_conflicts"] is True
    assert not any("token" in k for k in s)  # tokens never leave the server
    # Single use: replaying the same callback is refused.
    assert _callback(bk.client, url, "code-x") == "invalid_state"


def test_oauth_state_is_signed_single_use_and_bound_to_browser_and_session(bk, fake):
    url = _start(bk)
    code = fake.issue_code(url)
    st = parse_qs(urlparse(url).query)["state"][0]
    # Forged state (wrong key) and garbage are refused.
    forged = jwt.encode({**jwt.decode(st, options={"verify_signature": False})}, "not-the-key" * 4, algorithm="HS256")
    r = bk.client.get(CALLBACK, params={"state": forged, "code": code}, follow_redirects=False)
    assert "calendar=invalid_state" in r.headers["location"]
    r = bk.client.get(CALLBACK, params={"state": "nonsense", "code": code}, follow_redirects=False)
    assert "calendar=invalid_state" in r.headers["location"]
    # The consent link opened in another browser (no binding cookie), e.g. forwarded to someone else: refused, and
    # the attempt is used up.
    other = Api().register("mallory@example.com", "Mallory")
    assert _callback(other.client, url, code) == "invalid_state"
    assert _callback(bk.client, url, code) == "invalid_state"
    assert _conn(bk.user["id"]) is None and _conn(other.user["id"]) is None
    # Another user's own binding cookie doesn't help with this user's state either.
    url = _start(bk)
    _start(other)
    assert _callback(other.client, url, fake.issue_code(url)) == "invalid_state"
    # Signed out in between: the login session the state was bound to is gone.
    url = _start(bk)
    code = fake.issue_code(url)
    assert bk.post("/auth/logout").status_code == 200
    assert _callback(bk.client, url, code) == "invalid_state"
    # Expired.
    bk.login("owner@example.com")
    url = _start(bk)
    code = fake.issue_code(url)
    with SessionLocal() as db:
        for row in db.scalars(select(CalendarOAuthState)):
            row.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        db.commit()
    assert _callback(bk.client, url, code) == "invalid_state"
    # Cancelled on Google's screen.
    url = _start(bk)
    assert _callback(bk.client, url, None, error="access_denied") == "cancelled"
    assert _conn(bk.user["id"]) is None
    assert fake.count("authorization_code") == 0  # no code was ever exchanged


def test_unticked_scopes_are_refused_and_the_grant_revoked(bk, fake):
    fake.scope = f"openid email {google.SCOPE_EVENTS}"  # free/busy unticked on Google's granular consent screen
    url = _start(bk)
    assert _callback(bk.client, url, fake.issue_code(url)) == "missing_scopes"
    assert _conn(bk.user["id"]) is None and fake.count("revoke") == 1


def test_settings_choose_calendar_and_conflicts(bk, fake):
    _connect(bk, fake)
    cals = bk.get("/users/me/calendar/calendars").json()
    assert [c["id"] for c in cals] == ["primary", "work@group.calendar.google.com"]  # writable only
    r = bk.patch("/users/me/calendar", json={"calendar_id": "holidays@group.v.calendar.google.com"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "INVALID_CALENDAR"
    r = bk.patch("/users/me/calendar", json={"calendar_id": "work@group.calendar.google.com", "check_conflicts": False})
    assert r.status_code == 200, r.text
    assert r.json()["calendar_name"] == "Site visits" and r.json()["check_conflicts"] is False


# ------------------------------------------------------------------ busy times


def test_google_busy_times_remove_slots_and_are_cached(bk, fake):
    page = _page(bk)
    day = _day()
    before = _slots(bk, page, day)
    assert _ist(day, "10:00") in before and _ist(day, "10:30") in before
    _connect(bk, fake)
    fake.busy = [{"start": _ist(day, "10:00"), "end": _ist(day, "11:00")}]
    after = _slots(bk, page, day)
    assert _ist(day, "10:00") not in after and _ist(day, "10:30") not in after
    assert _ist(day, "09:30") in after and _ist(day, "11:00") in after
    assert fake.count("freebusy") == 1
    # Cached: browsing again doesn't call Google; neither does booking (which re-checks the slot).
    _slots(bk, page, day)
    r = _book(bk, page, _ist(day, "11:00"))
    assert r.status_code == 200, r.text
    assert fake.count("freebusy") == 1
    # A busy slot can't be booked even by posting it directly.
    r = _book(bk, page, _ist(day, "10:00"), email="asha@example.com")
    assert r.status_code == 409 and r.json()["error"]["code"] == "SLOT_TAKEN"
    # "Check for conflicts" off: Google is no longer asked.
    assert bk.patch("/users/me/calendar", json={"check_conflicts": False}).status_code == 200
    assert _ist(day, "10:00") in _slots(bk, page, day)
    assert fake.count("freebusy") == 1


def test_cache_expires(bk, fake, monkeypatch):
    page = _page(bk)
    _connect(bk, fake)
    _slots(bk, page, _day())
    monkeypatch.setattr(settings, "CALENDAR_BUSY_CACHE_SECONDS", 0)
    time.sleep(0.01)
    _slots(bk, page, _day())
    assert fake.count("freebusy") == 2


def test_google_unreachable_falls_back_to_lead_orbit_bookings(bk, fake):
    page = _page(bk)
    day = _day()
    expected = _slots(bk, page, day)
    _connect(bk, fake)
    fake.busy = [{"start": _ist(day, "10:00"), "end": _ist(day, "11:00")}]
    fake.down = True
    assert _slots(bk, page, day) == expected
    r = _book(bk, page, _ist(day, "10:00"))
    assert r.status_code == 200, r.text
    # Lead Orbit's own bookings still count, and the failure is remembered briefly (no call per request).
    assert _ist(day, "10:00") not in _slots(bk, page, day)
    assert fake.count("freebusy") == 1
    assert _conn(bk.user["id"]).status == "connected"


def test_own_booking_events_do_not_block_twice_or_block_a_reschedule(bk, fake):
    page = _page(bk)
    day = _day()
    _connect(bk, fake)
    r = _book(bk, page, _ist(day, "10:00"))
    assert r.status_code == 200
    bid = r.json()["booking"]["id"]
    # Google now reports the booking's own event (10:00-10:30) merged with a meeting right after it (10:30-11:00).
    fake.busy = [{"start": _ist(day, "10:00"), "end": _ist(day, "11:00")}]
    with SessionLocal() as db:
        db.execute(calendar_busy.CalendarBusyCache.__table__.delete())
        db.commit()
    token = _booking(bid).manage_token
    got = _slots(bk, page, day, token=token)
    # Rescheduling: the booking's own time is free again, the real meeting after it is not.
    assert _ist(day, "10:00") in got and _ist(day, "10:30") not in got


def test_subtract():
    t = datetime(2026, 12, 7, tzinfo=UTC)
    h = lambda m: t + timedelta(minutes=m)  # noqa: E731
    assert calendar_busy.subtract([(h(0), h(60))], [(h(0), h(30))]) == [(h(30), h(60))]
    assert calendar_busy.subtract([(h(0), h(60))], [(h(10), h(20))]) == [(h(0), h(10)), (h(20), h(60))]
    assert calendar_busy.subtract([(h(0), h(60))], [(h(0), h(60))]) == []
    assert calendar_busy.subtract([(h(0), h(60))], [(h(90), h(120))]) == [(h(0), h(60))]
    # Fixed 14-day buckets: nearby ranges share cache entries.
    b = calendar_busy.buckets(h(30), h(90))
    assert len(b) == 1 and b[0] <= h(30) < b[0] + calendar_busy.BUCKET
    many = calendar_busy.buckets(h(30), h(90) + timedelta(days=20))
    assert many[0] == b[0] and many[-1] + calendar_busy.BUCKET >= h(90) + timedelta(days=20)
    assert all(y - x == calendar_busy.BUCKET for x, y in zip(many, many[1:], strict=False))


# ------------------------------------------------------------------ events


def test_event_follows_the_booking_lifecycle(bk, fake):
    page = _page(bk, location_type="video", location_value="https://meet.google.com/abc-defg-hij")
    day = _day()
    _connect(bk, fake)
    r = _book(bk, page, _ist(day, "10:00"))
    assert r.status_code == 200, r.text
    bid = r.json()["booking"]["id"]
    eid = calendar_events.event_id_for(bid)
    ev = fake.events[("primary", eid)]
    assert ev["summary"] == "Site visit with Ravi Kumar"
    assert ev["attendees"] == [{"email": "ravi@example.com", "displayName": "Ravi Kumar"}]
    assert ev["location"] == "https://meet.google.com/abc-defg-hij"
    assert ev["start"]["dateTime"] == _ist(day, "10:00") and "Lead Orbit" in ev["description"]
    assert all(rq.url.params["sendUpdates"] == "none" for rq in fake.event_requests)  # Google never emails them
    ref = _booking(bid).external_refs["google"]
    assert ref["event_id"] == eid and ref["calendar_id"] == "primary" and ref["user_id"] == bk.user["id"]

    # Reschedule: the same event moves; the reference follows the new booking.
    token = _booking(bid).manage_token
    r = bk.client.post(f"/api/v1/public/booking/manage/{token}/reschedule",
                       json={"start": _ist(day, "11:00"), "timezone": "Asia/Kolkata"})
    assert r.status_code == 200, r.text
    new_id = r.json()["booking"]["id"]
    assert list(fake.events) == [("primary", eid)]
    assert fake.events[("primary", eid)]["start"]["dateTime"] == _ist(day, "11:00")
    assert fake.count("event_patch") == 1
    assert "google" not in _booking(bid).external_refs
    assert _booking(new_id).external_refs["google"]["event_id"] == eid

    # Cancel: the event is deleted.
    token = _booking(new_id).manage_token
    r = bk.client.post(f"/api/v1/public/booking/manage/{token}/cancel", json={"reason": "Can't make it"})
    assert r.status_code == 200, r.text
    assert fake.events == {} and "google" not in _booking(new_id).external_refs

    # The team cancelling from Lead Orbit deletes it too; new events go to the chosen calendar.
    assert bk.patch("/users/me/calendar", json={"calendar_id": "work@group.calendar.google.com"}).status_code == 200
    r = _book(bk, page, _ist(day, "09:00"), email="asha@example.com")
    b2 = r.json()["booking"]["id"]
    assert ("work@group.calendar.google.com", calendar_events.event_id_for(b2)) in fake.events
    r = bk.post(f"{bk.b}/{b2}/status", json={"status": "cancelled", "notify_visitor": False})
    assert r.status_code == 200, r.text
    assert fake.events == {}


def test_event_sync_is_idempotent(bk, fake):
    page = _page(bk)
    _connect(bk, fake)
    bid = _book(bk, page, _ist(_day(), "10:00")).json()["booking"]["id"]
    # A retry after a create that succeeded at Google but timed out here finds the event (409) instead of duplicating.
    with SessionLocal() as db:
        b = db.get(Booking, bid)
        b.external_refs = {}
        db.commit()
    with SessionLocal() as db:
        assert calendar_events.sync(db, bid) == "created"
    with SessionLocal() as db:
        assert calendar_events.sync(db, bid) == "updated"
    assert len(fake.events) == 1


def test_google_failures_never_block_the_booking(bk, fake):
    page = _page(bk)
    day = _day()
    _connect(bk, fake)
    fake.events_fail = True  # 503 on every event call: retried, then given up
    r = _book(bk, page, _ist(day, "10:00"))
    assert r.status_code == 200, r.text
    bid = r.json()["booking"]["id"]
    assert _booking(bid).status == "confirmed" and _booking(bid).external_refs == {}
    assert fake.count("event_post") > 1  # retried
    # Once Google is back, the next sync creates it.
    fake.events_fail = False
    with SessionLocal() as db:
        assert calendar_events.sync(db, bid) == "created"


def test_hosts_without_a_calendar_are_untouched(bk, fake):
    page = _page(bk)
    r = _book(bk, page, _ist(_day(), "10:00"))
    assert r.status_code == 200
    assert fake.calls == []


# ------------------------------------------------------------------ revoked grants


def test_revoked_grant_marks_disconnected_and_notifies_once(bk, fake):
    page = _page(bk)
    day = _day()
    _connect(bk, fake)
    fake.grant_revoked = True  # the person removed Lead Orbit's access in their Google account
    _expire_access_token(bk.user["id"])
    got = _slots(bk, page, day)
    assert _ist(day, "10:00") in got
    c = _conn(bk.user["id"])
    assert c.status == "revoked" and c.refresh_token_encrypted is None and c.access_token_encrypted is None
    with SessionLocal() as db:
        notes = list(db.scalars(select(Notification).where(Notification.user_id == bk.user["id"],
                                                           Notification.type == "calendar_disconnected")))
    assert len(notes) == 1 and notes[0].link == "/account#calendar" and "Lead Orbit" in notes[0].body
    # Further requests don't ask Google or notify again; bookings still work without calendar sync.
    _slots(bk, page, day)
    r = _book(bk, page, _ist(day, "10:00"))
    assert r.status_code == 200
    with SessionLocal() as db:
        assert len(list(db.scalars(select(Notification).where(Notification.type == "calendar_disconnected")))) == 1
    s = bk.get("/users/me/calendar").json()
    assert s["status"] == "revoked" and s["connected"] is False
    assert bk.get(f"{bk.b}/meta").json()["hosts"][0]["calendar"] == "revoked"
    # Reconnecting fixes it.
    fake.grant_revoked = False
    _connect(bk, fake)
    assert _conn(bk.user["id"]).status == "connected" and _conn(bk.user["id"]).revoked_notified_at is None


def test_booking_reads_google_before_locking_the_hosts(bk, fake):
    """Booking straight away (no slot list first) still checks Google, once, before the hosts are locked; a grant
    found revoked at that moment is handled (status + notification) without waiting on the booking's locks."""
    page = _page(bk)
    day = _day()
    _connect(bk, fake)
    fake.busy = [{"start": _ist(day, "10:00"), "end": _ist(day, "11:00")}]
    r = _book(bk, page, _ist(day, "10:00"))
    assert r.status_code == 409 and fake.count("freebusy") == 1
    with SessionLocal() as db:
        db.execute(calendar_busy.CalendarBusyCache.__table__.delete())
        db.commit()
    fake.grant_revoked = True
    _expire_access_token(bk.user["id"])
    t0 = time.monotonic()
    r = _book(bk, page, _ist(day, "10:00"))
    assert r.status_code == 200, r.text
    assert time.monotonic() - t0 < 10
    assert _conn(bk.user["id"]).status == "revoked"
    with SessionLocal() as db:
        assert len(list(db.scalars(select(Notification).where(Notification.type == "calendar_disconnected")))) == 1


def test_revoked_grant_during_event_sync(bk, fake):
    page = _page(bk)
    _connect(bk, fake)
    assert bk.patch("/users/me/calendar", json={"check_conflicts": False}).status_code == 200
    fake.grant_revoked = True
    _expire_access_token(bk.user["id"])
    r = _book(bk, page, _ist(_day(), "10:00"))
    assert r.status_code == 200, r.text
    assert fake.count("freebusy") == 0 and fake.count("refresh_token") == 1  # found out while adding the event
    assert _conn(bk.user["id"]).status == "revoked" and fake.events == {}
    assert _booking(r.json()["booking"]["id"]).status == "confirmed"
    with SessionLocal() as db:
        assert len(list(db.scalars(select(Notification).where(Notification.type == "calendar_disconnected")))) == 1


def test_disconnect_revokes_the_grant(bk, fake):
    _connect(bk, fake)
    rt = decrypt_str(_conn(bk.user["id"]).refresh_token_encrypted)
    assert bk.delete("/users/me/calendar").status_code == 204
    assert fake.revoked_tokens == [rt] and _conn(bk.user["id"]) is None
    assert bk.delete("/users/me/calendar").status_code == 404


# ------------------------------------------------------------------ isolation


def test_connections_are_per_user_and_tenant_isolated(bk, fake):
    page = _page(bk)
    day = _day()
    _connect(bk, fake, "olivia@gmail.com")
    olivia_token_prefix = next(iter(fake.refresh_tokens.values()))
    # Another organization's owner: their own (absent) connection, their own pages.
    other = Api().register("bob@example.com", "Bob Other")
    other.org = other.create_org("Other Co")
    other.app = other.create_app(other.org["id"])
    other.app_id, other.b = other.app["id"], f"/apps/{other.app['id']}/bookings"
    s = other.get("/users/me/calendar").json()
    assert s["connected"] is False and s["account_email"] is None
    assert other.delete("/users/me/calendar").status_code == 404
    assert _conn(bk.user["id"]).status == "connected"  # untouched
    meta = other.get(f"{other.b}/meta").json()
    assert [h["id"] for h in meta["hosts"]] == [other.user["id"]] and meta["hosts"][0]["calendar"] == "not_connected"
    # Olivia's busy times never affect Bob's page, and Bob's bookings never go to Olivia's calendar.
    fake.busy = [{"start": _ist(day, "10:00"), "end": _ist(day, "11:00")}]
    other_page = _page(other)
    assert _ist(day, "10:00") in _slots(other, other_page, day)
    assert fake.count("freebusy") == 0
    r = _book(other, other_page, _ist(day, "10:00"))
    assert r.status_code == 200
    assert fake.events == {}
    # Bob connects his own Google account: his events use his token, Olivia's use hers.
    _connect(other, fake, "bob@gmail.com")
    r = _book(other, other_page, _ist(day, "11:00"), email="asha@example.com")
    assert r.status_code == 200
    bob_ref = _booking(r.json()["booking"]["id"]).external_refs["google"]
    assert bob_ref["user_id"] == other.user["id"] and bob_ref["connection_id"] == _conn(other.user["id"]).id
    _book(bk, page, _ist(day, "11:00"), email="asha@example.com")
    post_tokens = [tok for kind, tok in fake.calls if kind == "event_post"]
    assert len(post_tokens) == 2 and not post_tokens[0].startswith(olivia_token_prefix) \
        and post_tokens[1].startswith(olivia_token_prefix)
    # The state of one user's connect attempt can't attach a Google account to another user.
    url = _start(bk)
    assert _callback(other.client, url, fake.issue_code(url, "mallory@gmail.com")) == "invalid_state"
    assert _conn(bk.user["id"]).account_email == "olivia@gmail.com"
    assert _conn(other.user["id"]).account_email == "bob@gmail.com"
