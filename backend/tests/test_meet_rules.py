"""Lead Orbit Meet settings and clinic rules: recording on or off, the line shown to guests (a doctor's registration),
US clinics without recording or AI notes (no HIPAA agreement), and clinic notes labelled a draft for the doctor."""
from sqlalchemy import select

from app.core.database import SessionLocal
from app.models import Application, Organization
from app.models.meetings import Meeting
from app.models.onboarding import ApplicationOnboarding
from app.services.meetings import rooms
from tests.test_meetings import _booked, _meeting_for, _recorded_meeting, mt  # noqa: F401


def _clinic(a, country: str) -> None:
    with SessionLocal() as db:
        app = db.get(Application, a.app_id)
        ob = db.scalar(select(ApplicationOnboarding).where(ApplicationOnboarding.application_id == a.app_id))
        if ob is None:
            ob = ApplicationOnboarding(organization_id=app.organization_id, application_id=a.app_id, applied={})
            db.add(ob)
        ob.industry = "clinic"
        db.get(Organization, app.organization_id).country = country
        app.default_country = country
        db.commit()


def test_settings_show_the_registration_to_guests_and_can_turn_recording_off(mt):  # noqa: F811
    a = mt
    s = a.get(f"{a.m}/settings").json()
    assert s == {"recording": True, "recording_locked": False, "recording_needs_pro": False, "clinic": False,
                 "draft_notes": False, "registration": None}
    r = a.patch(f"{a.m}/settings", json={"registration": "  Dr. Asha Rao · KMC Reg. No. 54321  "})
    assert r.status_code == 200 and r.json()["registration"] == "Dr. Asha Rao · KMC Reg. No. 54321"

    _, bid = _booked(a)
    m = _meeting_for(bid)
    info = a.client.get(f"/api/v1/public/meet/{m.token}").json()
    assert info["registration"] == "Dr. Asha Rao · KMC Reg. No. 54321"
    host = a.post(f"{a.m}/{m.id}/join", json={}).json()
    guest = a.client.post(f"/api/v1/public/meet/{m.token}/join", json={"name": "Ravi"}).json()
    assert host["can_record"] is True and guest["can_record"] is False
    assert host["business"] and guest["registration"] == info["registration"]

    assert a.patch(f"{a.m}/settings", json={"recording": False}).json()["recording"] is False
    assert a.post(f"{a.m}/{m.id}/join", json={}).json()["can_record"] is False
    with SessionLocal() as db:  # the host asking to record is ignored
        assert rooms.set_recording(db, host["participant_id"], True, [host["participant_id"]]) is None
        assert db.get(Meeting, m.id).recording == "off"


def test_us_clinics_have_no_recording_or_ai_notes(mt):  # noqa: F811
    a = mt
    m, _ = _recorded_meeting(a)
    _clinic(a, "US")
    s = a.get(f"{a.m}/settings").json()
    assert s["recording"] is False and s["recording_locked"] is True and s["clinic"] is True
    r = a.patch(f"{a.m}/settings", json={"recording": True})
    assert r.status_code == 422 and r.json()["error"]["code"] == "RECORDING_NOT_ALLOWED"
    r = a.post(f"{a.m}/{m.id}/notes")
    assert r.status_code == 409 and r.json()["error"]["code"] == "NOTES_NOT_ALLOWED"


def test_clinic_notes_are_a_draft_for_the_doctor(mt, monkeypatch):  # noqa: F811
    from decimal import Decimal

    import httpx

    from app.core.config import settings
    from app.services.ai_team import llm
    from app.services.billing import wallet as wl
    from app.services.meetings import notes
    from app.utils.time import utcnow

    a = mt
    m, _ = _recorded_meeting(a)
    _clinic(a, "IN")
    assert a.get(f"{a.m}/settings").json()["draft_notes"] is True
    seen = {}

    def fake_structured(instructions, user_text, name, schema, **kw):
        seen["system"] = instructions
        return ({"summary": "Follow-up for knee pain.", "key_points": [], "action_items": [],
                 "follow_up_email": {"subject": "", "body": ""}, "next_step": "", "sentiment": "neutral"},
                llm.Turn(text="{}", input_tokens=100, output_tokens=50, model="openai/gpt-6-luna"))

    monkeypatch.setattr(settings, "OPENROUTER_API_KEY", "k")
    monkeypatch.setattr(notes, "transport",
                        httpx.MockTransport(lambda request: httpx.Response(200, json={"text": "My knee hurts."})))
    monkeypatch.setattr(llm, "structured", fake_structured)
    with SessionLocal() as db:
        w = wl.get_wallet(db, a.org["id"])
        wl.post(db, w, "adjustment", Decimal("500"), description="Test", idempotency_key=f"t:{utcnow().timestamp()}")
        db.commit()
    r = a.post(f"{a.m}/{m.id}/notes")
    assert r.status_code == 200, r.text
    got = a.get(f"{a.m}/{m.id}").json()
    assert got["notes_status"] == "ready" and got["notes_draft"] is True
    assert "never give medical advice" in seen["system"]
