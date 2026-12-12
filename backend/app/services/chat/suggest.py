"""AI-suggested replies for people answering website chats (Chat > Inbox > "Suggest reply").

The draft is written from the same knowledge and instructions the bot answers with, for the visitor's latest
message, and lands in the agent's reply box: the agent reads and edits it, then sends it themselves (the AI never
sends on its own). Each suggestion is charged from the wallet like a bot reply (Lead Orbit's own website assistant
isn't charged); without OPENROUTER_API_KEY a free, labelled simulation answers from the knowledge."""
import secrets

from sqlalchemy.orm import Session

from app.core.errors import ValidationFailed
from app.core.logging import get_logger
from app.core.permissions import Perm
from app.models.chat import ChatBot, ChatVisitor
from app.services import ai_client as oai
from app.services.billing import plans
from app.services.billing import wallet as wl
from app.services.chat import ai, billing, inbox, knowledge
from app.services.chat.bots import snapshot
from app.services.chat.conversations import _context, _history

log = get_logger(__name__)

AGENT_RULES = """You are drafting the next reply for a person on the team who is answering this chat. They will read \
and edit your draft before sending it, so write only the reply itself: in the visitor's language, friendly, short \
(1 to 4 sentences), and grounded in the knowledge. If the knowledge doesn't answer it, write a brief holding reply \
that asks one clarifying question or says the team will check. Never add markers such as [HANDOFF] or \
[UNANSWERED], and never invent prices, dates or promises."""


def suggest(db: Session, ctx, conv_id: str) -> dict:
    ctx.require(Perm.CHAT_REPLY)
    inbox.require_agent(db, ctx)
    conv = inbox._conv_row(db, ctx, conv_id)
    bot = db.get(ChatBot, conv.bot_id)
    history = _history(db, conv)
    question = next((m["body"] for m in reversed(history) if m["role"] == "visitor"), "")
    if not question.strip():
        raise ValidationFailed("There's no message from the visitor to answer yet", code="NO_QUESTION")
    visitor = db.get(ChatVisitor, conv.visitor_id) if conv.visitor_id else None
    knowledge_text, need_retrieval = knowledge.inline_knowledge(db, bot)
    retrieved = knowledge.retrieve_any_language(db, bot, question) if need_retrieval else None
    if not ai.configured():
        kb = knowledge.simulated_kb(db, bot, question)
        text, _ = ai.clean(ai.simulated_reply(snapshot(db, bot), history, kb))
        return {"text": text, "simulated": True}
    if not billing.can_afford(db, bot):
        raise ValidationFailed("Your wallet is too low for AI suggestions. Top up to use them.", code="NO_CREDIT")
    req = ai.request(snapshot(db, bot), history, knowledge_text, retrieved, _context(db, bot, conv, visitor))
    req["instructions"] = f"{req['instructions']}\n\n{AGENT_RULES}"
    req["max_output_tokens"] = 400
    try:
        resp = oai.client(timeout=30.0, max_retries=1).responses.create(**req)
    except Exception as exc:  # noqa: BLE001 - network, auth and API errors read the same to the agent
        if oai.report_account_problem(exc):
            raise ValidationFailed(oai.ACCOUNT_MESSAGE, code="AI_UNAVAILABLE") from exc
        log.warning("chat_suggest_failed", error=type(exc).__name__)
        raise ValidationFailed("The AI couldn't draft a reply right now. Please try again.",
                               code="AI_UNAVAILABLE") from exc
    text, _ = ai.clean(getattr(resp, "output_text", "") or "")
    if not text:
        raise ValidationFailed("The AI couldn't draft a reply for this one. Please write it yourself.",
                               code="AI_EMPTY")
    _charge(db, bot, conv.id, oai.usage(resp))
    return {"text": text, "simulated": False}


def _charge(db: Session, bot: ChatBot, conv_id: str, usage: dict | None) -> None:
    if plans.is_platform(db, bot.organization_id):
        return
    w = wl.get_wallet(db, bot.organization_id)
    amount, _, cost = billing.reply_price(db, bot, w, usage)
    if amount > 0:
        wl.post(db, w, "usage", -amount, description=f"AI reply suggestion · {bot.name}"[:255],
                idempotency_key=f"chat-suggest:{secrets.token_hex(12)}", application_id=bot.application_id,
                channel="chat", reference_type="chat_conversation", reference_id=conv_id,
                meta={"cost_usd": float(cost), "bot_id": bot.id, "suggestion": True})
