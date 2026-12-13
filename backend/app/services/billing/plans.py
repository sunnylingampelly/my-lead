"""Plans: Starter and Pro, on top of the prepaid wallet (pay as you go).

Model
* Every organization has a prepaid wallet in its own currency (INR for India, AED for the UAE, USD otherwise). All usage
  (email, AI-agent call minutes, AI Team) and the Pro fee is debited from it.
* Starter costs nothing per month: standard usage rates and modest limits.
* Pro has a monthly fee, debited from the wallet, with lower usage rates and higher limits.
* Calls come from Lead Orbit-managed numbers: customers never rent or pay for phone numbers.
  Voice is charged per minute only.

This module is the single contract other modules use. Callers never read plan prices or limits
from anywhere else:
    current_plan(db, org_id) -> dict           # one of PLANS, plus "status"
    limit(db, org_id, key) -> int | None       # None = unlimited
    check_limit(db, org_id, key, used) -> None # raises ValidationFailed(code="PLAN_LIMIT")
    require_feature(db, org_id, key) -> None   # Pro-only capability; raises ValidationFailed(code="PLAN_FEATURE")
    usage_multiplier(db, org_id) -> Decimal    # applied to usage charges (Pro discount)
    plan_price(plan_key, currency) -> Decimal
    register_usage_counter(key, fn) / count_usage(db, org_id, key) / usage(db, org_id)

Subscriptions (upgrade, scheduled downgrade, monthly renewal, past due and grace) and the generic
recurring-charge helper live in services/billing/subscriptions.py.
"""
from collections.abc import Callable
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import ValidationFailed

STARTER, PRO = "starter", "pro"

# Pro-only capabilities. Starter shows them everywhere (so people see what Pro adds); using one asks to upgrade.
# Usage that earns from the wallet (sending email, AI calls, AI Assistant) stays open on Starter.
FEATURES: dict[str, str] = {
    "lead_scoring": "Lead scoring",
    "assignment_rules": "Automatic lead assignment",
    "prospects": "Prospect finder",
    "ai_agents": "AI agents",
    "slack": "Slack integration",
    "form_logic": "Multi-step forms and conditional logic",
    "remove_branding": "Removing Lead Orbit branding",
    "audit_log": "Audit log",
    "analytics_export": "Analytics export",
    "bot_improve": "AI suggestions for your chatbot",
    "api_access": "API and webhooks",
    "sales_rep_role": "Sales rep role with own-records access",
    "custom_roles": "Custom roles with the permissions you choose",
    "booking_round_robin": "Round-robin booking across several hosts",
    "ab_testing": "Email A/B testing",
    "meet_ai_notes": "Meeting recording and AI meeting notes",
    "paid_booking": "Paid booking pages (take payment when someone books)",
    "sheets_sync": "Google Sheets sync",
    "whatsapp_campaigns": "WhatsApp broadcasts and automation messages",
    # Not a Pro-only feature: Pro includes one AI receptionist number (others pay the monthly fee).
    "receptionist_number": "One AI receptionist number included",
}

PLANS: dict[str, dict] = {
    STARTER: {
        "key": STARTER,
        "name": "Starter",
        "tagline": "Everything you need to start. Pay only for what you send.",
        "price": {"INR": Decimal("0"), "AED": Decimal("0"), "USD": Decimal("0")},
        "usage_discount": Decimal("0"),
        "limits": {"applications": 2, "members": 3, "voice_agents": 1, "contacts": 10_000,
                   "lead_forms": 3, "chatbots": 1, "chat_seats": 2, "workflows": 2, "pipelines": 1,
                   "knowledge_sources": 3, "contact_fields": 5, "lead_sources": 2, "booking_pages": 1,
                   "ai_assistant_messages_per_day": 200, "ai_agent_runs_per_day": 300,
                   # A taste of cold outbound: Prospects and Outreach work on Starter within these.
                   "outreach_mailboxes": 1, "outreach_sequences": 1, "outreach_emails_per_day": 50,
                   "prospects_per_month": 100, "quotes_per_month": 10},
        # The sales rep role is on every plan (telecallers are often a business's first hires).
        "includes": frozenset({"prospects", "sales_rep_role"}),
        "features": ["Email campaigns and AI calls, pay as you go", "CRM with contacts, companies and 1 deal pipeline",
                     "3 lead forms", "2 lead sources (JustDial, IndiaMART, Google Ads and more)",
                     "Try cold outbound: 100 new prospects a month, 1 mailbox, 1 sequence, 50 cold emails a day",
                     "1 booking page for appointments, with free 1:1 video calls (Lead Orbit Meet)",
                     "10 quotes a month with UPI payment links",
                     "1 AI website chatbot with 3 knowledge sources", "2 live-chat agents",
                     "1 AI calling agent", "2 automation workflows", "Up to 3 team members and 10,000 contacts",
                     "Sales rep role: reps see only their own leads, deals and tasks",
                     "AI Assistant, pay per use", "Lead Orbit branding on forms and chat"],
        # Lead forms carry Lead Orbit branding on Starter.
        "form_branding": True,
    },
    PRO: {
        "key": PRO,
        "name": "Pro",
        "tagline": "Automate, score and scale your pipeline.",
        "price": {"INR": Decimal("4999"), "AED": Decimal("179"), "USD": Decimal("49")},
        "usage_discount": Decimal("0.20"),
        "limits": {"applications": 10, "members": 25, "voice_agents": 20, "contacts": None,
                   "lead_forms": None, "chatbots": 10, "chat_seats": 25, "workflows": None, "pipelines": 20,
                   "knowledge_sources": None, "contact_fields": None, "lead_sources": None,
                   "booking_pages": None,
                   "ai_assistant_messages_per_day": 2000, "ai_agent_runs_per_day": 5000,
                   "outreach_mailboxes": None, "outreach_sequences": None, "outreach_emails_per_day": None,
                   "prospects_per_month": None, "quotes_per_month": None},
        "includes": frozenset(FEATURES),
        "features": ["Everything in Starter", "20% off usage incl. AI (calls excluded)", "Unlimited automation workflows",
                     "Lead scoring and automatic lead assignment", "Up to 20 deal pipelines",
                     "Unlimited prospects, mailboxes and cold email sequences", "AI agents and Slack integration",
                     "Multi-step forms with conditional logic", "Unlimited lead sources",
                     "Unlimited booking pages with round-robin hosts, and paid bookings",
                     "Meeting recording with AI notes, action items and deal updates",
                     "Unlimited quotes", "Google Sheets sync", "WhatsApp broadcasts and automation messages",
                     "Email subject A/B tests that send the winner automatically",
                     "Unlimited chatbot knowledge, plus AI suggestions",
                     "No Lead Orbit branding on forms and chat", "Up to 20 AI calling agents and 10 chatbots",
                     "Up to 25 team members, unlimited contacts",
                     "Custom roles with the permissions you choose", "Audit log and analytics export",
                     "REST API and webhooks for developers", "1 AI receptionist number included (US)"],
        "form_branding": False,
    },
}

LIMIT_LABELS = {"applications": "applications", "members": "team members", "voice_agents": "AI agents",
                "contacts": "contacts", "lead_forms": "lead forms", "chatbots": "chatbots",
                "chat_seats": "live-chat agents", "workflows": "automation workflows", "pipelines": "deal pipelines",
                "knowledge_sources": "chatbot knowledge sources", "contact_fields": "custom contact fields",
                "lead_sources": "lead sources", "booking_pages": "booking pages",
                "ai_assistant_messages_per_day": "AI Assistant messages a day",
                "ai_agent_runs_per_day": "AI agent runs a day", "outreach_mailboxes": "cold email mailboxes",
                "outreach_sequences": "active cold email sequences",
                "outreach_emails_per_day": "cold emails a day", "prospects_per_month": "new prospects a month",
                "quotes_per_month": "quotes a month"}

# Grace period after a failed Pro renewal before the organization moves to Starter.
GRACE_DAYS = 7


def is_platform(db: Session, organization_id: str) -> bool:
    """Lead Orbit's own internal workspace (services/platform_assistant): Pro with no fee, no wallet charges."""
    from app.models import Organization

    org = db.get(Organization, organization_id)
    return bool(org is not None and org.is_platform)


def current_plan(db: Session, organization_id: str) -> dict:
    """The organization's plan, with its subscription status (active | past_due)."""
    from app.services.billing import subscriptions  # persistence lives there

    if is_platform(db, organization_id):
        return {**PLANS[PRO], "price": {k: Decimal(0) for k in PLANS[PRO]["price"]}, "status": "active"}

    sub = subscriptions.get(db, organization_id)
    plan = dict(PLANS.get(sub.plan if sub else STARTER, PLANS[STARTER]))
    plan["status"] = sub.status if sub else "active"
    return plan


def limit(db: Session, organization_id: str, key: str) -> int | None:
    return current_plan(db, organization_id)["limits"].get(key)


def check_limit(db: Session, organization_id: str, key: str, used: int) -> None:
    """Call before creating one more of `key`, with the number already in use."""
    plan = current_plan(db, organization_id)
    cap = plan["limits"].get(key)
    if cap is not None and used >= cap:
        what = LIMIT_LABELS.get(key, key)
        hint = " Upgrade to Pro for more." if plan["key"] == STARTER else ""
        raise ValidationFailed(f"Your {plan['name']} plan allows {cap} {what}.{hint}", code="PLAN_LIMIT",
                               details={"limit": key, "label": what, "cap": cap, "plan": plan["key"]})


def has_feature(db: Session, organization_id: str, key: str) -> bool:
    return key in current_plan(db, organization_id).get("includes", ())


def require_feature(db: Session, organization_id: str, key: str) -> None:
    """Call before using a Pro-only capability (see FEATURES). Raises PLAN_FEATURE, which the app shows as an
    upgrade prompt."""
    if not has_feature(db, organization_id, key):
        label = FEATURES.get(key, key)
        raise ValidationFailed(f"{label} is part of Pro. Upgrade to Pro to use it.", code="PLAN_FEATURE",
                               details={"feature": key, "label": label, "plan_required": PRO})


def usage_multiplier(db: Session, organization_id: str) -> Decimal:
    return Decimal("1") - current_plan(db, organization_id)["usage_discount"]


def plan_price(plan_key: str, currency: str) -> Decimal:
    return PLANS[plan_key]["price"].get(currency, PLANS[plan_key]["price"]["USD"])


# ------------------------------------------------------------------ usage counters
# How much of each limit an organization uses. applications / members / contacts are counted here;
# other modules (e.g. voice: voice_agents) add theirs with register_usage_counter().

UsageCounter = Callable[[Session, str], int]
_USAGE_COUNTERS: dict[str, UsageCounter] = {}


def register_usage_counter(key: str, fn: UsageCounter) -> None:
    """fn(db, organization_id) -> how many of `key` the organization uses now."""
    _USAGE_COUNTERS[key] = fn


def count_usage(db: Session, organization_id: str, key: str) -> int:
    fn = _USAGE_COUNTERS.get(key)
    return int(fn(db, organization_id)) if fn else 0


def usage(db: Session, organization_id: str) -> dict[str, int]:
    """Every registered counter, for the plan page's usage-vs-limit meters."""
    return {key: count_usage(db, organization_id, key) for key in _USAGE_COUNTERS}


def _count_applications(db: Session, organization_id: str) -> int:
    from app.models import Application

    return db.scalar(select(func.count(Application.id)).where(Application.organization_id == organization_id,
                                                              Application.deleted_at.is_(None))) or 0


def _count_members(db: Session, organization_id: str) -> int:
    """Members plus pending (unexpired) invitations: an invitation reserves a seat."""
    from app.models import Invitation, OrganizationMember
    from app.utils.time import utcnow

    members = db.scalar(select(func.count(OrganizationMember.id)).where(
        OrganizationMember.organization_id == organization_id)) or 0
    pending = db.scalar(select(func.count(Invitation.id)).where(
        Invitation.organization_id == organization_id, Invitation.status == "pending",
        Invitation.expires_at > utcnow())) or 0
    return members + pending


def _count_contacts(db: Session, organization_id: str) -> int:
    from app.models import Contact

    return db.scalar(select(func.count(Contact.id)).where(Contact.organization_id == organization_id)) or 0


register_usage_counter("applications", _count_applications)
register_usage_counter("members", _count_members)
register_usage_counter("contacts", _count_contacts)


def _count_rows(model_name: str) -> UsageCounter:
    def count(db: Session, organization_id: str) -> int:
        import app.models as m

        model = getattr(m, model_name)
        return db.scalar(select(func.count(model.id)).where(model.organization_id == organization_id)) or 0
    return count


def _count_quotes_this_month(db: Session, organization_id: str) -> int:
    from app.models.quotes import Quote
    from app.utils.time import utcnow

    start = utcnow().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    return db.scalar(select(func.count(Quote.id)).where(Quote.organization_id == organization_id,
                                                        Quote.created_at >= start)) or 0


register_usage_counter("workflows", _count_rows("Workflow"))
register_usage_counter("quotes_per_month", _count_quotes_this_month)
register_usage_counter("knowledge_sources", _count_rows("ChatKnowledgeSource"))
register_usage_counter("contact_fields", _count_rows("ContactAttributeDefinition"))
