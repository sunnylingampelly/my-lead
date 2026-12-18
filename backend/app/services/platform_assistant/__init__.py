"""Lead Orbit's own website assistant: the chatbot on leadorbit.si, trained and run from the platform admin console.

It reuses the customer chatbot engine (services/chat: knowledge, hybrid retrieval, streaming answers, lead capture,
hand-off, inbox, unanswered questions) inside an internal workspace:

* The internal workspace is an organization flagged `is_platform` ("Lead Orbit (website)") with one application
  ("Website"). It is created the first time a super admin opens Platform admin > Website assistant, and every super
  admin who opens it becomes an owner, so they can also see its leads and chats in the normal app.
* It has Pro features with no plan fee, and its AI replies are not charged to a wallet (plans.is_platform,
  chat/billing.py). The model cost is kept on each reply so the console can show what the assistant costs.
* Built-in knowledge, kept current automatically (`sync_knowledge`, on every console visit and daily):
  - one source per product from knowledge/products.md (exported from the marketing site's product pages by
    frontend/scripts/export-assistant-knowledge.mjs), and the home page FAQ;
  - "Plans and prices", generated live from the billing code (plans, fees, limits, Pro-only features, pay-as-you-go
    rates per currency), so answers follow every price change.
  Staff add their own FAQs, text, files and links next to these, like any chatbot.
* The marketing site asks GET /public/site-assistant for the install details and loads the widget when it's live."""
import hashlib
import re
from datetime import timedelta
from pathlib import Path

from fastapi import Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.logging import get_logger
from app.core.permissions import Role
from app.models import Application, Organization, OrganizationMember, User
from app.models.chat import ChatBot, ChatConversation, ChatKnowledgeSource, ChatMessage
from app.utils.time import utcnow

log = get_logger(__name__)

ORG_NAME = "Lead Orbit (website)"
APP_NAME = "Website"
BOT_NAME = "Lead Orbit assistant"
KNOWLEDGE_DIR = Path(__file__).with_name("knowledge")
SITE_DOMAINS = ["leadorbit.si", "www.leadorbit.si"]

INSTRUCTIONS = """You are Lead Orbit's assistant on leadorbit.si. Visitors are business owners, marketers and sales \
teams (mostly in India, also the UAE and elsewhere) deciding whether Lead Orbit fits them.

Goal: help them understand what Lead Orbit does, find the right plan, and get started, or connect them with our team.

How to answer:
- Answer only from the knowledge. Never invent features, integrations, prices, discounts, dates or promises. If \
something isn't covered, say so honestly and offer to connect them with our team.
- Prices: use only the "Plans and prices" knowledge, in the visitor's currency (INR for India, AED for the UAE, \
USD otherwise). Say when GST applies if the knowledge says so. Never quote a price that isn't in the knowledge.
- Plan advice: when someone asks which plan fits, ask at most two short questions (team size, and which channels \
they'll use: email, AI calls, chat, cold outreach), then recommend Starter or Pro with the reason, using the limits \
and Pro-only features in the knowledge. Pro also takes 20% off usage except calls; it pays for itself when their \
monthly usage (not counting calls) is above the break-even figure in the knowledge.
- Keep answers short: 2 to 5 sentences or a few bullets. Use the visitor's language.
- Point to the right next step: create a free account at /register (Starter is free, and a new workspace runs in \
simulation mode so they can try everything without sending anything real), see /pricing, or talk to our team.
- Sales: if they ask for a demo, custom volumes, an agency or enterprise setup, or seem ready to buy, ask for their \
name, work email, company and what they want to do, so our team can follow up.
- Existing customers with a problem in their account: tell them to use Help > Contact support inside the app.
- Don't discuss competitors in detail, legal advice, or topics unrelated to Lead Orbit."""

WELCOME = ("Hi! I'm Lead Orbit's assistant. Ask me anything about lead forms, CRM, email, AI calls, chat, pricing or "
           "which plan fits your team.")
QUICK_REPLIES = ["What does Lead Orbit do?", "How much does it cost?", "Which plan is right for me?",
                 "Talk to sales"]
# The welcome popup and launcher it starts with (staff can change both under Widget and Behaviour).
PROACTIVE = {"enabled": True, "delay_seconds": 6, "paths": [],
             "message": "Hi there! 👋 Want a quick tour of Lead Orbit, or help picking the right plan?"}
LAUNCHER = {"launcher_icon": "sparkles", "launcher_text": "Ask AI", "subtitle": "AI assistant · replies instantly"}


def avatar_url() -> str | None:
    """The Lead Orbit app icon, shown as the assistant's face (only over https, which the widget requires)."""
    base = (settings.FRONTEND_URL or "").rstrip("/")
    return f"{base}/icons/icon-192.png" if base.startswith("https://") else None


# ------------------------------------------------------------------ the internal workspace


def house(db: Session) -> Organization | None:
    return db.scalar(select(Organization).where(Organization.is_platform.is_(True),
                                                Organization.deleted_at.is_(None)).limit(1))


def _domains() -> list[str]:
    from urllib.parse import urlparse

    hosts = list(SITE_DOMAINS)
    front = urlparse(settings.FRONTEND_URL or "").hostname
    if front and front not in hosts:
        hosts.append(front)
    return hosts


def ensure(db: Session, staff: User) -> tuple[Organization, Application, ChatBot]:
    """The internal workspace, its application and the assistant, creating what's missing. `staff` (a super admin)
    becomes an owner of the workspace."""
    from app.schemas.application import ApplicationCreate
    from app.schemas.chat import BotCreate
    from app.services import application_service
    from app.services.chat import bots
    from app.services.crm.common import ensure_defaults, system_ctx
    from app.services.organization_service import _unique_org_slug
    from app.services.tenancy import resolve_app_context, resolve_org_context

    org = house(db)
    if org is None:
        org = Organization(name=ORG_NAME, slug=_unique_org_slug(db, "lead-orbit-website"), country="IN",
                           is_platform=True, created_by_id=staff.id)
        db.add(org)
        db.flush()
    if db.scalar(select(OrganizationMember.id).where(OrganizationMember.organization_id == org.id,
                                                     OrganizationMember.user_id == staff.id)) is None:
        db.add(OrganizationMember(organization_id=org.id, user_id=staff.id, role_key=Role.OWNER.value))
        db.flush()
    app = db.scalar(select(Application).where(Application.organization_id == org.id,
                                              Application.deleted_at.is_(None)).order_by(Application.created_at))
    if app is None:
        ctx = resolve_org_context(db, staff, org.id)
        app = application_service.create_application(db, ctx, ApplicationCreate(
            organization_id=org.id, name=APP_NAME, timezone="Asia/Kolkata", default_country="IN"))
        db.flush()
        ensure_defaults(db, system_ctx(db, org.id, app.id))  # a sales pipeline for the leads it captures
    bot = db.scalar(select(ChatBot).where(ChatBot.application_id == app.id).order_by(ChatBot.created_at))
    if bot is None:
        actx = resolve_app_context(db, staff, app.id)
        bot = bots.create_bot(db, actx, BotCreate(name=BOT_NAME, website=SITE_DOMAINS[0]))
        bot.instructions, bot.welcome_message, bot.quick_replies = INSTRUCTIONS, WELCOME, list(QUICK_REPLIES)
        bot.allowed_domains = _domains()
        bot.appearance = {**(bot.appearance or {}), "title": "Lead Orbit", **LAUNCHER}
        bot.proactive = dict(PROACTIVE)
        bot.avatar_url = avatar_url()
        bot.lead_capture = {**(bot.lead_capture or {}), "mode": "when_needed",
                            "prompt": "Share your details and our team will get back to you, usually the same day."}
        db.flush()
    return org, app, bot


# ------------------------------------------------------------------ built-in knowledge


def _sections() -> list[tuple[str, str, str]]:
    """(key, title, text) per product, and the FAQ, from knowledge/*.md."""
    out = []
    for path in sorted(KNOWLEDGE_DIR.glob("*.md")):
        text = path.read_text(encoding="utf-8")
        for block in re.split(r"(?m)^## ", text)[1:]:
            title, _, body = block.partition("\n")
            title = title.strip()
            key = f"{path.stem}:{re.sub(r'[^a-z0-9]+', '-', title.lower()).strip('-')}"
            out.append((key, f"Lead Orbit · {title}", f"{title}\n\n{body.strip()}"))
    return out


def _money(v, cur: str) -> str:
    sym = {"INR": "₹", "USD": "$", "AED": "AED "}.get(cur, f"{cur} ")
    v = float(v)
    if 0 < abs(v) < 1:  # small per-unit rates keep their meaningful digits ($0.0006, ₹0.05)
        return f"{sym}{v:.4f}".rstrip("0").rstrip(".")
    return f"{sym}{v:,.2f}".replace(".00", "")


def pricing_text() -> str:
    """Plans, fees, limits, Pro-only features and pay-as-you-go rates, read from the billing code (never stale)."""
    from app.api.v1.public_pricing import public_pricing
    from app.services.billing import plans

    lines = ["Plans and prices (always current: generated from Lead Orbit's billing)", ""]
    lines.append("Lead Orbit has two plans, Starter and Pro, and a Custom plan a customer builds themselves. "
                 "Usage (emails, AI calls, AI chatbot replies, AI Team) is paid as you go "
                 "from a prepaid wallet in the customer's currency (INR in India, AED in the UAE, USD elsewhere). "
                 "There is no card on file and no long-term contract; the Pro or Custom fee is taken from the wallet monthly.")
    lines.append("")
    for cur in ("INR", "USD", "AED"):
        p = public_pricing(Response(), cur)
        pro = next(x for x in p["plans"] if x["key"] == plans.PRO)
        gst = f" plus {float(p['gst_rate']):g}% GST" if p.get("gst_rate") else ""
        lines.append(f"In {cur}: Starter is free. Pro costs {_money(pro['price'], cur)} a month{gst}.")
        r = p["rates"]
        rates = []
        if r.get("email"):
            rates.append(f"email {_money(r['email'], cur)} per email")
        if r.get("voice_ai_minute"):
            rates.append(f"AI calls {_money(r['voice_ai_minute'], cur)} per minute"
                         + ("" if p["channels"].get("voice") else " (live calls in this market are coming soon)"))
        if r.get("chat_reply"):
            rates.append(f"AI chatbot replies from {_money(r['chat_reply'], cur)} per reply")
        if rates:
            lines.append(f"  Pay-as-you-go rates in {cur}: " + "; ".join(rates) + ".")
        if cur == "INR":
            be = float(pro["price"]) / float(plans.PLANS[plans.PRO]["usage_discount"])
            lines.append(f"  Break-even: Pro's 20% usage discount pays for its fee once monthly usage (not counting "
                         f"calls) is above about {_money(be, cur)}.")
        lines.append("")
    for key in (plans.STARTER, plans.PRO):
        plan = plans.PLANS[key]
        lines.append(f"{plan['name']}: {plan['tagline']}")
        lines.extend(f"- {f}" for f in plan["features"])
        lines.append("")
    pro_only = [v for k, v in plans.FEATURES.items() if k not in plans.PLANS[plans.STARTER]["includes"]]
    lines.append("Only on Pro (or added to a Custom plan): " + "; ".join(pro_only) + ".")
    cat = plans.custom_catalogue("INR")
    lines.append("Custom plan: Starter plus only the extras the customer picks on the Billing page (Plan > Custom > "
                 "Build your plan), charged monthly from the wallet at standard usage rates. Bigger changes apply "
                 "at once and the difference for the rest of the month is charged; smaller ones start at renewal. "
                 "If the extras would cost as much as Pro, Pro is offered instead. Prices in INR per month: "
                 + "; ".join(f"+{x['step']:,} {x['label']} {_money(x['price'], 'INR')}" for x in cat["limits"]) + "; "
                 + "; ".join(f"{x['label']} {_money(x['price'], 'INR')}" for x in cat["features"]) + ".")
    lines.append("Starter limits: " + "; ".join(
        f"{v} {plans.LIMIT_LABELS.get(k, k)}" for k, v in plans.PLANS[plans.STARTER]["limits"].items()
        if v is not None) + ".")
    lines.append("")
    lines.append("A new workspace starts in simulation mode with free test credit: everything works and shows up in "
                 "reports without sending anything real, until the customer switches to live sending.")
    return "\n".join(lines)


def _builtin() -> list[tuple[str, str, str]]:
    return [("pricing", "Lead Orbit · Plans and prices", pricing_text()), *_sections()]


def sync_knowledge(db: Session, bot: ChatBot) -> dict:
    """Bring the built-in sources up to date: add new ones, update changed ones (by content hash), remove ones no
    longer shipped. Staff's own sources are never touched. Returns counts."""
    from app.services.chat import knowledge

    existing = {(s.meta or {}).get("builtin"): s for s in db.scalars(select(ChatKnowledgeSource).where(
        ChatKnowledgeSource.bot_id == bot.id)) if (s.meta or {}).get("builtin")}
    added = updated = removed = 0
    wanted = set()
    for key, title, text in _builtin():
        wanted.add(key)
        digest = hashlib.sha256(text.encode()).hexdigest()[:16]
        s = existing.get(key)
        if s is not None and (s.meta or {}).get("hash") == digest and s.title == title:
            continue
        if s is None:
            s = ChatKnowledgeSource(organization_id=bot.organization_id, application_id=bot.application_id,
                                    bot_id=bot.id, kind="text", title=title, status="processing", char_count=0,
                                    meta={})
            db.add(s)
            db.flush()
            added += 1
        else:
            updated += 1
        s.title, s.meta = title, {"builtin": key, "hash": digest}
        knowledge._set_content(db, bot, s, text)
    for key, s in existing.items():
        if key not in wanted:
            knowledge.delete_source(db, bot, s.id)
            removed += 1
    db.flush()
    if added or updated or removed:
        log.info("site_assistant_knowledge_synced", added=added, updated=updated, removed=removed)
    return {"added": added, "updated": updated, "removed": removed}


def sync_if_present(db: Session) -> dict | None:
    """Daily job: keep the built-in knowledge current (prices change in code, products.md ships with deploys)."""
    org = house(db)
    if org is None:
        return None
    bot = db.scalar(select(ChatBot).where(ChatBot.organization_id == org.id).order_by(ChatBot.created_at))
    return sync_knowledge(db, bot) if bot else None


# ------------------------------------------------------------------ console and public site


def overview(db: Session, app: Application, bot: ChatBot) -> dict:
    from app.services.chat import knowledge

    since = utcnow() - timedelta(days=30)
    convs = db.scalar(select(func.count()).select_from(ChatConversation).where(
        ChatConversation.bot_id == bot.id, ChatConversation.created_at >= since)) or 0
    leads = db.scalar(select(func.count()).select_from(ChatConversation).where(
        ChatConversation.bot_id == bot.id, ChatConversation.lead_captured_at >= since)) or 0
    unanswered = db.scalar(select(func.count()).select_from(ChatMessage).join(
        ChatConversation, ChatConversation.id == ChatMessage.conversation_id).where(
        ChatConversation.bot_id == bot.id, ChatMessage.flag == "unanswered")) or 0
    cost = sum(float((m or {}).get("cost_usd") or 0) for m in db.scalars(
        select(ChatMessage.meta).join(ChatConversation, ChatConversation.id == ChatMessage.conversation_id).where(
            ChatConversation.bot_id == bot.id, ChatMessage.role == "bot", ChatMessage.created_at >= since)))
    builtin = [{"title": s.title, "chars": s.char_count, "synced_at": s.last_synced_at}
               for s in knowledge.sources(db, bot.id) if (s.meta or {}).get("builtin")]
    return {"application_id": app.id, "organization_id": app.organization_id, "bot_id": bot.id,
            "status": bot.status, "public_key": bot.public_key, "allowed_domains": bot.allowed_domains,
            "ai_configured": bool(settings.OPENROUTER_API_KEY),
            "last_30_days": {"conversations": convs, "leads": leads, "ai_cost_usd": round(cost, 4)},
            "unanswered": unanswered, "builtin_knowledge": builtin}


def public_config(db: Session) -> dict:
    """What the marketing site needs to load the assistant (only when it's live)."""
    org = house(db)
    bot = db.scalar(select(ChatBot).where(ChatBot.organization_id == org.id, ChatBot.status == "live")
                    .order_by(ChatBot.created_at)) if org else None
    if bot is None:
        return {"enabled": False}
    return {"enabled": True, "bot": bot.public_key,
            "script": f"{settings.BACKEND_PUBLIC_URL.rstrip('/')}/embed/chat.js"}
