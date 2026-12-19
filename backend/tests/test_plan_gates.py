"""Starter vs Pro: Pro-only features are visible on Starter but using them answers PLAN_FEATURE (the app shows an
upgrade prompt); Starter's new limits answer PLAN_LIMIT; Pro unlocks everything. Pro costs ₹4,999 a month in India."""
import pytest

from app.services.billing import plans
from tests.conftest import Api, make_pro

pytestmark = pytest.mark.real_plans


def _feature(r, key: str) -> None:
    assert r.status_code == 422, r.text
    err = r.json()["error"]
    assert err["code"] == "PLAN_FEATURE" and err["details"]["feature"] == key and "Upgrade to Pro" in err["message"]


def _limit(r, key: str, cap: int) -> None:
    assert r.status_code == 422, r.text
    err = r.json()["error"]
    assert err["code"] == "PLAN_LIMIT" and err["details"]["limit"] == key and err["details"]["cap"] == cap


def test_pro_price_and_feature_lists():
    assert plans.plan_price(plans.PRO, "INR") == 4999
    inr = Api().client.get("/api/v1/public/pricing?currency=INR").json()
    pro = next(p for p in inr["plans"] if p["key"] == "pro")
    assert pro["price"] == 4999 and "Lead scoring and automatic lead assignment" in pro["features"]
    starter = next(p for p in inr["plans"] if p["key"] == "starter")
    assert "Lead Orbit branding on forms and chat" in starter["features"]
    assert plans.PLANS[plans.PRO]["includes"] == frozenset(plans.FEATURES)
    # A small monthly prospects allowance, and the sales rep role (on every plan).
    assert plans.PLANS[plans.STARTER]["includes"] == frozenset({"prospects", "sales_rep_role"})


def test_starter_is_asked_to_upgrade_then_pro_unlocks(owner):
    a = owner
    base, crm, org = f"/apps/{a.app['id']}", f"/apps/{a.app['id']}/crm", a.org["id"]
    rule = {"kind": "fit", "field": "country", "operator": "eq", "value": "IN", "points": 10}
    _feature(a.post(f"{crm}/scoring-rules", json=rule), "lead_scoring")
    _feature(a.post(f"{crm}/scoring/rescore"), "lead_scoring")
    _feature(a.get(f"/organizations/{org}/audit-logs"), "audit_log")
    _feature(a.get(f"{base}/analytics/export.csv"), "analytics_export")
    # Limits: 1 deal pipeline (the default one), 2 workflows, 5 custom contact fields.
    assert a.get(f"{crm}/pipelines").status_code == 200  # creates the default pipeline
    _limit(a.post(f"{crm}/pipelines", json={"name": "Partnerships", "currency": "INR"}), "pipelines", 1)
    for i in range(2):
        assert a.post(f"{base}/automation/workflows", json={"name": f"Flow {i}"}).status_code == 201
    _limit(a.post(f"{base}/automation/workflows", json={"name": "Flow 3"}), "workflows", 2)
    for i in range(5):
        r = a.post(f"{base}/audience/attributes", json={"key": f"f{i}", "label": f"Field {i}", "data_type": "text"})
        assert r.status_code == 201, r.text
    _limit(a.post(f"{base}/audience/attributes", json={"key": "f5", "label": "Field 5", "data_type": "text"}),
           "contact_fields", 5)
    # The billing page meters show the new limits.
    ov = a.get(f"/organizations/{org}/billing/plan").json()
    assert ov["limits"]["workflows"] == 2 and ov["usage"]["workflows"] == 2 and ov["usage"]["contact_fields"] == 5

    make_pro(org)
    assert a.post(f"{crm}/scoring-rules", json=rule).status_code in (200, 201)
    assert a.post(f"{crm}/pipelines", json={"name": "Partnerships", "currency": "INR"}).status_code in (200, 201)
    assert a.post(f"{base}/automation/workflows", json={"name": "Flow 3"}).status_code == 201
    assert a.get(f"/organizations/{org}/audit-logs").status_code == 200
    assert a.get(f"{base}/analytics/export.csv").status_code == 200


def test_chat_branding_needs_pro_and_starter_always_shows_it(owner):
    a = owner
    base = f"/apps/{a.app['id']}"
    bot = a.post(f"{base}/chat/bots", json={"name": "Site helper", "template": "website_assistant",
                                            "website": "acme.example.com"}).json()
    _feature(a.patch(f"{base}/chat/bots/{bot['id']}", json={"appearance": {"show_branding": False}}),
             "remove_branding")
    assert a.post(f"{base}/chat/bots/{bot['id']}/publish").status_code == 200
    cfg = Api().client.get(f"/api/v1/public/chat/{bot['public_key']}/config").json()
    assert cfg["appearance"]["show_branding"] is True
    # Knowledge: 3 sources on Starter.
    for i in range(3):
        r = a.post(f"{base}/chat/bots/{bot['id']}/sources", json={"kind": "text", "title": f"Doc {i}",
                                                                   "content": f"Opening hours are 9 to {i + 5}."})
        assert r.status_code in (200, 201), r.text
    _limit(a.post(f"{base}/chat/bots/{bot['id']}/sources", json={"kind": "text", "content": "One more fact."}),
           "knowledge_sources", 3)
    make_pro(a.org["id"])
    cfg = Api().client.get(f"/api/v1/public/chat/{bot['public_key']}/config").json()
    assert cfg["appearance"]["show_branding"] is False


def test_public_pricing_lists_pro_features_and_live_call_markets(monkeypatch):
    """The marketing comparison table reads the Pro-only features and each plan's includes from the API, and AI
    calls show "coming soon" outside VOICE_LIVE_COUNTRIES (India is not live; US numbers are)."""
    from app.core.config import settings

    monkeypatch.setattr(settings, "VOICE_LIVE_COUNTRIES", ["US"])
    inr = Api().client.get("/api/v1/public/pricing?currency=INR").json()
    starter_has = plans.PLANS[plans.STARTER]["includes"]
    assert [f["key"] for f in inr["pro_features"]] == [k for k in plans.FEATURES if k not in starter_has]
    by_key = {p["key"]: p for p in inr["plans"]}
    assert by_key["pro"]["includes"] == sorted(plans.FEATURES)
    assert by_key["starter"]["includes"] == ["prospects", "sales_rep_role"]
    assert by_key["starter"]["limits"]["booking_pages"] == 1 and by_key["pro"]["limits"]["booking_pages"] is None
    assert inr["channels"] == {"voice": False}
    custom = inr["custom"]
    assert custom["pro_price"] == 4999 and {"key": "lead_scoring", "label": "Lead scoring", "price": 499.0} in custom["features"]
    assert next(x for x in custom["limits"] if x["key"] == "members")["price"] == 299
    assert Api().client.get("/api/v1/public/pricing?currency=USD").json()["channels"] == {"voice": True}
    monkeypatch.setattr(settings, "VOICE_LIVE_COUNTRIES", ["US", "IN"])
    assert Api().client.get("/api/v1/public/pricing?currency=INR").json()["channels"] == {"voice": True}


def test_meet_notes_paid_bookings_sheets_and_quotes_push_starter_to_pro(owner):
    """Recording with AI notes, paid booking pages and Google Sheets sync are Pro; Starter gets 10 quotes a month."""
    a = owner
    base, org = f"/apps/{a.app['id']}", a.org["id"]
    # Meet: recording is off on Starter (the settings say why) and can't be turned on.
    s = a.get(f"{base}/meetings/settings").json()
    assert s["recording"] is False and s["recording_needs_pro"] is True
    _feature(a.patch(f"{base}/meetings/settings", json={"recording": True}), "meet_ai_notes")
    # Paid booking pages.
    page = a.post(f"{base}/bookings/pages", json={"name": "Consultation"}).json()
    _feature(a.patch(f"{base}/bookings/pages/{page['id']}", json={"price": 500}), "paid_booking")
    # Google Sheets.
    _feature(a.post(f"{base}/integrations/google-sheets/connect"), "sheets_sync")
    # Quotes: 10 a month on Starter.
    from tests.test_quotes import ITEMS

    deal = a.post(f"{base}/crm/deals", json={"title": "Solar"}).json()
    for _ in range(10):
        assert a.post(f"{base}/crm/deals/{deal['id']}/quotes", json={"items": ITEMS}).status_code == 201
    _limit(a.post(f"{base}/crm/deals/{deal['id']}/quotes", json={"items": ITEMS}), "quotes_per_month", 10)
    assert a.get(f"/organizations/{org}/billing/plan").json()["usage"]["quotes_per_month"] == 10

    make_pro(org)
    s = a.get(f"{base}/meetings/settings").json()
    assert s["recording"] is True and s["recording_needs_pro"] is False
    assert a.post(f"{base}/crm/deals/{deal['id']}/quotes", json={"items": ITEMS}).status_code == 201
    r = a.patch(f"{base}/bookings/pages/{page['id']}", json={"price": 500})
    assert r.json()["error"]["code"] == "NO_UPI_ID"  # past the plan check: now it only needs the UPI ID
