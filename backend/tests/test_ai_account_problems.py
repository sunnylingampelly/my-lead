"""When the platform's own OpenRouter account is the problem (402: no credits, 401: bad or expired key), customers see
a plain message instead of a raw error, and the platform admins get an ops alert. Nothing here reaches the network."""
import httpx
import openai
import pytest

from app.services import ai_client
from app.services.ai_team import llm
from app.services.ops import alerts
from tests.test_meetings import mt  # noqa: F401 - fixture


def _api_error(code: int) -> openai.APIStatusError:
    req = httpx.Request("POST", "https://openrouter.ai/api/v1/responses")
    return openai.APIStatusError("boom", response=httpx.Response(code, request=req), body=None)


@pytest.fixture
def sent(monkeypatch):
    out: list[str] = []
    monkeypatch.setattr(alerts, "alert", lambda key, title, detail, **kw: out.append(key) or True)
    return out


class _Failing:
    def __init__(self, exc):
        self.responses = self
        self.exc = exc

    def create(self, **kw):
        raise self.exc


@pytest.mark.parametrize(("code", "key"), [(402, "openrouter_credits"), (401, "openrouter_key")])
def test_account_problems_alert_admins_and_read_plainly(monkeypatch, sent, code, key):
    monkeypatch.setattr(llm, "_client_override", _Failing(_api_error(code)))
    with pytest.raises(llm.LlmError) as err:
        llm.complete("Be brief.", [{"role": "user", "content": "hi"}])
    assert str(err.value) == ai_client.ACCOUNT_MESSAGE and sent == [key]
    with pytest.raises(llm.LlmError) as err:
        llm.structured("Be brief.", "hi", "x", {"type": "object"})
    assert str(err.value) == ai_client.ACCOUNT_MESSAGE


def test_other_errors_keep_the_usual_message(monkeypatch, sent):
    monkeypatch.setattr(llm, "_client_override", _Failing(_api_error(500)))
    with pytest.raises(llm.LlmError) as err:
        llm.complete("Be brief.", [{"role": "user", "content": "hi"}])
    assert "unavailable right now" in str(err.value) and sent == []


def test_meeting_notes_say_the_ai_is_paused_on_a_402(mt, monkeypatch, sent):  # noqa: F811
    from app.core.config import settings
    from app.core.database import SessionLocal
    from app.models.meetings import Meeting
    from app.services.meetings import notes
    from tests.test_meetings import _recorded_meeting

    m, _ = _recorded_meeting(mt)
    monkeypatch.setattr(settings, "OPENROUTER_API_KEY", "k")
    monkeypatch.setattr(notes, "transport", httpx.MockTransport(lambda r: httpx.Response(402, json={})))
    with SessionLocal() as db:
        db.get(Meeting, m.id).notes_status = "queued"
        db.commit()
        assert notes.process(db, m.id) == "failed"
        assert db.get(Meeting, m.id).notes_error == ai_client.ACCOUNT_MESSAGE
    assert sent == ["openrouter_credits"]
