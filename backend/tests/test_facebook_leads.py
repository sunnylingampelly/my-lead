"""Facebook & Instagram lead ads: a lead source connected to a Facebook Page. Test Page, Meta's signed leadgen
webhook, dedupe on Meta's lead id, form filter, one Page per source, and the real Graph API flow (mocked)."""
import hashlib
import hmac
import json
from datetime import timedelta

import httpx
import pytest
from sqlalchemy import select

from app.core.config import settings
from app.core.crypto import encrypt_str
from app.core.database import SessionLocal
from app.models import Contact, CrmNote
from app.models.lead_sources import MetaLeadPage
from app.providers.whatsapp import client as meta_http
from app.services.lead_sources import facebook
from app.utils.time import utcnow


@pytest.fixture(autouse=True)
def _meta_secret(monkeypatch):
    monkeypatch.setattr(settings, "META_APP_SECRET", "test-app-secret")
    monkeypatch.setattr(settings, "LEAD_ADS_ENABLED", True)
    yield
    meta_http.transport = None


@pytest.fixture
def fb(owner):
    owner.base = f"/apps/{owner.app['id']}"
    r = owner.post(f"{owner.base}/lead-sources", json={"name": "Facebook ads", "kind": "facebook"})
    assert r.status_code == 201, r.text
    owner.src = r.json()
    assert owner.src["facebook"]["status"] == "not_connected" and not owner.src["facebook"]["live"]
    owner.fb = f"{owner.base}/lead-sources/{owner.src['id']}/facebook"
    return owner


def signed(body: bytes) -> dict:
    return {"X-Hub-Signature-256": "sha256=" + hmac.new(b"test-app-secret", body, hashlib.sha256).hexdigest(),
            "Content-Type": "application/json"}


def leadgen(page_id: str, leadgen_id: str, form_id: str = "sim-form-1") -> bytes:
    return json.dumps({"object": "page", "entry": [{"id": page_id, "time": 1, "changes": [{"field": "leadgen", "value": {
        "leadgen_id": leadgen_id, "page_id": page_id, "form_id": form_id, "created_time": 1}}]}]}).encode()


def contacts(app_id: str) -> list[Contact]:
    with SessionLocal() as db:
        return list(db.scalars(select(Contact).where(Contact.application_id == app_id)))


def test_test_page_leads_webhook_dedupe_and_form_filter(fb):
    a = fb
    # Before a Page is connected the real sign-in refuses on a server without Meta keys; a test Page works.
    assert a.post(f"{a.fb}/connect").json()["error"]["code"] == "META_NOT_CONFIGURED"
    r = a.post(f"{a.fb}/connect-test")
    assert r.status_code == 200 and r.json()["facebook"]["connected"] and r.json()["facebook"]["simulated"]
    assert [f["id"] for f in a.get(f"{a.fb}/forms").json()] == ["sim-form-1"]

    # A lead "from Instagram" through the same path as the webhook.
    t = a.post(f"{a.fb}/test-lead", json={"platform": "ig"})
    assert t.status_code == 200 and t.json()["added"] == 1
    cs = contacts(a.app["id"])
    assert len(cs) == 1 and cs[0].city == "Pune" and cs[0].source
    with SessionLocal() as db:
        note = db.scalar(select(CrmNote).where(CrmNote.contact_id == cs[0].id))
    assert note and "Instagram" in note.body and "2BHK" in note.body

    # Meta's signed webhook: the lead is read with the Page token and added once, however often Meta repeats it.
    page_id = f"sim-page-{a.src['id']}"
    body = leadgen(page_id, "lead-123")
    c = a.client
    unsigned = c.post("/api/v1/public/meta/webhook", content=body, headers={"Content-Type": "application/json"})
    assert unsigned.status_code == 401
    assert c.post("/api/v1/public/meta/webhook", content=body, headers=signed(body)).status_code == 200
    again = leadgen(page_id, "lead-123").replace(b'"time": 1', b'"time": 2')  # a retry with a new envelope
    assert c.post("/api/v1/public/meta/webhook", content=again, headers=signed(again)).status_code == 200
    assert len(contacts(a.app["id"])) == 2
    deliveries = a.get(f"{a.base}/lead-sources/{a.src['id']}/deliveries").json()
    assert sum(1 for d in deliveries if d["outcome"] == "duplicate") == 1

    # Only the chosen forms are taken in.
    assert a.put(f"{a.fb}/forms", json={"form_ids": ["another-form"]}).status_code == 200
    other = leadgen(page_id, "lead-456")
    c.post("/api/v1/public/meta/webhook", content=other, headers=signed(other))
    assert len(contacts(a.app["id"])) == 2

    # A Page belongs to one source: a lead for an unknown Page is ignored.
    stray = leadgen("someone-elses-page", "lead-789")
    c.post("/api/v1/public/meta/webhook", content=stray, headers=signed(stray))
    assert len(contacts(a.app["id"])) == 2

    # Disconnect: further leads are ignored.
    assert a.delete(a.fb).json()["facebook"]["status"] == "disconnected"
    a.put(f"{a.fb}/forms", json={"form_ids": []})
    late = leadgen(page_id, "lead-999")
    c.post("/api/v1/public/meta/webhook", content=late, headers=signed(late))
    assert len(contacts(a.app["id"])) == 2


def test_only_facebook_sources_and_permissions(fb, api_factory):
    from tests.conftest import invite_and_join

    a = fb
    g = a.post(f"{a.base}/lead-sources", json={"name": "Site", "kind": "generic"}).json()
    assert a.post(f"{a.base}/lead-sources/{g['id']}/facebook/connect-test").json()["error"]["code"] == "NOT_FACEBOOK"
    other = api_factory().register("other@example.com")
    other.org = other.create_org("Other")
    other.app = other.create_app(other.org["id"])
    assert other.post(f"/apps/{other.app['id']}/lead-sources/{a.src['id']}/facebook/connect-test").status_code == 404
    viewer = invite_and_join(a, "viewer@example.com", "viewer", [a.app["id"]])
    assert viewer.post(f"{a.fb}/connect-test").status_code == 403


def test_callback_rejects_a_bad_state(fb):
    r = fb.client.get("/api/v1/integrations/facebook-leads/callback", params={"code": "x", "state": "nope"},
                      follow_redirects=False)
    assert r.status_code == 302 and r.headers["location"].endswith("?facebook=invalid_state")


def test_real_page_flow_with_mocked_meta(fb, monkeypatch):
    """Choose a Page from the Facebook Login result, subscribe it, take a webhook lead and poll missed ones."""
    a = fb
    monkeypatch.setattr(settings, "LEAD_ADS_MODE", "live")
    monkeypatch.setattr(settings, "META_APP_ID", "123")
    calls: list[tuple[str, str]] = []

    def lead(i: str) -> dict:
        return {"id": i, "form_id": "form-1", "platform": "fb", "campaign_name": "Diwali",
                "field_data": [{"name": "full_name", "values": [f"Lead {i}"]},
                               {"name": "phone_number", "values": [f"+91987650{i[-4:]}"]}]}

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append((req.method, req.url.path))
        assert "access_token" not in str(req.url) and "client_secret" not in str(req.url)  # never in a URL
        p = req.url.path
        if p.endswith("/subscribed_apps"):
            return httpx.Response(200, json={"success": True})
        if p.endswith("/leadgen_forms"):
            return httpx.Response(200, json={"data": [{"id": "form-1", "name": "Diwali form", "status": "ACTIVE"}]})
        if p.endswith("/form-1/leads"):
            return httpx.Response(200, json={"data": [lead("1001"), lead("2002")], "paging": {}})
        if p.endswith("/1001"):
            return httpx.Response(200, json=lead("1001"))
        return httpx.Response(404, json={"error": {"message": "unexpected", "code": 100}})

    meta_http.transport = httpx.MockTransport(handler)
    with SessionLocal() as db:
        from app.models import LeadSource

        s = db.get(LeadSource, a.src["id"])
        p = MetaLeadPage(organization_id=s.organization_id, application_id=s.application_id, source_id=s.id,
                         status="pending", form_ids=[], simulated=False,
                         pending_pages_encrypted=encrypt_str(json.dumps([{"id": "777", "name": "Sharma Interiors",
                                                                         "access_token": "PAGE-TOKEN"}])),
                         pending_expires_at=utcnow() + timedelta(minutes=10))
        db.add(p)
        db.commit()
    pages = a.get(f"{a.fb}/pages").json()
    assert pages == [{"id": "777", "name": "Sharma Interiors", "in_use": False}]  # no token leaves the server
    r = a.post(f"{a.fb}/page", json={"page_id": "777"})
    assert r.status_code == 200, r.text
    assert r.json()["facebook"]["page_name"] == "Sharma Interiors" and ("POST", "/v23.0/777/subscribed_apps") in calls

    body = leadgen("777", "1001", "form-1")
    assert a.client.post("/api/v1/public/meta/webhook", content=body, headers=signed(body)).status_code == 200
    assert len(contacts(a.app["id"])) == 1
    # The poll picks up 2002 (missed by the webhook) and skips 1001 (already received).
    assert a.post(f"{a.fb}/fetch", json={"days": 3}).json() == {"added": 1, "error": None}
    assert len(contacts(a.app["id"])) == 2

    # A revoked token: the Page is marked as needing a reconnect.
    expired = {"error": {"message": "Session expired", "code": 190}}
    meta_http.transport = httpx.MockTransport(lambda req: httpx.Response(400, json=expired))
    r = a.post(f"{a.fb}/fetch")
    assert r.status_code == 200 and "Session expired" in r.json()["error"]
    assert a.get(f"{a.base}/lead-sources/{a.src['id']}").json()["facebook"]["status"] == "error"


def test_one_page_one_source(fb):
    a = fb
    a.post(f"{a.fb}/connect-test")
    second = a.post(f"{a.base}/lead-sources", json={"name": "Facebook 2", "kind": "facebook"}).json()
    with SessionLocal() as db:
        assert facebook.in_use_elsewhere(db, f"sim-page-{a.src['id']}", second["id"])
        assert not facebook.in_use_elsewhere(db, f"sim-page-{a.src['id']}", a.src["id"])
