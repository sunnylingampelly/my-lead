"""IndiaMART Pull API (lead sources with a Lead Manager CRM key): the key encrypted at rest and masked, leads pulled
through the intake pipeline, the cursor and its overlap, dedupe on UNIQUE_QUERY_ID across overlapping pulls and
across push + pull, IndiaMART's rate limit, invalid keys pausing the pull (and telling the team), backfill, errors
and tenant isolation. IndiaMART is never called: the HTTP call is replaced by a fake."""
from datetime import datetime, timedelta

import httpx
import pytest
from sqlalchemy import select

from app.core.config import settings
from app.core.crypto import decrypt_str
from app.core.database import SessionLocal
from app.models import Contact, CrmEvent, Notification
from app.models.lead_sources import LeadSource, LeadSourceDelivery, LeadSourceExternalId
from app.services.lead_sources import indiamart
from app.utils.time import as_utc, utcnow
from tests.conftest import Api, invite_and_join

KEY = "mRyzE7xp4XvMSvehz5yN7lmZpw7MnTU="


class FakeIndiaMart:
    """Stands in for mapi.indiamart.com. Queue responses with .reply(); every call is recorded."""

    def __init__(self):
        self.calls: list[dict] = []
        self.queue: list = []

    def reply(self, body=None, status=200, error: Exception | None = None):
        self.queue.append(error or (status, body))

    def ok(self, *records):
        self.reply({"CODE": 200, "STATUS": "SUCCESS", "MESSAGE": "", "TOTAL_RECORDS": len(records),
                    "RESPONSE": list(records)})

    def __call__(self, url, params, timeout):
        self.calls.append({"url": url, **params})
        nxt = self.queue.pop(0) if self.queue else (200, {"CODE": 204, "STATUS": "SUCCESS", "MESSAGE":
                                                           "There are no leads in the given time duration.",
                                                           "TOTAL_RECORDS": 0, "RESPONSE": []})
        if isinstance(nxt, Exception):
            raise nxt
        return nxt

    def window(self, i=-1) -> tuple[datetime, datetime]:
        c = self.calls[i]
        p = lambda s: datetime.strptime(s, "%d-%m-%Y%H:%M:%S").replace(tzinfo=indiamart.IST)  # noqa: E731
        return p(c["start_time"]), p(c["end_time"])


@pytest.fixture(autouse=True)
def fake(monkeypatch):
    f = FakeIndiaMart()
    monkeypatch.setattr(indiamart, "_http_get", f)
    return f


@pytest.fixture
def im(owner):
    a = owner
    a.app_id = a.app["id"]
    a.b = f"/apps/{a.app_id}/lead-sources"
    r = a.post(a.b, json={"name": "IndiaMART", "kind": "indiamart"})
    assert r.status_code == 201, r.text
    a.src = r.json()
    a.sb = f"{a.b}/{a.src['id']}"
    return a


def lead(qid="Q1", name="Vikram Shah", mobile="+91-9876501234", email="vikram@shah.example", **extra):
    return {"UNIQUE_QUERY_ID": qid, "QUERY_TYPE": "W", "QUERY_TIME": "2026-12-06 10:15:00", "SENDER_NAME": name,
            "SENDER_MOBILE": mobile, "SENDER_EMAIL": email, "SENDER_COMPANY": "Shah Traders",
            "SENDER_CITY": "Surat", "SENDER_STATE": "Gujarat", "SENDER_PINCODE": "395003",
            "SENDER_COUNTRY_ISO": "IN", "SUBJECT": "Requirement for steel pipes",
            "QUERY_PRODUCT_NAME": "Steel pipes", "QUERY_MESSAGE": "Need 500 units", **extra}


def _source(sid) -> LeadSource:
    with SessionLocal() as db:
        s = db.get(LeadSource, sid)
        db.expunge(s)
        return s


def _rewind(sid, minutes=11):
    """Pretend the last pull happened `minutes` ago (IndiaMART's 5-minute slot and our interval have passed)."""
    with SessionLocal() as db:
        s = db.get(LeadSource, sid)
        back = timedelta(minutes=minutes)
        s.last_pulled_at = as_utc(s.last_pulled_at) - back if s.last_pulled_at else None
        s.next_pull_at = as_utc(s.next_pull_at) - back if s.next_pull_at else None
        db.commit()


def _contacts(app_id) -> list[Contact]:
    with SessionLocal() as db:
        return list(db.scalars(select(Contact).where(Contact.application_id == app_id).order_by(Contact.created_at)))


def _deliveries(sid) -> list[LeadSourceDelivery]:
    with SessionLocal() as db:
        return list(db.scalars(select(LeadSourceDelivery).where(LeadSourceDelivery.source_id == sid)
                               .order_by(LeadSourceDelivery.created_at)))


def _enable(a, key=KEY):
    r = a.put(f"{a.sb}/indiamart-pull", json={"key": key, "enabled": True})
    assert r.status_code == 200, r.text
    return r.json()


# ------------------------------------------------------------------ the key

def test_key_encrypted_masked_and_validated(im):
    assert im.src["pull"] == {"has_key": False, "key_hint": None, "enabled": False, "status": None, "error": None,
                              "last_pulled_at": None, "pulled_until": None, "next_pull_at": None,
                              "interval_minutes": 10}
    # Can't turn on without a key; junk isn't a key.
    assert im.put(f"{im.sb}/indiamart-pull", json={"enabled": True}).status_code == 422
    assert im.put(f"{im.sb}/indiamart-pull", json={"key": "short"}).status_code == 422
    assert im.put(f"{im.sb}/indiamart-pull", json={"key": "has spaces in it 1234567"}).status_code == 422

    out = _enable(im)
    assert out["pull"]["has_key"] and out["pull"]["enabled"] and out["pull"]["key_hint"] == "••••" + KEY[-4:]
    assert KEY not in str(out)
    s = _source(im.src["id"])
    assert s.pull_key_encrypted and KEY not in s.pull_key_encrypted and decrypt_str(s.pull_key_encrypted) == KEY
    # Not in the list, the single source or the audit trail either.
    assert KEY not in im.get(im.b).text and KEY not in im.get(im.sb).text

    # Viewers see the status but not even the hint, and can't change anything or pull.
    viewer = invite_and_join(im, "viewer@example.com", "viewer", [im.app_id])
    v = viewer.get(im.sb).json()["pull"]
    assert v["has_key"] and v["key_hint"] is None
    assert viewer.put(f"{im.sb}/indiamart-pull", json={"enabled": False}).status_code == 403
    assert viewer.post(f"{im.sb}/indiamart-pull/run").status_code == 403

    # Other kinds can't pull.
    jd = im.post(im.b, json={"name": "JD", "kind": "justdial"}).json()
    assert jd["pull"] is None
    assert im.put(f"{im.b}/{jd['id']}/indiamart-pull", json={"key": KEY}).status_code == 422

    # Removing the key turns pulling off.
    r = im.put(f"{im.sb}/indiamart-pull", json={"clear_key": True}).json()["pull"]
    assert not r["has_key"] and not r["enabled"] and _source(im.src["id"]).pull_key_encrypted is None


# ------------------------------------------------------------------ pulling

def test_tick_pulls_leads_through_the_pipeline_and_advances_the_cursor(im, fake):
    im.patch(im.sb, json={"owner_id": im.user["id"]})
    _enable(im)
    fake.ok(lead("Q1"), lead("Q2", "Asha Rao", "9123456780", "asha@example.com"))
    before = utcnow()
    out = indiamart.tick()
    assert out == {"due": 1, "pulled": 1, "leads": 2, "errors": 0}

    [call] = fake.calls
    assert call["url"] == settings.INDIAMART_PULL_URL and call["glusr_crm_key"] == KEY
    start, end = fake.window()
    assert abs((end - before).total_seconds()) < 60  # up to now...
    assert abs((end - start) - indiamart.FIRST_PULL - timedelta(minutes=15)) < timedelta(minutes=1)  # ...a day back

    cs = {c.email: c for c in _contacts(im.app_id)}
    v = cs["vikram@shah.example"]
    assert (v.phone, v.company, v.city, v.state, v.source, v.owner_id) == \
        ("+919876501234", "Shah Traders", "Surat", "Gujarat", "IndiaMART", im.user["id"])
    assert cs["asha@example.com"].phone == "+919123456780"
    with SessionLocal() as db:
        kinds = {e.kind for e in db.scalars(select(CrmEvent).where(CrmEvent.contact_id == v.id))}
        assert "lead_received" in kinds
        ext = set(db.scalars(select(LeadSourceExternalId.external_id).where(
            LeadSourceExternalId.source_id == im.src["id"])))
        assert ext == {"Q1", "Q2"}
    assert [d.outcome for d in _deliveries(im.src["id"])] == ["created", "created"]

    s = _source(im.src["id"])
    assert abs(as_utc(s.pull_cursor) - end) < timedelta(seconds=1)
    assert s.pull_status == "ok" and s.pull_error is None and s.received_count == 2
    assert timedelta(minutes=9) < as_utc(s.next_pull_at) - before < timedelta(minutes=11)

    # Not due again yet: IndiaMART isn't called.
    assert indiamart.tick()["due"] == 0 and len(fake.calls) == 1

    # Next window starts at the cursor minus the overlap.
    _rewind(im.src["id"])
    indiamart.tick()
    start2, _ = fake.window()
    assert abs((as_utc(s.pull_cursor) - timedelta(minutes=15)) - start2) < timedelta(seconds=2)


def test_overlapping_pulls_never_create_twice(im, fake):
    _enable(im)
    fake.ok(lead("Q1"))
    indiamart.tick()
    _rewind(im.src["id"])
    fake.ok(lead("Q1"), lead("Q3", "Neha", "9000011111", "neha@example.com"))  # Q1 again: in the overlap
    r = im.post(f"{im.sb}/indiamart-pull/run")
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["status"], body["created"], body["duplicates"]) == ("ok", 1, 1)
    assert body["message"].startswith("1 new lead")
    assert sorted(c.email for c in _contacts(im.app_id)) == ["neha@example.com", "vikram@shah.example"]
    assert len(_deliveries(im.src["id"])) == 2  # a pulled duplicate isn't logged
    assert _source(im.src["id"]).received_count == 2


def test_push_and_pull_of_the_same_enquiry_is_one_lead(im, fake):
    path = "/api/v1/public/leads/" + im.src["url"].rsplit("/", 1)[-1]
    # Pushed first, then pulled.
    assert im.client.post(path, json={"CODE": 200, "STATUS": "SUCCESS", "RESPONSE": lead("Q1")}).status_code == 200
    _enable(im)
    fake.ok(lead("Q1"), lead("Q2", "Asha Rao", "9123456780", "asha@example.com"))
    indiamart.tick()
    assert len(_contacts(im.app_id)) == 2
    with SessionLocal() as db:
        via = dict(db.execute(select(LeadSourceExternalId.external_id, LeadSourceExternalId.via)
                              .where(LeadSourceExternalId.source_id == im.src["id"])).all())
    assert via == {"Q1": "push", "Q2": "pull"}

    # Pulled first, then pushed: IndiaMART gets a 200 (no retries) and nothing is added again.
    r = im.client.post(path, json={"CODE": 200, "STATUS": "SUCCESS", "RESPONSE": lead("Q2", "Asha Rao", "9123456780",
                                                                                       "asha@example.com")})
    assert r.status_code == 200 and r.json()["status"] == "duplicate", r.text
    assert len(_contacts(im.app_id)) == 2
    last = _deliveries(im.src["id"])[-1]
    assert last.outcome == "duplicate" and "Q2" in last.message
    assert _source(im.src["id"]).received_count == 2  # Q1 push + Q2 pull; the duplicate isn't counted

    # Test leads are never deduplicated (the sample always has the same id).
    for _ in range(2):
        assert im.post(f"{im.sb}/test").json()["delivery"]["status"] == "ok"


def test_backfill_reads_the_last_seven_days(im, fake):
    _enable(im)
    fake.ok(lead("Q1"))
    r = im.post(f"{im.sb}/indiamart-pull/run", json={"backfill": True})
    assert r.status_code == 200, r.text
    start, end = fake.window()
    assert timedelta(days=6, hours=23) < end - start <= timedelta(days=7)
    assert len(_contacts(im.app_id)) == 1
    assert abs(as_utc(_source(im.src["id"]).pull_cursor) - end) < timedelta(seconds=1)


def test_old_cursor_catches_up_seven_days_at_a_time(im, fake):
    _enable(im)
    with SessionLocal() as db:
        db.get(LeadSource, im.src["id"]).pull_cursor = utcnow() - timedelta(days=20)
        db.commit()
    before = utcnow()
    indiamart.tick()
    start, end = fake.window()
    assert end - start == indiamart.MAX_WINDOW and end < before - timedelta(days=12)
    s = _source(im.src["id"])
    assert abs(as_utc(s.pull_cursor) - end) < timedelta(seconds=1)
    # Catching up: the next window comes after IndiaMART's 5 minutes, not the 10-minute interval.
    assert as_utc(s.next_pull_at) - before < timedelta(minutes=6)


# ------------------------------------------------------------------ limits and errors

def test_rate_limit_respected_and_shown(im, fake):
    _enable(im)
    fake.ok(lead("Q1"))
    assert im.post(f"{im.sb}/indiamart-pull/run").status_code == 200
    # Within IndiaMART's 5 minutes, "Pull now" doesn't call IndiaMART at all.
    r = im.post(f"{im.sb}/indiamart-pull/run")
    assert r.status_code == 429 and r.json()["error"]["code"] == "PULL_TOO_SOON", r.text
    assert len(fake.calls) == 1

    cursor = _source(im.src["id"]).pull_cursor
    _rewind(im.src["id"])
    fake.reply({"CODE": 429, "STATUS": "FAILURE", "MESSAGE": "It is advised to hit this API once in every 5 minutes",
                "TOTAL_RECORDS": 0, "RESPONSE": []}, status=429)
    before = utcnow()
    assert indiamart.tick()["errors"] == 1
    s = _source(im.src["id"])
    assert s.pull_status == "rate_limited" and "once in every 5 minutes" in s.pull_error
    assert s.pull_cursor == cursor and s.pull_enabled  # nothing skipped, still on
    assert as_utc(s.next_pull_at) - before > timedelta(minutes=14)
    out = im.get(im.sb).json()["pull"]
    assert out["status"] == "rate_limited" and out["error"]
    errs = [d for d in _deliveries(im.src["id"]) if d.status == "error"]
    assert len(errs) == 1 and errs[0].payload["pull"]["code"] == 429 and KEY not in str(errs[0].payload)

    # The same failure again is not logged again.
    _rewind(im.src["id"], 16)
    fake.reply({"CODE": 429, "STATUS": "FAILURE", "MESSAGE": "It is advised to hit this API once in every 5 minutes"},
               status=429)
    indiamart.tick()
    assert len([d for d in _deliveries(im.src["id"]) if d.status == "error"]) == 1

    # Recovered: the status clears.
    _rewind(im.src["id"], 16)
    indiamart.tick()
    s = _source(im.src["id"])
    assert s.pull_status == "ok" and s.pull_error is None


def test_invalid_key_pauses_pulling_and_notifies(im, fake, monkeypatch):
    monkeypatch.setattr(settings, "INDIAMART_PULL_PAUSE_AFTER_AUTH_FAILURES", 3)
    colleague = invite_and_join(im, "sales@example.com", "admin", [im.app_id])
    im.patch(im.sb, json={"notify_user_ids": [colleague.user["id"]]})
    _enable(im)
    refused = {"CODE": 401, "STATUS": "FAILURE", "MESSAGE": "Pull API Key that you are using is incorrect.",
               "TOTAL_RECORDS": 0, "RESPONSE": []}
    for i in range(3):
        fake.reply(refused, status=200)
        indiamart.tick()
        s = _source(im.src["id"])
        assert s.pull_auth_failures == i + 1
        if i < 2:
            assert s.pull_enabled and s.pull_status == "error" and "incorrect" in s.pull_error
            _rewind(im.src["id"])
    assert not s.pull_enabled and s.pull_status == "paused" and "paused" in s.pull_error
    with SessionLocal() as db:
        notes = list(db.scalars(select(Notification).where(Notification.type == "lead_source_pull_paused")))
    assert [n.user_id for n in notes] == [colleague.user["id"]]
    assert notes[0].link == f"/apps/{im.app_id}/lead-sources/{im.src['id']}"
    assert {d.status for d in _deliveries(im.src["id"])} == {"rejected"}

    # Paused: the tick leaves it alone.
    _rewind(im.src["id"])
    assert indiamart.tick()["due"] == 0 and len(fake.calls) == 3

    # A new key clears the failures; turning on again resumes.
    out = _enable(im, KEY[::-1])["pull"]
    assert out["enabled"] and out["status"] is None and out["error"] is None
    s = _source(im.src["id"])
    assert s.pull_auth_failures == 0 and decrypt_str(s.pull_key_encrypted) == KEY[::-1]
    _rewind(im.src["id"])
    fake.ok(lead("Q9"))
    indiamart.tick()
    assert fake.calls[-1]["glusr_crm_key"] == KEY[::-1] and len(_contacts(im.app_id)) == 1


def test_network_errors_keep_the_cursor(im, fake):
    _enable(im)
    fake.reply(error=httpx.ConnectTimeout("slow"))
    indiamart.tick()
    s = _source(im.src["id"])
    assert s.pull_status == "error" and "in time" in s.pull_error and s.pull_cursor is None and s.pull_enabled
    _rewind(im.src["id"])
    fake.reply("<html>oops</html>", status=502)  # not JSON
    indiamart.tick()
    assert "couldn't read" in _source(im.src["id"]).pull_error
    _rewind(im.src["id"])
    fake.reply({"CODE": 500, "STATUS": "FAILURE", "MESSAGE": "Some Error Occured"})
    indiamart.tick()
    s = _source(im.src["id"])
    assert "Some Error Occured" in s.pull_error and s.pull_cursor is None
    # A failed pull is not a received lead.
    assert s.last_received_at is None and s.received_count == 0


def test_disabled_source_or_pull_off_is_not_pulled(im, fake):
    _enable(im)
    im.patch(im.sb, json={"enabled": False})
    assert indiamart.tick()["due"] == 0
    r = im.post(f"{im.sb}/indiamart-pull/run")
    assert r.status_code == 422 and r.json()["error"]["code"] == "SOURCE_DISABLED"
    im.patch(im.sb, json={"enabled": True})
    im.put(f"{im.sb}/indiamart-pull", json={"enabled": False})
    assert indiamart.tick()["due"] == 0 and fake.calls == []
    # "Pull now" still works with pulling off (e.g. to check the key).
    fake.ok(lead("Q1"))
    assert im.post(f"{im.sb}/indiamart-pull/run").json()["created"] == 1


def test_tenant_isolation(im, fake):
    _enable(im)
    other = Api().register("other@example.com", "Other Owner")
    other.org = other.create_org("Other Co")
    other.app = other.create_app(other.org["id"], "Other App")
    ob = f"/apps/{other.app['id']}/lead-sources"
    assert other.put(f"{ob}/{im.src['id']}/indiamart-pull", json={"key": KEY[::-1]}).status_code == 404
    assert other.post(f"{ob}/{im.src['id']}/indiamart-pull/run").status_code == 404
    assert other.put(f"{im.sb}/indiamart-pull", json={"key": KEY[::-1]}).status_code in (403, 404)
    assert decrypt_str(_source(im.src["id"]).pull_key_encrypted) == KEY

    # Their own IndiaMART source with the same enquiry ids: dedupe is per source, leads stay in each application.
    theirs = other.post(ob, json={"name": "IndiaMART", "kind": "indiamart"}).json()
    assert other.put(f"{ob}/{theirs['id']}/indiamart-pull", json={"key": KEY[::-1], "enabled": True}) \
        .status_code == 200
    fake.ok(lead("Q1"))
    fake.ok(lead("Q1"))
    assert indiamart.tick()["pulled"] == 2
    assert {c.application_id for c in _contacts(im.app_id)} == {im.app_id}
    assert len(_contacts(im.app_id)) == 1 and len(_contacts(other.app["id"])) == 1
    assert sorted(c["glusr_crm_key"] for c in fake.calls) == sorted([KEY, KEY[::-1]])
