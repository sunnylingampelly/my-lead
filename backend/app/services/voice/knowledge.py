"""Knowledge for AI calling agents that use a chatbot's training (web pages, files, FAQs).

Calls need short prompts so replies start quickly. Small training goes whole into the agent's (cached) prompt
once per call. Larger training is searched on every turn: what the person just said (with the agent's previous
line for context, since replies like "how much is it?" mean little alone) finds the best few passages through
the chatbot's hybrid keyword + meaning search, and only those are added to that turn."""
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.chat import ChatBot
from app.services.chat import knowledge

TURN_PASSAGES = 4
FAQ_INLINE_CAP = 8_000


def linked(db: Session, agent: dict, application_id: str | None = None) -> tuple[str, str | None]:
    """(training text for the call prompt, the bot to search on each turn, or None when nothing needs searching)."""
    bot_id = agent.get("knowledge_bot_id")
    app_id = application_id or agent.get("application_id")
    bot = db.get(ChatBot, bot_id) if bot_id else None
    if bot is None or (app_id and bot.application_id != app_id):
        return "", None
    rows = knowledge.sources(db, bot.id, ready_only=True)
    if sum(s.char_count for s in rows) <= settings.VOICE_KNOWLEDGE_INLINE_CHARS:
        return knowledge._format(rows), None
    faqs, size = [], 0
    for s in rows:
        if s.kind == "faq" and size + s.char_count <= FAQ_INLINE_CAP:
            faqs.append(s)
            size += s.char_count
    return knowledge._format(faqs), bot.id


def turn_query(messages: list[dict]) -> str:
    """The search text for the latest turn: the person's words, plus the agent's last line when they are short."""
    said = [(m.get("role"), (m.get("content") or m.get("text") or "").strip()) for m in messages]
    users = [t for r, t in said if r == "user" and t]
    if not users:
        return ""
    last = users[-1]
    if len(last.split()) < 8:
        prior = next((t for r, t in reversed(said[:-1]) if r == "assistant" and t), "")
        if prior:
            last = f"{prior[-200:]}\n{last}"
    return last


def passages(db: Session, bot_id: str, query: str, k: int = TURN_PASSAGES) -> list[dict]:
    bot = db.get(ChatBot, bot_id)
    if bot is None or not query.strip():
        return []
    return knowledge.retrieve(db, bot, query, k=k, exclude_faq=False)


def prepare(db: Session, agent: dict, messages: list[dict], application_id: str | None = None) -> dict:
    """The agent with its linked training for one reply (browser test chat and simulated calls)."""
    text, search_bot = linked(db, agent, application_id)
    if not text and not search_bot:
        return agent
    out = {**agent, "linked_knowledge": text}
    if search_bot:
        out["retrieved"] = passages(db, search_bot, turn_query(messages))
    return out
