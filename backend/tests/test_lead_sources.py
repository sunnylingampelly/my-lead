"""Lead sources (inbound lead webhooks): JSON, form-encoded, GET and multipart posts, Google Ads lead forms with
their key, IndiaMART/JustDial shapes, field mapping and custom fields, dedupe, Indian phone numbers, the on/off
switch, the Starter limit, the delivery log (and its trim), test leads, downstream effects and tenant isolation."""
import pytest
from sqlalchemy import select

from app.core.database import SessionLocal
from app.core.rate_limit import reset_rate_limits
from app.models import Contact, ContactActivity, ContactTag, CrmEvent, CrmNote, Notification
from app.models.lead_sources import DELIVERY_KEEP, LeadSourceDelivery
from app.services.lead_sources import intake
from tests.conftest import Api, invite_and_join


@pytest.fixture
def ls(owner):
    a = owner
    a.app_id = a.app["id"]
    a.b = f"/apps/{a.app_id}/lead-sources"
    return a


def _create(a, name="JustDial Andheri", kind="justdial") -> dict:
    r = a.post(a.b, json={"name": name, "kind": kind})
    assert r.status_code == 201, r.text
    return r.json()


def _path(src) -> str:
    return "/api/v1/public/leads/" + src["url"].rsplit("/", 1)[-1]


def _contacts(app_id: str) -> list[Contact]:
    with SessionLocal() as db:
        return list(db.scalars(select(Contact).where(Contact.application_id == app_id).order_by(Contact.created_at)))


def _log(a, src) -> list[dict]:
    r = a.get(f"{a.b}/{src['id']}/deliveries")
    assert r.status_code == 200, r.text
    return r.json()


def _google(src, key=None, **extra):
    return {"lead_id": "L-1", "api_version": "1.0", "form_id": 42, "campaign_id": 7, "google_key": key,
            "user_column_data": [{"column_id": "FULL_NAME", "string_value": "Ravi Kumar"},
                                 {"column_id": "EMAIL", "string_value": "Ravi@Example.com"},
                                 {"column_id": "PHONE_NUMBER", "string_value": "+91 99887 76655"},
                                 {"column_id": "what_is_your_budget?", "string_value": "50 lakh"}], **extra}


# ------------------------------------------------------------------ CRUD

def test_crud_url_and_permissions(ls):
    src = _create(ls)
    assert src["kind"] == "justdial" and src["enabled"] and src["url"].endswith(_path(src).rsplit("/", 1)[-1])
    assert "/api/v1/public/leads/" in src["url"] and len(src["url"].rsplit("/", 1)[-1]) >= 32
    assert src["verify_key"] is None  # only Google Ads sources have a key
    assert ls.get(ls.b).json()[0]["id"] == src["id"]
    meta = ls.get(f"{ls.b}/meta").json()
    assert {k["key"] for k in meta["kinds"]} >= {"google_ads", "indiamart", "99acres", "zapier"}
    assert meta["usage"] == {"used": 1, "limit": None}

    r = ls.patch(f"{ls.b}/{src['id']}", json={"name": "JD", "field_mapping": {"Lead Type": "tag", "Area": "ignore"}})
    assert r.status_code == 200 and r.json()["field_mapping"] == {"lead_type": "tag", "area": "ignore"}
    bad = ls.patch(f"{ls.b}/{src['id']}", json={"field_mapping": {"x": "attr:missing"}})
    assert bad.status_code == 422
    assert ls.patch(f"{ls.b}/{src['id']}", json={"field_mapping": {"x": "drop_table"}}).status_code == 422

    old = src["url"]
    rotated = ls.post(f"{ls.b}/{src['id']}/rotate-url").json()
    assert rotated["url"] != old
    assert ls.client.post("/api/v1/public/leads/" + old.rsplit("/", 1)[-1], json={"email": "a@example.com"}) \
        .status_code == 404

    # Viewers see sources but never the secret URL, and can't change them.
    viewer = invite_and_join(ls, "viewer@example.com", "viewer", [ls.app_id])
    seen = viewer.get(ls.b).json()[0]
    assert seen["url"] is None and seen["verify_key"] is None
    assert viewer.post(ls.b, json={"name": "x", "kind": "generic"}).status_code == 403
    assert viewer.delete(f"{ls.b}/{src['id']}").status_code == 403

    assert ls.delete(f"{ls.b}/{src['id']}").status_code == 204
    assert ls.get(ls.b).json() == []


# ------------------------------------------------------------------ receiving

def test_json_post_creates_contact_with_downstream_effects(ls):
    tag = ls.post(f"/apps/{ls.app_id}/tags", json={"name": "Portal"}).json()
    src = _create(ls, "Website", "generic")
    ls.patch(f"{ls.b}/{src['id']}", json={"tag_ids": [tag["id"]], "owner_id": ls.user["id"],
                                          "notify_user_ids": [ls.user["id"]]})
    r = ls.client.post(_path(src), json={
        "Full Name": "Asha Rao", "Email": "ASHA@example.com", "Mobile": "098765 43210", "City": "Pune",
        "Company": "Rao Interiors", "Message": "Need a quote for 3BHK", "utm_source": "google", "budget": "20L"})
    assert r.status_code == 200, r.text
    assert r.json()["ok"] and r.json()["status"] == "created"

    [c] = _contacts(ls.app_id)
    assert (c.first_name, c.last_name, c.email, c.phone, c.city, c.company) == \
        ("Asha", "Rao", "asha@example.com", "+919876543210", "Pune", "Rao Interiors")
    assert c.source == "Website" and c.lifecycle_stage == "lead" and c.owner_id == ls.user["id"]
    with SessionLocal() as db:
        note = db.scalar(select(CrmNote).where(CrmNote.contact_id == c.id))
        assert "Need a quote for 3BHK" in note.body and "Budget: 20L" in note.body and "utm_source: google" in note.body
        assert db.scalar(select(ContactTag).where(ContactTag.contact_id == c.id)).tag_id == tag["id"]
        kinds = {e.kind for e in db.scalars(select(CrmEvent).where(CrmEvent.contact_id == c.id))}
        assert {"lead_received", "owner_assigned"} <= kinds
        acts = {x.type for x in db.scalars(select(ContactActivity).where(ContactActivity.contact_id == c.id))}
        assert {"created", "lead_received"} <= acts
        types = {n.type for n in db.scalars(select(Notification).where(Notification.user_id == ls.user["id"]))}
        assert "crm_lead_assigned" in types  # the owner is told; the notify list skips them

    [d] = _log(ls, src)
    assert d["status"] == "ok" and d["outcome"] == "created" and d["contact_id"] == c.id
    assert d["contact_name"] == "Asha Rao" and d["payload"]["Mobile"] == "098765 43210"
    s = ls.get(f"{ls.b}/{src['id']}").json()
    assert s["received_count"] == 1 and s["last_received_at"]


def test_form_encoded_get_and_multipart(ls):
    src = _create(ls, "99acres", "99acres")
    r = ls.client.post(_path(src), data={"name": "Meena Iyer", "mobile": "+91-99001 12233", "project": "Skyline"})
    assert r.status_code == 200, r.text
    r = ls.client.get(_path(src), params={"name": "Kiran", "phone": "919812345678", "email": "kiran@example.com"})
    assert r.status_code == 200, r.text
    r = ls.client.post(_path(src), files={"name": (None, "Zoya"), "email": (None, "zoya@example.com")})
    assert r.status_code == 200, r.text
    got = {(c.first_name, c.phone, c.email) for c in _contacts(ls.app_id)}
    assert got == {("Meena", "+919900112233", None), ("Kiran", "+919812345678", "kiran@example.com"),
                   ("Zoya", None, "zoya@example.com")}


def test_indiamart_wrapper_and_justdial_shapes(ls):
    im = _create(ls, "IndiaMART", "indiamart")
    r = ls.client.post(_path(im), json={"CODE": 200, "STATUS": "SUCCESS", "RESPONSE": {
        "UNIQUE_QUERY_ID": "Q1", "SENDER_NAME": "Vikram Shah", "SENDER_MOBILE": "+91-9876501234",
        "SENDER_EMAIL": "vikram@shah.example", "SENDER_COMPANY": "Shah Traders", "SENDER_CITY": "Surat",
        "SENDER_STATE": "Gujarat", "SENDER_COUNTRY_ISO": "IN", "QUERY_MESSAGE": "Need 500 units"}})
    assert r.status_code == 200, r.text
    jd = _create(ls, "JustDial", "justdial")
    r = ls.client.post(_path(jd), data={"leadid": "J1", "name": "Mr Anil", "mobile": "9123456780,9988776655",
                                        "city": "Mumbai", "area": "Andheri"})
    assert r.status_code == 200, r.text
    by_name = {c.first_name: c for c in _contacts(ls.app_id)}
    v = by_name["Vikram"]
    assert (v.phone, v.company, v.state, v.country, v.source) == ("+919876501234", "Shah Traders", "Gujarat", "IN",
                                                                 "IndiaMART")
    assert by_name["Mr"].phone == "+919123456780"  # the first of several numbers


def test_google_ads_key_checked(ls):
    src = _create(ls, "Google Ads", "google_ads")
    key = src["verify_key"]
    assert key and len(key) >= 16
    bad = ls.client.post(_path(src), json=_google(src, key="wrong"))
    assert bad.status_code == 403 and bad.json()["error"]["code"] == "INVALID_KEY"
    missing = ls.client.post(_path(src), json={"name": "x", "email": "x@example.com"})
    assert missing.status_code == 403
    assert _contacts(ls.app_id) == []
    ok = ls.client.post(_path(src), json=_google(src, key=key))
    assert ok.status_code == 200, ok.text
    [c] = _contacts(ls.app_id)
    assert (c.first_name, c.email, c.phone) == ("Ravi", "ravi@example.com", "+919988776655")
    log = _log(ls, src)
    assert [d["status"] for d in log] == ["ok", "rejected", "rejected"]
    assert all(d["payload"].get("google_key") in (None, "••••") for d in log)  # the key is never logged
    with SessionLocal() as db:
        assert "What is your budget: 50 lakh" in db.scalar(select(CrmNote).where(CrmNote.contact_id == c.id)).body


def test_dedupe_updates_existing_contact(ls):
    ls.post(f"/apps/{ls.app_id}/contacts", json={"email": "dup@example.com", "first_name": "Existing",
                                                 "city": "Delhi"})
    src = _create(ls, "Zapier", "zapier")
    r = ls.client.post(_path(src), json={"email": "Dup@Example.com", "name": "Someone Else", "phone": "9876543210"})
    assert r.status_code == 200 and r.json()["status"] == "updated"
    r = ls.client.post(_path(src), json={"phone": "+91 98765 43210", "company": "Acme"})
    assert r.json()["status"] == "updated"
    [c] = _contacts(ls.app_id)
    assert c.first_name == "Someone" and c.city == "Delhi" and c.phone == "+919876543210" and c.company == "Acme"
    assert c.source != "Zapier"  # the first source keeps the credit


def test_mapping_custom_fields_and_bad_leads(ls):
    assert ls.post(f"/apps/{ls.app_id}/audience/attributes",
                   json={"key": "budget", "label": "Budget", "data_type": "number"}).status_code == 201
    src = _create(ls, "Site", "generic")
    ls.patch(f"{ls.b}/{src['id']}", json={"field_mapping": {"cust_ph": "phone", "who": "full_name",
                                                             "lead_kind": "tag", "secret_field": "ignore"}})
    r = ls.client.post(_path(src), json={"who": "Lata M", "cust_ph": "99887 66554", "budget": "₹25,000",
                                         "lead_kind": "Hot", "secret_field": "nope"})
    assert r.status_code == 200, r.text
    [c] = _contacts(ls.app_id)
    assert c.first_name == "Lata" and c.phone == "+919988766554" and c.attributes == {"budget": 25000}
    with SessionLocal() as db:
        assert db.scalar(select(CrmNote).where(CrmNote.contact_id == c.id)) is None  # nothing left over
    # No identifier: logged as an error, answered with 422.
    r = ls.client.post(_path(src), json={"who": "No Contact", "cust_ph": "12"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "LEAD_REJECTED"
    # Not JSON at all.
    r = ls.client.post(_path(src), content=b"{broken", headers={"content-type": "application/json"})
    assert r.status_code == 422
    assert [d["status"] for d in _log(ls, src)] == ["error", "error", "ok"]
    assert ls.get(f"{ls.b}/{src['id']}").json()["error_count"] == 2


def test_disabled_source_rejected_and_limits(ls, monkeypatch):
    src = _create(ls, "Off", "generic")
    ls.patch(f"{ls.b}/{src['id']}", json={"enabled": False})
    r = ls.client.post(_path(src), json={"email": "off@example.com"})
    assert r.status_code == 403 and r.json()["error"]["code"] == "SOURCE_DISABLED"
    assert _contacts(ls.app_id) == [] and _log(ls, src)[0]["status"] == "rejected"
    assert ls.client.post("/api/v1/public/leads/not-a-real-key", json={"email": "x@example.com"}).status_code == 404

    ls.patch(f"{ls.b}/{src['id']}", json={"enabled": True})
    big = ls.client.post(_path(src), content=b"x" * (intake.MAX_BYTES + 1),
                         headers={"content-type": "text/plain"})
    assert big.status_code == 413
    reset_rate_limits()
    monkeypatch.setitem(intake.LIMITS, "ip", (2, 60))
    codes = [ls.client.post(_path(src), json={"email": f"r{i}@example.com"}).status_code for i in range(3)]
    assert codes == [200, 200, 429]


def test_log_keeps_latest_and_batch(ls, monkeypatch):
    monkeypatch.setattr(intake, "DELIVERY_KEEP", 3)
    src = _create(ls, "Batch", "zapier")
    r = ls.client.post(_path(src), json=[{"email": f"b{i}@example.com"} for i in range(4)] + [{"name": "nobody"}])
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is False and [x["ok"] for x in body["results"]] == [True, True, True, True, False]
    assert len(_contacts(ls.app_id)) == 4
    with SessionLocal() as db:
        assert len(list(db.scalars(select(LeadSourceDelivery).where(LeadSourceDelivery.source_id == src["id"])))) == 3
    assert DELIVERY_KEEP == 50


def test_send_test_lead(ls):
    for kind in ("google_ads", "indiamart", "justdial", "magicbricks", "generic"):
        src = _create(ls, f"T {kind}", kind)
        r = ls.post(f"{ls.b}/{src['id']}/test")
        assert r.status_code == 200, r.text
        d = r.json()["delivery"]
        assert d["status"] == "ok" and d["is_test"], (kind, d)
    assert len(_contacts(ls.app_id)) == 1  # every sample is the same test person: deduped
    custom = ls.post(f"{ls.b}/{src['id']}/test", json={"payload": {"name": "Custom", "phone": "9000000001"}})
    assert custom.json()["delivery"]["outcome"] == "created"


def test_lead_received_trigger_is_known():
    from app.services.automation.graph import TRIGGER_NAMES, TRIGGERS

    assert "lead_received" in TRIGGERS and TRIGGER_NAMES["lead_received"]


def test_tenant_isolation(ls):
    src = _create(ls, "Mine", "generic")
    ls.client.post(_path(src), json={"email": "mine@example.com"})
    other = Api().register("other@example.com", "Other Owner")
    other.org = other.create_org("Other Co")
    other.app = other.create_app(other.org["id"], "Other App")
    ob = f"/apps/{other.app['id']}/lead-sources"
    assert other.get(ob).json() == []
    assert other.get(f"{ob}/{src['id']}").status_code == 404
    assert other.patch(f"{ob}/{src['id']}", json={"enabled": False}).status_code == 404
    assert other.get(f"{ob}/{src['id']}/deliveries").status_code == 404
    assert other.post(f"{ob}/{src['id']}/test").status_code == 404
    assert other.delete(f"{ob}/{src['id']}").status_code == 404
    assert other.get(f"{ls.b}").status_code in (403, 404)
    # A lead posted to my source lands in my application only.
    assert _contacts(other.app["id"]) == []
    assert [c.email for c in _contacts(ls.app_id)] == ["mine@example.com"]
    # Another application's tag or owner can't be attached to my source.
    t = other.post(f"/apps/{other.app['id']}/tags", json={"name": "Theirs"}).json()
    assert ls.patch(f"{ls.b}/{src['id']}", json={"tag_ids": [t["id"]]}).status_code == 422
    assert ls.patch(f"{ls.b}/{src['id']}", json={"owner_id": other.user["id"]}).status_code == 422


@pytest.mark.real_plans
def test_starter_limit_two_sources(ls):
    _create(ls, "One", "generic")
    _create(ls, "Two", "justdial")
    r = ls.post(ls.b, json={"name": "Three", "kind": "indiamart"})
    assert r.status_code == 422, r.text
    err = r.json()["error"]
    assert err["code"] == "PLAN_LIMIT" and err["details"]["limit"] == "lead_sources" and err["details"]["cap"] == 2
    assert ls.get(f"{ls.b}/meta").json()["usage"] == {"used": 2, "limit": 2}


def test_deleted_application_refuses_leads(ls):
    from app.models import Application
    from app.utils.time import utcnow

    src = _create(ls, "Gone", "generic")
    with SessionLocal() as db:
        db.get(Application, ls.app_id).deleted_at = utcnow()
        db.commit()
    assert ls.client.post(_path(src), json={"email": "late@example.com"}).status_code == 404
    assert _contacts(ls.app_id) == []
