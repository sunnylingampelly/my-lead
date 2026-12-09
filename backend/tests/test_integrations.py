"""Integrations: the public API for forms, submissions, booking pages, bookings, lists and campaigns; REST hooks for
Zapier / Make (subscribe, samples, unsubscribe, scopes) and the quote.accepted / payment.received events; Google
Sheets sync (connect with drive.file only, a feed creates a spreadsheet with a header row, events append RAW rows,
a deleted spreadsheet turns the feed off).

Google and customers' servers are fakes: nothing here reaches the network."""
import json
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from sqlalchemy import select

from app.core.config import settings
from app.core.database import SessionLocal
from app.models.email import EmailCampaign
from app.models.sheets import SheetFeed
from app.services.calendar import google
from app.services.integrations import sheets
from tests.test_booking_pages import _book, _day, _ist, _page
from tests.test_calendar_sync import FakeGoogle
from tests.test_forms import CONTACT, _create, _publish, _submit
from tests.test_outbound_webhooks import URL, receiver  # noqa: F401 - `receiver` is a fixture
from tests.test_public_api import _key, _pub


@pytest.fixture
def it(owner):
    a = owner
    a.app_id = a.app["id"]
    a.key = _key(a)
    a.f = f"/apps/{a.app_id}/forms"
    a.b = f"/apps/{a.app_id}/bookings"
    return a


# ------------------------------------------------------------------ public API: forms, bookings, lists, campaigns


def test_forms_and_submissions(it):
    form = _publish(it, _create(it))
    assert _submit(it, form, CONTACT).status_code == 200
    r = _pub(it, it.key, "GET", "/forms")
    assert r.status_code == 200, r.text
    [f] = r.json()["items"]
    assert f["id"] == form["id"] and any(x["label"] for x in f["fields"])
    r = _pub(it, it.key, "GET", f"/forms/{form['id']}/submissions")
    body = r.json()
    assert body["total"] == 1
    sub = body["items"][0]
    assert sub["contact_id"] and "Need a quote" in sub["values"].values()
    assert "Need a quote" in sub["answers"].values()
    assert _pub(it, it.key, "GET", "/forms/nope/submissions").status_code == 404


def test_booking_pages_bookings_and_cancel(it):
    page = _page(it)
    bid = _book(it, page, _ist(_day(), "10:00")).json()["booking"]["id"]
    pages = _pub(it, it.key, "GET", "/booking-pages").json()["items"]
    assert pages[0]["id"] == page["id"] and pages[0]["url"].endswith(f"/embed/book/{page['slug']}")
    r = _pub(it, it.key, "GET", "/bookings", params={"status": "confirmed"})
    assert [b["id"] for b in r.json()["items"]] == [bid]
    r = _pub(it, it.key, "POST", f"/bookings/{bid}/cancel", json={"reason": "Host unwell", "notify_visitor": False})
    assert r.status_code == 200 and r.json()["status"] == "cancelled" and r.json()["cancel_reason"] == "Host unwell"
    read_only = _key(it, scopes=("read",), name="Reports")
    assert _pub(it, read_only, "POST", f"/bookings/{bid}/cancel", json={}).status_code == 403


def test_lists_and_campaigns(it):
    li = it.post(f"/apps/{it.app_id}/lists", json={"name": "Webinar"}).json()
    c = _pub(it, it.key, "POST", "/contacts", json={"email": "neha@example.com"}).json()
    assert [x["name"] for x in _pub(it, it.key, "GET", "/lists").json()["items"]] == ["Webinar"]
    r = _pub(it, it.key, "POST", f"/lists/{li['id']}/contacts", json={"contact_ids": [c["id"]]})
    assert r.status_code == 200 and r.json()["added"] == 1
    with SessionLocal() as db:
        db.add(EmailCampaign(organization_id=it.org["id"], application_id=it.app_id, name="Diwali offer",
                             status="completed", subject="20% off", audience={}, links=[], excluded={}))
        db.commit()
    r = _pub(it, it.key, "GET", "/campaigns")
    [camp] = r.json()["items"]
    assert camp["name"] == "Diwali offer" and camp["stats"]["sent"] == 0
    assert _pub(it, it.key, "GET", f"/campaigns/{camp['id']}").json()["subject"] == "20% off"


# ------------------------------------------------------------------ REST hooks


def test_rest_hooks_subscribe_receive_and_unsubscribe(it, receiver):  # noqa: F811
    r = _pub(it, it.key, "POST", "/hooks", json={"target_url": URL, "event": "contact.created", "source": "Zapier"})
    assert r.status_code == 201, r.text
    hook = r.json()
    assert hook["event"] == "contact.created" and hook["target_url"] == URL
    eps = it.get(f"/apps/{it.app_id}/developers/webhooks").json()
    assert eps[0]["description"] == "[hook] Zapier"
    _pub(it, it.key, "POST", "/contacts", json={"email": "ravi@example.com"})
    assert [e["data"]["contact"]["email"] for e in receiver.events("contact.created")] == ["ravi@example.com"]
    samples = _pub(it, it.key, "GET", "/hooks/samples/contact.created").json()
    assert samples[0]["data"]["contact"]["email"] == "ravi@example.com"
    made_up = _pub(it, it.key, "GET", "/hooks/samples/payment.received").json()
    assert made_up[0]["data"]["payment"]["amount"] == 10000.0

    assert _pub(it, it.key, "POST", "/hooks", json={"target_url": URL, "event": "nope"}).status_code == 422
    read_only = _key(it, scopes=("read",), name="Reports")
    assert _pub(it, read_only, "POST", "/hooks", json={"target_url": URL, "event": "deal.won"}).status_code == 403
    # Only hooks can be removed through the API (not webhooks the team set up).
    team = it.post(f"/apps/{it.app_id}/developers/webhooks", json={"url": URL, "events": ["deal.won"]}).json()
    assert _pub(it, it.key, "DELETE", f"/hooks/{team['id']}").status_code == 404
    assert _pub(it, it.key, "DELETE", f"/hooks/{hook['id']}").status_code == 204
    _pub(it, it.key, "POST", "/contacts", json={"email": "asha@example.com"})
    assert len(receiver.events("contact.created")) == 1


def test_payment_received_event(it, receiver):  # noqa: F811
    it.patch(f"/apps/{it.app_id}/crm/quote-settings", json={"upi_id": "clinic@okicici"})
    page = _page(it, price=500)
    _pub(it, it.key, "POST", "/hooks", json={"target_url": URL, "event": "payment.received"})
    bid = _book(it, page, _ist(_day(), "10:00")).json()["booking"]["id"]
    pay = it.get(f"{it.b}/{bid}").json()["payment"]
    assert it.post(f"/apps/{it.app_id}/crm/payment-requests/{pay['id']}/confirm").status_code == 200
    [ev] = receiver.events("payment.received")
    assert ev["data"]["payment"]["amount"] == 500.0 and ev["data"]["payment"]["booking_id"] == bid
    assert ev["data"]["contact"]["email"] == "ravi@example.com"


# ------------------------------------------------------------------ Google Sheets


class FakeSheets(FakeGoogle):
    def __init__(self):
        super().__init__()
        self.scope = f"openid email {sheets.SCOPE}"
        self.sheets: dict[str, list[list]] = {}
        self.append_params: list[dict] = []
        self.gone: set[str] = set()

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url.host != "sheets.googleapis.com":
            return super().__call__(request)
        path = request.url.path.removeprefix("/v4/spreadsheets")
        body = json.loads(request.content) if request.content else {}
        if request.method == "POST" and path == "":
            sid = f"sheet{len(self.sheets) + 1}"
            self.sheets[sid] = []
            return httpx.Response(200, json={"spreadsheetId": sid,
                                             "spreadsheetUrl": f"https://docs.google.com/spreadsheets/d/{sid}/edit"})
        sid = path.split("/")[1]
        if sid in self.gone:
            return httpx.Response(404, json={"error": {"code": 404, "message": "Requested entity was not found."}})
        assert path.endswith(":append")
        self.append_params.append(dict(request.url.params))
        self.sheets[sid].extend(body["values"])
        return httpx.Response(200, json={"updates": {"updatedRows": len(body["values"])}})


@pytest.fixture
def gs(monkeypatch):
    g = FakeSheets()
    monkeypatch.setattr(google, "transport", httpx.MockTransport(g))
    monkeypatch.setattr(settings, "GOOGLE_OAUTH_CLIENT_ID", "client-id.apps.googleusercontent.com")
    monkeypatch.setattr(settings, "GOOGLE_OAUTH_CLIENT_SECRET", "client-secret")
    return g


def _connect_sheets(a, g: FakeSheets) -> str:
    r = a.post(f"/apps/{a.app_id}/integrations/google-sheets/connect")
    assert r.status_code == 200, r.text
    url = r.json()["url"]
    q = parse_qs(urlparse(url).query)
    assert set(q["scope"][0].split()) == {"openid", "email", sheets.SCOPE}  # never the whole Drive
    r = a.client.get("/api/v1/integrations/google-sheets/oauth/callback",
                     params={"state": q["state"][0], "code": g.issue_code(url)}, follow_redirects=False)
    assert r.status_code == 302, r.text
    return parse_qs(urlparse(r.headers["location"]).query)["sheets"][0]


def test_sheets_feed_appends_form_submissions(it, gs):
    base = f"/apps/{it.app_id}/integrations/google-sheets"
    s = it.get(base).json()
    assert s["configured"] and not s["connected"]
    assert it.post(f"{base}/feeds", json={"event": "form.submitted"}).status_code == 422  # not connected
    assert _connect_sheets(it, gs) == "connected"
    s = it.get(base).json()
    assert s["connected"] and s["account_email"] == "olivia@gmail.com"

    form = _publish(it, _create(it))
    r = it.post(f"{base}/feeds", json={"event": "form.submitted", "form_id": form["id"]})
    assert r.status_code == 201, r.text
    feed = r.json()
    assert feed["spreadsheet_url"].startswith("https://docs.google.com/spreadsheets/d/sheet1")
    header = gs.sheets["sheet1"][0]
    assert header[:6] == ["Submitted at", "Form", "Name", "Email", "Phone", "Company"] and "Page" in header

    r = _submit(it, form, {**CONTACT, "message": "=HYPERLINK(\"http://evil\")"})
    assert r.status_code == 200, r.text
    row = gs.sheets["sheet1"][1]
    assert row[1] == "Contact us" and row[3] == "asha@example.com"
    assert "=HYPERLINK(\"http://evil\")" in row  # sent RAW: stays text in the sheet
    assert all(p["valueInputOption"] == "RAW" for p in gs.append_params)
    assert it.get(base).json()["feeds"][0]["rows_sent"] == 1

    # A contact feed gets new contacts; the form feed only its form's submissions.
    it.post(f"{base}/feeds", json={"event": "contact.created"})
    _pub(it, it.key, "POST", "/contacts", json={"email": "neha@example.com", "first_name": "Neha"})
    assert gs.sheets["sheet2"][1][2] == "neha@example.com" and len(gs.sheets["sheet1"]) == 2

    # The spreadsheet was deleted in Drive: the feed turns itself off.
    gs.gone.add("sheet2")
    _pub(it, it.key, "POST", "/contacts", json={"email": "arjun@example.com"})
    with SessionLocal() as db:
        f = db.scalar(select(SheetFeed).where(SheetFeed.spreadsheet_id == "sheet2"))
        assert f.enabled is False and "deleted" in f.last_error

    assert it.delete(f"{base}/feeds/{feed['id']}").status_code == 204
    assert it.delete(base).status_code == 204
    assert it.get(base).json()["connected"] is False


def test_sheets_needs_settings_permission(it, gs):
    from tests.conftest import invite_and_join

    viewer = invite_and_join(it, "viewer@example.com", "viewer", [it.app_id])
    assert viewer.post(f"/apps/{it.app_id}/integrations/google-sheets/connect").status_code == 403
