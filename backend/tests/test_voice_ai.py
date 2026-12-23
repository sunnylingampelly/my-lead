"""The business's own numbers and AI calling agents, all offline: connected numbers and the automatic caller, agents
and templates, the browser test chat and evaluation (offline responder), AI-agent campaigns in simulation
with CRM results, and the ConversationRelay WebSocket with a mocked model."""
import asyncio
import json
import shutil
from decimal import Decimal

import pytest
from sqlalchemy import select, update
from starlette.websockets import WebSocketDisconnect

from app.core.config import settings
from app.core.database import SessionLocal
from app.models import ApplicationSettings, Contact, CrmActivity, CrmEvent, CrmTask
from app.models.voice import VoiceCall, VoiceCallerId
from app.providers.voice.simulation import call_log_path
from app.services.billing import wallet as wl
from app.services.voice import ai, numbers, relay, rules
from app.utils.time import utcnow
from tests.conftest import invite_and_join, make_pro
from tests.voice_helpers import connect_provider


@pytest.fixture(autouse=True)
def _clean_call_log():
    yield
    shutil.rmtree(call_log_path(), ignore_errors=True)  # other voice tests read the simulated call log


def balance(org_id: str) -> Decimal:
    with SessionLocal() as db:
        return wl.dec(wl.get_wallet(db, org_id).balance)


def set_balance(org_id: str, amount: str) -> None:
    with SessionLocal() as db:
        w = wl.get_wallet(db, org_id)
        wl.post(db, w, "adjustment", Decimal(amount) - wl.dec(w.balance), description="Test adjustment",
                idempotency_key=f"adj:{amount}:{w.balance}:{utcnow().timestamp()}")
        db.commit()


@pytest.fixture
def app_in(owner, monkeypatch):
    monkeypatch.setattr(rules, "LEGAL_WINDOW", {"IN": ("00:00", "23:59"), "US": ("00:00", "23:59")})
    r = owner.post("/applications", json={"organization_id": owner.org["id"], "name": "AI India",
                                           "default_country": "IN", "timezone": "Asia/Kolkata"})
    owner.app_id = r.json()["id"]
    owner.base = f"/apps/{owner.app_id}"
    owner.v = f"{owner.base}/voice"
    with SessionLocal() as db:
        db.execute(update(ApplicationSettings).where(ApplicationSettings.application_id == owner.app_id)
                   .values(quiet_hours_start="00:00", quiet_hours_end="00:00", business_name="Acme Solar"))
        db.commit()
    owner.contacts = {}
    for name, phone in [("Asha", "+919876543210"), ("Stopper", "+919876599999"), ("Nobody", "+919876500000")]:
        r = owner.post(f"{owner.base}/contacts", json={"first_name": name, "phone": phone, "consent": {
            "voice": True, "source": "Store form", "evidence": "Signed form"}})
        assert r.status_code == 201, r.text
        owner.contacts[name] = r.json()["id"]
    return owner


# ------------------------------------------------------------------ your own numbers


def test_pick_caller_is_stable_per_contact_and_follows_the_category(app_in, monkeypatch):
    a = app_in
    conn = connect_provider(a, "exotel", [("+911405550001", "series_140"), ("+911405550002", "series_140"),
                                          ("+911605550001", "series_160")])
    ids = {n["number"]: n["id"] for n in conn["numbers"]}
    p1, p2, s1 = ids["+911405550001"], ids["+911405550002"], ids["+911605550001"]
    app_id = a.app_id
    with SessionLocal() as db:
        first = numbers.pick_caller(db, application_id=app_id, country="IN", kind="series_140", contact_id="c-1")
        assert first.id in (p1, p2) and first.provider == "exotel" and first.connection_id == conn["id"]
        # The same person always gets the same number; different people spread over the numbers.
        assert {numbers.pick_caller(db, application_id=app_id, country="IN", kind="series_140", contact_id="c-1").id
                for _ in range(3)} == {first.id}
        assert {numbers.pick_caller(db, application_id=app_id, country="IN", kind="series_140", contact_id=f"c-{i}").id
                for i in range(30)} == {p1, p2}
        # Service and transactional calls to India come from 160-series numbers (then a regular number).
        assert numbers.kinds_for("IN", "service") == ("series_160", "exophone")
        assert numbers.pick_caller(db, application_id=app_id, country="IN", kind=numbers.kinds_for("IN", "service"),
                                   contact_id="c-1").id == s1
        assert numbers.pick_caller(db, application_id=app_id, country="GB", kind="local", contact_id="c-1") is None
        # A number switched off for outbound calls is never used.
        db.execute(update(VoiceCallerId).where(VoiceCallerId.id == first.id).values(outbound=False))
        db.flush()
        assert numbers.pick_caller(db, application_id=app_id, country="IN", kind="series_140",
                                   contact_id="c-1").id != first.id
        db.rollback()
        # Another workspace never calls from these numbers; in simulation it gets a made-up number.
        other = numbers.pick_caller(db, application_id="someone-else", country="IN", kind="series_140",
                                    contact_id="c-1")
        assert other.provider == "simulation" and other.connection_id is None
        # Live mode: readiness explains what's missing.
        monkeypatch.setattr(numbers.settings, "COMMUNICATION_MODE", "live")
        assert numbers.availability(db, app_id, "IN", "promotional") is None
        assert "Connect your phone provider" in numbers.availability(db, app_id, "US", "promotional")
        db.execute(update(VoiceCallerId).where(VoiceCallerId.application_id == app_id,
                                               VoiceCallerId.kind == "series_140").values(kind="exophone"))
        db.flush()
        assert "140-series" in numbers.availability(db, app_id, "IN", "promotional")
        db.rollback()
        assert numbers.availability(db, app_id, "GB", "promotional").startswith("Calling is available to India")
def test_connecting_your_provider_and_numbers(app_in, api_factory):
    """Credentials are stored encrypted and never shown again; numbers get a kind; other workspaces see nothing;
    the platform number pool is gone."""
    from app.core import crypto
    from app.models.voice import VoiceConnection

    a = app_in
    bad = a.post(f"{a.v}/connections", json={"provider": "twilio", "credentials": {"account_sid": "AC1"}})
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "INVALID_CREDENTIALS"
    conn = connect_provider(a, "twilio", [("+14155550123", "local")])
    assert conn["provider_name"] == "Twilio" and conn["status"] == "active" and conn["account"] == "AC123"
    assert "twilio-secret" not in json.dumps(a.get(f"{a.v}/connections").json())
    assert conn["inbound_url"] is None  # Twilio numbers are pointed at Lead Orbit automatically
    bad_id = a.post(f"{a.v}/connections", json={"provider": "twilio",
                                                "credentials": {"account_sid": "AC../x?y", "auth_token": "t"}})
    assert bad_id.status_code == 422 and bad_id.json()["error"]["code"] == "INVALID_CREDENTIALS"
    ex = connect_provider(a, "exotel")
    assert ex["inbound_url"].startswith("ws") and "/public/voice/exotel-in/" in ex["inbound_url"]
    with SessionLocal() as db:
        row = db.get(VoiceConnection, conn["id"])
        assert "twilio-secret" not in row.credentials and crypto.decrypt_json(row.credentials)["auth_token"] == \
            "twilio-secret"
    num = conn["numbers"][0]
    assert num["country"] == "US" and num["kind"] == "local" and num["outbound"]
    # Kinds follow the number's country; Indian numbers can't be "local".
    assert a.patch(f"{a.v}/numbers/{num['id']}", json={"kind": "series_140"}).status_code == 422
    r = a.patch(f"{a.v}/numbers/{num['id']}", json={"kind": "toll_free", "label": "Main line", "outbound": False})
    assert r.json()["kind"] == "toll_free" and r.json()["label"] == "Main line" and not r.json()["outbound"]
    bad = a.post(f"{a.v}/connections/{conn['id']}/numbers", json={"number": "not a number"})
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "INVALID_PHONE"
    meta = a.get(f"{a.v}/connections").json()["meta"]
    assert {p["key"] for p in meta["providers"]} == {"exotel", "plivo", "twilio"}
    assert meta["price"]["IN"] == {"per_minute": 4.99, "currency": "INR"}
    # Another business can't see or change them.
    other = api_factory().register("stranger@example.com", "Stranger")
    assert other.patch(f"{a.v}/numbers/{num['id']}", json={"label": "x"}).status_code in (403, 404)
    assert other.get(f"{a.v}/connections").status_code in (403, 404)
    # Removing a number, then the whole account.
    assert a.delete(f"{a.v}/numbers/{num['id']}").status_code == 204
    assert a.delete(f"{a.v}/connections/{conn['id']}").status_code == 204
    assert a.delete(f"{a.v}/connections/{ex['id']}").status_code == 204
    assert a.get(f"{a.v}/connections").json()["items"] == []
    # Lead Orbit no longer has a number pool.
    root = api_factory().register("root@example.com", "Platform Root")
    from app.cli import main as cli

    assert cli(["grant-admin", "root@example.com"]) == 0
    assert root.get("/admin/phone-numbers").status_code == 404


# ------------------------------------------------------------------ agents


def test_agent_crud_templates_and_plan_limit(app_in):
    a = app_in
    tpl = a.get(f"{a.v}/agents/templates").json()
    assert {t["key"] for t in tpl} == {"lead_qualification", "appointment", "feedback", "payment_reminder"}
    r = a.post(f"{a.v}/agents", json={"name": "Maya", "template": "lead_qualification"})
    assert r.status_code == 201, r.text
    ag = r.json()
    assert ag["status"] == "draft" and ag["version"] == 1 and ag["language"] == "en-IN"
    assert "{{business_name}}" in ag["greeting"] and [f["key"] for f in ag["outcome_fields"]][:2] == ["need", "budget"]
    bad = a.patch(f"{a.v}/agents/{ag['id']}", json={"outcome_fields": [{"key": "x", "label": "X"},
                                                                       {"key": "x", "label": "Y"}]})
    assert bad.status_code == 422
    bad = a.patch(f"{a.v}/agents/{ag['id']}", json={"outcome_fields": [{"key": "size", "label": "Size",
                                                                        "type": "choice", "options": ["S"]}]})
    assert bad.status_code == 422
    r = a.patch(f"{a.v}/agents/{ag['id']}", json={
        "instructions": ag["instructions"] + "\nAlways mention the free site survey.", "knowledge": "Panels: 5kW.",
        "transfer_number": "+91 98765 11111", "max_call_minutes": 4})
    assert r.status_code == 200 and r.json()["version"] == 2 and r.json()["transfer_number"] == "+919876511111"
    assert a.post(f"{a.v}/agents/{ag['id']}/activate").json()["status"] == "active"
    assert a.get(f"{a.v}/agents").json()[0]["used_by"] == []
    # Starter allows one agent.
    assert a.post(f"{a.v}/agents", json={"name": "Second"}).json()["error"]["code"] == "PLAN_LIMIT"
    assert a.post(f"{a.v}/agents/{ag['id']}/duplicate").json()["error"]["code"] == "PLAN_LIMIT"
    make_pro(a.org["id"])
    dup = a.post(f"{a.v}/agents/{ag['id']}/duplicate").json()
    assert dup["name"] == "Maya (copy)" and dup["status"] == "draft" and dup["knowledge"] == "Panels: 5kW."
    blank = a.post(f"{a.v}/agents", json={"name": "Blank"}).json()
    assert a.post(f"{a.v}/agents/{blank['id']}/activate").json()["error"]["code"] == "AGENT_INCOMPLETE"
    assert a.delete(f"{a.v}/agents/{blank['id']}").status_code == 204
    viewer = invite_and_join(a, "viewer@example.com", "viewer", [a.app_id])
    assert viewer.get(f"{a.v}/agents").status_code == 200
    assert viewer.post(f"{a.v}/agents", json={"name": "x"}).status_code == 403
    assert viewer.post(f"{a.v}/agents/{ag['id']}/test", json={"messages": []}).status_code == 403


def test_test_chat_uses_the_offline_responder_without_a_key(app_in):
    a = app_in
    assert a.get(f"{a.v}/ai/status").json() == {"configured": False, "model": "openai/gpt-6-luna"}
    ag = a.post(f"{a.v}/agents", json={"name": "Maya", "template": "lead_qualification"}).json()
    url = f"{a.v}/agents/{ag['id']}/test"
    first = a.post(url, json={"messages": [], "contact": {"first_name": "Ravi"}}).json()
    assert first["simulated"] and not first["end_call"]
    assert first["reply"].startswith("Hi Ravi, this is Maya calling from Acme Solar")
    msgs = [{"role": "assistant", "content": first["reply"]}, {"role": "user", "content": "Hi, who is this?"}]
    second = a.post(url, json={"messages": msgs}).json()
    assert second["simulated"] and "qualify the lead" in second["reply"] and not second["end_call"]
    msgs += [{"role": "assistant", "content": second["reply"]}, {"role": "user", "content": "We need solar panels."}]
    third = a.post(url, json={"messages": msgs}).json()
    msgs += [{"role": "assistant", "content": third["reply"]}, {"role": "user", "content": "Tomorrow is fine."}]
    last = a.post(url, json={"messages": msgs}).json()
    assert last["end_call"] and "[END_CALL]" not in last["reply"] and "Goodbye" in last["reply"]
    stop = a.post(url, json={"messages": [{"role": "user", "content": "Please stop calling me"}]}).json()
    assert stop["end_call"] and "won't call you again" in stop["reply"]


def test_evaluate_returns_structured_outcomes(app_in):
    a = app_in
    ag = a.post(f"{a.v}/agents", json={"name": "Maya", "template": "lead_qualification"}).json()
    out = a.post(f"{a.v}/agents/{ag['id']}/test/evaluate", json={"messages": [
        {"role": "assistant", "content": "Hi, this is Maya from Acme Solar."},
        {"role": "user", "content": "Yes, I'm interested. Call me back tomorrow please."}]}).json()
    assert out["simulated"] and out["summary"].startswith("Simulated summary")
    assert out["interest"] == "hot" and out["sentiment"] == "positive" and out["callback_requested_at"]
    assert set(out["outcomes"]) == {"need", "budget", "timeline", "decision_maker"}
    assert out["outcomes"]["timeline"] == "This month" and out["outcomes"]["decision_maker"] is True
    assert a.post(f"{a.v}/agents/{ag['id']}/test/evaluate", json={"messages": []}).status_code == 422


def test_extraction_model_follows_the_outcome_fields():
    fields = [{"key": "score", "label": "Score", "type": "number"},
              {"key": "plan", "label": "Plan", "type": "choice", "options": ["Basic", "Pro"]},
              {"key": "ok", "label": "OK", "type": "yes_no"}]
    schema = ai.extraction_model(fields).model_json_schema()
    assert {"summary", "sentiment", "interest", "next_step", "callback_requested_at", "do_not_call",
            "outcomes"} <= set(schema["properties"])
    m = ai.extraction_model(fields).model_validate({
        "summary": "s", "sentiment": "neutral", "interest": "warm", "next_step": None, "callback_requested_at": None,
        "do_not_call": False, "outcomes": {"score": 8, "plan": "Pro", "ok": None}})
    assert m.outcomes.plan == "Pro"
    blocks = ai.system_blocks({"instructions": "Be nice to {{first_name}} at {{business_name}}", "greeting": "Hi"},
                              ai.values_for("Ravi", "Acme"))
    assert blocks[-2].get("stable") and not blocks[-1].get("stable")  # cacheable prefix, then per-call context
    assert "Ravi" not in "".join(b["text"] for b in blocks[:-1]) and "Ravi" in blocks[-1]["text"]
    assert "Acme" in blocks[1]["text"] and "[END_CALL]" in blocks[0]["text"]


# ------------------------------------------------------------------ AI-agent campaigns (simulation)


def ai_campaign(a, transfer: str | None = None) -> dict:
    a.put(f"{a.base}/sms/registration", json={"principal_entity_id": "1101456789012345678", "attest": True})
    ag = a.post(f"{a.v}/agents", json={"name": "Maya", "template": "lead_qualification"}).json()
    if transfer:
        a.patch(f"{a.v}/agents/{ag['id']}", json={"transfer_number": transfer})
    camp = a.post(f"{a.v}/campaigns", json={"name": "Solar leads", "agent_id": ag["id"]}).json()
    assert camp["message_type"] == "ai_agent" and camp["agent_id"] == ag["id"]
    a.patch(f"{a.v}/campaigns/{camp['id']}", json={"audience": {"all": True}})
    rd = a.get(f"{a.v}/campaigns/{camp['id']}/readiness").json()
    assert {ch["key"] for ch in rd["checks"] if not ch["ok"]} == {"message"}  # the agent is still a draft
    assert a.post(f"{a.v}/agents/{ag['id']}/activate").status_code == 200
    rd = a.get(f"{a.v}/campaigns/{camp['id']}/readiness").json()
    assert rd["ready"], rd
    # AI rate x 2 expected minutes per answered call.
    assert rd["cost"]["ai"] and rd["cost"]["per_minute"] == settings.VOICE_AI_PRICING["IN"]["per_minute"] and rd["cost"]["minutes_per_call"] == 2
    assert rd["cost"]["total"] == pytest.approx(3 * 2 * settings.VOICE_AI_PRICING["IN"]["per_minute"])
    prev = a.get(f"{a.v}/campaigns/{camp['id']}/preview").json()
    assert prev["ai_agent"] and prev["steps"][0]["text"].startswith("Hi Asha, this is Maya calling from Acme Solar")
    return {"campaign": camp, "agent": ag}


def test_ai_campaign_in_simulation_records_transcripts_and_updates_the_crm(app_in):
    a = app_in
    x = ai_campaign(a)
    cid = x["campaign"]["id"]
    assert a.post(f"{a.v}/campaigns/{cid}/send").status_code == 200
    out = a.get(f"{a.v}/campaigns/{cid}").json()
    assert out["snapshot"]["agent"]["version"] == 1 and out["snapshot"]["message_type"] == "ai_agent"
    assert out["snapshot"]["agent_id"] == x["agent"]["id"]
    calls = {c["to_phone"]: c for c in a.get(f"{a.v}/campaigns/{cid}/calls").json()["items"]}
    asha = calls["+919876543210"]
    assert asha["status"] == "completed" and asha["has_transcript"] and asha["ai_interest"] == "hot"
    assert asha["ai_summary"].startswith("Simulated summary") and asha["contact_name"] == "Asha"
    # Charged at the AI rate per started minute.
    assert float(asha["cost"]) == pytest.approx(asha["billable_minutes"] * settings.VOICE_AI_PRICING["IN"]["per_minute"]) and asha["billable_minutes"] >= 1
    detail = a.get(f"{a.v}/campaigns/{cid}/calls/{asha['id']}").json()
    roles = [t["role"] for t in detail["transcript"]]
    assert roles[0] == "assistant" and "user" in roles and detail["simulated"]
    assert detail["transcript"][0]["text"].startswith("Hi Asha")
    assert "[END_CALL]" not in " ".join(t["text"] for t in detail["transcript"])
    assert {o["key"] for o in detail["ai_outcomes"]} == {"need", "budget", "timeline", "decision_maker"}
    assert detail["callback_requested_at"] and detail["agent"]["name"] == "Maya"
    with SessionLocal() as db:
        act = db.scalar(select(CrmActivity).where(CrmActivity.contact_id == a.contacts["Asha"],
                                                  CrmActivity.type == "ai_call"))
        assert act is not None and act.meta["voice_call_id"] == asha["id"] and act.meta["interest"] == "hot"
        task = db.scalar(select(CrmTask).where(CrmTask.contact_id == a.contacts["Asha"]))
        assert task is not None and task.title == "Call back Asha" and task.type == "call" and task.due_at > utcnow()
        ev = db.scalar(select(CrmEvent).where(CrmEvent.kind == "ai_call_completed",
                                              CrmEvent.contact_id == a.contacts["Asha"]))
        assert ev is not None and ev.data["interest"] == "hot"
        assert db.get(Contact, a.contacts["Asha"]).last_activity_at is not None
    # "Please stop calling me": opted out, no task.
    stop = calls["+919876599999"]
    assert stop["opted_out"] and stop["ai_interest"] == "not_interested"
    stopper = a.get(f"{a.base}/contacts/{a.contacts['Stopper']}").json()
    assert stopper["voice_consent"] is False
    with SessionLocal() as db:
        assert db.scalar(select(CrmTask).where(CrmTask.contact_id == a.contacts["Stopper"])) is None
    # The contact's timeline shows the AI call with its summary.
    tl = a.get(f"{a.base}/crm/timeline?contact_id={a.contacts['Asha']}")
    assert tl.status_code == 200, tl.text
    entry = next(i for i in tl.json() if i["type"] == "ai_call")
    assert entry["kind"] == "activity" and entry["meta"]["voice_call_id"] == asha["id"]
    assert entry["body"].startswith("Simulated summary") and entry["meta"]["outcomes"]
    agents = a.get(f"{a.v}/agents").json()
    assert agents[0]["used_by"][0]["id"] == cid
    # Still calling (a retry is pending), so the agent can't be switched off or deleted.
    assert a.post(f"{a.v}/agents/{x['agent']['id']}/deactivate").json()["error"]["code"] == "AGENT_IN_USE"
    assert a.delete(f"{a.v}/agents/{x['agent']['id']}").status_code == 409
    # A test call to your own phone works on a running campaign too (simulated here).
    tc = a.post(f"{a.v}/campaigns/{cid}/test", json={"phones": ["+919876543210"]})
    assert tc.status_code == 200 and tc.json()["calls"][0]["simulated"]


def test_live_calls_need_one_of_your_numbers(app_in, monkeypatch):
    """Live mode: calls go out only from the workspace's own numbers, of the kind the category needs."""
    a = app_in
    a.put(f"{a.base}/sms/registration", json={"principal_entity_id": "1101456789012345678", "attest": True})
    monkeypatch.setattr(numbers.settings, "COMMUNICATION_MODE", "live")
    monkeypatch.setattr(numbers.settings, "TELNYX_API_KEY", "speech-key")
    ag = a.post(f"{a.v}/agents", json={"name": "Maya", "template": "feedback"}).json()
    a.post(f"{a.v}/agents/{ag['id']}/activate")
    camp = a.post(f"{a.v}/campaigns", json={"name": "Survey", "agent_id": ag["id"]}).json()
    a.patch(f"{a.v}/campaigns/{camp['id']}", json={"audience": {"all": True}})

    def calling(cid):
        rd = a.get(f"{a.v}/campaigns/{cid}/readiness").json()
        return next(ch for ch in rd["checks"] if ch["key"] == "calling")

    c = calling(camp["id"])
    assert not c["ok"] and "Connect your phone provider" in c["detail"]
    monkeypatch.setattr(numbers.settings, "COMMUNICATION_MODE", "simulation")  # connecting doesn't call Exotel
    connect_provider(a, "exotel", [("+918047112233", "exophone")])
    monkeypatch.setattr(numbers.settings, "COMMUNICATION_MODE", "live")
    c = calling(camp["id"])
    assert not c["ok"] and "140-series" in c["detail"]  # promotional calls need a 140-series number
    with SessionLocal() as db:
        db.execute(update(VoiceCallerId).where(VoiceCallerId.application_id == a.app_id).values(kind="series_140"))
        db.commit()
    assert calling(camp["id"])["ok"]


# ------------------------------------------------------------------ ConversationRelay


def test_marker_filter():
    f = ai.MarkerFilter()
    out = "".join(f.feed(p) for p in ["Thanks, bye. [EN", "D_CA", "LL]"]) + f.flush()
    assert out.strip() == "Thanks, bye." and f.end and not f.transfer
    f = ai.MarkerFilter()
    out = "".join(f.feed(p) for p in ["Costs [about] 5. ", "Connecting [TRANS", "FER]"]) + f.flush()
    assert out == "Costs [about] 5. Connecting " and f.transfer


def _live_call(a, transfer: str | None = None) -> tuple[str, str]:
    """Run an AI campaign in simulation, then reopen Asha's call as if it were in progress on Telnyx."""
    x = ai_campaign(a, transfer)
    cid = x["campaign"]["id"]
    a.post(f"{a.v}/campaigns/{cid}/send")
    with SessionLocal() as db:
        call = db.scalar(select(VoiceCall).where(VoiceCall.campaign_id == cid, VoiceCall.to_phone == "+919876543210"))
        call.status, call.transcript, call.ai_processed_at, call.provider = "in_progress", None, None, "telnyx"
        call.handoff = None
        db.commit()
        return call.id, cid


def test_relay_socket_streams_replies_and_ends_the_call(app_in, monkeypatch):
    a = app_in
    call_id, _ = _live_call(a)
    seen = {}

    async def fake_stream(agent, messages, values):
        seen["messages"] = messages
        for piece in ["Great to hear. ", "Thanks for your time, goodbye! [END", "_CALL]"]:
            yield "text", piece
        yield "done", "end_turn"

    monkeypatch.setattr(ai, "stream_reply", fake_stream)
    with pytest.raises(WebSocketDisconnect):
        with a.client.websocket_connect(f"/api/v1/public/voice/agent/{call_id}/ws?token=forged") as ws:
            ws.receive_text()
    other = relay.ws_token("00000000" + call_id[8:])  # signed, but for another call
    with pytest.raises(WebSocketDisconnect):
        with a.client.websocket_connect(f"/api/v1/public/voice/agent/{call_id}/ws?token={other}") as ws:
            ws.receive_text()
    assert not relay.verify(call_id, relay.ws_token(call_id)[:-2] + "AA")

    with a.client.websocket_connect(f"/api/v1/public/voice/agent/{call_id}/ws?token={relay.ws_token(call_id)}") as ws:
        ws.send_text(json.dumps({"type": "setup", "callSid": "CA1", "customParameters": {}}))
        ws.send_text(json.dumps({"type": "prompt", "voicePrompt": "Yes, I want solar", "last": False}))  # partial
        ws.send_text(json.dumps({"type": "prompt", "voicePrompt": "Yes, I want solar panels.", "last": True}))
        got = []
        while True:
            msg = json.loads(ws.receive_text())
            got.append(msg)
            if msg["type"] == "end":
                break
    texts = [m for m in got if m["type"] == "text"]
    assert all("[" not in m["token"] for m in texts) and texts[-1]["last"] is True
    assert "".join(m["token"] for m in texts).strip() == "Great to hear. Thanks for your time, goodbye!"
    assert json.loads(got[-1]["handoffData"])["reason"] == "completed"
    assert seen["messages"][-1] == {"role": "user", "content": "Yes, I want solar panels."}
    with SessionLocal() as db:
        call = db.get(VoiceCall, call_id)
        assert [t["role"] for t in call.transcript] == ["assistant", "user", "assistant"]
        assert call.transcript[0]["text"].startswith("Hi Asha")
        assert call.transcript[2]["text"] == "Great to hear. Thanks for your time, goodbye!"


def test_relay_dtmf_9_opts_out_and_transfer_dials_the_agent_number(app_in, monkeypatch):
    a = app_in
    call_id, _ = _live_call(a, transfer="+919876511111")
    with a.client.websocket_connect(f"/api/v1/public/voice/agent/{call_id}/ws?token={relay.ws_token(call_id)}") as ws:
        ws.send_text(json.dumps({"type": "setup"}))
        ws.send_text(json.dumps({"type": "dtmf", "digit": "1"}))  # ignored
        ws.send_text(json.dumps({"type": "dtmf", "digit": "9"}))
        text = json.loads(ws.receive_text())
        end = json.loads(ws.receive_text())
    assert text["type"] == "text" and "won't receive further calls" in text["token"]
    assert json.loads(end["handoffData"])["reason"] == "opt_out"
    asha = a.get(f"{a.base}/contacts/{a.contacts['Asha']}").json()
    assert asha["voice_consent"] is False
    with SessionLocal() as db:
        assert db.get(VoiceCall, call_id).opted_out

    # Hand-off: [TRANSFER] ends the session and records the hand-off; when Telnyx reports the relay ended, the
    # call is transferred to the agent's own number (never one taken from a request).
    async def wants_human(agent, messages, values):
        yield "text", "Connecting you now. [TRANSFER]"
        yield "done", "end_turn"

    monkeypatch.setattr(ai, "stream_reply", wants_human)
    with SessionLocal() as db:
        db.execute(update(VoiceCall).where(VoiceCall.id == call_id).values(transcript=None))
        db.commit()
    with a.client.websocket_connect(f"/api/v1/public/voice/agent/{call_id}/ws?token={relay.ws_token(call_id)}") as ws:
        ws.send_text(json.dumps({"type": "setup"}))
        ws.send_text(json.dumps({"type": "prompt", "voicePrompt": "Can I talk to a person?", "last": True}))
        msgs = []
        while not msgs or msgs[-1]["type"] != "end":
            msgs.append(json.loads(ws.receive_text()))
    assert json.loads(msgs[-1]["handoffData"]) == {"reason": "transfer", "transfer_to": "+919876511111"}
    with SessionLocal() as db:
        call = db.get(VoiceCall, call_id)
        assert call.handoff == "transfer"
        attempt, from_number = call.attempts, call.from_number
    from tests.voice_helpers import TelnyxHooks

    hooks = TelnyxHooks(a.client, monkeypatch, call_id, attempt)
    hooks.post("call.conversation_relay.ended", step="ai", reason="ended_by_app")
    assert hooks.api.commands == [("transfer", "+919876511111", from_number)]
    with SessionLocal() as db:
        db.execute(update(VoiceCall).where(VoiceCall.id == call_id).values(handoff=None))
        db.commit()
    hooks.post("call.conversation.ended", step="ai")
    assert hooks.api.commands[-1] == ("hangup",)  # no hand-off requested: just hang up


def test_telnyx_starts_the_relay_for_people_and_hangs_up_on_voicemail(app_in, monkeypatch):
    from tests.voice_helpers import TelnyxHooks

    a = app_in
    call_id, cid = _live_call(a)
    with SessionLocal() as db:
        call = db.get(VoiceCall, call_id)
        call.status, call.answered_at = "ringing", None
        # A second person in the same campaign, whose phone goes to voicemail.
        other = db.scalar(select(VoiceCall).where(VoiceCall.campaign_id == cid, VoiceCall.id != call_id))
        other.status, other.provider, other.ended_at, other.answered_at, other.answered_by =             "ringing", "telnyx", None, None, None
        db.commit()
        attempt, other_id, other_attempt = call.attempts, other.id, other.attempts
    hooks = TelnyxHooks(a.client, monkeypatch, call_id, attempt)
    hooks.post("call.answered", occurred_at="2026-07-01T10:00:00Z")
    hooks.post("call.machine.detection.ended", result="human")
    (kind, url, greeting, language), = hooks.api.commands
    assert kind == "relay" and f"/public/voice/agent/{call_id}/ws?token=" in url and url.startswith("ws")
    assert "Maya" in greeting and language

    # Voicemail: an AI agent never talks to the greeting.
    vm = TelnyxHooks(a.client, monkeypatch, other_id, other_attempt)
    vm.post("call.answered", occurred_at="2026-07-01T10:00:00Z")
    vm.post("call.machine.detection.ended", result="machine")
    assert vm.api.commands == [("hangup",)]
    vm.post("call.hangup", hangup_cause="normal_clearing", end_time="2026-07-01T10:00:12Z")
    with SessionLocal() as db:
        call = db.get(VoiceCall, other_id)
        assert call.status == "voicemail" and call.answered_by == "machine"


def test_relay_interrupt_errors_and_refusals():
    """The session alone: interrupt truncates what was said; model errors end the call politely."""
    sent: list[dict] = []

    async def send(m):
        sent.append(m)

    async def run(streamer, msgs):
        s = relay.RelaySession("c", None, send, streamer=streamer)
        s.agent, s.values = {"greeting": "Hi", "max_call_minutes": 5}, {"first_name": "Asha"}
        s.transcript = [{"role": "assistant", "text": "Hi", "at": ""}]
        s.persist = _noop.__get__(s)
        for m in msgs:
            await s.handle(m)
        return s

    async def _noop(self):
        return None

    async def long_reply(agent, messages, values):
        yield "text", "Our panels come with a twenty five year warranty and free installation."
        yield "done", "end_turn"

    s = asyncio.run(run(long_reply, [{"type": "prompt", "voicePrompt": "Tell me more", "last": True},
                                     {"type": "interrupt", "utteranceUntilInterrupt": "Our panels come with",
                                      "durationUntilInterruptMs": 900}]))
    assert s.transcript[-1]["text"] == "Our panels come with …" and s.transcript[-1]["interrupted"]
    assert not s.ended

    async def refuses(agent, messages, values):
        yield "refusal", ""

    sent.clear()
    s = asyncio.run(run(refuses, [{"type": "prompt", "voicePrompt": "Something odd", "last": True}]))
    assert s.ended and ai.REFUSAL_LINE in "".join(m.get("token", "") for m in sent)
    assert json.loads(sent[-1]["handoffData"])["reason"] == "refusal"

    async def broken(agent, messages, values):
        yield "error", "rate_limited"

    sent.clear()
    s = asyncio.run(run(broken, [{"type": "prompt", "voicePrompt": "Hello?", "last": True}]))
    assert s.ended and ai.ERROR_LINE in s.transcript[-1]["text"]


def test_openai_request_uses_fast_model_low_effort_and_refusal_line(monkeypatch):
    """With a key set, test chat calls OpenAI's Responses API on the fast model with low reasoning effort and a
    stable instructions prefix; a refusal ends the call politely; extraction uses structured output."""
    from types import SimpleNamespace as NS

    import openai

    from app.core.config import settings

    calls: list[dict] = []
    outcome = {"text": "Hello! This is Chai calling. [END_CALL]", "refuse": False}

    def _create(**kw):
        calls.append(kw)
        part = {"type": "refusal", "refusal": "no"} if outcome["refuse"] else \
            {"type": "output_text", "text": outcome["text"]}
        return NS(output=[{"type": "message", "content": [part]}],
                  output_text="" if outcome["refuse"] else outcome["text"])

    def _parse(**kw):
        calls.append(kw)
        parsed = kw["text_format"].model_validate({
            "summary": "Asked for a tasting.", "sentiment": "positive", "interest": "hot", "next_step": None,
            "callback_requested_at": None, "do_not_call": False, "outcomes": {"budget": None, "size": "Large"}})
        return NS(output=[{"type": "message", "content": [{"type": "output_text", "text": "{}"}]}],
                  output_parsed=parsed)

    class FakeClient:
        def __init__(self, **kw):
            self.responses = NS(create=_create, parse=_parse)

    monkeypatch.setattr(settings, "OPENROUTER_API_KEY", "test-key")
    monkeypatch.setattr(openai, "OpenAI", FakeClient)
    agent = {"name": "Asha", "instructions": "Be brief.", "knowledge": "We sell chai.", "greeting": "Hi",
             "goal": "Book a tasting", "outcome_fields": [{"key": "budget", "label": "Budget", "type": "number"},
                                                          {"key": "size", "label": "Size", "type": "choice",
                                                           "options": ["Small", "Large"]}]}
    r = ai.reply_sync(agent, [{"role": "user", "content": "Who is this?"}], {"business_name": "Chai"})
    assert r == {"text": "Hello! This is Chai calling.", "end": True, "transfer": False, "simulated": False,
                 "error": None}
    req = calls[0]
    assert req["model"] == "openai/gpt-6-luna" and req["reasoning"] == {"effort": "low"} and req["store"] is False
    assert "temperature" not in req and req["prompt_cache_key"] == "voice-agent-Asha"
    assert req["instructions"].index("We sell chai.") < req["instructions"].index("Today is")  # volatile last
    assert req["input"] == [{"role": "user", "content": "Who is this?"}]

    outcome["refuse"] = True
    r = ai.reply_sync(agent, [{"role": "user", "content": "Who is this?"}], {"business_name": "Chai"})
    assert r["text"] == ai.REFUSAL_LINE and r["end"] and r["error"] == "refusal"

    out = ai.extract(agent, [{"role": "user", "text": "Yes, a large one please"}], {"business_name": "Chai"})
    assert out["interest"] == "hot" and out["outcomes"] == {"size": "Large"} and out["simulated"] is False
    assert calls[-1]["model"] == "openai/gpt-6-luna" and calls[-1]["store"] is False


def test_ai_minute_prices_and_never_discounted(app_in):
    """The business pays its own provider for the call; Lead Orbit charges per AI minute (₹4.99 in India), and
    Pro's usage discount never applies to calls."""
    from decimal import Decimal

    from app.core.config import settings

    assert settings.VOICE_AI_PRICING["IN"] == {"currency": "INR", "per_minute": 4.99}
    assert settings.VOICE_AI_PRICING["US"] == {"currency": "USD", "per_minute": 0.06}
    assert rules.price_per_minute("IN", ai=True) == (4.99, "INR")
    make_pro(app_in.org["id"])
    with SessionLocal() as db:
        assert wl._multiplier(db, app_in.org["id"], "voice") == Decimal("1")
        assert wl._multiplier(db, app_in.org["id"], "email") == Decimal("0.80")
        assert wl._multiplier(db, app_in.org["id"]) == Decimal("0.80")
def test_test_call_rings_your_phone_with_the_agent(app_in, monkeypatch):
    """A test call before launch: placed with the campaign's agent, billed at the AI rate, kept out of the
    campaign list and report, and limited to a few an hour."""
    from app.services.voice import campaigns as vc

    a = app_in
    x = ai_campaign(a)
    cid = x["campaign"]["id"]
    bad = a.post(f"{a.v}/campaigns/{cid}/test", json={"phones": ["not a phone"]})
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "INVALID_PHONE"
    r = a.post(f"{a.v}/campaigns/{cid}/test", json={"phones": ["+919876500001"]})
    assert r.status_code == 200, r.text
    call = r.json()["calls"][0]
    assert call["simulated"] and call["to"] == "+919876500001"
    out = a.get(f"{a.v}/campaigns/{cid}/test/{call['id']}").json()
    assert out["status"] == "completed" and out["duration_seconds"] > 0 and out["cost"] > 0
    assert out["transcript"][0]["role"] == "assistant" and "Maya" in out["transcript"][0]["text"]
    assert out["summary_done"] and out["summary"]  # summarised right away, like a live call after it ends
    # Not one of the customer's campaigns, and not in this campaign's report.
    names = [c["name"] for c in a.get(f"{a.v}/campaigns").json()["items"]]
    assert not any(n.startswith("Test call:") for n in names)
    assert a.get(f"{a.v}/campaigns/{cid}").json()["status"] == "draft"
    assert a.get(f"{a.v}/campaigns/{cid}/test/does-not-exist").status_code == 404
    # The hourly limit.
    monkeypatch.setattr(vc, "TEST_CALLS_PER_HOUR", 1)
    lim = a.post(f"{a.v}/campaigns/{cid}/test", json={"phones": ["+919876500002"]})
    assert lim.status_code == 422 and lim.json()["error"]["code"] == "TEST_CALL_LIMIT"
    # An agent that isn't active can't call.
    monkeypatch.setattr(vc, "TEST_CALLS_PER_HOUR", 10)
    a.post(f"{a.v}/agents/{x['agent']['id']}/deactivate")
    off = a.post(f"{a.v}/campaigns/{cid}/test", json={"phones": ["+919876500003"]})
    assert off.status_code == 422 and off.json()["error"]["code"] in ("AGENT_NOT_ACTIVE", "AGENT_REQUIRED")


# ------------------------------------------------------------------ knowledge from a chatbot's training


def _training_bot(a, body: str) -> str:
    r = a.post(f"{a.base}/chat/bots", json={"name": "Site helper", "template": "website_assistant",
                                            "website": "acme.example.com"})
    assert r.status_code == 201, r.text
    bot_id = r.json()["id"]
    r = a.post(f"{a.base}/chat/bots/{bot_id}/sources", json={"kind": "text", "title": "Handbook", "content": body})
    assert r.status_code == 201, r.text
    return bot_id


HANDBOOK = "\n\n".join(t + " " + ("Some background about the company and its founders. " * 14) for t in [
    "Installation: a 5kW rooftop system is installed in two days.",
    "Warranty: every inverter is covered for ten years against manufacturing defects.",
    "Subsidy: homes can claim the PM Surya Ghar subsidy of up to 78,000 rupees.",
    "Payment: we offer zero-cost EMI over twelve months on all systems."])


def test_agent_uses_a_chatbots_training_inline_when_small(app_in):
    from app.services.voice import knowledge as voice_knowledge

    a = app_in
    bot_id = _training_bot(a, "We install rooftop solar in Pune and Mumbai. Site survey is free.")
    ag = a.post(f"{a.v}/agents", json={"name": "Maya", "template": "lead_qualification"}).json()
    r = a.patch(f"{a.v}/agents/{ag['id']}", json={"knowledge_bot_id": "00000000-0000-0000-0000-000000000000"})
    assert r.status_code == 422 and "UNKNOWN_CHATBOT" in r.text
    r = a.patch(f"{a.v}/agents/{ag['id']}", json={"knowledge_bot_id": bot_id})
    assert r.status_code == 200 and r.json()["knowledge_bot_id"] == bot_id and r.json()["version"] == ag["version"] + 1
    with SessionLocal() as db:
        from app.models.voice import VoiceAgent
        from app.services.voice import agents

        snap = agents.snapshot(db.get(VoiceAgent, ag["id"]))
        assert snap["knowledge_bot_id"] == bot_id
        prepared = voice_knowledge.prepare(db, snap, [{"role": "user", "content": "Where do you work?"}])
        assert "Pune and Mumbai" in prepared["linked_knowledge"] and not prepared.get("retrieved")
        text = ai.instructions_text(ai.system_blocks(prepared, {"business_name": "Acme Solar"}))
        assert "Pune and Mumbai" in text
        # A bot from another app is never read, even if an old snapshot points at it.
        assert voice_knowledge.linked(db, snap, "another-app") == ("", None)
    assert a.post(f"{a.v}/agents/{ag['id']}/test", json={"messages": [
        {"role": "user", "content": "Where do you work?"}]}).status_code == 200
    r = a.patch(f"{a.v}/agents/{ag['id']}", json={"knowledge_bot_id": None})
    assert r.status_code == 200 and r.json()["knowledge_bot_id"] is None


def test_large_training_is_searched_on_every_turn_of_a_call(app_in, monkeypatch):
    monkeypatch.setattr(settings, "VOICE_KNOWLEDGE_INLINE_CHARS", 500)
    a = app_in
    bot_id = _training_bot(a, HANDBOOK)
    x = ai_campaign(a)
    a.patch(f"{a.v}/agents/{x['agent']['id']}", json={"knowledge_bot_id": bot_id})
    a.post(f"{a.v}/campaigns/{x['campaign']['id']}/send")
    with SessionLocal() as db:
        call = db.scalar(select(VoiceCall).where(VoiceCall.campaign_id == x["campaign"]["id"],
                                                 VoiceCall.to_phone == "+919876543210"))
        call.status, call.transcript, call.ai_processed_at, call.provider = "in_progress", None, None, "telnyx"
        db.commit()
        call_id = call.id
    seen: list[dict] = []

    async def fake_stream(agent, messages, values):
        seen.append(agent)
        yield "text", "Sure. "
        yield "done", "end_turn"

    monkeypatch.setattr(ai, "stream_reply", fake_stream)
    with a.client.websocket_connect(f"/api/v1/public/voice/agent/{call_id}/ws?token={relay.ws_token(call_id)}") as ws:
        ws.send_text(json.dumps({"type": "setup", "callSid": "CA1", "customParameters": {}}))
        for said in ["How long is the warranty on the inverter?", "And the subsidy amount?"]:
            ws.send_text(json.dumps({"type": "prompt", "voicePrompt": said, "last": True}))
            while not json.loads(ws.receive_text()).get("last"):
                pass
    assert len(seen) == 2
    assert "ten years" in seen[0]["retrieved"][0]["content"]
    assert "78,000" in seen[1]["retrieved"][0]["content"]
    assert "ten years" not in ai.system_blocks(seen[0], {})[2]["text"]  # not pasted whole into the prompt
    blocks = ai.system_blocks(seen[1], {"business_name": "Acme Solar"})
    assert "78,000" in blocks[-1]["text"] and not blocks[-1].get("stable")  # per-turn, after the cached prefix
