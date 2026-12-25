"""Public price list for the marketing home page: plans and pay-as-you-go rates, read from the same
settings billing charges with, so the page can never drift from what customers actually pay."""
from typing import Literal

from fastapi import APIRouter, Query, Response

from app.core.config import settings
from app.services.billing import plans
from app.services.billing import wallet as wl
from app.services.billing.service import pricing
from app.services.billing.subscriptions import _plan_card

router = APIRouter(prefix="/public", tags=["Public"])


MARKET_FOR_CURRENCY = {"INR": "IN", "AED": "AE", "USD": "US"}


def _voice_open(market: str) -> bool:
    if not settings.VOICE_ENABLED:  # AI calls are "coming soon" everywhere while switched off
        return False
    if market == "AE":
        return bool(settings.VOICE_UAE_ENABLED)
    return market in {c.upper() for c in settings.VOICE_LIVE_COUNTRIES}


@router.get("/pricing")
def public_pricing(response: Response, currency: Literal["INR", "AED", "USD"] = Query("INR")) -> dict:
    home = MARKET_FOR_CURRENCY[currency]
    rates = next(r for r in pricing(currency) if r["country"] == home)
    ai = settings.VOICE_AI_PRICING.get(home) or settings.VOICE_AI_PRICING["default"]
    rates["voice_ai_minute"] = float(wl.convert(ai["per_minute"], ai["currency"], currency))
    # AI Team: metered from the wallet (about AI_MARKUP x the model cost), at least the minimum per message/run.
    from app.services.ai_team.metering import typical

    rates.update(typical(currency))
    # WhatsApp: Lead Orbit's own fee per template message (the business pays Meta directly; replies in the 24-hour
    # window carry no fee). No plan discount applies.
    wa = settings.WHATSAPP_FEE.get(currency) or settings.WHATSAPP_FEE["USD"]
    rates["whatsapp_marketing"] = float(wa["marketing"])
    rates["whatsapp_utility"] = float(wa["utility"])
    response.headers["Cache-Control"] = "public, max-age=300"
    uae = home == "AE"
    return {
        "currency": currency,
        "market": home,
        "gst_rate": float(settings.GST_RATE) if currency == "INR" and settings.GST_REGISTERED else None,
        # UAE: sold to VAT-registered businesses only, reverse charge (no UAE VAT on our invoice).
        "reverse_charge": uae,
        # Channels open in this market: live AI calls only go to VOICE_LIVE_COUNTRIES (India and the US); UAE calls are
        # also behind VOICE_UAE_ENABLED. Anything else shows "coming soon". SMS is not offered.
        "channels": {"voice": _voice_open(home)},
        # False: AI calls are coming soon in every market (the site says "coming soon", not "coming soon in India").
        "voice_enabled": bool(settings.VOICE_ENABLED),
        # False: the site shows WhatsApp as coming soon (WHATSAPP_ENABLED is the kill switch).
        "whatsapp_enabled": bool(settings.WHATSAPP_ENABLED),
        "plans": [_plan_card(p, currency) for p in plans.PLANS.values()],
        # Pro-only capabilities (plans.FEATURES), so the comparison table lists exactly what the plans gate.
        "pro_features": [{"key": k, "label": v} for k, v in plans.FEATURES.items()
                         if k not in plans.PLANS[plans.STARTER]["includes"]],
        # Custom plan builder: Starter plus extra packs and single Pro features, priced per item per month.
        "custom": plans.custom_catalogue(currency),
        # Agency plan (client workspaces, white label): shown on /pricing and /agencies once agencies are open.
        "agency": plans.agency_catalogue(currency) if settings.AGENCY_ENABLED else None,
        "rates": rates,
        "topup_min": float(settings.TOPUP_MIN[currency]),
        # The one-time welcome credit a new verified owner gets (TRIAL_CREDIT_INR, in this currency), for the site's
        # promotion banner. Only with live payments: simulation wallets get test credit instead, which isn't an offer.
        "welcome_credit": _welcome(currency),
    }


def _welcome(currency: str) -> float | None:
    if not settings.payments_live:
        return None
    amt = wl.welcome_amount(currency)
    return float(amt) if amt else None


@router.get("/company")
def public_company(response: Response) -> dict:
    """The business behind Lead Orbit, for the Contact us and policy pages (the same details as on invoices)."""
    response.headers["Cache-Control"] = "public, max-age=300"
    return {
        "legal_name": settings.SELLER_LEGAL_NAME,
        "address": settings.SELLER_ADDRESS or None,
        "gstin": settings.SELLER_GSTIN if settings.GST_REGISTERED else None,
        "phone": settings.SUPPORT_PHONE or None,
    }
