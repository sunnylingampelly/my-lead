"""Outbound webhooks: endpoint setup, events from the app, the public API and lead sources, HMAC signatures, retries
with backoff, SSRF protection (on save and on every attempt), auto-disable after repeated failures, test events,
the delivery log trim, the Pro gate and tenant isolation. HTTP and DNS are mocked: the suite never calls the network.
"""
import json
from datetime import timedelta

import httpx
import pytest
from sqlalchemy import select, update

from app.core.config import settings
from app.core.database import SessionLocal
from app.models import Notification
from app.models.developers import DELIVERY_KEEP, WebhookDelivery, WebhookEndpoint
from app.services.developers import webhooks
from app.utils.time import utcnow
from tests.conftest import Api, make_pro

HOSTS = {"hooks.example.com": ["93.184.216.34"], "crm.example.org": ["93.184.216.35", "2606:2800:220:1::1"],
         "evil.example.com": ["10.1.2.3"], "mixed.example.com": ["93.184.216.36", "192.168.1.10"],
         "meta.example.com": ["169.254.169.254"]}
URL = "https://hooks.example.com/leadorbit"


class Receiver:
    """Stands in for customers' servers: records every POST and answers with `status` (or raises `error`)."""

    def __init__(self):
        self.calls: list[dict] = []
        self.status = 200
        self.error: Exception | None = None

    def __call__(self, url, body, headers, timeout):
        self.calls.append({"url": url, "body": body, "headers": headers, "json": json.loads(body)})
        if self.error:
            raise self.error
        return self.status, "ok" if self.status < 300 else "nope"

    def events(self, kind=None):
        return [c["json"] for c in self.calls if kind is None or c["json"]["type"] == kind]


@pytest.fixture
def receiver(monkeypatch):
    rec = Receiver()

    def resolve(host, port):
        if host not in HOSTS:
            raise OSError("unknown host")
        return HOSTS[host]

    monkeypatch.setattr(webhooks, "_resolve", resolve)
    monkeypatch.setattr(webhooks, "_post", rec)
    return rec


@pytest.fixture
def wh(owner, receiver):
    a = owner
    a.b = f"/apps/{a.app['id']}/developers/webhooks"
    a.rec = receiver
    return a


def _endpoint(a, events=("contact.created", "contact.updated"), url=URL) -> dict:
    r = a.post(a.b, json={"url": url, "events": list(events), "description": "Our CRM sync"})
    assert r.status_code == 201, r.text
    return r.json()


def _contact(a, email="asha@example.com", **extra) -> dict:
    r = a.post(f"/apps/{a.app['id']}/contacts", json={"email": email, "first_name": "Asha", **extra})
    assert r.status_code == 201, r.text
    return r.json()


def _deliveries(endpoint_id: str) -> list[WebhookDelivery]:
    with SessionLocal() as db:
        return list(db.scalars(select(WebhookDelivery).where(WebhookDelivery.endpoint_id == endpoint_id)
                               .order_by(WebhookDelivery.created_at)))


# ------------------------------------------------------------------ signatures and events

def test_signed_delivery_on_contact_created_and_updated(wh):
    a = wh
    ep = _endpoint(a)
    assert ep["secret"].startswith("whsec_") and ep["enabled"] and ep["events"] == ["contact.created", "contact.updated"]
    c = _contact(a)

    assert len(a.rec.calls) == 1
    call = a.rec.calls[0]
    ev = call["json"]
    assert ev["type"] == "contact.created" and ev["id"].startswith("evt_") and ev["test"] is False
    assert ev["application_id"] == a.app["id"] and ev["data"]["contact"]["id"] == c["id"]
    assert ev["data"]["contact"]["email"] == "asha@example.com"
    h = call["headers"]
    assert h["X-LeadOrbit-Event"] == "contact.created" and h["Content-Type"] == "application/json"
    sig = h[webhooks.SIGNATURE_HEADER]
    ts = int(sig.split(",")[0][2:])
    assert sig == webhooks.sign(ep["secret"], ts, call["body"])
    assert webhooks.verify(ep["secret"], sig, call["body"])
    assert not webhooks.verify(ep["secret"], sig, call["body"] + b" ")  # tampered body
    assert not webhooks.verify("whsec_other", sig, call["body"])
    assert not webhooks.verify(ep["secret"], sig, call["body"], now=ts + 3600)  # replayed much later

    # A meaningful change sends contact.updated; the delivery log shows both.
    r = a.patch(f"/apps/{a.app['id']}/contacts/{c['id']}", json={"city": "Jaipur"})
    assert r.status_code == 200, r.text
    assert [e["type"] for e in a.rec.events()] == ["contact.created", "contact.updated"]
    assert a.rec.events("contact.updated")[0]["data"]["contact"]["city"] == "Jaipur"
    log = a.get(f"{a.b}/{ep['id']}/deliveries").json()
    assert [d["status"] for d in log] == ["succeeded", "succeeded"] and log[0]["response_status"] == 200
    assert log[0]["attempts"] == 1 and log[0]["payload"]["type"] == "contact.updated"


def test_deal_events_from_the_public_api(wh):
    a = wh
    _endpoint(a, events=("deal.created", "deal.stage_changed", "deal.won", "deal.lost"))
    k = a.post(f"/apps/{a.app['id']}/developers/keys", json={"name": "Sync", "scopes": ["read", "write"]}).json()
    hdr = {"Authorization": f"Bearer {k['key']}"}
    pipes = a.client.get("/api/public/v1/pipelines", headers=hdr).json()
    stages = {s["name"]: s["id"] for s in pipes["items"][0]["stages"]}
    c = a.client.post("/api/public/v1/contacts", headers=hdr, json={"email": "buyer@example.com"}).json()
    d = a.client.post("/api/public/v1/deals", headers=hdr, json={"title": "Big one", "contact_id": c["id"]}).json()
    a.client.patch(f"/api/public/v1/deals/{d['id']}", headers=hdr, json={"stage_id": stages["Won"]})

    types = [e["type"] for e in a.rec.events()]
    assert types == ["deal.created", "deal.stage_changed", "deal.won"]  # contact.* not subscribed
    won = a.rec.events("deal.won")[0]["data"]
    assert won["deal"]["id"] == d["id"] and won["deal"]["status"] == "won" and won["contact"]["id"] == c["id"]
    moved = a.rec.events("deal.stage_changed")[0]["data"]
    assert moved["previous_stage_id"] == stages["New"] and moved["deal"]["stage_id"] == stages["Won"]


def test_lead_received_from_a_lead_source(wh):
    a = wh
    _endpoint(a, events=("lead.received", "contact.created"))
    src = a.post(f"/apps/{a.app['id']}/lead-sources", json={"name": "JustDial", "kind": "justdial"}).json()
    path = "/api/v1/public/leads/" + src["url"].rsplit("/", 1)[-1]
    r = a.client.post(path, json={"name": "Kiran Rao", "mobile": "+91 99887 76655", "email": "kiran@example.com"})
    assert r.status_code == 200, r.text
    assert sorted(e["type"] for e in a.rec.events()) == ["contact.created", "lead.received"]
    lead = a.rec.events("lead.received")[0]["data"]
    assert lead["lead_source"] == {"id": src["id"], "name": "JustDial", "kind": "justdial"}
    assert lead["contact"]["email"] == "kiran@example.com"


def test_nothing_sent_for_unsubscribed_or_other_applications(wh):
    a = wh
    _endpoint(a, events=("deal.created",))
    _contact(a)  # contact.created is not subscribed
    second = a.create_app(a.org["id"], "Second App")
    r = a.post(f"/apps/{second['id']}/contacts", json={"email": "elsewhere@example.com"})
    assert r.status_code == 201
    assert a.rec.calls == []
    # Another organization can't see or change this application's endpoints.
    other = Api().register("other@example.com", "Oscar Other")
    other.create_org("Other Co")
    assert other.get(a.b).status_code == 404


# ------------------------------------------------------------------ retries, timeouts, auto-disable

def _due_now(delivery_id: str) -> None:
    with SessionLocal() as db:
        db.execute(update(WebhookDelivery).where(WebhookDelivery.id == delivery_id)
                   .values(next_attempt_at=utcnow() - timedelta(seconds=1)))
        db.commit()


def test_retries_with_backoff_then_success(wh):
    a = wh
    ep = _endpoint(a)
    a.rec.status = 503
    _contact(a)
    [d] = _deliveries(ep["id"])
    assert d.status == "retrying" and d.attempts == 1 and d.response_status == 503
    assert "503" in d.error
    wait = d.next_attempt_at - d.last_attempt_at
    assert timedelta(seconds=55) <= wait <= timedelta(seconds=65)  # first retry after a minute
    assert webhooks.retry_due() == 0  # not due yet

    a.rec.status, a.rec.error = None, httpx.ReadTimeout("slow")
    _due_now(d.id)
    assert webhooks.retry_due() == 1
    [d] = _deliveries(ep["id"])
    assert d.status == "retrying" and d.attempts == 2 and "Timed out" in d.error
    assert d.next_attempt_at - d.last_attempt_at >= timedelta(minutes=4)  # then five minutes

    a.rec.status, a.rec.error = 200, None
    _due_now(d.id)
    assert webhooks.retry_due() == 1
    [d] = _deliveries(ep["id"])
    assert d.status == "succeeded" and d.attempts == 3 and d.error is None and d.next_attempt_at is None
    # Every attempt carried the same event id, with a fresh signature.
    assert len({c["json"]["id"] for c in a.rec.calls}) == 1 and len(a.rec.calls) == 3
    e = a.get(f"{a.b}/{ep['id']}").json()
    assert e["failure_count"] == 0 and e["last_success_at"]


def test_gives_up_after_the_last_attempt(wh):
    a = wh
    ep = _endpoint(a)
    a.rec.status = 500
    _contact(a)
    [d] = _deliveries(ep["id"])
    for _ in range(webhooks.MAX_ATTEMPTS - 1):
        _due_now(d.id)
        webhooks.retry_due()
    [d] = _deliveries(ep["id"])
    assert d.status == "failed" and d.attempts == webhooks.MAX_ATTEMPTS and d.next_attempt_at is None
    assert webhooks.retry_due() == 0


def test_auto_disable_after_consecutive_failures(wh, monkeypatch):
    monkeypatch.setattr(settings, "WEBHOOK_DISABLE_AFTER_FAILURES", 3)
    a = wh
    ep = _endpoint(a)
    a.rec.status = 500
    for i in range(3):
        _contact(a, email=f"c{i}@example.com")
    e = a.get(f"{a.b}/{ep['id']}").json()
    assert e["enabled"] is False and e["failure_count"] == 3 and "failed attempts" in e["disabled_reason"]
    with SessionLocal() as db:
        n = db.scalar(select(Notification).where(Notification.type == "webhook_disabled"))
        assert n is not None and n.user_id == a.user["id"]
    # Pending retries are not sent to a disabled endpoint, and new events are not queued for it.
    calls = len(a.rec.calls)
    d = _deliveries(ep["id"])[0]
    _due_now(d.id)
    webhooks.retry_due()
    _contact(a, email="later@example.com")
    assert len(a.rec.calls) == calls
    assert next(x for x in _deliveries(ep["id"]) if x.id == d.id).status == "failed"

    # Turning it back on starts counting again.
    r = a.patch(f"{a.b}/{ep['id']}", json={"enabled": True})
    assert r.json()["enabled"] and r.json()["failure_count"] == 0 and r.json()["disabled_reason"] is None
    a.rec.status = 200
    _contact(a, email="back@example.com")
    assert a.rec.events()[-1]["data"]["contact"]["email"] == "back@example.com"


def test_a_success_resets_the_failure_streak(wh, monkeypatch):
    monkeypatch.setattr(settings, "WEBHOOK_DISABLE_AFTER_FAILURES", 3)
    a = wh
    ep = _endpoint(a)
    a.rec.status = 500
    _contact(a, email="one@example.com")
    _contact(a, email="two@example.com")
    a.rec.status = 200
    _contact(a, email="three@example.com")
    a.rec.status = 500
    _contact(a, email="four@example.com")
    e = a.get(f"{a.b}/{ep['id']}").json()
    assert e["enabled"] and e["failure_count"] == 1


# ------------------------------------------------------------------ SSRF

@pytest.mark.parametrize("url", [
    "https://evil.example.com/hook",  # resolves to a private address
    "https://mixed.example.com/hook",  # one of its addresses is private
    "https://meta.example.com/latest",  # cloud metadata (link-local)
    "https://127.0.0.1/hook", "https://10.0.0.8/hook", "https://169.254.169.254/latest/meta-data",
    "https://[::1]/hook", "https://[::ffff:192.168.0.1]/hook", "https://100.64.0.1/hook", "https://0.0.0.0/hook",
    "https://localhost/hook", "https://printer.local/hook", "https://db.internal/hook",
    "https://user:pass@hooks.example.com/hook", "ftp://hooks.example.com/hook", "https://unknown.example.net/x",
    "not a url",
])
def test_unsafe_urls_are_refused(wh, url):
    r = wh.post(wh.b, json={"url": url, "events": ["contact.created"]})
    assert r.status_code == 422, r.text
    assert r.json()["error"]["code"] in ("INVALID_WEBHOOK_URL", "VALIDATION_ERROR")


def test_https_required_outside_tests(wh, monkeypatch):
    assert webhooks.check_url("http://hooks.example.com/x")  # tests may use http
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    with pytest.raises(webhooks.UnsafeUrl, match="https"):
        webhooks.check_url("http://hooks.example.com/x")
    assert webhooks.check_url("https://crm.example.org/x") == "https://crm.example.org/x"


def test_host_that_turns_private_later_is_not_called(wh):
    """DNS rebinding: the URL was public when saved; every attempt checks the addresses again."""
    a = wh
    ep = _endpoint(a, url="https://crm.example.org/hook")
    HOSTS["crm.example.org"], before = ["10.0.0.7"], HOSTS["crm.example.org"]
    try:
        _contact(a)
    finally:
        HOSTS["crm.example.org"] = before
    assert a.rec.calls == []
    [d] = _deliveries(ep["id"])
    assert d.status == "retrying" and "private" in d.error and d.response_status is None


def test_url_change_is_validated(wh):
    ep = _endpoint(wh)
    r = wh.patch(f"{wh.b}/{ep['id']}", json={"url": "https://evil.example.com/x"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "INVALID_WEBHOOK_URL"
    r = wh.patch(f"{wh.b}/{ep['id']}", json={"events": ["nope.event"]})
    assert r.status_code == 422 and r.json()["error"]["code"] == "INVALID_EVENT"


# ------------------------------------------------------------------ test events, secret, log, plan

def test_send_test_event_and_rotate_secret(wh):
    a = wh
    ep = _endpoint(a, events=("deal.won",))
    r = a.post(f"{a.b}/{ep['id']}/test")
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["status"] == "succeeded" and d["is_test"] and d["event_type"] == "deal.won"
    sent = a.rec.calls[-1]
    assert sent["json"]["test"] is True and sent["json"]["data"]["deal"]["status"] == "won"
    assert webhooks.verify(ep["secret"], sent["headers"][webhooks.SIGNATURE_HEADER], sent["body"])

    rotated = a.post(f"{a.b}/{ep['id']}/rotate-secret").json()
    assert rotated["secret"] != ep["secret"]
    a.post(f"{a.b}/{ep['id']}/test", json={"event": "form.submitted"})
    sent = a.rec.calls[-1]
    assert sent["json"]["type"] == "form.submitted"
    assert webhooks.verify(rotated["secret"], sent["headers"][webhooks.SIGNATURE_HEADER], sent["body"])
    assert not webhooks.verify(ep["secret"], sent["headers"][webhooks.SIGNATURE_HEADER], sent["body"])

    # A failing test shows the error, is not retried and doesn't count towards turning the endpoint off.
    a.rec.status = 404
    d = a.post(f"{a.b}/{ep['id']}/test").json()
    assert d["status"] == "failed" and d["response_status"] == 404 and d["next_attempt_at"] is None
    assert a.get(f"{a.b}/{ep['id']}").json()["failure_count"] == 0
    assert a.post(f"{a.b}/{ep['id']}/test", json={"event": "bogus"}).status_code == 422


def test_delivery_log_keeps_the_last_50(wh):
    a = wh
    ep = _endpoint(a)
    for _ in range(DELIVERY_KEEP + 3):
        assert a.post(f"{a.b}/{ep['id']}/test").status_code == 200
    assert len(_deliveries(ep["id"])) == DELIVERY_KEEP
    assert len(a.get(f"{a.b}/{ep['id']}/deliveries").json()) == DELIVERY_KEEP


def test_delete_endpoint_and_permissions(wh):
    a = wh
    ep = _endpoint(a)
    from tests.conftest import invite_and_join

    analyst = invite_and_join(a, "analyst@example.com", "analyst", [a.app["id"]])
    listed = analyst.get(a.b)
    assert listed.status_code == 200 and listed.json()[0]["secret"] is None  # read-only: no secret
    assert analyst.post(a.b, json={"url": URL, "events": ["contact.created"]}).status_code == 403
    assert analyst.post(f"{a.b}/{ep['id']}/test").status_code == 403
    assert a.delete(f"{a.b}/{ep['id']}").status_code == 204
    assert a.get(a.b).json() == []


@pytest.mark.real_plans
def test_starter_cannot_add_endpoints_and_events_stop_after_downgrade(owner, receiver):
    a = owner
    b = f"/apps/{a.app['id']}/developers/webhooks"
    r = a.post(b, json={"url": URL, "events": ["contact.created"]})
    assert r.status_code == 422 and r.json()["error"]["code"] == "PLAN_FEATURE"
    make_pro(a.org["id"])
    assert a.post(b, json={"url": URL, "events": ["contact.created"]}).status_code == 201
    _contact(a, email="pro@example.com")
    assert len(receiver.calls) == 1
    with SessionLocal() as db:
        from app.services.billing import subscriptions

        subscriptions.get(db, a.org["id"]).plan = "starter"
        db.commit()
    _contact(a, email="starter@example.com")
    assert len(receiver.calls) == 1
    with SessionLocal() as db:
        assert db.scalar(select(WebhookEndpoint)).enabled  # kept, ready for when they upgrade again
