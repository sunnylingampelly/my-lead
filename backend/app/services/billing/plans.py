"""Plans: Starter and Pro, on top of the prepaid wallet (pay as you go).

Model
* Every organization has a prepaid wallet in its own currency (INR for India, AED for the UAE, USD otherwise). All usage
  (email, AI-agent call minutes, AI Team) and the Pro fee is debited from it.
* Starter costs nothing per month: standard usage rates and modest limits.
* Pro has a monthly fee, debited from the wallet, with lower usage rates and higher limits.
* Custom is Starter plus the extra packs (team members, contacts, workflows...) and Pro features a customer picks,
  priced per item and debited monthly from the wallet like Pro. Standard usage rates.
* Agency (docs/AGENCY_MODEL.md) is Pro for agencies that run their clients' businesses: priced by client workspaces,
  with limits that grow with the number of clients, client logins and the Clients dashboard. Pro usage rates.
* Calls come from Lead Orbit-managed numbers: customers never rent or pay for phone numbers.
  Voice is charged per minute only.

This module is the single contract other modules use. Callers never read plan prices or limits
from anywhere else:
    current_plan(db, org_id) -> dict           # one of PLANS, plus "status"
    limit(db, org_id, key) -> int | None       # None = unlimited
    check_limit(db, org_id, key, used) -> None # raises ValidationFailed(code="PLAN_LIMIT")
    require_feature(db, org_id, key) -> None   # Pro-only capability; raises ValidationFailed(code="PLAN_FEATURE")
    usage_multiplier(db, org_id) -> Decimal    # applied to usage charges (Pro discount)
    plan_price(plan_key, currency) -> Decimal  # Starter / Pro; a Custom plan's price is custom_price(items, ...)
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

LIMIT_LABELS = {"applications": "applications", "members": "team members", "voice_agents": "AI calling agents",
                "contacts": "contacts", "lead_forms": "lead forms", "chatbots": "chatbots",
                "chat_seats": "live-chat agents", "workflows": "automation workflows", "pipelines": "deal pipelines",
                "knowledge_sources": "chatbot knowledge sources", "contact_fields": "custom contact fields",
                "lead_sources": "lead sources", "booking_pages": "booking pages",
                "ai_assistant_messages_per_day": "AI Assistant messages a day",
                "ai_agent_runs_per_day": "AI agent runs a day", "outreach_mailboxes": "cold email mailboxes",
                "outreach_sequences": "active cold email sequences",
                "outreach_emails_per_day": "cold emails a day", "prospects_per_month": "new prospects a month",
                "quotes_per_month": "quotes a month", "client_logins": "client logins"}

# Grace period after a failed Pro renewal before the organization moves to Starter.
GRACE_DAYS = 7

# ------------------------------------------------------------------ Custom plan
# Starter plus the extra packs and Pro features a customer picks; charged monthly from the wallet like Pro.
# Items are stored as {"limits": {key: packs}, "features": [key, ...]}: a pack adds `step` to the Starter limit.
# Every limit stays at or below Pro's, so a Custom plan never costs as much as Pro (Pro would then be the
# better deal and is offered instead; see check_custom).
CUSTOM = "custom"


def _aed(usd: int) -> Decimal:
    return Decimal(max(1, round(usd * 3.67)))


def _price(inr: int, usd: int) -> dict[str, Decimal]:
    return {"INR": Decimal(inr), "USD": Decimal(usd), "AED": _aed(usd)}


# key: (step, max packs, INR, USD) per pack per month. Order is the order shown in the app.
_CUSTOM_LIMITS: dict[str, tuple[int, int, int, int]] = {
    "members": (1, 22, 299, 4),
    "contacts": (10_000, 49, 299, 4),
    "applications": (1, 8, 199, 3),
    "lead_forms": (1, 47, 99, 2),
    "lead_sources": (1, 18, 149, 2),
    "pipelines": (1, 19, 149, 2),
    "workflows": (1, 48, 99, 2),
    "contact_fields": (5, 19, 49, 1),
    "booking_pages": (1, 19, 99, 2),
    "quotes_per_month": (25, 19, 99, 2),
    "chatbots": (1, 9, 299, 4),
    "chat_seats": (1, 23, 149, 2),
    "knowledge_sources": (5, 19, 99, 2),
    "voice_agents": (1, 19, 199, 3),
    "ai_assistant_messages_per_day": (200, 9, 149, 2),
    "ai_agent_runs_per_day": (500, 9, 199, 3),
    "outreach_mailboxes": (1, 9, 299, 4),
    "outreach_sequences": (1, 19, 99, 2),
    "outreach_emails_per_day": (100, 19, 199, 3),
    "prospects_per_month": (500, 19, 299, 4),
}
CUSTOM_LIMITS: dict[str, dict] = {
    k: {"step": step, "max_packs": mx, "price": _price(inr, usd)}
    for k, (step, mx, inr, usd) in _CUSTOM_LIMITS.items()
}
# Pro features sold one by one, per month. The included receptionist number stays a Pro benefit.
CUSTOM_FEATURES: dict[str, dict[str, Decimal]] = {
    "lead_scoring": _price(499, 6),
    "assignment_rules": _price(499, 6),
    "form_logic": _price(399, 5),
    "remove_branding": _price(799, 8),
    "ai_agents": _price(999, 10),
    "bot_improve": _price(299, 4),
    "whatsapp_campaigns": _price(799, 8),
    "ab_testing": _price(399, 5),
    "booking_round_robin": _price(399, 5),
    "paid_booking": _price(399, 5),
    "meet_ai_notes": _price(799, 8),
    "sheets_sync": _price(299, 4),
    "slack": _price(299, 4),
    "custom_roles": _price(499, 6),
    "audit_log": _price(299, 4),
    "analytics_export": _price(299, 4),
    "api_access": _price(999, 10),
}


def _money(prices: dict[str, Decimal], currency: str) -> Decimal:
    return prices.get(currency, prices["USD"])


def clean_custom(items: dict | None) -> dict:
    """Validated, canonical Custom items: packs within range (zero packs dropped), known features only."""
    items = items or {}
    raw_limits, raw_features = items.get("limits") or {}, items.get("features") or []
    if not isinstance(raw_limits, dict) or not isinstance(raw_features, list):
        raise ValidationFailed("Choose quantities and features for the Custom plan", code="INVALID_CUSTOM_PLAN")
    limits: dict[str, int] = {}
    for key, packs in raw_limits.items():
        spec = CUSTOM_LIMITS.get(key)
        if spec is None:
            raise ValidationFailed(f"{key} can't be added to a Custom plan", code="INVALID_CUSTOM_PLAN",
                                   details={"field": key})
        if isinstance(packs, bool) or not isinstance(packs, int) or not 0 <= packs <= spec["max_packs"]:
            raise ValidationFailed(f"Choose between 0 and {spec['max_packs']} extra packs of "
                                   f"{LIMIT_LABELS.get(key, key)}", code="INVALID_CUSTOM_PLAN", details={"field": key})
        if packs:
            limits[key] = packs
    features = []
    for key in raw_features:
        if key not in CUSTOM_FEATURES:
            raise ValidationFailed(f"{FEATURES.get(key, key)} can't be added to a Custom plan",
                                   code="INVALID_CUSTOM_PLAN", details={"field": key})
        if key not in features:
            features.append(key)
    return {"limits": {k: limits[k] for k in CUSTOM_LIMITS if k in limits},
            "features": [k for k in CUSTOM_FEATURES if k in features]}


def custom_price(items: dict | None, currency: str) -> Decimal:
    """Monthly price of Custom items in `currency`."""
    items = items or {}
    total = sum((_money(CUSTOM_LIMITS[k]["price"], currency) * n
                 for k, n in (items.get("limits") or {}).items() if k in CUSTOM_LIMITS), Decimal(0))
    total += sum((_money(CUSTOM_FEATURES[k], currency) for k in items.get("features") or () if k in CUSTOM_FEATURES),
                 Decimal(0))
    return total


def check_custom(items: dict, currency: str) -> Decimal:
    """Raises unless the items make a sensible Custom plan; returns its monthly price."""
    price = custom_price(items, currency)
    if price <= 0:
        raise ValidationFailed("Add at least one item to build a Custom plan", code="INVALID_CUSTOM_PLAN")
    pro = plan_price(PRO, currency)
    if price >= pro:
        raise ValidationFailed(f"This Custom plan would cost {currency} {price:,.2f} a month. Pro costs {currency} "
                               f"{pro:,.2f}, includes all of it and takes 20% off usage, so choose Pro instead.",
                               code="CUSTOM_PRO_CHEAPER", details={"price": float(price), "pro_price": float(pro)})
    return price


def custom_plan(items: dict | None) -> dict:
    """A plan dict (same shape as PLANS entries) for Custom items: Starter plus the chosen packs and features."""
    items = items or {}
    base = PLANS[STARTER]
    limits = dict(base["limits"])
    for key, packs in (items.get("limits") or {}).items():
        if key in CUSTOM_LIMITS and limits.get(key) is not None:
            limits[key] = limits[key] + CUSTOM_LIMITS[key]["step"] * packs
    features = [k for k in items.get("features") or () if k in CUSTOM_FEATURES]
    return {
        "key": CUSTOM,
        "name": "Custom",
        "tagline": "Starter plus exactly the extras you need.",
        "price": {c: custom_price(items, c) for c in ("INR", "AED", "USD")},
        "usage_discount": Decimal("0"),
        "limits": limits,
        "includes": frozenset(base["includes"]) | frozenset(features),
        "features": [f"{FEATURES[k]}" for k in features],
        "form_branding": "remove_branding" not in features,
        "items": {"limits": dict(items.get("limits") or {}), "features": features},
    }


def custom_catalogue(currency: str) -> dict:
    """What can go into a Custom plan, with prices in `currency`, for the plan builder."""
    starter = PLANS[STARTER]["limits"]
    return {
        "limits": [{"key": k, "label": LIMIT_LABELS.get(k, k), "base": starter[k], "step": s["step"],
                    "max_packs": s["max_packs"], "pro": PLANS[PRO]["limits"].get(k),
                    "price": float(_money(s["price"], currency))} for k, s in CUSTOM_LIMITS.items()],
        "features": [{"key": k, "label": FEATURES[k], "price": float(_money(p, currency))}
                     for k, p in CUSTOM_FEATURES.items()],
        "pro_price": float(plan_price(PRO, currency)),
    }


# ------------------------------------------------------------------ Agency plan
# Pro for agencies, priced by client workspaces: AGENCY_INCLUDED_CLIENTS in the base price, more at
# AGENCY_EXTRA_CLIENT each. Items are stored as {"clients": n} in subscriptions.custom_items. Limits that matter per
# client grow with n (AGENCY_PER_CLIENT), and never fall below Pro's. Client logins (the "client" role) don't take
# team seats; they have their own limit, AGENCY_PER_CLIENT["client_logins"] per client.
AGENCY = "agency"
AGENCY_INCLUDED_CLIENTS = 10
AGENCY_MAX_CLIENTS = 200
AGENCY_BASE = _price(9999, 99)
AGENCY_EXTRA_CLIENT = _price(699, 8)
AGENCY_PER_CLIENT: dict[str, int] = {"chatbots": 3, "voice_agents": 3, "pipelines": 3, "chat_seats": 5,
                                     "ai_assistant_messages_per_day": 500, "ai_agent_runs_per_day": 1000,
                                     "client_logins": 5}
# Agency staff: Pro's team seats plus one per client workspace.
AGENCY_MEMBERS_PER_CLIENT = 1
# Capabilities only the Agency plan has (on top of every Pro feature).
AGENCY_FEATURES: dict[str, str] = {
    "agency": "Agency tools (client workspaces and logins, budgets, templates, client reports and white label)"}


def clean_agency(items: dict | None) -> dict:
    """Validated Agency items: {"clients": n}, n from AGENCY_INCLUDED_CLIENTS to AGENCY_MAX_CLIENTS."""
    n = (items or {}).get("clients", AGENCY_INCLUDED_CLIENTS)
    if isinstance(n, bool) or not isinstance(n, int) or not AGENCY_INCLUDED_CLIENTS <= n <= AGENCY_MAX_CLIENTS:
        raise ValidationFailed(f"Choose between {AGENCY_INCLUDED_CLIENTS} and {AGENCY_MAX_CLIENTS} client workspaces",
                               code="INVALID_AGENCY_PLAN", details={"field": "clients"})
    return {"clients": n}


def agency_price(items: dict | None, currency: str) -> Decimal:
    n = (items or {}).get("clients", AGENCY_INCLUDED_CLIENTS)
    return _money(AGENCY_BASE, currency) + _money(AGENCY_EXTRA_CLIENT, currency) * max(0, n - AGENCY_INCLUDED_CLIENTS)


def agency_plan(items: dict | None) -> dict:
    """A plan dict (same shape as PLANS entries) for an Agency plan with this many client workspaces."""
    n = (items or {}).get("clients", AGENCY_INCLUDED_CLIENTS)
    pro = PLANS[PRO]
    limits = dict(pro["limits"])
    for key, per in AGENCY_PER_CLIENT.items():
        limits[key] = max(per * n, pro["limits"].get(key) or 0)
    limits["applications"] = n + 1  # every client, plus the agency's own workspace
    limits["members"] = pro["limits"]["members"] + AGENCY_MEMBERS_PER_CLIENT * n
    return {
        "key": AGENCY,
        "name": "Agency",
        "tagline": "Run every client's leads from one account.",
        "price": {c: agency_price(items, c) for c in ("INR", "AED", "USD")},
        "usage_discount": pro["usage_discount"],
        "limits": limits,
        "includes": frozenset(pro["includes"]) | frozenset(AGENCY_FEATURES),
        "features": [f"{n} client workspaces, plus your agency's own", "Everything in Pro, for every client",
                     "Clients dashboard: leads, replies, bookings" + (", calls" if _voice() else "")
                     + " and spend for every client",
                     f"Up to {AGENCY_PER_CLIENT['client_logins']} client logins per client, which don't use team seats",
                     "A monthly budget per client from your wallet, with alerts or a hard stop",
                     "Client logins see only their own business", "20% off usage incl. AI (calls excluded)"],
        "form_branding": False,
        "items": {"clients": n},
    }


def _voice() -> bool:
    from app.core.config import settings

    return bool(settings.VOICE_ENABLED)  # AI calls are "coming soon" while off


def agency_catalogue(currency: str) -> dict:
    """What an Agency plan costs and includes, in `currency`, for the plan picker."""
    return {
        "base_price": float(_money(AGENCY_BASE, currency)),
        "included_clients": AGENCY_INCLUDED_CLIENTS,
        "extra_client_price": float(_money(AGENCY_EXTRA_CLIENT, currency)),
        "max_clients": AGENCY_MAX_CLIENTS,
        "per_client": [{"key": k, "label": LIMIT_LABELS.get(k, k), "amount": v} for k, v in AGENCY_PER_CLIENT.items()],
        "pro_price": float(plan_price(PRO, currency)),
        "features": agency_plan(None)["features"],
    }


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
    if sub is not None and sub.plan == CUSTOM:
        plan = custom_plan(sub.custom_items)
    elif sub is not None and sub.plan == AGENCY:
        plan = agency_plan(sub.custom_items)
    else:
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
        hint = {STARTER: " Upgrade to Pro, or build a Custom plan, for more.",
                CUSTOM: " Add more to your Custom plan, or upgrade to Pro.",
                AGENCY: " Add client workspaces to your Agency plan for more."}.get(plan["key"], "")
        raise ValidationFailed(f"Your {plan['name']} plan allows {cap} {what}.{hint}", code="PLAN_LIMIT",
                               details={"limit": key, "label": what, "cap": cap, "plan": plan["key"]})


def has_feature(db: Session, organization_id: str, key: str) -> bool:
    return key in current_plan(db, organization_id).get("includes", ())


def require_feature(db: Session, organization_id: str, key: str) -> None:
    """Call before using a Pro-only capability (see FEATURES). Raises PLAN_FEATURE, which the app shows as an
    upgrade prompt."""
    if not has_feature(db, organization_id, key):
        if key in AGENCY_FEATURES:
            raise ValidationFailed(f"{AGENCY_FEATURES[key]} are part of the Agency plan.", code="PLAN_FEATURE",
                                   details={"feature": key, "label": AGENCY_FEATURES[key], "plan_required": AGENCY})
        label = FEATURES.get(key, key)
        extra = " or add it to a Custom plan" if key in CUSTOM_FEATURES else ""
        raise ValidationFailed(f"{label} is part of Pro. Upgrade to Pro{extra} to use it.", code="PLAN_FEATURE",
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

    # An agency's archived clients don't count (services/agency/lifecycle.py).
    return db.scalar(select(func.count(Application.id)).where(Application.organization_id == organization_id,
                                                              Application.deleted_at.is_(None),
                                                              Application.client_status != "archived")) or 0


def _count_members(db: Session, organization_id: str, *, clients: bool = False) -> int:
    """Members plus pending (unexpired) invitations: an invitation reserves a seat. Client logins (agencies) are
    counted apart from team seats: `clients` counts only them, otherwise they are left out."""
    from app.models import Invitation, OrganizationMember
    from app.utils.time import utcnow

    role = OrganizationMember.role_key == "client" if clients else OrganizationMember.role_key != "client"
    inv_role = Invitation.role_key == "client" if clients else Invitation.role_key != "client"
    members = db.scalar(select(func.count(OrganizationMember.id)).where(
        OrganizationMember.organization_id == organization_id, role)) or 0
    pending = db.scalar(select(func.count(Invitation.id)).where(
        Invitation.organization_id == organization_id, Invitation.status == "pending",
        Invitation.expires_at > utcnow(), inv_role)) or 0
    return members + pending


def _count_client_logins(db: Session, organization_id: str) -> int:
    return _count_members(db, organization_id, clients=True)


def seat_key(role: str) -> str:
    """The limit a member with this role counts toward: client logins (agencies) or team seats."""
    return "client_logins" if str(role) == "client" else "members"


def check_seat(db: Session, organization_id: str, role: str, already: int = 0) -> None:
    """Before adding a member (or a pending invitation) with `role`: the Client role needs the Agency plan, and the
    seat must fit the plan. `already` is a seat this person holds already (a replaced invitation)."""
    if str(role) == "client":
        require_feature(db, organization_id, "agency")
    key = seat_key(role)
    check_limit(db, organization_id, key, count_usage(db, organization_id, key) - already)


def _count_contacts(db: Session, organization_id: str) -> int:
    from app.models import Contact

    return db.scalar(select(func.count(Contact.id)).where(Contact.organization_id == organization_id)) or 0


register_usage_counter("applications", _count_applications)
register_usage_counter("members", _count_members)
register_usage_counter("contacts", _count_contacts)
register_usage_counter("client_logins", _count_client_logins)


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
