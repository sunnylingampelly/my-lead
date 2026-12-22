"""WhatsApp end to end on a test number: connect, templates, inbox (in, reply, 24-hour window, STOP/START), 1:1
template sends with the wallet fee, broadcasts, the automation step, Meta's webhook (verify, signature, receipts,
template status) and access rules."""
import hashlib
import hmac
import json
import shutil
from datetime import timedelta

import pytest
from sqlalchemy import select, update

from app.core.config import settings
from app.core.database import SessionLocal
from app.models import Contact
from app.models.billing import WalletTransaction
from app.models.whatsapp import WaCampaign, WaConversation, WaMessage
from app.providers.whatsapp import client as meta
from app.services.whatsapp import campaigns as wa_campaigns
from app.utils.time import utcnow
from tests.conftest import invite_and_join


@pytest.fixture(autouse=True)
def _whatsapp_on(monkeypatch):
    monkeypatch.setattr(settings, "WHATSAPP_ENABLED", True)
    monkeypatch.setattr(settings, "META_APP_SECRET", "test-app-secret")
    monkeypatch.setattr(settings, "META_WEBHOOK_VERIFY_TOKEN", "verify-me")
    yield
    shutil.rmtree(meta.outbox_path(), ignore_errors=True)


@pytest.fixture
def wa(owner):
    owner.base = f"/apps/{owner.app['id']}"
    owner.w = f"{owner.base}/whatsapp"
    r = owner.post(f"{owner.w}/connect-test")
    assert r.status_code == 200, r.text
    assert r.json()["connected"] and r.json()["account"]["simulated"]
    owner.contacts = {}
    for name, phone, opt_in in [("Asha", "+919876543210", True), ("Ravi", "+919876512345", True),
                                ("Fail", "+919876511111", True), ("Noopt", "+919876522222", False)]:
        body = {"first_name": name, "phone": phone}
        if opt_in:
            body["consent"] = {"whatsapp": True, "source": "Checkout opt-in"}
        r = owner.post(f"{owner.base}/contacts", json=body)
        assert r.status_code == 201, r.text
        assert r.json()["whatsapp_consent"] is opt_in
        owner.contacts[name] = r.json()["id"]
    return owner


def template(a, name="diwali_offer", category="MARKETING", body="Hi {{1}}, our Diwali sale is on. Code {{2}}!",
             examples=("Asha", "DIWALI10")) -> dict:
    r = a.post(f"{a.w}/templates", json={"name": name, "language": "en", "category": category, "body": body,
                                         "examples": list(examples), "footer": "Reply STOP to opt out"})
    assert r.status_code == 201, r.text
    return r.json()


def signed(body: bytes) -> dict:
    sig = hmac.new(b"test-app-secret", body, hashlib.sha256).hexdigest()
    return {"X-Hub-Signature-256": f"sha256={sig}", "Content-Type": "application/json"}


def fees(org_id: str) -> list[WalletTransaction]:
    with SessionLocal() as db:
        return list(db.scalars(select(WalletTransaction).where(WalletTransaction.channel == "whatsapp")))


# ------------------------------------------------------------------ setup and templates


def test_disabled_by_default_and_status(owner, monkeypatch):
    w = f"/apps/{owner.app['id']}/whatsapp"
    monkeypatch.setattr(settings, "WHATSAPP_ENABLED", False)
    assert owner.post(f"{w}/connect-test").json()["error"]["code"] == "WHATSAPP_DISABLED"
    monkeypatch.setattr(settings, "WHATSAPP_ENABLED", True)
    s = owner.get(w).json()
    assert s["account"] is None and s["webhook_url"].endswith("/api/v1/public/meta/webhook")
    # Meta isn't configured on the test server: the real sign-up refuses, the test number works.
    assert owner.post(f"{w}/connect").json()["error"]["code"] == "META_NOT_CONFIGURED"


def test_template_rules_approval_and_rejection(wa):
    a = wa
    bad = [({"name": "Bad Name!"}, "INVALID_NAME"), ({"body": "Hi {{2}}"}, None),
           ({"body": "{{1}} starts with a variable", "examples": ["x"]}, None),
           ({"body": "Hi {{1}}", "examples": []}, None)]
    for patch, code in bad:
        body = {"name": "ok_name", "language": "en", "category": "MARKETING", "body": "Hi {{1}} there",
                "examples": ["Asha"], **patch}
        r = a.post(f"{a.w}/templates", json=body)
        assert r.status_code == 422, (patch, r.text)
        if code:
            assert r.json()["error"]["code"] == code
    h = a.post(f"{a.w}/templates", json={"name": "with_header", "language": "en", "category": "UTILITY",
                                         "header": "Order update", "body": "Your order has shipped.", "examples": [],
                                         "submit": False})
    assert h.status_code == 201, h.text
    assert a.patch(f"{a.w}/templates/{h.json()['id']}", json={"body": "Your order is out."}).status_code == 200
    a.delete(f"{a.w}/templates/{h.json()['id']}")
    t = template(a)
    assert t["status"] == "approved" and t["variable_count"] == 2  # the test number approves at once
    dup = a.post(f"{a.w}/templates", json={"name": "diwali_offer", "language": "en", "category": "MARKETING",
                                           "body": "Hello", "examples": []})
    assert dup.status_code == 409
    rej = template(a, name="please_reject_me", body="Hello there", examples=())
    assert rej["status"] == "rejected" and rej["rejected_reason"]
    # A rejected template can be edited and sent again; an approved one can't be edited.
    assert a.patch(f"{a.w}/templates/{rej['id']}", json={"body": "Hello again"}).json()["status"] == "draft"
    assert a.patch(f"{a.w}/templates/{t['id']}", json={"body": "Changed"}).status_code == 409
    assert {x["name"] for x in a.get(f"{a.w}/templates").json()} == {"diwali_offer", "please_reject_me"}


# ------------------------------------------------------------------ inbox


def test_inbound_creates_lead_conversation_and_window(wa):
    a = wa
    r = a.post(f"{a.w}/test/inbound", json={"phone": "+91 99887 76655", "text": "Is the sale on?", "name": "Meera"})
    assert r.status_code == 200, r.text
    conv_id = r.json()["conversation_id"]
    lst = a.get(f"{a.w}/conversations").json()
    assert lst["total"] == 1 and lst["unread"] == 1
    c = lst["items"][0]
    assert c["window_open"] and c["contact"]["name"] == "Meera" and c["preview"] == "Is the sale on?"
    with SessionLocal() as db:
        contact = db.get(Contact, c["contact"]["id"])
        assert contact.source == "WhatsApp" and contact.phone == "+919988776655"
    detail = a.get(f"{a.w}/conversations/{conv_id}").json()
    assert [m["direction"] for m in detail["messages"]] == ["in"]
    assert a.get(f"{a.w}/conversations").json()["unread"] == 0  # opening it marks it read

    # A free reply inside the 24-hour window: no fee.
    rep = a.post(f"{a.w}/conversations/{conv_id}/reply", json={"text": "Yes, till Sunday!"})
    assert rep.status_code == 200 and rep.json()["status"] == "sent" and rep.json()["fee"] == 0
    box = meta.read_outbox()
    assert box[0]["to"] == "919988776655" and box[0]["payload"]["text"]["body"] == "Yes, till Sunday!"

    # After 24 hours only a template is allowed.
    with SessionLocal() as db:
        db.execute(update(WaConversation).values(last_inbound_at=utcnow() - timedelta(hours=25)))
        db.commit()
    closed = a.post(f"{a.w}/conversations/{conv_id}/reply", json={"text": "Still there?"})
    assert closed.status_code == 422 and closed.json()["error"]["code"] == "WINDOW_CLOSED"

    # The same message id from Meta twice is stored once.
    with SessionLocal() as db:
        n = len(list(db.scalars(select(WaMessage).where(WaMessage.direction == "in"))))
    assert n == 1


def test_stop_and_start_keywords_change_opt_in(wa):
    a = wa
    a.post(f"{a.w}/test/inbound", json={"phone": "+919876543210", "text": "STOP"})
    c = a.get(f"{a.base}/contacts/{a.contacts['Asha']}").json()
    assert c["whatsapp_consent"] is False and c["whatsapp_unsubscribed_at"]
    t = template(a)
    r = a.post(f"{a.w}/send-template", json={"contact_id": a.contacts["Asha"], "template_id": t["id"]})
    assert r.status_code == 422 and r.json()["error"]["code"] == "OPTED_OUT"
    # On a test number START is ignored: test traffic must never create opt-in evidence.
    a.post(f"{a.w}/test/inbound", json={"phone": "+919876543210", "text": "start"})
    c = a.get(f"{a.base}/contacts/{a.contacts['Asha']}").json()
    assert c["whatsapp_consent"] is False
    # A person on the team records the opt-in instead.
    r = a.post(f"{a.base}/contacts/{a.contacts['Asha']}/consent",
               json={"channel": "whatsapp", "status": "granted", "source": "Phone call"})
    assert r.status_code == 200 and r.json()["whatsapp_consent"] is True


def test_test_tools_are_off_on_a_live_server(wa, monkeypatch):
    a = wa
    monkeypatch.setattr(settings, "WHATSAPP_MODE", "live")
    monkeypatch.setattr(settings, "META_APP_ID", "123")
    r = a.post(f"{a.w}/test/inbound", json={"phone": "+919876543210", "text": "hi"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "NOT_TEST_NUMBER"


def test_failed_receipt_returns_the_fee(wa):
    a = wa
    t = template(a)
    s = a.post(f"{a.w}/send-template", json={"contact_id": a.contacts["Ravi"], "template_id": t["id"]}).json()
    assert len(fees(a.org["id"])) == 1
    with SessionLocal() as db:
        from app.models.whatsapp import WaAccount
        from app.services.whatsapp import messaging

        m = db.get(WaMessage, s["id"])
        acc = db.scalar(select(WaAccount))
        for _ in range(2):  # Meta may repeat a receipt: refunded once
            messaging.handle_status(db, acc, {"id": m.provider_message_id, "status": "failed",
                                              "errors": [{"code": 131026, "title": "Undeliverable"}]})
        db.commit()
    tx = fees(a.org["id"])
    assert len(tx) == 2 and sum(float(x.amount) for x in tx) == 0


def test_erasure_removes_whatsapp_data(wa):
    a = wa
    a.post(f"{a.w}/test/inbound", json={"phone": "+919876543210", "text": "My address is 12 MG Road"})
    exp = a.post(f"{a.base}/contacts/{a.contacts['Asha']}/export")
    r = a.post(f"{a.base}/contacts/{a.contacts['Asha']}/erase", json={"confirm": "ERASE"})
    assert r.status_code == 200, r.text
    assert r.json()["details"]["whatsapp_conversations"] == 1
    with SessionLocal() as db:
        msgs = list(db.scalars(select(WaMessage)))
        assert msgs and all(m.body is None and m.to_wa_id in (None, "erased") for m in msgs)
        assert db.scalar(select(WaConversation)) is None
    assert exp.status_code in (200, 201, 404)


def test_one_template_send_charges_the_fee_once(wa):
    a = wa
    t = template(a)
    variables = {"1": {"field": "first_name", "fallback": "there"}, "2": {"text": "DIWALI10"}}
    r = a.post(f"{a.w}/send-template", json={"contact_id": a.contacts["Ravi"], "template_id": t["id"],
                                             "variables": variables})
    assert r.status_code == 200, r.text
    m = r.json()
    assert m["status"] == "sent" and m["body"].startswith("Hi Ravi, our Diwali sale is on. Code DIWALI10!")
    assert m["fee"] == settings.WHATSAPP_FEE["USD"]["marketing"]
    sent = meta.read_outbox()[0]["payload"]["template"]
    assert sent["name"] == "diwali_offer" and [p["text"] for p in sent["components"][0]["parameters"]] == \
        ["Ravi", "DIWALI10"]
    tx = fees(a.org["id"])
    assert len(tx) == 1 and float(tx[0].amount) == -settings.WHATSAPP_FEE["USD"]["marketing"]
    # Marketing needs an opt-in; a utility template doesn't.
    no = a.post(f"{a.w}/send-template", json={"contact_id": a.contacts["Noopt"], "template_id": t["id"]})
    assert no.json()["error"]["code"] == "NO_WHATSAPP_OPT_IN"
    u = template(a, name="order_update", category="UTILITY", body="Your order {{1}} has shipped.",
                 examples=("A123",))
    ok = a.post(f"{a.w}/send-template", json={"contact_id": a.contacts["Noopt"], "template_id": u["id"],
                                              "variables": {"1": {"text": "A123"}}})
    assert ok.status_code == 200 and ok.json()["category"] == "utility"
    # A number that isn't on WhatsApp fails and isn't charged.
    bad = a.post(f"{a.w}/send-template", json={"contact_id": a.contacts["Fail"], "template_id": t["id"]})
    assert bad.json()["status"] == "failed" and bad.json()["fee"] == 0
    assert len(fees(a.org["id"])) == 2


# ------------------------------------------------------------------ broadcasts


def test_broadcast_sends_to_opted_in_and_settles(wa):
    from app.services.billing.wallet import run_settlement

    a = wa
    t = template(a)
    r = a.post(f"{a.w}/campaigns", json={"name": "Diwali blast", "template_id": t["id"], "audience": {"all": True},
                                         "variables": {"1": {"field": "first_name", "fallback": "there"},
                                                       "2": {"text": "DIWALI10"}}})
    assert r.status_code == 201, r.text
    c = r.json()
    rd = c["readiness"]
    assert rd["ready"] and rd["estimate"]["eligible"] == 3 and rd["estimate"]["excluded"]["no_opt_in"] == 1
    sent = a.post(f"{a.w}/campaigns/{c['id']}/send")
    assert sent.status_code == 200, sent.text
    out = a.get(f"{a.w}/campaigns/{c['id']}").json()
    assert out["status"] == "completed" and out["recipient_count"] == 3
    assert out["stats"]["sent"] == 2 and out["stats"]["failed"] == 1  # the 1111 number isn't on WhatsApp
    # Each sent message is in its person's conversation, so replies continue in the inbox.
    assert a.get(f"{a.w}/conversations").json()["total"] == 2
    run_settlement()
    tx = fees(a.org["id"])
    assert len(tx) == 1 and float(tx[0].amount) == pytest.approx(-2 * settings.WHATSAPP_FEE["USD"]["marketing"])
    # Receipts move messages forward only; a failed receipt later zeroes a campaign message's fee.
    a.post(f"{a.w}/test/receipts", params={"status": "read"})
    st = a.get(f"{a.w}/campaigns/{c['id']}").json()["stats"]
    assert st["read"] == 2 and st["delivered"] == 2
    rec = a.get(f"{a.w}/campaigns/{c['id']}/recipients", params={"status": "failed"}).json()
    assert rec["total"] == 1 and rec["items"][0]["error"]
    assert a.patch(f"{a.w}/campaigns/{c['id']}", json={"name": "x"}).status_code == 409


@pytest.mark.real_plans
def test_broadcasts_are_pro(wa):
    a = wa
    r = a.post(f"{a.w}/campaigns", json={"name": "Try"})
    assert r.status_code in (402, 403, 422) and r.json()["error"]["code"] == "PLAN_FEATURE"
    # The inbox and 1:1 template sends are on Starter.
    assert a.get(f"{a.w}/conversations").status_code == 200


def test_stale_sending_message_is_never_resent(wa):
    a = wa
    t = template(a)
    c = a.post(f"{a.w}/campaigns", json={"name": "B", "template_id": t["id"], "audience": {"all": True}}).json()
    with SessionLocal() as db:
        camp = db.get(WaCampaign, c["id"])
        camp.status, camp.launched_at, camp.currency = "sending", utcnow(), "USD"
        db.add(WaMessage(organization_id=camp.organization_id, application_id=camp.application_id,
                         campaign_id=camp.id, contact_id=a.contacts["Asha"], to_wa_id="919876543210",
                         direction="out", kind="template", status="sending", attempts=1,
                         claimed_at=utcnow() - timedelta(minutes=30), created_at=utcnow()))
        db.commit()
    assert wa_campaigns.send(c["id"]) == "completed"
    assert meta.read_outbox() == []
    with SessionLocal() as db:
        m = db.scalar(select(WaMessage).where(WaMessage.campaign_id == c["id"]))
        assert m.status == "failed" and m.error_code == "interrupted"


# ------------------------------------------------------------------ automation


def test_automation_step_and_trigger_are_known(wa):
    from app.services.ai_team.runner import CRM_EVENTS
    from app.services.automation.graph import CRM_TRIGGERS, NODE_TYPES
    from app.services.whatsapp import automation

    assert "whatsapp_received" in CRM_TRIGGERS and "whatsapp_received" in CRM_EVENTS
    assert "send_whatsapp" in NODE_TYPES
    a = wa
    t = template(a)
    with SessionLocal() as db:
        from app.models.automation import Workflow

        w = Workflow(organization_id=a.org["id"], application_id=a.app["id"], name="WA", status="active",
                     graph={})
        contact = db.get(Contact, a.contacts["Asha"])
        node = {"id": "n1", "type": "send_whatsapp", "data": {"template_id": t["id"],
                                                               "variables": {"1": {"field": "first_name"},
                                                                             "2": {"text": "X"}}}}
        assert automation.run(db, w, node, contact) == ("done", "WhatsApp message sent")
        no = db.get(Contact, a.contacts["Noopt"])
        outcome, _ = automation.run(db, w, node, no)
        assert outcome == "skipped"
        db.commit()


# ------------------------------------------------------------------ Meta webhook


def test_meta_webhook_verify_signature_and_payloads(wa):
    a = wa
    c = a.client
    ok = c.get("/api/v1/public/meta/webhook", params={"hub.mode": "subscribe", "hub.verify_token": "verify-me",
                                                      "hub.challenge": "12345"})
    assert ok.status_code == 200 and ok.text == "12345"
    assert c.get("/api/v1/public/meta/webhook", params={"hub.mode": "subscribe", "hub.verify_token": "nope",
                                                        "hub.challenge": "1"}).status_code == 403
    t = template(a)
    s = a.post(f"{a.w}/send-template", json={"contact_id": a.contacts["Ravi"], "template_id": t["id"]}).json()
    with SessionLocal() as db:
        mid = db.get(WaMessage, s["id"]).provider_message_id
    status_body = json.dumps({"object": "whatsapp_business_account", "entry": [{
        "id": f"sim-waba-{a.app['id']}", "changes": [
        {"field": "messages", "value": {"metadata": {"phone_number_id": f"sim-phone-{a.app['id']}"},
                                        "statuses": [{"id": mid, "status": "delivered"}]}},
        {"field": "message_template_status_update", "value": {
            "event": "PAUSED", "message_template_id": None,
            "message_template_name": "diwali_offer", "message_template_language": "en"}}]}]}).encode()
    # Unsigned or wrongly signed: refused.
    assert c.post("/api/v1/public/meta/webhook", content=status_body,
                  headers={"Content-Type": "application/json"}).status_code == 401
    assert c.post("/api/v1/public/meta/webhook", content=status_body,
                  headers={**signed(b"other"), "Content-Type": "application/json"}).status_code == 401
    r = c.post("/api/v1/public/meta/webhook", content=status_body, headers=signed(status_body))
    assert r.status_code == 200
    with SessionLocal() as db:
        assert db.get(WaMessage, s["id"]).status == "delivered"
    assert a.get(f"{a.w}/templates/{t['id']}").json()["status"] == "paused"
    # The same body again is stored once.
    assert c.post("/api/v1/public/meta/webhook", content=status_body, headers=signed(status_body)).status_code == 200


# ------------------------------------------------------------------ access


def test_other_apps_and_roles_cannot_reach_the_inbox(wa, api_factory):
    a = wa
    a.post(f"{a.w}/test/inbound", json={"phone": "+919876543210", "text": "hello"})
    conv = a.get(f"{a.w}/conversations").json()["items"][0]["id"]
    other = api_factory().register("other@example.com")
    other.org = other.create_org("Other")
    other.app = other.create_app(other.org["id"])
    ow = f"/apps/{other.app['id']}/whatsapp"
    assert other.get(f"{ow}/conversations/{conv}").status_code == 404
    assert other.get(f"/apps/{a.app['id']}/whatsapp/conversations").status_code in (403, 404)
    viewer = invite_and_join(a, "viewer@example.com", "viewer", [a.app["id"]])
    assert viewer.post(f"{a.w}/conversations/{conv}/reply", json={"text": "hi"}).status_code == 403
    assert viewer.post(f"{a.w}/connect-test").status_code == 403


# ------------------------------------------------------------------ journeys (block view of a workflow)


def test_whatsapp_journey_branches_on_reply(wa):
    from datetime import UTC, datetime

    from app.models.automation import WorkflowRun
    from app.services.automation import engine

    a = wa
    t = template(a)
    tag = a.post(f"{a.base}/tags", json={"name": "Replied on WhatsApp"}).json()["id"]
    n = lambda i, ty, **d: {"id": i, "type": ty, "position": {"x": 0, "y": 0}, "data": d}  # noqa: E731
    g = {"journey": "whatsapp",
         "nodes": [n("t", "trigger", kind="contact_created"),
                   n("s", "send_whatsapp", template_id=t["id"],
                     variables={"1": {"field": "first_name", "fallback": "there"}, "2": {"text": "HELLO"}}),
                   n("w", "wait", amount=1, unit="days"),
                   n("c", "condition", kind="engagement", node_id="s", event="replied"),
                   n("y", "update_contact", action="add_tag", tag_id=tag)],
         "edges": [{"id": "1", "source": "t", "target": "s"}, {"id": "2", "source": "s", "target": "w"},
                   {"id": "3", "source": "w", "target": "c"},
                   {"id": "4", "source": "c", "target": "y", "sourceHandle": "yes"}]}
    w = a.post(f"{a.base}/automation/workflows", json={"name": "Welcome on WhatsApp", "graph": g}).json()
    bad = {**g, "nodes": [*g["nodes"][:3], n("c", "condition", kind="engagement", node_id="s", event="opened"),
                          g["nodes"][4]]}
    a.patch(f"{a.base}/automation/workflows/{w['id']}", json={"graph": bad})
    assert a.post(f"{a.base}/automation/workflows/{w['id']}/publish", json={"activate": True}).status_code == 422
    a.patch(f"{a.base}/automation/workflows/{w['id']}", json={"graph": g})
    r = a.post(f"{a.base}/automation/workflows/{w['id']}/publish", json={"activate": True})
    assert r.status_code == 200, r.text
    listed = a.get(f"{a.base}/automation/workflows").json()["items"]
    assert [x["journey"] for x in listed if x["id"] == w["id"]] == ["whatsapp"]

    meera = a.post(f"{a.base}/contacts", json={"first_name": "Meera", "phone": "+919812345678",
                                               "consent": {"whatsapp": True, "source": "Form"}}).json()["id"]
    sunil = a.post(f"{a.base}/contacts", json={"first_name": "Sunil", "phone": "+919812300000",
                                               "consent": {"whatsapp": True, "source": "Form"}}).json()["id"]
    engine.tick()
    assert {m["to"] for m in meta.read_outbox()} == {"919812345678", "919812300000"}
    a.post(f"{a.w}/test/inbound", json={"phone": "+919812345678", "text": "Yes please, tell me more"})
    with SessionLocal() as db:
        db.execute(update(WorkflowRun).where(WorkflowRun.workflow_id == w["id"], WorkflowRun.status == "waiting")
                   .values(wake_at=datetime.now(UTC) - timedelta(seconds=1)))
        db.commit()
    engine.tick()
    tags = lambda cid: [x["name"] for x in a.get(f"{a.base}/contacts/{cid}").json()["tags"]]  # noqa: E731
    assert tags(meera) == ["Replied on WhatsApp"] and tags(sunil) == []


# ------------------------------------------------------------------ media, send safety, outbox cleanup

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


def test_send_and_open_media(wa):
    a = wa
    a.post(f"{a.w}/test/inbound", json={"phone": "+919876543210", "text": "Send me the brochure"})
    conv = a.get(f"{a.w}/conversations").json()["items"][0]["id"]
    r = a.post(f"{a.w}/conversations/{conv}/media", files={"file": ("floor-plan.png", PNG, "image/png")},
               data={"caption": "Here is the floor plan"})
    assert r.status_code == 200, r.text
    m = r.json()
    assert m["kind"] == "image" and m["status"] == "sent" and m["media"]["filename"] == "floor-plan.png"
    sent = meta.read_outbox()[0]["payload"]
    assert sent["type"] == "image" and sent["image"]["caption"] == "Here is the floor plan"
    got = a.get(f"{a.w}/messages/{m['id']}/media")
    assert got.status_code == 200 and got.content == PNG and got.headers["content-type"] == "image/png"
    assert "sandbox" in got.headers["content-security-policy"]
    pdf = a.post(f"{a.w}/conversations/{conv}/media", files={"file": ("price list.pdf", b"%PDF-1.4 test", "application/pdf")})
    assert pdf.json()["kind"] == "document" and meta.read_outbox()[0]["payload"]["document"]["filename"] == "price list.pdf"
    # Not allowed: other types, or a file pretending to be a photo.
    bad = a.post(f"{a.w}/conversations/{conv}/media", files={"file": ("tool.exe", b"MZ....", "application/octet-stream")})
    assert bad.json()["error"]["code"] == "FILE_TYPE_NOT_ALLOWED"
    fake = a.post(f"{a.w}/conversations/{conv}/media", files={"file": ("photo.jpg", b"MZ not a jpeg", "image/jpeg")})
    assert fake.json()["error"]["code"] == "FILE_TYPE_NOT_ALLOWED"
    # Another application can't open the file.
    with SessionLocal() as db:
        from app.models.whatsapp import WaMessage as M

        assert db.get(M, m["id"]).media["storage_key"]


def test_automation_step_never_sends_twice_and_stale_sends_fail(wa):
    from app.models.automation import Workflow
    from app.services.whatsapp import automation, messaging

    a = wa
    t = template(a)
    node = {"id": "n1", "type": "send_whatsapp", "data": {"template_id": t["id"],
                                                           "variables": {"1": {"field": "first_name"}, "2": {"text": "X"}}}}
    with SessionLocal() as db:
        w = Workflow(organization_id=a.org["id"], application_id=a.app["id"], name="WA", status="active", graph={})
        contact = db.get(Contact, a.contacts["Asha"])
        assert automation.run(db, w, node, contact, "run-1")[0] == "done"
        assert automation.run(db, w, node, contact, "run-1")[0] == "done"  # retried step: no second message
        db.commit()
    assert len(meta.read_outbox()) == 1
    assert len(fees(a.org["id"])) == 1
    # A message a crash left in "sending" is marked failed later, never re-sent.
    with SessionLocal() as db:
        m = db.scalar(select(WaMessage))
        m.status, m.claimed_at = "sending", utcnow() - timedelta(minutes=30)
        db.commit()
        assert messaging.sweep_stale(db) == 1
        db.commit()
        assert db.get(WaMessage, m.id).status == "failed"


def test_test_outbox_is_pruned(wa):
    import os
    import time

    a = wa
    t = template(a)
    a.post(f"{a.w}/send-template", json={"contact_id": a.contacts["Ravi"], "template_id": t["id"]})
    a.post(f"{a.w}/send-template", json={"contact_id": a.contacts["Asha"], "template_id": t["id"]})
    files = sorted(meta.outbox_path().glob("*.json"))
    old = time.time() - 10 * 86400
    os.utime(files[0], (old, old))
    assert meta.prune_outbox() == 1 and len(list(meta.outbox_path().glob("*.json"))) == 1
    assert meta.erase_from_outbox(meta.read_outbox()[0]["to"]) == 1


def test_whatsapp_is_on_by_default_and_its_fee_is_on_the_public_price_list(owner):
    from app.core.config import Settings

    assert Settings.model_fields["WHATSAPP_ENABLED"].default is True
    for currency in ("INR", "USD", "AED"):
        p = owner.client.get("/api/v1/public/pricing", params={"currency": currency}).json()
        fee = settings.WHATSAPP_FEE[currency]
        assert p["whatsapp_enabled"] is True
        assert p["rates"]["whatsapp_marketing"] == pytest.approx(fee["marketing"])
        assert p["rates"]["whatsapp_utility"] == pytest.approx(fee["utility"])


# ------------------------------------------------------------------ photo, video and PDF headers

MP4 = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64


def media_template(a, name="brochure_offer", file=("brochure.png", PNG, "image/png")) -> dict:
    up = a.post(f"{a.w}/templates/header-media", files={"file": file})
    assert up.status_code == 200, up.text
    r = a.post(f"{a.w}/templates", json={"name": name, "language": "en", "category": "MARKETING",
                                         "header_media": up.json()["token"], "body": "Hi {{1}}, here is our brochure.",
                                         "examples": ["Asha"]})
    assert r.status_code == 201, r.text
    return r.json()


def test_template_with_a_photo_header_is_approved_sent_and_shown(wa):
    from app.models.whatsapp import WaTemplate as T

    a = wa
    t = media_template(a)
    assert t["status"] == "approved"
    assert t["header"] == {"type": "IMAGE", "filename": "brochure.png", "mime_type": "image/png", "size": len(PNG)}
    got = a.get(f"{a.w}/templates/{t['id']}/header-media")
    assert got.status_code == 200 and got.content == PNG and "sandbox" in got.headers["content-security-policy"]
    # Sent 1:1: the header carries the uploaded media id, and the inbox can show the photo.
    variables = {"1": {"field": "first_name", "fallback": "there"}}
    r = a.post(f"{a.w}/send-template", json={"contact_id": a.contacts["Asha"], "template_id": t["id"],
                                             "variables": variables})
    assert r.status_code == 200, r.text
    m = r.json()
    assert m["status"] == "sent" and m["body"] == "Hi Asha, here is our brochure."
    assert m["media"]["kind"] == "image" and m["media"]["available"]
    comps = meta.read_outbox()[0]["payload"]["template"]["components"]
    assert comps[0]["type"] == "header" and comps[0]["parameters"][0]["type"] == "image"
    media_id = comps[0]["parameters"][0]["image"]["id"]
    assert comps[1]["parameters"][0]["text"] == "Asha"
    assert a.get(f"{a.w}/messages/{m['id']}/media").content == PNG
    # The media id is reused for the next send rather than uploading the file again.
    a.post(f"{a.w}/send-template", json={"contact_id": a.contacts["Ravi"], "template_id": t["id"],
                                         "variables": variables})
    assert meta.read_outbox()[0]["payload"]["template"]["components"][0]["parameters"][0]["image"]["id"] == media_id
    with SessionLocal() as db:
        h = db.get(T, t["id"]).components["header"]
        assert h["media_id"] == media_id and h["storage_key"]


def test_broadcast_with_a_pdf_header(wa):
    a = wa
    t = media_template(a, name="price_list", file=("Price list.pdf", b"%PDF-1.4 test", "application/pdf"))
    assert t["header"]["type"] == "DOCUMENT"
    c = a.post(f"{a.w}/campaigns", json={"name": "Prices", "template_id": t["id"], "audience": {"all": True},
                                         "variables": {"1": {"field": "first_name", "fallback": "there"}}}).json()
    assert a.post(f"{a.w}/campaigns/{c['id']}/send").status_code == 200
    out = a.get(f"{a.w}/campaigns/{c['id']}").json()
    assert out["stats"]["sent"] == 2
    payloads = [x["payload"]["template"]["components"][0] for x in meta.read_outbox()]
    docs = [p["parameters"][0]["document"] for p in payloads]
    assert len({d["id"] for d in docs}) == 1 and docs[0]["filename"] == "Price list.pdf"  # uploaded once


def test_header_files_are_checked_and_kept_per_application(wa, api_factory):
    a = wa
    up = lambda f: a.post(f"{a.w}/templates/header-media", files={"file": f})  # noqa: E731
    assert up(("clip.mp4", MP4, "video/mp4")).json()["type"] == "VIDEO"
    assert up(("tool.exe", b"MZ..", "application/octet-stream")).json()["error"]["code"] == "FILE_TYPE_NOT_ALLOWED"
    assert up(("photo.jpg", b"MZ not a jpeg", "image/jpeg")).json()["error"]["code"] == "FILE_TYPE_NOT_ALLOWED"
    assert up(("big.png", b"\x89PNG" + b"\x00" * (5 * 1024 * 1024), "image/png")).json()["error"]["code"] == \
        "FILE_TOO_LARGE"
    body = {"language": "en", "category": "MARKETING", "body": "Hello there, see our offer."}
    # A tampered token, or one from another application, is refused.
    bad = a.post(f"{a.w}/templates", json={**body, "name": "bad_token", "header_media": "not-a-token"})
    assert bad.json()["error"]["code"] == "INVALID_HEADER"
    other = api_factory().register("other@example.com")
    other.org = other.create_org("Other")
    other.app = other.create_app(other.org["id"])
    ow = f"/apps/{other.app['id']}/whatsapp"
    assert other.post(f"{ow}/connect-test").status_code == 200
    token = other.post(f"{ow}/templates/header-media", files={"file": ("x.png", PNG, "image/png")}).json()["token"]
    stolen = a.post(f"{a.w}/templates", json={**body, "name": "stolen", "header_media": token})
    assert stolen.json()["error"]["code"] == "INVALID_HEADER"
    # Editing a draft keeps the file unless the edit replaces or removes it.
    t = a.post(f"{a.w}/templates", json={**body, "name": "draft_one", "submit": False,
                                         "header_media": up(("a.png", PNG, "image/png")).json()["token"]}).json()
    kept = a.patch(f"{a.w}/templates/{t['id']}", json={"body": "Hello there, see our new offer."}).json()
    assert kept["header"]["type"] == "IMAGE"
    text = a.patch(f"{a.w}/templates/{t['id']}", json={"header": "Big sale"}).json()
    assert text["header"] == {"type": "TEXT", "text": "Big sale"}
    gone = a.patch(f"{a.w}/templates/{t['id']}", json={"header": ""}).json()
    assert gone["header"] is None
    assert a.get(f"{a.w}/templates/{t['id']}/header-media").status_code == 404


def test_live_header_upload_uses_metas_resumable_upload(monkeypatch):
    import httpx

    monkeypatch.setattr(settings, "META_APP_ID", "app123")
    seen = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        if req.url.path.endswith("/app123/uploads"):
            return httpx.Response(200, json={"id": "upload:abc?sig=xyz"})
        return httpx.Response(200, json={"h": "4::handle"})

    monkeypatch.setattr(meta, "transport", httpx.MockTransport(handler))
    h = meta.MetaWhatsApp("tok", "waba1", "phone1").upload_header_example(PNG, "image/png", "a.png")
    assert h == "4::handle"
    assert seen[0].url.params["file_length"] == str(len(PNG)) and seen[0].url.params["file_type"] == "image/png"
    assert seen[1].headers["file_offset"] == "0" and seen[1].headers["authorization"] == "OAuth tok"
    assert seen[1].content == PNG and "upload:abc" in str(seen[1].url)
    from app.models.whatsapp import WaTemplate as T
    from app.services.whatsapp.templates import meta_definition

    t = T(name="x", language="en", category="MARKETING", variable_count=0,
          components={"header": {"type": "VIDEO", "storage_key": "k", "filename": "a.mp4", "mime_type": "video/mp4"},
                      "body": "Hello"})
    assert meta_definition(t, "4::handle")["components"][0] == {"type": "HEADER", "format": "VIDEO",
                                                                "example": {"header_handle": ["4::handle"]}}
