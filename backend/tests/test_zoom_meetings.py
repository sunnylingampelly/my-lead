"""Zoom meetings for bookings: connecting Zoom (alongside any calendar, PKCE, meeting:write scope, email from
/users/me), the Zoom page rule (every host on Zoom), a meeting per booking (link emailed and shown, moved on
reschedule, deleted on cancel), and a revoked grant.

Zoom is a fake behind httpx.MockTransport: nothing here reaches the network."""
import json
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from app.core.config import settings
from app.core.database import SessionLocal
from app.models.calendar import CalendarConnection
from app.services.calendar import zoom
from tests.conftest import mailbox
from tests.test_booking_pages import _book, _day, _ist, _page
from tests.test_calendar_sync import _booking

CALLBACK = "/api/v1/integrations/zoom/oauth/callback"


class FakeZoom:
    def __init__(self):
        self.challenges: dict[str, str] = {}
        self.n = 0
        self.grant_revoked = False
        self.scope = "meeting:write:meeting user:read:user"
        self.meetings: dict[str, dict] = {}
        self.calls: list[str] = []

    def issue_code(self, auth_url: str) -> str:
        q = parse_qs(urlparse(auth_url).query)
        self.n += 1
        code = f"zcode-{self.n}"
        self.challenges[code] = q["code_challenge"][0]
        return code

    def __call__(self, request: httpx.Request) -> httpx.Response:
        url = request.url
        if url.host == "zoom.us":
            assert request.headers["authorization"].startswith("Basic ")
            form = parse_qs(request.content.decode())
            if url.path == "/oauth/revoke":
                self.calls.append("revoke")
                return httpx.Response(200, json={"status": "success"})
            self.n += 1
            if form["grant_type"][0] == "authorization_code":
                code = form["code"][0]
                if code not in self.challenges or \
                        zoom.pkce_challenge(form["code_verifier"][0]) != self.challenges.pop(code):
                    return httpx.Response(400, json={"error": "invalid_grant"})
            elif self.grant_revoked:
                return httpx.Response(400, json={"reason": "Invalid Token!", "error": "invalid_request"})
            return httpx.Response(200, json={"access_token": f"zat-{self.n}", "refresh_token": f"zrt-{self.n}",
                                             "expires_in": 3599, "scope": self.scope})
        assert url.host == "api.zoom.us" and request.headers["authorization"].startswith("Bearer zat-")
        path = url.path.removeprefix("/v2")
        self.calls.append(f"{request.method} {path}")
        if path == "/users/me":
            return httpx.Response(200, json={"email": "olivia@zoom.example"})
        if path == "/users/me/meetings":
            body = json.loads(request.content)
            mid = str(8000000000 + len(self.meetings) + 1)
            self.meetings[mid] = {**body, "id": int(mid), "join_url": f"https://us05web.zoom.us/j/{mid}?pwd=x"}
            return httpx.Response(201, json=self.meetings[mid])
        mid = path.removeprefix("/meetings/")
        if mid not in self.meetings:
            return httpx.Response(404, json={"code": 3001, "message": "Meeting does not exist"})
        if request.method == "PATCH":
            self.meetings[mid].update(json.loads(request.content))
            return httpx.Response(204)
        del self.meetings[mid]
        return httpx.Response(204)


@pytest.fixture
def zm(monkeypatch):
    z = FakeZoom()
    monkeypatch.setattr(zoom, "transport", httpx.MockTransport(z))
    monkeypatch.setattr(settings, "ZOOM_CLIENT_ID", "zoom-client")
    monkeypatch.setattr(settings, "ZOOM_CLIENT_SECRET", "zoom-secret")
    return z


@pytest.fixture
def bk(owner):
    a = owner
    a.app_id = a.app["id"]
    a.b = f"/apps/{a.app_id}/bookings"
    return a


def _connect(a, z: FakeZoom) -> str:
    r = a.post("/users/me/calendar/zoom/connect")
    assert r.status_code == 200, r.text
    url = r.json()["url"]
    state = parse_qs(urlparse(url).query)["state"][0]
    r = a.client.get(CALLBACK, params={"state": state, "code": z.issue_code(url)}, follow_redirects=False)
    assert r.status_code == 302, r.text
    return parse_qs(urlparse(r.headers["location"]).query)["calendar"][0]


def _zoom_conn(user_id: str) -> CalendarConnection | None:
    with SessionLocal() as db:
        return db.query(CalendarConnection).filter_by(user_id=user_id, provider="zoom").one_or_none()


def test_connect_zoom(bk, zm):
    s = bk.get("/users/me/calendar").json()
    assert s["zoom"] == {"configured": True, "status": "not_connected", "connected": False, "account_email": None}
    assert _connect(bk, zm) == "connected"
    s = bk.get("/users/me/calendar").json()
    assert s["zoom"]["connected"] and s["zoom"]["account_email"] == "olivia@zoom.example"
    assert s["connected"] is False  # Zoom isn't a calendar
    zm.scope = "user:read:user"
    assert _connect(bk, zm) == "missing_scopes"
    assert bk.delete("/users/me/calendar/zoom").status_code == 204
    assert _zoom_conn(bk.user["id"]) is None and "revoke" in zm.calls


def test_zoom_meeting_per_booking(bk, zm):
    page = _page(bk)
    r = bk.patch(f"{bk.b}/pages/{page['id']}", json={"location_type": "zoom"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "MEET_NEEDS_CALENDAR"
    _connect(bk, zm)
    page = _page(bk, name="Demo", location_type="zoom")
    assert bk.get(f"{bk.b}/meta").json()["hosts"][0]["zoom"] is True
    day = _day()
    r = _book(bk, page, _ist(day, "10:00"))
    assert r.status_code == 200, r.text
    bid = r.json()["booking"]["id"]
    [m] = zm.meetings.values()
    assert m["start_time"] == _ist(day, "10:00") and m["duration"] == 30 and m["topic"] == "Demo with Ravi Kumar"
    refs = _booking(bid).external_refs
    assert refs["meeting"] == {"provider": "zoom", "url": m["join_url"]}
    mails = mailbox("ravi@example.com")
    assert "Zoom (we'll email you the link)" in mails[0]["text"]
    assert mails[-1]["subject"].startswith("Your Zoom link") and m["join_url"] in mails[-1]["text"]
    assert bk.get(f"{bk.b}/{bid}").json()["meeting_url"] == m["join_url"]

    # Reschedule: the same meeting moves; cancel deletes it.
    token = _booking(bid).manage_token
    r = bk.client.post(f"/api/v1/public/booking/manage/{token}/reschedule",
                       json={"start": _ist(day, "11:00"), "timezone": "Asia/Kolkata"})
    new_id = r.json()["booking"]["id"]
    assert len(zm.meetings) == 1 and next(iter(zm.meetings.values()))["start_time"] == _ist(day, "11:00")
    assert _booking(new_id).external_refs["meeting"]["url"] == m["join_url"]
    assert "zoom" not in _booking(bid).external_refs
    r = bk.client.post(f"/api/v1/public/booking/manage/{_booking(new_id).manage_token}/cancel", json={})
    assert r.status_code == 200 and zm.meetings == {}
    assert "meeting" not in _booking(new_id).external_refs


def test_revoked_zoom_grant(bk, zm):
    _connect(bk, zm)
    page = _page(bk, location_type="zoom")
    from datetime import UTC, datetime, timedelta

    with SessionLocal() as db:
        c = db.query(CalendarConnection).filter_by(user_id=bk.user["id"], provider="zoom").one()
        c.access_token_expires_at = datetime.now(UTC) - timedelta(minutes=1)
        db.commit()
    zm.grant_revoked = True
    r = _book(bk, page, _ist(_day(), "10:00"))
    assert r.status_code == 200, r.text  # the booking stands without a meeting
    assert zm.meetings == {} and _zoom_conn(bk.user["id"]).status == "revoked"
    assert bk.get("/users/me/calendar").json()["zoom"]["status"] == "revoked"
