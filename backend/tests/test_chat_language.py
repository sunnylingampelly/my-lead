"""Chatbot reply language: the per-bot setting reaches the system prompt (auto, fixed languages, Hinglish), covers
the AI's fallback and hand-off replies, and knowledge retrieval still works for questions in another language."""
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app.core.config import settings
from app.core.database import SessionLocal
from app.models.chat import ChatBot
from app.services.chat import ai, knowledge
from tests.test_chat import Visitor, chat, new_bot  # noqa: F401 - the `chat` fixture

BOT = {"id": "b1", "name": "Asha", "business_name": "Acme Solar", "instructions": "Be brief.", "fallback": "human"}


def prompt(language: str | None) -> str:
    return ai.instructions_text(ai.system_blocks({**BOT, "language": language}, "Panels: 25 year warranty.", None,
                                                 {"now": "Monday"}))


def test_auto_mode_replies_in_the_visitors_language():
    for lang in (None, "auto"):
        text = prompt(lang)
        assert "Reply in the language the visitor writes in" in text
        assert "Hinglish" in text  # Hindi typed in Latin letters gets a Hinglish reply
        assert "including when you can't answer, hand the chat to the team" in text


@pytest.mark.parametrize("code,name", [("en", "English"), ("hi", "Hindi"), ("ta", "Tamil"), ("te", "Telugu"),
                                       ("kn", "Kannada"), ("ml", "Malayalam"), ("mr", "Marathi"),
                                       ("bn", "Bengali"), ("gu", "Gujarati"), ("pa", "Punjabi")])
def test_fixed_language_is_in_the_prompt_for_every_reply(code, name):
    text = prompt(code)
    assert f"Always reply in {name}, whatever language the visitor writes in." in text
    assert "Reply in the language the visitor writes in" not in text
    # Fallback / hand-off replies are written by the model too, so the rule names them explicitly.
    assert "including when you can't answer, hand the chat to the team or ask for contact details" in text
    # The knowledge may be in English: facts are carried over without changing prices or links.
    assert "without changing names, prices, links or numbers" in text
    # The stable, cacheable prefix keeps the language rule (it is per bot, not per turn).
    assert text.index("Always reply in") < text.index("<knowledge>")


def test_hinglish_means_latin_script_hindi():
    text = prompt("hinglish")
    assert "Always reply in Hinglish" in text and "Latin (English) letters" in text
    assert "Never use Devanagari" in text


def test_bot_settings_accept_the_reply_languages(chat):  # noqa: F811
    bot = new_bot(chat, live=False)
    for code in ("hinglish", "kn", "pa", "auto"):
        r = chat.patch(f"{chat.c}/bots/{bot['id']}", json={"language": code})
        assert r.status_code == 200, r.text
        assert r.json()["language"] == code
    assert chat.patch(f"{chat.c}/bots/{bot['id']}", json={"language": "klingon"}).status_code == 422


def test_reply_uses_the_bots_language_in_the_live_request(chat, monkeypatch):  # noqa: F811
    import openai

    calls: list[dict] = []

    class FakeClient:
        def __init__(self, **kw):
            self.responses = SimpleNamespace(create=self._create)

        def _create(self, **kw):
            calls.append(kw)
            done = SimpleNamespace(status="completed", incomplete_details=None,
                                   output=[{"type": "message", "content": [{"type": "output_text", "text": "Haan!"}]}],
                                   usage=SimpleNamespace(input_tokens=10, output_tokens=2, input_tokens_details=None))
            return iter([SimpleNamespace(type="response.output_text.delta", delta="Haan!"),
                         SimpleNamespace(type="response.completed", response=done)])

    monkeypatch.setattr(settings, "OPENROUTER_API_KEY", "test-key")
    monkeypatch.setattr(openai, "OpenAI", FakeClient)
    bot = new_bot(chat)
    chat.patch(f"{chat.c}/bots/{bot['id']}", json={"language": "hinglish"})
    v = Visitor(bot["public_key"])
    v.hello()
    v.start()
    assert v.say("Kya aap Sunday ko open ho?").json()["messages"][-1]["body"] == "Haan!"
    assert "Always reply in Hinglish" in calls[-1]["instructions"]


def test_mostly_non_latin_detection():
    assert ai.mostly_non_latin("वारंटी कितने साल की है?")
    assert ai.mostly_non_latin("வாரண்டி எவ்வளவு?")
    assert not ai.mostly_non_latin("warranty kitne saal ki hai?")
    assert not ai.mostly_non_latin("123 ?")


def test_search_query_is_offline_without_a_key():
    assert ai.search_query("वारंटी कितने साल की है?") is None


def test_search_query_translates_with_the_model(monkeypatch):
    import openai

    seen: list[dict] = []

    class FakeClient:
        def __init__(self, **kw):
            self.responses = SimpleNamespace(create=self._create)

        def _create(self, **kw):
            seen.append(kw)
            return SimpleNamespace(output_text="  how many years warranty  ")

    monkeypatch.setattr(settings, "OPENROUTER_API_KEY", "test-key")
    monkeypatch.setattr(openai, "OpenAI", FakeClient)
    assert ai.search_query("वारंटी कितने साल की है?") == "how many years warranty"
    assert seen[0]["store"] is False and "search query" in seen[0]["instructions"]
    assert seen[0]["input"] == [{"role": "user", "content": "वारंटी कितने साल की है?"}]


def test_retrieval_translates_questions_in_another_language(chat, monkeypatch):  # noqa: F811
    monkeypatch.setattr(settings, "CHAT_KNOWLEDGE_INLINE_CHARS", 3000)
    bot = new_bot(chat, live=False)
    topics = ["Shipping takes three to five business days across India. Express delivery costs extra.",
              "Our refund policy: return any unused item within 30 days for a full refund to the original card.",
              "Warranty: every inverter is covered for ten years against manufacturing defects.",
              "Showroom hours are ten to seven, Monday to Saturday, at MG Road in Bengaluru."]
    body = "\n\n".join(f"{t} " + ("Filler sentence about the company history and values. " * 12) for t in topics * 2)
    assert chat.post(f"{chat.c}/bots/{bot['id']}/sources",
                     json={"kind": "text", "title": "Handbook", "content": body}).status_code == 201
    asked: list[str] = []

    def fake_query(q):
        asked.append(q)
        return "inverter warranty years"

    monkeypatch.setattr(ai, "search_query", fake_query)
    with SessionLocal() as db:
        b = db.scalar(select(ChatBot).where(ChatBot.id == bot["id"]))
        hindi = "इन्वर्टर की वारंटी कितने साल की है?"
        assert knowledge.retrieve(db, b, hindi) == []  # keyword search alone finds nothing
        found = knowledge.retrieve_any_language(db, b, hindi)
        assert found and "warranty" in found[0]["content"].lower() and asked == [hindi]
        # Hinglish (Latin letters) with no keyword hit is translated too.
        found = knowledge.retrieve_any_language(db, b, "zzkya qqwaranti")
        assert found and "warranty" in found[0]["content"].lower() and len(asked) == 2
        # English questions that already match don't spend a model call.
        found = knowledge.retrieve_any_language(db, b, "What is the refund policy?")
        assert found and "refund" in found[0]["content"].lower() and len(asked) == 2
