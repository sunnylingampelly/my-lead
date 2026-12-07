"""Onboarding: "What do you sell?" setup packs (every pack applies within Starter's limits, re-applying is a no-op),
sample data (added and removed without touching anything else), the industry-aware getting-started checklist,
server-side checklist dismissal, and tenant isolation."""
import pytest
from sqlalchemy import func, select

from app.core.database import SessionLocal
from app.models import (
    ChatBot,
    Contact,
    ContactAttributeDefinition,
    CrmTask,
    Deal,
    LeadForm,
    Pipeline,
    PipelineStage,
    Tag,
    Workflow,
)
from app.models.booking import BookingPage
from app.models.lead_sources import LeadSource
from app.services.billing import plans
from app.services.onboarding.packs import INDUSTRIES, ITEMS, PACKS, industry_key
from tests.conftest import Api, invite_and_join

ALL = list(ITEMS)


def _setup(email: str, industry: str | None = None) -> Api:
    a = Api().register(email, "Priya Owner")
    body = {"name": f"Org {email.split('@')[0]}", **({"industry": industry} if industry else {})}
    r = a.post("/organizations", json=body)
    assert r.status_code == 201, r.text
    a.org = r.json()
    a.app = a.create_app(a.org["id"], "Main")
    a.base = f"/apps/{a.app['id']}"
    return a


def _apply(a: Api, industry: str, items=None, **extra) -> dict:
    r = a.post(f"{a.base}/onboarding/apply", json={"industry": industry, "items": ALL if items is None else items,
                                                   "website": "https://example.com", **extra})
    assert r.status_code == 200, r.text
    return r.json()


def _count(model, app_id: str, *where) -> int:
    with SessionLocal() as db:
        return db.scalar(select(func.count()).select_from(model).where(model.application_id == app_id, *where)) or 0


def _org_count(model, org_id: str) -> int:
    with SessionLocal() as db:
        return db.scalar(select(func.count()).select_from(model).where(model.organization_id == org_id)) or 0


def test_industry_mapping_and_suggestion():
    assert industry_key("Real estate") == "real_estate" and industry_key("real_estate") == "real_estate"
    assert industry_key("Healthcare") == "clinic" and industry_key("Coaching institute") == "education"
    assert industry_key("E-commerce") == "ecommerce" and industry_key("Exporter of textiles") == "manufacturing"
    assert industry_key("SaaS") == "other" and industry_key("") is None and industry_key(None) is None
    a = _setup("sugg@example.com", "Real estate")
    d = a.get(f"{a.base}/onboarding").json()
    assert d["industry"] is None and d["suggested_industry"] == "real_estate"
    assert [i["key"] for i in d["industries"]] == list(INDUSTRIES)
    assert {i["key"] for i in d["packs"]["real_estate"]} == set(ITEMS)
    stages = next(i for i in d["packs"]["real_estate"] if i["key"] == "pipeline")["details"]
    assert stages == ["New enquiry", "Site visit scheduled", "Site visited", "Negotiation", "Booked", "Lost"]
    assert d["sample"] == {"present": False, "contacts": 0, "deals": 0, "tasks": 0} and d["can_apply"] is True
    # Unknown industry or item.
    assert a.post(f"{a.base}/onboarding/apply", json={"industry": "space", "items": []}).status_code == 422
    assert a.post(f"{a.base}/onboarding/apply", json={"industry": "other", "items": ["rockets"]}).status_code == 422


@pytest.mark.real_plans
@pytest.mark.parametrize("industry", list(PACKS))
def test_each_pack_applies_within_starter_limits(industry):
    a = _setup(f"{industry}@example.com")
    out = _apply(a, industry)
    res = {r["key"]: r for r in out["results"]}
    assert set(res) == set(ITEMS)
    pack = PACKS[industry]
    # Everything fits Starter except a third suggested lead source.
    for key, r in res.items():
        if key == "lead_sources" and len(pack["lead_sources"]) > 2:
            assert r["status"] == "partial" and len(r["created"]) == 2 and "Starter" in r["skipped"][0], r
        elif key == "pipeline" and industry == "other":
            assert r["status"] == "exists", r  # "Other" keeps the default pipeline as it is
        else:
            assert r["status"] in ("created", "updated") and not r["skipped"], r
    app_id, org_id = a.app["id"], a.org["id"]
    limits = plans.PLANS[plans.STARTER]["limits"]
    assert _count(Pipeline, app_id) == 1 <= limits["pipelines"]
    assert _org_count(Workflow, org_id) == 2 <= limits["workflows"]
    assert _org_count(BookingPage, org_id) == 1 <= limits["booking_pages"]
    assert _org_count(LeadSource, org_id) == min(2, len(pack["lead_sources"])) <= limits["lead_sources"]
    assert _org_count(ContactAttributeDefinition, org_id) == len(pack["contact_fields"]) <= limits["contact_fields"]
    assert _count(LeadForm, app_id) == 1 and _count(ChatBot, app_id) == 1
    # The default pipeline now has the industry's stages, still one Won and one Lost.
    pipes = a.get(f"{a.base}/crm/pipelines").json()
    assert len(pipes) == 1 and pipes[0]["name"] == pack["pipeline"]["name"] and pipes[0]["is_default"]
    assert [s["name"] for s in pipes[0]["stages"]] == [s[0] for s in pack["pipeline"]["stages"]]
    # Drafts the user finishes: the form maps the pack's questions to the new contact fields.
    with SessionLocal() as db:
        form = db.scalar(select(LeadForm).where(LeadForm.application_id == app_id))
        mapped = {f["map_to"]["key"] for f in form.draft["fields"] if f["map_to"]["kind"] == "custom"}
        assert mapped and mapped <= {f["key"] for f in pack["contact_fields"]}
        assert form.status == "draft" and form.draft["settings"]["create_deal"] is True
        assert any(f["type"] == "consent" for f in form.draft["fields"])
        bot = db.scalar(select(ChatBot).where(ChatBot.application_id == app_id))
        assert bot.status == "draft" and bot.welcome_message == pack["chatbot"]["welcome"]
        flows = list(db.scalars(select(Workflow).where(Workflow.application_id == app_id)))
        assert {w.status for w in flows} == {"draft"} and any(w.stop_on_reply for w in flows)
    # The checklist now speaks the industry's language.
    items = {c["key"]: c for c in a.get(f"{a.base}/dashboard").json()["checklist"]}
    assert items["setup_pack"]["done"] is True
    assert pack["lead_sources"][0][1] in items["lead_source"]["label"] and not items["lead_source"]["done"]
    assert pack["terms"]["meeting"] in items["booking_page"]["label"]


@pytest.mark.real_plans
def test_reapply_is_idempotent_and_keeps_deals_in_place():
    a = _setup("again@example.com")
    _apply(a, "real_estate", sample_data=True)
    app_id = a.app["id"]
    before = {m.__name__: _count(m, app_id) for m in (Pipeline, PipelineStage, Workflow, BookingPage, LeadSource,
                                                         ContactAttributeDefinition, LeadForm, ChatBot, Contact,
                                                         Deal, CrmTask)}
    with SessionLocal() as db:
        stage_of = dict(db.execute(select(Deal.id, Deal.stage_id).where(Deal.application_id == app_id)).all())
    out = _apply(a, "real_estate", sample_data=True)
    # Everything exists; only the third lead source is still over Starter's limit ("partial").
    assert {r["key"]: r["status"] for r in out["results"] if r["status"] != "exists"} == {"lead_sources": "partial"}
    assert all(not r["created"] for r in out["results"])
    after = {m.__name__: _count(m, app_id) for m in (Pipeline, PipelineStage, Workflow, BookingPage, LeadSource,
                                                        ContactAttributeDefinition, LeadForm, ChatBot, Contact,
                                                        Deal, CrmTask)}
    assert after == before
    with SessionLocal() as db:
        assert dict(db.execute(select(Deal.id, Deal.stage_id).where(Deal.application_id == app_id)).all()) == stage_of
    # Switching industry renames the stages in place: the sample deals keep their stage rows.
    out = _apply(a, "education", items=["pipeline"])
    assert out["results"][0]["status"] == "updated"
    pipes = a.get(f"{a.base}/crm/pipelines").json()
    assert [s["name"] for s in pipes[0]["stages"]] == [s[0] for s in PACKS["education"]["pipeline"]["stages"]]
    with SessionLocal() as db:
        assert set(db.scalars(select(Deal.stage_id).where(Deal.application_id == app_id))) <= {
            s["id"] for s in pipes[0]["stages"]}


def test_items_are_optional_and_chatbot_needs_a_website():
    a = _setup("pick@example.com")
    r = a.post(f"{a.base}/onboarding/apply", json={"industry": "clinic", "items": ["chatbot", "contact_fields"]})
    assert r.status_code == 200, r.text
    res = {x["key"]: x for x in r.json()["results"]}
    assert set(res) == {"chatbot", "contact_fields"}
    assert res["chatbot"]["status"] == "skipped" and "website" in res["chatbot"]["skipped"][0]
    assert res["contact_fields"]["status"] == "created"
    app_id = a.app["id"]
    assert _count(ChatBot, app_id) == 0 and _count(LeadForm, app_id) == 0 and _count(Workflow, app_id) == 0
    d = a.get(f"{a.base}/onboarding").json()
    assert d["industry"] == "clinic" and d["applied_items"] == ["chatbot", "contact_fields"]


def test_sample_data_add_and_remove_touch_only_sample_records(owner):
    a = owner
    base = f"/apps/{a.app['id']}"
    app_id = a.app["id"]
    real = a.post(f"{base}/contacts", json={"first_name": "Real", "email": "real@example.com"}).json()
    real_deal = a.post(f"{base}/crm/deals", json={"title": "Real deal", "contact_id": real["id"]}).json()
    real_task = a.post(f"{base}/crm/tasks", json={"title": "Real task", "contact_id": real["id"]}).json()
    r = a.post(f"{base}/onboarding/sample-data")
    assert r.status_code == 200, r.text
    assert r.json() == {"present": True, "contacts": 10, "deals": 3, "tasks": 2}
    assert a.get(f"{base}/dashboard").json()["sample_data"] is True
    # Again: no duplicates.
    assert a.post(f"{base}/onboarding/sample-data").json() == {"present": True, "contacts": 10, "deals": 3, "tasks": 2}
    with SessionLocal() as db:
        tag = db.scalar(select(Tag).where(Tag.application_id == app_id, Tag.name == "sample"))
        samples = list(db.scalars(select(Contact).where(Contact.application_id == app_id, Contact.source == "Sample data")))
        assert len(samples) == 10 and all(tag.id in {t.id for t in c.tags} for c in samples)
        assert all("sample" in c.last_name for c in samples) and all(c.email.endswith("@example.com") for c in samples)
        assert all(not (c.email_consent or c.voice_consent or c.sms_consent) for c in samples)  # never messaged
        titles = list(db.scalars(select(Deal.title).where(Deal.application_id == app_id, Deal.source == "Sample data")))
        assert len(titles) == 3 and all(t.startswith("[Sample]") for t in titles)
        kept, untagged = samples[0], samples[1]
    # The user's own work on sample records survives removal; a sample contact they untagged is theirs now.
    mine = a.post(f"{base}/crm/tasks", json={"title": "Call the sample lead", "contact_id": kept.id}).json()
    assert a.delete(f"{base}/contacts/{untagged.id}/tags/{tag.id}").status_code in (200, 204)
    r = a.delete(f"{base}/onboarding/sample-data")
    assert r.status_code == 200, r.text
    assert r.json() == {"contacts": 9, "deals": 3, "tasks": 2}
    with SessionLocal() as db:
        left = set(db.scalars(select(Contact.id).where(Contact.application_id == app_id)))
        assert left == {real["id"], untagged.id}
        assert set(db.scalars(select(Deal.id).where(Deal.application_id == app_id))) == {real_deal["id"]}
        tasks = {t.id: t for t in db.scalars(select(CrmTask).where(CrmTask.application_id == app_id))}
        assert set(tasks) == {real_task["id"], mine["id"]} and tasks[mine["id"]].contact_id is None
        # Onboarding made the tag and no contact carries it any more, so it goes too.
        assert db.scalar(select(Tag.id).where(Tag.id == tag.id)) is None
    assert a.get(f"{base}/onboarding").json()["sample"]["present"] is False
    assert a.get(f"{base}/dashboard").json()["sample_data"] is False
    # Nothing left to remove.
    assert a.delete(f"{base}/onboarding/sample-data").json() == {"contacts": 0, "deals": 0, "tasks": 0}


def test_sample_tag_removed_when_unused(owner):
    base = f"/apps/{owner.app['id']}"
    assert owner.post(f"{base}/onboarding/sample-data").status_code == 200
    assert owner.delete(f"{base}/onboarding/sample-data").json() == {"contacts": 10, "deals": 3, "tasks": 2}
    assert _count(Tag, owner.app["id"], Tag.name == "sample") == 0


def test_checklist_dismissal_is_per_user_on_the_server(owner):
    base = f"/apps/{owner.app['id']}"
    assert owner.get(f"{base}/dashboard").json()["checklist_hidden"] is False
    r = owner.put(f"{base}/dashboard/checklist/hidden", json={"hidden": True})
    assert r.status_code == 200 and r.json() == {"hidden": True}
    assert owner.put(f"{base}/dashboard/checklist/hidden", json={"hidden": True}).status_code == 200  # idempotent
    assert owner.get(f"{base}/dashboard").json()["checklist_hidden"] is True
    # A fresh sign-in (another device) still sees it hidden; a teammate does not.
    again = Api().login("owner@example.com")
    assert again.get(f"{base}/dashboard").json()["checklist_hidden"] is True
    mate = invite_and_join(owner, "mate@example.com", "admin")
    assert mate.get(f"{base}/dashboard").json()["checklist_hidden"] is False
    assert owner.put(f"{base}/dashboard/checklist/hidden", json={"hidden": False}).json() == {"hidden": False}
    assert owner.get(f"{base}/dashboard").json()["checklist_hidden"] is False


def test_no_industry_keeps_the_standard_checklist(owner):
    d = owner.get(f"/apps/{owner.app['id']}/dashboard").json()
    assert d["industry"] is None
    assert not {"setup_pack", "lead_source", "booking_page"} & {c["key"] for c in d["checklist"]}


def test_tenant_isolation():
    a = _setup("alpha@example.com")
    b = _setup("beta@example.com")
    _apply(a, "real_estate", sample_data=True)
    assert b.post(f"{b.base}/onboarding/sample-data").status_code == 200
    # B cannot read or change A's onboarding.
    assert b.get(f"{a.base}/onboarding").status_code in (403, 404)
    assert b.post(f"{a.base}/onboarding/apply", json={"industry": "clinic", "items": ALL}).status_code in (403, 404)
    assert b.delete(f"{a.base}/onboarding/sample-data").status_code in (403, 404)
    assert b.put(f"{a.base}/dashboard/checklist/hidden", json={"hidden": True}).status_code in (403, 404)
    # Removing A's sample data leaves B's untouched, and B's pack did not reuse A's records.
    assert a.delete(f"{a.base}/onboarding/sample-data").json() == {"contacts": 10, "deals": 3, "tasks": 2}
    assert _count(Contact, b.app["id"]) == 10 and _count(Deal, b.app["id"]) == 3
    assert _count(Pipeline, a.app["id"]) == 1 and a.get(f"{a.base}/crm/pipelines").json()[0]["name"] == "Property sales"
    out = _apply(b, "real_estate")
    assert all(r["status"] in ("created", "updated", "partial") for r in out["results"])
    assert _count(LeadForm, b.app["id"]) == 1 and _count(LeadForm, a.app["id"]) == 1


def test_viewer_cannot_apply(owner):
    viewer = invite_and_join(owner, "view@example.com", "viewer", [owner.app["id"]])
    base = f"/apps/{owner.app['id']}"
    assert viewer.get(f"{base}/onboarding").json()["can_apply"] is False
    assert viewer.post(f"{base}/onboarding/apply", json={"industry": "other", "items": ALL}).status_code == 403
    assert viewer.post(f"{base}/onboarding/sample-data").status_code == 403
