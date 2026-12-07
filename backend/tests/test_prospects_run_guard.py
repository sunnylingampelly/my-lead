"""Live prospect searches in production: a search run never holds a lock on its search while discovery waits on the
network, a second run of the same search is skipped while one is in progress, and an open-data mirror that answers
200 with something other than usable JSON is treated like a busy mirror (the next one is tried). No network."""
import httpx
import pytest
from sqlalchemy import select, text, update

from app.core.config import settings
from app.core.database import SessionLocal
from app.models.prospects import ProspectRun, ProspectSearch
from app.services.prospects import discovery, engine, net
from tests.test_prospects_free import SEARCH, _offline, pa  # noqa: F401  (fixtures)


def test_non_json_200_from_a_mirror_tries_the_next_one(monkeypatch):
    seen = []

    def req(method, url, **kw):
        seen.append(url)
        if url == "https://a/api":
            return httpx.Response(200, text="<html>Too many requests, try later</html>", request=httpx.Request(method, url))
        return httpx.Response(200, json={"elements": [{"id": 1}]}, request=httpx.Request(method, url))

    monkeypatch.setattr(net.httpx, "request", req)
    assert net.request_json("POST", ["https://a/api", "https://b/api"], data={"data": "x"}) == {"elements": [{"id": 1}]}
    assert seen == ["https://a/api", "https://b/api"]


def test_rejected_answer_tries_the_next_mirror_and_reports_the_remark(monkeypatch):
    def req(method, url, **kw):
        if url == "https://a/api":
            return httpx.Response(200, json={"remark": "runtime error: Query timed out", "elements": []},
                                  request=httpx.Request(method, url))
        return httpx.Response(200, json={"elements": [{"id": 2}]}, request=httpx.Request(method, url))

    def ok(d):
        return not (d.get("remark") and not d.get("elements"))

    monkeypatch.setattr(net.httpx, "request", req)
    assert net.request_json("POST", ["https://a/api", "https://b/api"], accept=ok) == {"elements": [{"id": 2}]}
    with pytest.raises(net.ServiceBusy, match="Query timed out"):
        net.request_json("POST", ["https://a/api"], accept=ok, attempts=1)


def _search_id(pa) -> str:  # noqa: F811
    r = pa.post(f"{pa.p}/searches", json=SEARCH)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_search_row_is_not_locked_while_discovery_waits(pa, monkeypatch):  # noqa: F811
    sid = _search_id(pa)
    monkeypatch.setattr(settings, "PROSPECTS_LIVE", True)
    wrote = []

    def slow_discover(criteria, source, limit, skip, db=None):
        # Another writer (a second click on Run, the scheduler) updates the search while discovery is "on the
        # network". Before the fix this waited on the run row's foreign-key lock until "Lock wait timeout exceeded".
        with SessionLocal() as other:
            other.execute(text("SET SESSION innodb_lock_wait_timeout = 2"))
            other.execute(update(ProspectSearch).where(ProspectSearch.id == sid).values(name="Renamed meanwhile"))
            other.commit()
        wrote.append(True)
        return discovery.Batch(source="auto", simulated=False, queries=1, items=[])

    monkeypatch.setattr(engine, "discover", slow_discover)
    engine.run_now(sid)
    assert wrote == [True]
    with SessionLocal() as db:
        runs = list(db.scalars(select(ProspectRun).where(ProspectRun.search_id == sid)))
        assert len(runs) >= 2 and all(r.status != "running" and r.finished_at is not None for r in runs)
        assert db.get(ProspectSearch, sid).name == "Renamed meanwhile"


def test_a_second_run_is_skipped_while_one_is_in_progress(pa, monkeypatch):  # noqa: F811
    sid = _search_id(pa)
    with SessionLocal() as db:
        s = db.get(ProspectSearch, sid)
        db.add(ProspectRun(organization_id=s.organization_id, application_id=s.application_id, search_id=sid,
                           source="auto", status="running", simulated=False))
        db.commit()
    called = []
    monkeypatch.setattr(engine, "discover", lambda *a, **k: called.append(1))
    engine.run_now(sid)
    assert called == []
    with SessionLocal() as db:
        assert db.scalar(select(ProspectRun.id).where(ProspectRun.search_id == sid,
                                                      ProspectRun.status == "running")) is not None


def test_an_unexpected_error_marks_the_run_failed(pa, monkeypatch):  # noqa: F811
    sid = _search_id(pa)

    def boom(*a, **k):
        raise RuntimeError("bug")

    monkeypatch.setattr(engine, "discover", boom)
    with pytest.raises(RuntimeError):
        engine.run_now(sid)
    with SessionLocal() as db:
        failed = db.scalar(select(ProspectRun).where(ProspectRun.search_id == sid, ProspectRun.error == "Unexpected error"))
        assert failed is not None and failed.status == "failed" and failed.finished_at is not None
        assert db.scalar(select(ProspectRun.id).where(ProspectRun.search_id == sid, ProspectRun.status == "running")) is None
