"""Voice end to end: number rules, calling windows, AI-agent campaigns (calling, retries, opt-outs), the end of
recorded / text-to-speech campaigns, signed callbacks and access control."""
import io
import json
import wave
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, update

from app.api.v1.public_email import simulation_signature
from app.core.config import settings
from app.core.database import SessionLocal
from app.models import ApplicationSettings, Contact
from app.models.voice import VoiceCall, VoiceCampaign
from app.providers.voice.simulation import call_log_path
from app.services.email import tokens
from app.services.voice import engine, rules
from tests.conftest import Api, invite_and_join, make_pro


def wav_bytes(seconds: float = 2.0) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(b"\x00\x00" * int(8000 * seconds))
    return buf.getvalue()


# ------------------------------------------------------------------ pure rules

def test_caller_rules_windows_and_voices():
    assert rules.validate_caller("IN", "series_140", "+911401234567") is None
    assert rules.validate_caller("IN", "series_140", "+919876543210")
    assert rules.validate_caller("IN", "series_160", "+911601234567") is None
    assert rules.validate_caller("US", "local", "+14155550100") is None
    assert rules.validate_caller("US", "toll_free", "+14155550100")
    assert rules.validate_caller("US", "toll_free", "+18885550100") is None
    assert rules.caller_fits_category("IN", "series_140", "promotional")
    assert not rules.caller_fits_category("IN", "series_140", "transactional")

    no_quiet = ("00:00", "00:00")
    # 07:00 in New York: marketing calls wait for 08:00 (TCPA); transactional calls may go now.
    ny7 = datetime(2026, 7, 1, 11, 0, tzinfo=UTC)
    assert rules.next_allowed(ny7, "America/New_York", "US", "promotional", no_quiet) == datetime(2026, 7, 1, 12, 0, tzinfo=UTC)
    assert rules.next_allowed(ny7, "America/New_York", "US", "transactional", no_quiet) is None
    # 08:30 IST: India's promotional window opens at 09:00.
    ist = datetime(2026, 3, 10, 3, 0, tzinfo=UTC)
    assert rules.next_allowed(ist, "Asia/Kolkata", "IN", "promotional", no_quiet) == datetime(2026, 3, 10, 3, 30, tzinfo=UTC)
    # App quiet hours can only narrow the window: quiet until 11:00 IST.
    assert rules.next_allowed(ist, "Asia/Kolkata", "IN", "promotional", ("21:00", "11:00")) == \
        datetime(2026, 3, 10, 5, 30, tzinfo=UTC)
    assert rules.billable_minutes(61) == 2 and rules.billable_minutes(0) == 0

    from app.services.voice.speech import supported, voice_for

    assert voice_for("hi-IN", "female") == "ritu:hi-IN" and voice_for("te-IN", "male") == "shubh:te-IN"
    assert voice_for("en-US", None) == "ritu:en-IN" and voice_for(None, None) == "ritu:en-IN"
    assert supported("ta-IN") and supported("en-US") and not supported("es-US") and not supported("ar-AE")


# ------------------------------------------------------------------ fixtures

def _open_window(app_id: str) -> None:
    with SessionLocal() as db:
        db.execute(update(ApplicationSettings).where(ApplicationSettings.application_id == app_id)
                   .values(quiet_hours_start="00:00", quiet_hours_end="00:00"))
        db.commit()


@pytest.fixture
def india(owner, monkeypatch):
    # Treat every hour as inside the legal window so results do not depend on when tests run.
    monkeypatch.setattr(rules, "LEGAL_WINDOW", {"IN": ("00:00", "23:59"), "US": ("00:00", "23:59")})
    r = owner.post("/applications", json={"organization_id": owner.org["id"], "name": "Voice India",
                                           "default_country": "IN", "timezone": "Asia/Kolkata"})
    owner.app_id = r.json()["id"]
    owner.base = f"/apps/{owner.app_id}"
    owner.v = f"{owner.base}/voice"
    _open_window(owner.app_id)
    owner.contacts = {}
    for name, phone, consent in [("Asha", "+919876543210", True), ("Nobody", "+919876500000", True),
                                 ("Busy", "+919876522222", True), ("Machine", "+919876533333", True),
                                 ("Stopper", "+919876599999", True), ("Silent", "+919876512345", False)]:
        body = {"first_name": name, "phone": phone}
        if consent:
            body["consent"] = {"voice": True, "source": "Store form", "evidence": "Signed form"}
        r = owner.post(f"{owner.base}/contacts", json=body)
        assert r.status_code == 201, r.text
        owner.contacts[name] = r.json()["id"]
    return owner


def active_agent(a, name: str = "Maya") -> dict:
    ag = a.post(f"{a.v}/agents", json={"name": name, "template": "lead_qualification"})
    assert ag.status_code == 201, ag.text
    assert a.post(f"{a.v}/agents/{ag.json()['id']}/activate").status_code == 200
    return ag.json()


def ready_india(a, category: str = "promotional") -> dict:
    """An AI-agent campaign (the only kind there is) to everyone, ready to call."""
    a.put(f"{a.base}/sms/registration", json={"principal_entity_id": "1101456789012345678", "attest": True})
    # No caller to choose: Lead Orbit picks a managed number for every call.
    ag = active_agent(a)
    camp = a.post(f"{a.v}/campaigns", json={"name": "Diwali calls", "category": category, "agent_id": ag["id"]}).json()
    assert camp["caller_ref"] is None and camp["message_type"] == "ai_agent" and camp["audio_id"] is None
    r = a.patch(f"{a.v}/campaigns/{camp['id']}", json={"audience": {"all": True}})
    assert r.status_code == 200, r.text
    return r.json()


def legacy_message_campaign(a, text: str, intro: str | None, category: str = "promotional",
                            opt_out: bool = True, status: str = "draft") -> str:
    """A recorded / text-to-speech campaign made before voice campaigns became AI-only. The API can no longer
    create one, so it is written to the database as it was then (with its snapshot frozen when "sending")."""
    from app.models.voice import VoiceAudio
    from app.services.voice.campaigns import draft_snapshot

    t = a.post(f"{a.v}/audio/tts", json={"name": "Old message", "tts_text": text, "tts_language": "en-US"})
    assert t.status_code == 201, t.text
    with SessionLocal() as db:
        audio = db.get(VoiceAudio, t.json()["id"])
        c = VoiceCampaign(organization_id=audio.organization_id, application_id=a.app_id, name="Old message calls",
                          category=category, status=status, audio_id=audio.id, message_type="tts", intro_text=intro,
                          opt_out_keypress=opt_out, max_attempts=2, retry_delay_minutes=60, audience={"all": True},
                          excluded={}, snapshot={})
        db.add(c)
        db.flush()
        if status == "sending":
            c.snapshot, c.provider, c.currency = draft_snapshot(db, c), "auto", "USD"
            c.launched_at = datetime.now(UTC)
        db.commit()
        return c.id


# ------------------------------------------------------------------ audio library

def test_audio_upload_validation_and_signed_playback(india):
    a = india
    bad = a.client.post(f"/api/v1{a.v}/audio/upload", files={"file": ("x.mp3", b"not audio at all", "audio/mpeg")},
                        headers=a.headers)
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "UNSUPPORTED_AUDIO"
    r = a.client.post(f"/api/v1{a.v}/audio/upload", files={"file": ("welcome.wav", wav_bytes(2.0), "audio/wav")},
                      headers=a.headers)
    assert r.status_code == 201, r.text
    au = r.json()
    assert au["kind"] == "upload" and au["name"] == "welcome" and abs(float(au["duration_seconds"]) - 2.0) < 0.1
    path = au["url"].split("/api/v1", 1)[1]
    got = Api().client.get(f"/api/v1{path}")
    assert got.status_code == 200 and got.content[:4] == b"RIFF"
    assert Api().client.get(f"/api/v1/public/voice/audio/{tokens.make('vs', au['id'])}").status_code == 404
    long = a.client.post(f"/api/v1{a.v}/audio/upload", files={"file": ("long.wav", wav_bytes(130), "audio/wav")},
                         headers=a.headers)
    assert long.status_code == 422 and long.json()["error"]["code"] == "AUDIO_TOO_LONG"
    assert a.patch(f"{a.v}/audio/{au['id']}", json={"tts_text": "x"}).status_code == 422
    assert a.delete(f"{a.v}/audio/{au['id']}").status_code == 204
    assert Api().client.get(f"/api/v1{path}").status_code == 404


# ------------------------------------------------------------------ calling

def test_message_calls_are_no_longer_offered(india):
    """Voice campaigns are AI-agent calls only: recorded and text-to-speech campaigns can't be created, an older
    draft can't be launched until an agent is chosen, and older campaigns still load and report."""
    a = india
    t = a.post(f"{a.v}/audio/tts", json={"name": "Diwali", "tts_text": "Namaste {{first_name}}.", "tts_language": "en-IN"})
    r = a.post(f"{a.v}/campaigns", json={"name": "Old style", "audio_id": t.json()["id"]})
    assert r.status_code == 422 and r.json()["error"]["code"] == "MESSAGE_CALLS_UNAVAILABLE"
    camp = a.post(f"{a.v}/campaigns", json={"name": "New"}).json()
    assert camp["message_type"] == "ai_agent" and camp["intro_text"] is None
    for body in ({"audio_id": t.json()["id"]}, {"message_type": "tts"}, {"message_type": "audio"}):
        r = a.patch(f"{a.v}/campaigns/{camp['id']}", json=body)
        assert r.status_code == 422 and r.json()["error"]["code"] == "MESSAGE_CALLS_UNAVAILABLE", body

    old = legacy_message_campaign(a, "Namaste {{first_name}}, our sale starts today.", "Hello from Chai.")
    got = a.get(f"{a.v}/campaigns/{old}").json()
    assert got["message_type"] == "tts" and got["audio_id"]
    assert a.get(f"{a.v}/campaigns/{old}/preview").json()["steps"]  # the old message still previews
    rd = a.get(f"{a.v}/campaigns/{old}/readiness").json()
    msg = next(ch for ch in rd["checks"] if ch["key"] == "message")
    assert not rd["ready"] and not msg["ok"] and "no longer offered" in msg["detail"]
    assert a.post(f"{a.v}/campaigns/{old}/send").json()["error"]["code"] == "CAMPAIGN_NOT_READY"
    assert a.post(f"{a.v}/campaigns/{old}/test", json={"phones": ["+919876543210"]}).json()["error"]["code"] == \
        "MESSAGE_CALLS_UNAVAILABLE"
    # A copy is an AI-agent draft without a message; choosing an agent turns the old draft into an AI campaign.
    dup = a.post(f"{a.v}/campaigns/{old}/duplicate").json()
    assert dup["message_type"] == "ai_agent" and dup["audio_id"] is None and dup["agent_id"] is None
    ag = active_agent(a)
    upd = a.patch(f"{a.v}/campaigns/{old}", json={"agent_id": ag["id"]}).json()
    assert upd["message_type"] == "ai_agent" and upd["agent_id"] == ag["id"] and upd["audio_id"] is None
    assert next(ch for ch in a.get(f"{a.v}/campaigns/{old}/readiness").json()["checks"]
                if ch["key"] == "message")["ok"]


def test_readiness_blocks_missing_registration_and_message(india, monkeypatch):
    a = india
    camp = a.post(f"{a.v}/campaigns", json={"name": "Promo"}).json()
    a.patch(f"{a.v}/campaigns/{camp['id']}", json={"audience": {"all": True}})
    # Calls to India need the TRAI DLT registration recorded.
    assert a.get(f"{a.v}/overview").json()["setup"]["dlt_required"] is True
    rd = a.get(f"{a.v}/campaigns/{camp['id']}/readiness").json()
    # Simulation needs no number of your own: registration and message are missing.
    assert {ch["key"] for ch in rd["checks"] if not ch["ok"]} == {"registration", "message"}
    calling = next(ch for ch in rd["checks"] if ch["key"] == "calling")
    assert calling["ok"] and calling["label"] == "A number for promotional calls to India"
    assert rd["estimate"]["eligible"] == 5 and rd["estimate"]["excluded"]["no_consent"] == 1
    assert a.post(f"{a.v}/campaigns/{camp['id']}/send").json()["error"]["code"] == "CAMPAIGN_NOT_READY"


def test_campaign_outcomes_retry_opt_out_and_cost(india):
    a = india
    c = ready_india(a)
    rd = a.get(f"{a.v}/campaigns/{c['id']}/readiness").json()
    assert rd["ready"], rd
    assert rd["cost"]["currency"] == "INR" and rd["cost"]["ai"] and rd["cost"]["minutes_per_call"] == 2
    prev = a.get(f"{a.v}/campaigns/{c['id']}/preview").json()
    assert prev["ai_agent"] and prev["steps"][0]["text"].startswith("Hi Asha, this is Maya calling from")

    assert a.post(f"{a.v}/campaigns/{c['id']}/send").status_code == 200
    out = a.get(f"{a.v}/campaigns/{c['id']}").json()
    st = out["stats"]
    # Five recipients: answered, no answer (retry pending), busy (retry pending), voicemail, asked to stop.
    assert out["status"] == "sending" and out["recipient_count"] == 5 and out["provider"] == "simulation"
    assert out["snapshot"]["message_type"] == "ai_agent"
    assert (st["answered"], st["voicemail"], st["pending"], st["opted_out"]) == (2, 1, 2, 1)
    # Billed per started minute at the AI rate.
    assert st["billable_minutes"] >= 3
    assert st["cost"] == pytest.approx(st["billable_minutes"] * settings.VOICE_AI_PRICING["IN"]["per_minute"])
    files = [json.loads(f.read_text(encoding="utf-8")) for f in call_log_path().glob("*.json")]
    asha = next(f for f in files if f["to"] == "+919876543210")
    assert "this is Maya calling from" in asha["script"][0]["text"]
    stopper = a.get(f"{a.base}/contacts/{a.contacts['Stopper']}").json()
    assert stopper["voice_consent"] is False and stopper["voice_unsubscribed_at"]

    # Retries become due: second attempt is the last, so no answer / busy become final.
    with SessionLocal() as db:
        db.execute(update(VoiceCall).where(VoiceCall.campaign_id == c["id"], VoiceCall.status == "queued")
                   .values(next_attempt_at=datetime.now(UTC) - timedelta(seconds=1)))
        db.commit()
    assert engine.dispatch_due() == 1
    out = a.get(f"{a.v}/campaigns/{c['id']}").json()
    assert out["status"] == "completed", out["stats"]
    assert (out["stats"]["no_answer"], out["stats"]["busy"], out["stats"]["attempts"]) == (1, 1, 7)
    rep = a.get(f"{a.v}/campaigns/{c['id']}/report").json()
    assert rep["outcomes"] == {"answered": 2, "voicemail": 1, "no_answer": 1, "busy": 1, "failed": 0}
    assert rep["rates"]["answer_rate"] == pytest.approx(40.0) and rep["simulated"]
    # Every call came from a Lead Orbit 140-series number, the same one for the same person.
    calls = a.get(f"{a.v}/campaigns/{c['id']}/calls").json()["items"]
    assert all(x["from_number"] and x["from_number"].startswith("+91140") for x in calls if x["attempts"])
    opted = a.get(f"{a.v}/campaigns/{c['id']}/calls?status=opted_out").json()
    assert opted["total"] == 1 and opted["items"][0]["to_phone"] == "+919876599999"
    assert a.patch(f"{a.v}/campaigns/{c['id']}", json={"name": "x"}).status_code == 409
    ov = a.get(f"{a.v}/overview").json()
    assert ov["last_30_days"]["answered"] == 2
    assert ov["last_30_days"]["spend"] == {"INR": pytest.approx(out["stats"]["cost"])}


def test_calling_window_defers_until_open(india, monkeypatch):
    a = india
    c = ready_india(a)
    monkeypatch.setattr(rules, "LEGAL_WINDOW", {"IN": ("00:00", "00:01")})
    with SessionLocal() as db:
        db.execute(update(Contact).where(Contact.application_id == a.app_id).values(timezone="UTC"))
        db.commit()
    now = datetime.now(UTC)
    if now.hour == 0 and now.minute < 2:
        pytest.skip("too close to the test window")
    a.post(f"{a.v}/campaigns/{c['id']}/send")
    out = a.get(f"{a.v}/campaigns/{c['id']}").json()
    assert out["stats"]["deferred"] == 5 and out["stats"]["attempts"] == 0
    rep = a.get(f"{a.v}/campaigns/{c['id']}/report").json()
    assert rep["waiting"][0]["reason"] == "calling_window"
    assert a.post(f"{a.v}/campaigns/{c['id']}/cancel").json()["status"] == "cancelled"
    assert a.get(f"{a.v}/campaigns/{c['id']}").json()["stats"]["skipped"] == 5


# ------------------------------------------------------------------ US & callbacks

@pytest.fixture
def us(owner, monkeypatch):
    monkeypatch.setattr(rules, "LEGAL_WINDOW", {"US": ("00:00", "23:59")})
    r = owner.post("/applications", json={"organization_id": owner.org["id"], "name": "Voice US",
                                           "default_country": "US", "timezone": "America/New_York"})
    owner.app_id = r.json()["id"]
    owner.base = f"/apps/{owner.app_id}"
    owner.v = f"{owner.base}/voice"
    _open_window(owner.app_id)
    r = owner.post(f"{owner.base}/contacts", json={"first_name": "Jane", "phone": "+14155552671", "consent": {
        "voice": True, "source": "Checkout", "evidence": "TCPA disclosure accepted, order 1001"}})
    owner.jane = r.json()["id"]
    return owner


def test_simulation_webhook_requires_signature(india):
    a = india
    c = ready_india(a, "transactional")
    a.post(f"{a.v}/campaigns/{c['id']}/send")
    with SessionLocal() as db:
        call = db.scalar(select(VoiceCall).where(VoiceCall.to_phone == "+919876543210"))
        pid = call.provider_call_id
    body = json.dumps({"event_id": "sim-x", "call_id": pid, "type": "keypress", "digits": "9"}).encode()
    anon = Api()
    assert anon.client.post("/api/v1/webhooks/voice/simulation", content=body,
                            headers={"x-signature": "bad"}).status_code == 401
    assert anon.client.post("/api/v1/webhooks/voice/simulation", content=body,
                            headers={"x-signature": simulation_signature(body)}).status_code == 200
    assert a.get(f"{a.base}/contacts/{a.contacts['Asha']}").json()["voice_consent"] is False


def test_permissions_and_isolation(india):
    a = india
    c = ready_india(a)
    viewer = invite_and_join(a, "viewer@example.com", "viewer", [a.app_id])
    assert viewer.get(f"{a.v}/campaigns").status_code == 200
    # Customers have no phone-number endpoints at all.
    assert a.get(f"{a.v}/numbers").status_code == 404 and a.post(f"{a.v}/callers", json={}).status_code in (404, 405)
    assert viewer.post(f"{a.v}/audio/tts", json={"name": "x", "tts_text": "hello"}).status_code == 403
    assert viewer.post(f"{a.v}/campaigns/{c['id']}/send").status_code == 403
    other = Api().register("other@example.com", "Other")
    org = other.post("/organizations", json={"name": "Other Org"}).json()
    other.post("/applications", json={"organization_id": org["id"], "name": "Theirs"})
    assert other.get(f"{a.v}/campaigns/{c['id']}").status_code in (403, 404)
    assert other.get(f"{a.v}/audio").status_code in (403, 404)


# ------------------------------------------------------------------ first-send guidance (UX fixes)

def test_calling_window_and_currency_follow_the_app_market(owner, monkeypatch):
    monkeypatch.setattr(settings, "VOICE_LIVE_COUNTRIES", ["US", "IN"])  # India on: DLT is checked
    assert rules.DEFAULT_WINDOW[1] == "21:00" and rules.window_for("IN") == ("09:00", "21:00")
    assert rules.window_for("US") == ("08:00", "21:00")
    make_pro(owner.org["id"])  # two more applications than Starter allows
    for country, window, currency in (("IN", ["09:00", "21:00"], "INR"), ("US", ["08:00", "21:00"], "USD")):
        app = owner.post("/applications", json={"organization_id": owner.org["id"], "name": f"Voice {country}",
                                                 "default_country": country,
                                                 "timezone": "Asia/Kolkata" if country == "IN" else
                                                 "America/New_York"}).json()
        v = f"/apps/{app['id']}/voice"
        c = owner.post(f"{v}/campaigns", json={"name": "First calls"}).json()
        rd = owner.get(f"{v}/campaigns/{c['id']}/readiness").json()
        assert rd["country"] == country and "caller_chosen" not in rd
        assert list(rd["window"]) == window and rd["cost"]["currency"] == currency
        hours = rd["calling_hours"]["window"]
        # Default quiet hours match the market's legal window, so review, setup and settings agree.
        assert [hours["start"], hours["end"]] == window and "narrowed" not in hours["reason"]
        assert ("India" if country == "IN" else "United States") in hours["reason"]
        # Stricter quiet hours narrow the window, and the reason says so.
        owner.patch(f"/applications/{app['id']}/settings", json={"quiet_hours_start": "20:00",
                                                                  "quiet_hours_end": "10:00"})
        hours = owner.get(f"{v}/campaigns/{c['id']}/readiness").json()["calling_hours"]["window"]
        assert (hours["start"], hours["end"]) == ("10:00", "20:00") and "narrowed by your quiet hours" in hours["reason"]
        checks = {ch["key"]: ch for ch in rd["checks"]}
        assert "caller" not in checks and checks["calling"]["ok"]
        if country == "IN":
            assert checks["registration"]["action_url"] == f"/apps/{app['id']}/voice/registration"
            assert "category" not in checks
        else:
            assert "registration" not in checks


def test_calls_waiting_for_the_calling_window(india, monkeypatch):
    a = india
    c = ready_india(a)
    rd = a.get(f"{a.v}/campaigns/{c['id']}/readiness").json()
    assert rd["calling_hours"]["waiting"] == 0
    # Close the legal window around now: everyone reachable would wait.
    from zoneinfo import ZoneInfo

    now = datetime.now(ZoneInfo("Asia/Kolkata"))
    start = (now + timedelta(hours=1)).strftime("%H:%M")
    end = (now + timedelta(hours=2)).strftime("%H:%M")
    monkeypatch.setattr(rules, "LEGAL_WINDOW", {"IN": (start, end), "US": (start, end)})
    rd = a.get(f"{a.v}/campaigns/{c['id']}/readiness").json()
    assert rd["calling_hours"]["waiting"] == 5 and rd["calling_hours"]["next_window_at"]
    ids = a.get(f"{a.v}/campaigns/{c['id']}/recipients/ids").json()
    assert ids["total"] == 0  # nothing called yet
