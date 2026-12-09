"""Workflow "Send to a webhook" step and "A date is reached" trigger."""
import json
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import select, update

from app.core.database import SessionLocal
from app.models import Contact
from app.models.automation import Workflow, WorkflowRun, WorkflowStep
from app.services.automation import engine, extras
from app.services.developers import webhooks
from tests.conftest import make_pro
from tests.test_automation import edge, node, wake_all


@pytest.fixture
def hook(monkeypatch):
    calls: list[dict] = []
    answers: list[int | Exception] = []

    def resolve(host, port):
        if host == "internal.example":
            return ["10.0.0.5"]
        return ["93.184.216.34"]

    def post(url, body, headers, timeout):
        calls.append({"url": url, "json": json.loads(body), "headers": headers})
        a = answers.pop(0) if answers else 200
        if isinstance(a, Exception):
            raise a
        return a, "ok"

    monkeypatch.setattr(webhooks, "_resolve", resolve)
    monkeypatch.setattr(webhooks, "_post", post)
    return calls, answers


@pytest.fixture
def wf(owner):
    a = owner
    a.base = f"/apps/{a.app['id']}"
    a.a = f"{a.base}/automation"
    r = a.post(f"{a.base}/audience/attributes", json={"key": "renewal_date", "label": "Renewal date", "data_type": "date"})
    assert r.status_code == 201, r.text
    r = a.post(f"{a.base}/contacts", json={"first_name": "Asha", "email": "asha@example.com",
                                            "consent": {"email": True, "source": "Web form"}})
    assert r.status_code == 201, r.text
    a.contact_id = r.json()["id"]
    return a


def _webhook_flow(**data) -> dict:
    return {"nodes": [node("t", "trigger", kind="contact_created"),
                      node("h", "webhook", url="https://hooks.example/lead", **data), node("end", "end")],
            "edges": [edge("t", "h"), edge("h", "end")]}


def _steps(wid: str) -> list[WorkflowStep]:
    with SessionLocal() as db:
        return list(db.scalars(select(WorkflowStep).where(WorkflowStep.workflow_id == wid,
                                                          WorkflowStep.node_type == "webhook")
                               .order_by(WorkflowStep.created_at, WorkflowStep.id)))


@pytest.mark.real_plans
def test_webhook_step_is_pro_and_validated(wf, hook):
    w = wf.post(f"{wf.a}/workflows", json={"name": "Hook", "graph": _webhook_flow()}).json()
    r = wf.post(f"{wf.a}/workflows/{w['id']}/publish", json={"activate": True})
    assert r.status_code == 422 and "part of Pro" in json.dumps(r.json())
    make_pro(wf.org["id"])
    for bad, why in (("ftp://hooks.example/x", "https://"), ("https://internal.example/x", "private"),
                     ("https://user:pw@hooks.example/x", "user name")):
        g = _webhook_flow()
        g["nodes"][1]["data"]["url"] = bad
        wf.patch(f"{wf.a}/workflows/{w['id']}", json={"graph": g})
        r = wf.post(f"{wf.a}/workflows/{w['id']}/publish", json={"activate": True})
        assert r.status_code == 422 and why in json.dumps(r.json()), bad
    wf.patch(f"{wf.a}/workflows/{w['id']}", json={"graph": _webhook_flow(header_name="Host", header_value="x")})
    assert wf.post(f"{wf.a}/workflows/{w['id']}/publish", json={"activate": True}).status_code == 422


def test_webhook_step_posts_the_contact_and_retries(wf, hook, monkeypatch):
    calls, answers = hook
    w = wf.post(f"{wf.a}/workflows", json={"name": "Hook", "graph": _webhook_flow(
        header_name="X-Api-Key", header_value="k-123")}).json()
    assert wf.post(f"{wf.a}/workflows/{w['id']}/publish", json={"activate": True}).status_code == 200
    answers += [503, TimeoutError("slow")]
    r = wf.post(f"{wf.base}/contacts", json={"first_name": "Ravi", "email": "ravi@example.com"})
    rid = r.json()["id"]
    engine.tick()
    assert len(calls) == 1 and calls[0]["headers"]["X-Api-Key"] == "k-123"
    assert calls[0]["headers"]["X-LeadOrbit-Workflow"] == w["id"]
    body = calls[0]["json"]
    assert body["event"] == "workflow.step" and body["contact"]["id"] == rid and body["contact"]["email"] == "ravi@example.com"
    assert body["workflow"]["name"] == "Hook" and body["step_id"] == "h"
    assert [s.outcome for s in _steps(w["id"])] == ["waiting"]  # 503: retried later
    wake_all(w["id"])
    engine.tick()
    wake_all(w["id"])
    engine.tick()  # third try: 200
    assert [s.outcome for s in _steps(w["id"])] == ["waiting", "waiting", "done"]
    with SessionLocal() as db:
        run = db.scalar(select(WorkflowRun).where(WorkflowRun.workflow_id == w["id"], WorkflowRun.contact_id == rid))
        assert run.status == "completed"

    # A 4xx fails at once and the journey goes on.
    answers.append(404)
    wf.post(f"{wf.base}/contacts", json={"first_name": "Mira", "email": "mira@example.com"})
    engine.tick()
    assert _steps(w["id"])[-1].outcome == "failed" and "HTTP 404" in _steps(w["id"])[-1].detail

    dry = wf.post(f"{wf.a}/workflows/{w['id']}/test", json={"contact_id": rid, "graph": "published"})
    assert dry.status_code == 200, dry.text
    assert "hooks.example" in json.dumps(dry.json())


def _date_flow(**data) -> dict:
    return {"nodes": [node("t", "trigger", kind="date_reached", field="renewal_date", **data), node("end", "end")],
            "edges": [edge("t", "end")]}


def _set_date(contact_id: str, value: str | None) -> None:
    with SessionLocal() as db:
        c = db.get(Contact, contact_id)
        c.attributes = {**(c.attributes or {}), "renewal_date": value}
        db.commit()


def _runs(wid: str) -> list[WorkflowRun]:
    with SessionLocal() as db:
        return list(db.scalars(select(WorkflowRun).where(WorkflowRun.workflow_id == wid)))


def test_date_trigger_validation(wf):
    g = _date_flow()
    g["nodes"][0]["data"]["field"] = "nope"
    w = wf.post(f"{wf.a}/workflows", json={"name": "Renewals", "graph": g}).json()
    r = wf.post(f"{wf.a}/workflows/{w['id']}/publish", json={"activate": True})
    assert r.status_code == 422 and "date field" in json.dumps(r.json())
    wf.patch(f"{wf.a}/workflows/{w['id']}", json={"graph": _date_flow(offset_days=999)})
    assert wf.post(f"{wf.a}/workflows/{w['id']}/publish", json={"activate": True}).status_code == 422
    wf.patch(f"{wf.a}/workflows/{w['id']}", json={"graph": _date_flow(offset_days=-7, time="25:00")})
    assert wf.post(f"{wf.a}/workflows/{w['id']}/publish", json={"activate": True}).status_code == 422
    wf.patch(f"{wf.a}/workflows/{w['id']}", json={"graph": _date_flow(offset_days=-7, time="10:30")})
    assert wf.post(f"{wf.a}/workflows/{w['id']}/publish", json={"activate": True}).status_code == 200


def test_date_trigger_fires_before_the_date_once(wf):
    # Fires at 00:00 local (so "now" is always after it); 7 days before the renewal date.
    w = wf.post(f"{wf.a}/workflows", json={"name": "Renewals", "graph": _date_flow(offset_days=-7, time="00:00")}).json()
    assert wf.post(f"{wf.a}/workflows/{w['id']}/publish", json={"activate": True}).status_code == 200
    with SessionLocal() as db:
        today, _ = extras.fire_moment(db, wf.app["id"], {"time": "00:00"})
    other = wf.post(f"{wf.base}/contacts", json={"first_name": "Ravi", "email": "ravi@example.com"}).json()["id"]
    _set_date(wf.contact_id, (today + timedelta(days=7)).isoformat())
    _set_date(other, (today + timedelta(days=8)).isoformat())
    with SessionLocal() as db:
        engine.scan_triggers(db)
    runs = _runs(w["id"])
    assert [r.contact_id for r in runs] == [wf.contact_id]
    assert runs[0].trigger_key == f"date:renewal_date:{(today + timedelta(days=7)).isoformat()}"
    with SessionLocal() as db:  # an hour later: scanned again, nobody enters twice
        db.execute(update(Workflow).where(Workflow.id == w["id"]).values(
            trigger_cursor=datetime.now(UTC) - timedelta(hours=2)))
        db.commit()
        engine.scan_triggers(db)
    assert len(_runs(w["id"])) == 1


def test_date_trigger_waits_for_its_time_and_yearly_dates(wf):
    with SessionLocal() as db:
        w = type("W", (), {"application_id": wf.app["id"], "trigger_cursor": None})()
        d = {"time": "09:00"}
        today, at = extras.fire_moment(db, wf.app["id"], d)
        assert extras.date_due(db, w, d, at - timedelta(minutes=1)) is False
        assert extras.date_due(db, w, d, at) is True
        w.trigger_cursor = at
        assert extras.date_due(db, w, d, at + timedelta(minutes=10)) is False
        assert extras.date_due(db, w, d, at + timedelta(minutes=61)) is True

    # Yearly: a birthday in 1990 on today's month and day matches; the year is part of the key.
    born = date(1990, today.month, min(today.day, 28))
    _set_date(wf.contact_id, born.isoformat())
    with SessionLocal() as db:
        wobj = type("W", (), {"application_id": wf.app["id"]})()
        hits = extras.date_candidates(db, wobj, {"field": "renewal_date", "yearly": True, "time": "00:00"})
    if today.day <= 28:
        assert hits == [(wf.contact_id, f"date:renewal_date:{today.year}")]
    assert extras._leap(2028) and not extras._leap(2100)
