"""Public REST API (/api/public/v1): API keys (shown once, hashed, revoke, last used), authentication, scopes,
tenant isolation, the Pro gate, contact upsert by email/phone, tags and notes, deals (create, stage move, won/lost),
tasks, pipelines, updated_since paging and the per-key rate limit."""
import pytest
from sqlalchemy import select

from app.core.config import settings
from app.core.database import SessionLocal
from app.models import Contact, CrmEvent, CrmNote, CrmTask
from app.models.developers import ApiKey
from app.services.developers.api_keys import hash_key
from tests.conftest import Api, invite_and_join, make_pro

V1 = "/api/public/v1"


def _key(a: Api, scopes=("read", "write"), name="Zapier") -> str:
    r = a.post(f"/apps/{a.app['id']}/developers/keys", json={"name": name, "scopes": list(scopes)})
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["key"].startswith("lo_live_") and body["key_prefix"] == body["key"][:16]
    return body["key"]


def _pub(a: Api, key: str, method: str, path: str, **kw):
    return a.client.request(method, f"{V1}{path}", headers={"Authorization": f"Bearer {key}"}, **kw)


@pytest.fixture
def dev(owner):
    owner.key = _key(owner)
    return owner


# ------------------------------------------------------------------ keys and auth

def test_key_shown_once_stored_hashed_and_revocable(owner):
    a = owner
    key = _key(a, ("read",), "Reporting")
    with SessionLocal() as db:
        row = db.scalar(select(ApiKey))
        assert row.key_hash == hash_key(key) and key not in (row.key_hash, row.key_prefix)
        assert row.scopes == ["read"] and row.last_used_at is None
    listed = a.get(f"/apps/{a.app['id']}/developers/keys").json()
    assert len(listed) == 1 and "key" not in listed[0] and listed[0]["created_by"] == "Olivia Owner"

    me = _pub(a, key, "GET", "/me")
    assert me.status_code == 200, me.text
    assert me.json()["application"]["id"] == a.app["id"] and me.json()["key"]["scopes"] == ["read"]
    assert me.headers["X-RateLimit-Limit"] == str(settings.PUBLIC_API_RATE_LIMIT_PER_MINUTE)
    assert a.get(f"/apps/{a.app['id']}/developers/keys").json()[0]["last_used_at"] is not None

    r = a.post(f"/apps/{a.app['id']}/developers/keys/{listed[0]['id']}/revoke")
    assert r.status_code == 200 and r.json()["revoked_at"]
    r = _pub(a, key, "GET", "/me")
    assert r.status_code == 401 and r.json()["error"]["code"] == "INVALID_API_KEY"


def test_authentication_errors_and_separation_from_app_api(dev):
    a = dev
    r = a.client.get(f"{V1}/contacts")
    assert r.status_code == 401 and r.json()["error"]["code"] == "API_KEY_REQUIRED"
    assert r.json()["error"]["request_id"]
    assert _pub(a, "lo_live_nope", "GET", "/contacts").json()["error"]["code"] == "INVALID_API_KEY"
    # The signed-in user's token is not an API key...
    assert _pub(a, a.token, "GET", "/contacts").status_code == 401
    # ...and an API key is not accepted by the app's own API.
    r = a.client.get(f"/api/v1/apps/{a.app['id']}/crm/deals", headers={"Authorization": f"Bearer {a.key}"})
    assert r.status_code == 401


def test_only_settings_managers_create_keys(dev):
    a = dev
    viewer = invite_and_join(a, "viewer@example.com", "viewer", [a.app["id"]])
    r = viewer.post(f"/apps/{a.app['id']}/developers/keys", json={"name": "Mine", "scopes": ["read"]})
    assert r.status_code == 403
    assert viewer.get(f"/apps/{a.app['id']}/developers/keys").status_code == 403
    assert a.post(f"/apps/{a.app['id']}/developers/keys", json={"name": "Bad", "scopes": ["admin"]}).status_code == 422


def test_read_scope_cannot_write(owner):
    a = owner
    key = _key(a, ("read",))
    assert _pub(a, key, "GET", "/contacts").status_code == 200
    r = _pub(a, key, "POST", "/contacts", json={"email": "ro@example.com"})
    assert r.status_code == 403 and r.json()["error"]["code"] == "INSUFFICIENT_SCOPE"
    assert _pub(a, key, "POST", "/tasks", json={"title": "Call"}).status_code == 403


def test_tenant_isolation(dev):
    a = dev
    other = Api().register("other@example.com", "Oscar Other")
    other.org = other.create_org("Other Co")
    other.app = other.create_app(other.org["id"], "Other App")
    other_key = _key(other)
    mine = _pub(a, a.key, "POST", "/contacts", json={"email": "mine@example.com", "first_name": "Mina"}).json()
    deal = _pub(a, a.key, "POST", "/deals", json={"title": "Mine deal", "contact_id": mine["id"]}).json()

    assert _pub(other, other_key, "GET", f"/contacts/{mine['id']}").status_code == 404
    assert _pub(other, other_key, "PATCH", f"/contacts/{mine['id']}", json={"city": "Delhi"}).status_code == 404
    assert _pub(other, other_key, "POST", f"/contacts/{mine['id']}/notes", json={"body": "x"}).status_code == 404
    assert _pub(other, other_key, "GET", f"/deals/{deal['id']}").status_code == 404
    assert _pub(other, other_key, "PATCH", f"/deals/{deal['id']}", json={"title": "Stolen"}).status_code == 404
    assert _pub(other, other_key, "POST", "/deals", json={"title": "x", "contact_id": mine["id"]}).status_code == 404
    assert _pub(other, other_key, "GET", "/contacts").json()["total"] == 0
    # The same email in another application is a different contact.
    r = _pub(other, other_key, "POST", "/contacts", json={"email": "mine@example.com"})
    assert r.status_code == 201 and r.json()["id"] != mine["id"]
    # Another organization's admin can't manage this application's keys.
    assert other.get(f"/apps/{a.app['id']}/developers/keys").status_code == 404


@pytest.mark.real_plans
def test_starter_is_blocked_until_pro(owner):
    a = owner
    r = a.post(f"/apps/{a.app['id']}/developers/keys", json={"name": "Zap", "scopes": ["read"]})
    assert r.status_code == 422 and r.json()["error"]["code"] == "PLAN_FEATURE"
    assert r.json()["error"]["details"]["feature"] == "api_access"
    assert a.get(f"/apps/{a.app['id']}/developers/meta").json()["api_access"] is False
    assert a.get(f"/apps/{a.app['id']}/developers/keys").status_code == 200  # the page still loads

    make_pro(a.org["id"])
    key = _key(a)
    assert _pub(a, key, "GET", "/me").status_code == 200
    # Back on Starter: existing keys stop working with the plan error.
    with SessionLocal() as db:
        from app.services.billing import subscriptions

        sub = subscriptions.get(db, a.org["id"])
        sub.plan = "starter"
        db.commit()
    r = _pub(a, key, "GET", "/contacts")
    assert r.status_code == 422 and r.json()["error"]["code"] == "PLAN_FEATURE"


def test_rate_limit_per_key(dev, monkeypatch):
    monkeypatch.setattr(settings, "PUBLIC_API_RATE_LIMIT_PER_MINUTE", 3)
    a = dev
    for i in range(3):
        r = _pub(a, a.key, "GET", "/me")
        assert r.status_code == 200 and r.headers["X-RateLimit-Remaining"] == str(2 - i)
    r = _pub(a, a.key, "GET", "/me")
    assert r.status_code == 429 and r.json()["error"]["code"] == "RATE_LIMITED"
    assert _pub(a, _key(a, name="Second"), "GET", "/me").status_code == 200  # a separate budget per key


# ------------------------------------------------------------------ contacts

def test_contact_upsert_by_email_and_phone(dev):
    a = dev
    r = _pub(a, a.key, "POST", "/contacts", json={
        "first_name": "Ravi", "email": "Ravi@Example.com", "phone": "+91 98765 43210", "city": "Pune",
        "tags": ["webinar", " vip "], "source": "Typeform"})
    assert r.status_code == 201, r.text
    c = r.json()
    assert c["created"] is True and c["email"] == "ravi@example.com" and c["phone"] == "+919876543210"
    assert c["tags"] == ["vip", "webinar"] and c["source"] == "Typeform"

    # Same email: the existing contact is updated (only the fields sent); the first source keeps the credit.
    r = _pub(a, a.key, "POST", "/contacts", json={"email": "ravi@example.com", "last_name": "Kumar",
                                                   "source": "Other", "tags": ["paid"]})
    assert r.status_code == 200, r.text
    u = r.json()
    assert u["created"] is False and u["id"] == c["id"]
    assert (u["first_name"], u["last_name"], u["city"], u["source"]) == ("Ravi", "Kumar", "Pune", "Typeform")
    assert u["tags"] == ["paid", "vip", "webinar"]

    # Same phone, written differently: still the same contact.
    r = _pub(a, a.key, "POST", "/contacts", json={"phone": "+91 98765-43210", "company": "Kumar & Sons"})
    assert r.status_code == 200 and r.json()["id"] == c["id"] and r.json()["company"] == "Kumar & Sons"
    with SessionLocal() as db:
        assert len(db.scalars(select(Contact).where(Contact.application_id == a.app["id"])).all()) == 1

    # Neither email nor phone: refused with the app's identity error.
    r = _pub(a, a.key, "POST", "/contacts", json={"first_name": "Nobody"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "IDENTIFIER_REQUIRED"
    r = _pub(a, a.key, "POST", "/contacts", json={"email": "x@example.com", "unknown_field": 1})
    assert r.status_code == 422 and r.json()["error"]["code"] == "VALIDATION_ERROR"


def test_contact_get_update_tags_notes_and_listing(dev):
    a = dev
    c = _pub(a, a.key, "POST", "/contacts", json={"email": "meera@example.com", "first_name": "Meera"}).json()
    r = _pub(a, a.key, "PATCH", f"/contacts/{c['id']}", json={"lifecycle_stage": "mql", "city": "Chennai"})
    assert r.status_code == 200 and r.json()["lifecycle_stage"] == "mql" and r.json()["city"] == "Chennai"
    r = _pub(a, a.key, "POST", f"/contacts/{c['id']}/tags", json={"tags": ["hot", "hot", "Expo 2026"]})
    assert r.status_code == 200 and r.json()["tags"] == ["Expo 2026", "hot"]
    r = _pub(a, a.key, "POST", f"/contacts/{c['id']}/notes", json={"body": "Asked for a demo on Monday"})
    assert r.status_code == 201 and r.json()["contact_id"] == c["id"]
    with SessionLocal() as db:
        note = db.scalar(select(CrmNote).where(CrmNote.contact_id == c["id"]))
        assert note.body == "Asked for a demo on Monday" and note.author_id is None
    got = _pub(a, a.key, "GET", f"/contacts/{c['id']}").json()
    assert got["first_name"] == "Meera" and got["tags"] == ["Expo 2026", "hot"]
    assert _pub(a, a.key, "GET", "/contacts/does-not-exist").json()["error"]["code"] == "NOT_FOUND"

    for i in range(3):
        _pub(a, a.key, "POST", "/contacts", json={"email": f"p{i}@example.com"})
    page = _pub(a, a.key, "GET", "/contacts", params={"page_size": 2}).json()
    assert page["total"] == 4 and len(page["items"]) == 2 and page["has_more"] is True
    page2 = _pub(a, a.key, "GET", "/contacts", params={"page_size": 2, "page": 2}).json()
    assert {x["id"] for x in page["items"]}.isdisjoint({x["id"] for x in page2["items"]})
    assert page2["has_more"] is False
    assert _pub(a, a.key, "GET", "/contacts", params={"email": "p1@example.com"}).json()["total"] == 1

    # updated_since: only what changed at or after the time.
    since = page2["items"][-1]["updated_at"]
    later = _pub(a, a.key, "GET", "/contacts", params={"updated_since": since}).json()
    assert later["total"] >= 1 and all(x["updated_at"] >= since for x in later["items"])
    far = _pub(a, a.key, "GET", "/contacts", params={"updated_since": "2099-01-01T00:00:00Z"}).json()
    assert far["total"] == 0


# ------------------------------------------------------------------ deals, pipelines, tasks

def test_deal_create_update_and_stage_move(dev):
    a = dev
    pipes = _pub(a, a.key, "GET", "/pipelines").json()
    assert len(pipes["items"]) == 1 and pipes["lost_reasons"]
    stages = {s["name"]: s for s in pipes["items"][0]["stages"]}
    c = _pub(a, a.key, "POST", "/contacts", json={"email": "deal@example.com"}).json()

    r = _pub(a, a.key, "POST", "/deals", json={"title": "Annual plan", "amount": "120000", "contact_id": c["id"]})
    assert r.status_code == 201, r.text
    d = r.json()
    assert d["stage_name"] == "New" and d["status"] == "open" and d["amount"] == "120000.00" and d["source"] == "api"

    r = _pub(a, a.key, "PATCH", f"/deals/{d['id']}", json={"stage_id": stages["Qualified"]["id"], "amount": "150000"})
    assert r.status_code == 200, r.text
    assert r.json()["stage_name"] == "Qualified" and r.json()["amount"] == "150000.00"

    # Lost needs a reason; with one, the deal closes.
    r = _pub(a, a.key, "PATCH", f"/deals/{d['id']}", json={"stage_id": stages["Lost"]["id"]})
    assert r.status_code == 422 and r.json()["error"]["code"] == "LOST_REASON_REQUIRED"
    r = _pub(a, a.key, "PATCH", f"/deals/{d['id']}", json={"stage_id": stages["Lost"]["id"],
                                                         "lost_reason_id": pipes["lost_reasons"][0]["id"]})
    assert r.status_code == 200 and r.json()["status"] == "lost" and r.json()["lost_reason"]
    r = _pub(a, a.key, "PATCH", f"/deals/{d['id']}", json={"stage_id": stages["Won"]["id"]})
    assert r.json()["status"] == "won" and r.json()["closed_at"]
    with SessionLocal() as db:
        kinds = [e.kind for e in db.scalars(select(CrmEvent).where(CrmEvent.deal_id == d["id"])
                                             .order_by(CrmEvent.created_at))]
    assert kinds.count("deal_stage_changed") == 3 and "deal_lost" in kinds and "deal_won" in kinds
    assert _pub(a, a.key, "PATCH", f"/deals/{d['id']}", json={}).json()["error"]["code"] == "EMPTY_UPDATE"

    listed = _pub(a, a.key, "GET", "/deals", params={"status": "won"}).json()
    assert listed["total"] == 1 and listed["items"][0]["id"] == d["id"]
    assert _pub(a, a.key, "GET", f"/deals/{d['id']}").json()["stage_name"] == "Won"


def test_create_task(dev):
    a = dev
    c = _pub(a, a.key, "POST", "/contacts", json={"email": "task@example.com"}).json()
    r = _pub(a, a.key, "POST", "/tasks", json={"title": "Call back", "type": "call", "contact_id": c["id"],
                                               "due_at": "2030-01-01T10:00:00Z"})
    assert r.status_code == 201, r.text
    assert r.json()["contact_id"] == c["id"] and r.json()["status"] == "open"
    with SessionLocal() as db:
        assert db.scalar(select(CrmTask).where(CrmTask.contact_id == c["id"])).title == "Call back"
    assert _pub(a, a.key, "POST", "/tasks", json={"title": "x", "contact_id": "nope"}).status_code == 404
