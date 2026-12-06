"""Chatbot billing: each AI reply is charged from the wallet right away, once per message (idempotent).

* Price: settings.CHAT_AI_PRICING by the application's default country, converted to the wallet currency and
  multiplied by the plan's usage multiplier (Pro: 20% off).
* Before generating a reply we check the wallet can pay for it. If it can't, the bot stops answering with AI
  and offers the lead form / a human instead; owners are told at most once a day per bot.
* Human live chat and simulated replies (no OPENROUTER_API_KEY) are free.
* Optional monthly spend cap per bot (wallet currency, calendar month in UTC): once this month's AI reply
  charges for the bot reach it, the bot behaves as if the wallet were empty (lead form / a human instead of AI)
  until the month ends or the cap is raised. Owners and admins are told once per month (chat_spend_cap).
"""
from datetime import datetime, timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models import Application, OrganizationMember
from app.models.billing import WalletTransaction
from app.models.chat import ChatBot, ChatConversation, ChatMessage
from app.services.billing import plans
from app.services.billing import wallet as wl
from app.utils.time import utcnow


def price_row(country: str | None) -> dict:
    return settings.CHAT_AI_PRICING.get((country or "").upper()) or settings.CHAT_AI_PRICING["default"]


def reply_price(db: Session, bot: ChatBot, wallet=None) -> tuple[Decimal, dict]:
    """(price of one AI reply in the wallet currency after the plan discount, the list price row)."""
    app = db.get(Application, bot.application_id)
    row = price_row(app.default_country if app else None)
    w = wallet or wl.get_wallet(db, bot.organization_id)
    amount = wl.dec(wl.convert(row["per_reply"], row["currency"], w.currency) * plans.usage_multiplier(
        db, bot.organization_id))
    return amount, row


def can_afford(db: Session, bot: ChatBot) -> bool:
    w = wl.get_wallet(db, bot.organization_id)
    amount, _ = reply_price(db, bot, w)
    return wl.available(db, w) >= amount


def charge_reply(db: Session, bot: ChatBot, conversation_id: str, message_id: str):
    """Debit one AI reply. Returns the ledger entry, or None if this message was already charged."""
    w = wl.get_wallet(db, bot.organization_id)
    amount, row = reply_price(db, bot, w)
    if amount <= 0:
        return None
    return wl.post(db, w, "usage", -amount, description=f"AI chat reply · {bot.name}"[:255],
                   idempotency_key=f"chat:{message_id}", application_id=bot.application_id, channel="chat",
                   reference_type="chat_message", reference_id=message_id,
                   meta={"units": 1, "original_amount": row["per_reply"], "original_currency": row["currency"],
                         "bot_id": bot.id, "conversation_id": conversation_id})


def notify_paused(db: Session, bot: ChatBot) -> bool:
    """Tell owners and admins (once a day per bot) that AI replies are paused until the wallet is topped up."""
    now = utcnow()
    if bot.wallet_paused_notified_at and bot.wallet_paused_notified_at > now - timedelta(days=1):
        return False
    from app.services.notification_service import notify

    bot.wallet_paused_notified_at = now
    for uid in db.scalars(select(OrganizationMember.user_id).where(
            OrganizationMember.organization_id == bot.organization_id,
            OrganizationMember.role_key.in_(("owner", "admin")))):
        notify(db, uid, type_="chat_wallet_empty", level="warning",
               title=f"Chatbot “{bot.name}” paused its AI replies"[:160],
               body="Your wallet is empty, so visitors are offered the contact form and live chat instead of AI "
                    "answers. Add credit to turn AI replies back on.",
               link=f"/orgs/{bot.organization_id}/billing", organization_id=bot.organization_id,
               application_id=bot.application_id)
    return True


# ------------------------------------------------------------------ monthly spend cap


def month_start(now: datetime | None = None) -> datetime:
    now = now or utcnow()
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def month_spend(db: Session, bot: ChatBot) -> Decimal:
    """What this bot's AI replies cost this calendar month (UTC), in the wallet currency (refunds net off)."""
    total = db.scalar(
        select(func.coalesce(func.sum(WalletTransaction.amount), 0))
        .join(ChatMessage, ChatMessage.id == WalletTransaction.reference_id)
        .join(ChatConversation, ChatConversation.id == ChatMessage.conversation_id)
        .where(WalletTransaction.organization_id == bot.organization_id,
               WalletTransaction.reference_type == "chat_message", ChatConversation.bot_id == bot.id,
               WalletTransaction.created_at >= month_start()))
    return wl.dec(-Decimal(str(total or 0)))


def cap_reached(db: Session, bot: ChatBot) -> bool:
    if bot.monthly_spend_cap is None:
        return False
    return month_spend(db, bot) >= wl.dec(bot.monthly_spend_cap)


def spend_out(db: Session, bot: ChatBot) -> dict:
    w = wl.get_wallet(db, bot.organization_id)
    cap = bot.monthly_spend_cap
    spent = month_spend(db, bot)
    return {"currency": w.currency, "spent_this_month": float(spent),
            "monthly_spend_cap": float(cap) if cap is not None else None,
            "cap_reached": cap is not None and spent >= wl.dec(cap)}


def notify_cap_reached(db: Session, bot: ChatBot) -> bool:
    """Tell owners and admins, once per calendar month per bot, that the bot hit its spend cap."""
    if bot.spend_cap_notified_at and bot.spend_cap_notified_at >= month_start():
        return False
    from app.services.notification_service import notify

    bot.spend_cap_notified_at = utcnow()
    w = wl.get_wallet(db, bot.organization_id)
    cap = f"{w.currency} {wl.dec(bot.monthly_spend_cap or 0):,.2f}"
    for uid in db.scalars(select(OrganizationMember.user_id).where(
            OrganizationMember.organization_id == bot.organization_id,
            OrganizationMember.role_key.in_(("owner", "admin")))):
        notify(db, uid, type_="chat_spend_cap", level="warning",
               title=f"Chatbot “{bot.name}” reached its monthly spend cap"[:160],
               body=f"AI replies from this chatbot cost {cap} this month, its monthly cap, so visitors are offered "
                    "the contact form and live chat instead of AI answers until next month. Raise or remove the "
                    "cap in the chatbot's settings to turn AI replies back on.",
               link=f"/apps/{bot.application_id}/chat/bots/{bot.id}", organization_id=bot.organization_id,
               application_id=bot.application_id)
    return True
