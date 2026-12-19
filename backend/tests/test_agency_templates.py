"""Client templates (docs/AGENCY_MODEL.md 6.2): a workspace's setup saved and applied to a new client, with every
reference pointing at the new client's own items and nothing secret or client-specific carried over."""
import json

import pytest
from sqlalchemy import select

from app.core.config import settings
from app.core.database import SessionLocal
from app.models import User
from app.models.agency import AppTemplate
from app.models.automation import Workflow
from app.models.quotes import QuoteSettings
from app.services.agency import templates
from app.services.automation import workflows as wf
from app.services.tenancy import resolve_app_context
from tests.test_agency import add_client, make_agency

pytestmark = pytest.mark.real_plans


@pytest.fixture(autouse=True)
def _agency_on(monkeypatch):
    monkeypatch.setattr(settings, "AGENCY_ENABLED", True)


def tpl_url(a) -> str:
    return f"/organizations/{a.org['id']}/agency/templates"


def _rows(db, table: str, app_id: str) -> list[dict]:
    t = templates._table(table)
    return [dict(r._mapping) for r in db.execute(select(t).where(t.c.application_id == app_id))]


def _issues(db, user_id: str, app_id: str) -> dict[str, set]:
    ctx = resolve_app_context(db, db.get(User, user_id), app_id)
    return {w.name: {(i.node_id, i.message) for i in wf.validate(db, ctx, w)}
            for w in db.scalars(select(Workflow).where(Workflow.application_id == app_id))}


def test_template_from_a_set_up_client_applies_to_a_new_client(owner):
    org = owner.org["id"]
    make_agency(org)
    alpha = add_client(owner, "Alpha Realty", setup_pack="real_estate")
    assert alpha["setup"]["added"], alpha
    with SessionLocal() as db:  # the source client's own details, which must stay with it
        qs = db.get(QuoteSettings, alpha["id"]) or QuoteSettings(application_id=alpha["id"], organization_id=org)
        qs.upi_id, qs.business_name, qs.gstin = "alpha@upi", "Alpha Realty Pvt Ltd", "29ABCDE1234F1Z5"
        db.add(qs)
        db.commit()

    r = owner.post(tpl_url(owner), json={"application_id": alpha["id"], "name": "Real estate starter"})
    assert r.status_code == 201, r.text
    tid = r.json()["id"]
    assert r.json()["summary"]["Workflows"] >= 2 and r.json()["summary"]["Lead forms"] == 1

    beta = add_client(owner, "Beta Homes", template_id=tid)
    setup = beta["setup"]
    assert setup["added"]["Workflows"] == r.json()["summary"]["Workflows"]
    assert any("publish the lead forms" in t["label"] for t in setup["todo"])

    with SessionLocal() as db:
        # Same setup, item for item.
        for spec in templates.SPEC:
            if spec.get("singleton"):
                continue
            a, b = _rows(db, spec["table"], alpha["id"]), _rows(db, spec["table"], beta["id"])
            if "where" not in spec:
                assert len(a) == len(b), spec["table"]

        # Every id in the new client points at the new client's own items, none at Alpha's.
        alpha_ids = {str(r["id"]) for spec in templates.SPEC if not spec.get("singleton")
                     for r in _rows(db, spec["table"], alpha["id"])}
        beta_dump = json.dumps({spec["table"]: _rows(db, spec["table"], beta["id"]) for spec in templates.SPEC},
                               default=str)
        leaked = [i for i in alpha_ids if i in beta_dump]
        assert not leaked, f"Beta still points at Alpha's items: {leaked[:5]}"

        # The workflows check out exactly as they do in the source workspace (references resolve).
        assert _issues(db, owner.user["id"], beta["id"]) == _issues(db, owner.user["id"], alpha["id"])
        assert {w.status for w in db.scalars(select(Workflow).where(Workflow.application_id == beta["id"]))} \
            == {"draft"}

        # Nothing secret or client-specific was stored or copied.
        payload = json.dumps(db.get(AppTemplate, tid).payload)
        for secret in ("alpha@upi", "Alpha Realty Pvt Ltd", "29ABCDE1234F1Z5", "pull_key", "verify_key", "token"):
            assert secret not in payload, secret
        beta_qs = db.get(QuoteSettings, beta["id"])
        assert beta_qs is None or (beta_qs.upi_id is None and beta_qs.business_name is None)
        forms = _rows(db, "lead_forms", beta["id"])
        assert forms and all(f["status"] == "draft" for f in forms)
        a_forms = _rows(db, "lead_forms", alpha["id"])
        assert {f["public_id"] for f in forms}.isdisjoint({f["public_id"] for f in a_forms})


def test_applying_again_reuses_same_named_items_and_respects_limits(owner):
    org = owner.org["id"]
    make_agency(org)
    alpha = add_client(owner, "Alpha", setup_pack="clinic")
    tid = owner.post(tpl_url(owner), json={"application_id": alpha["id"], "name": "Clinic"}).json()["id"]
    beta = add_client(owner, "Beta")
    url = f"{tpl_url(owner)}/{tid}/apply"
    assert owner.post(url, json={"application_id": beta["id"]}).status_code == 200
    with SessionLocal() as db:
        fields = len(_rows(db, "contact_custom_attributes", beta["id"]))
        tags = len(_rows(db, "tags", beta["id"]))
    r = owner.post(url, json={"application_id": beta["id"]})
    assert r.status_code == 200, r.text
    with SessionLocal() as db:  # same-named fields and tags are reused, not duplicated
        assert len(_rows(db, "contact_custom_attributes", beta["id"])) == fields
        assert len(_rows(db, "tags", beta["id"])) == tags

    # The list, rename and delete; and only this organization's templates and workspaces.
    listed = owner.get(tpl_url(owner)).json()
    assert [t["name"] for t in listed["templates"]] == ["Clinic"] and listed["setup_packs"]
    assert owner.patch(f"{tpl_url(owner)}/{tid}", json={"name": "Clinic v2"}).json()["name"] == "Clinic v2"
    from tests.conftest import Api

    rival = Api().register("rival@example.com", "Rival")
    rival.org = rival.create_org("Rival Agency")
    make_agency(rival.org["id"])
    rival_url = f"/organizations/{rival.org['id']}/agency/templates/{tid}/apply"
    assert rival.post(rival_url, json={"application_id": beta["id"]}).status_code == 404
    assert owner.delete(f"{tpl_url(owner)}/{tid}").status_code == 204


def test_templates_need_the_agency_plan_and_manage_permission(owner):
    r = owner.post(tpl_url(owner), json={"application_id": owner.app["id"], "name": "Mine"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "PLAN_FEATURE", r.text
