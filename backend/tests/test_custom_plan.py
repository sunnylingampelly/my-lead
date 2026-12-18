"""Custom plan: Starter plus chosen packs and Pro features, charged monthly from the wallet; prorated upgrades,
smaller plans scheduled for the period end, moves to and from Pro, renewal and limits."""
from datetime import timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.core.database import SessionLocal
from app.models import AuditLog
from app.services.billing import plans
from tests.test_billing import set_balance
from tests.test_plans import period_end, plan_url, renew, sub_txs

# Starter's real limits and Pro-only features (conftest loosens them by default).
pytestmark = pytest.mark.real_plans

# USD wallet prices per month: members $4 a pack, workflows $2, lead scoring $6, AI agents $10, Pro $49.
SMALL = {"limits": {"members": 2, "workflows": 3}, "features": ["lead_scoring"]}  # $8 + $6 + $6 = $20


def custom(a, items, **kw):
    return a.post(f"{plan_url(a)}/custom", json={"items": items, **kw})


def preview(a, items):
    return a.post(f"{plan_url(a)}/custom/preview", json={"items": items})


def test_catalogue_preview_and_activate_from_starter(owner):
    org = owner.org["id"]
    p = owner.get(plan_url(owner)).json()
    cat = p["custom"]["catalogue"]
    members = next(x for x in cat["limits"] if x["key"] == "members")
    assert members == {"key": "members", "label": "team members", "base": 3, "step": 1, "max_packs": 22, "pro": 25,
                       "price": 4.0}
    assert {"key": "lead_scoring", "label": "Lead scoring", "price": 6.0} in cat["features"]
    assert "receptionist_number" not in {f["key"] for f in cat["features"]} and cat["pro_price"] == 49
    assert p["custom"]["items"] is None

    set_balance(org, "100")
    pv = preview(owner, SMALL).json()
    assert pv["action"] == "start" and pv["price"] == 20 and pv["charge_now"] == 20 and pv["enough"] is True
    assert pv["limits"]["members"] == 5 and pv["limits"]["workflows"] == 5
    assert sub_txs(org) == []  # a preview charges nothing

    r = custom(owner, SMALL, expected_charge=20)
    assert r.status_code == 200, r.text
    p = r.json()
    assert p["plan"] == "custom" and p["name"] == "Custom" and p["status"] == "active"
    assert p["limits"]["members"] == 5 and p["limits"]["workflows"] == 5 and p["limits"]["contacts"] == 10_000
    assert p["custom"]["items"] == SMALL and p["custom"]["price"] == 20
    assert p["next_charge"]["total"] == 20 and p["next_charge"]["date"] == p["current_period_end"]
    txs = sub_txs(org)
    assert len(txs) == 1 and txs[0].amount == Decimal("-20") and txs[0].meta["plan"] == "custom"
    assert "Custom plan" in txs[0].description
    with SessionLocal() as db:
        assert plans.has_feature(db, org, "lead_scoring") and not plans.has_feature(db, org, "ai_agents")
        assert plans.usage_multiplier(db, org) == 1  # standard usage rates
        assert plans.current_plan(db, org)["form_branding"] is True
        assert db.scalar(select(AuditLog.id).where(AuditLog.action == "billing.custom_plan_start"))
    # Same items again: nothing happens.
    custom(owner, SMALL)
    assert len(sub_txs(org)) == 1


def test_rejects_bad_items_low_balance_and_plans_pro_would_beat(owner):
    org = owner.org["id"]
    set_balance(org, "10")
    for items in ({"limits": {}, "features": []}, {"limits": {"members": 23}}, {"limits": {"members": -1}},
                  {"limits": {"phone_numbers": 1}}, {"features": ["receptionist_number"]}):
        r = custom(owner, items)
        assert r.status_code == 422 and r.json()["error"]["code"] == "INVALID_CUSTOM_PLAN", (items, r.text)
    big = {"limits": {"members": 2}, "features": ["ai_agents", "api_access", "remove_branding", "meet_ai_notes",
                                                  "whatsapp_campaigns"]}  # $52 >= Pro $49
    r = custom(owner, big)
    assert r.status_code == 422 and r.json()["error"]["code"] == "CUSTOM_PRO_CHEAPER"
    r = custom(owner, SMALL)
    assert r.status_code == 422 and r.json()["error"]["code"] == "INSUFFICIENT_BALANCE"
    assert preview(owner, SMALL).json()["enough"] is False
    assert owner.get(plan_url(owner)).json()["plan"] == "starter" and sub_txs(org) == []


def test_bigger_plan_prorated_now_smaller_plan_at_period_end(owner):
    org = owner.org["id"]
    set_balance(org, "100")
    custom(owner, SMALL)
    bigger = {"limits": {"members": 4, "workflows": 3}, "features": ["lead_scoring"]}  # $28: +$8
    pv = preview(owner, bigger).json()
    assert pv["action"] == "upgrade" and pv["price"] == 28 and 7.9 <= pv["charge_now"] <= 8
    # Confirming with a lower reviewed amount than the real one is refused.
    r = custom(owner, bigger, expected_charge=1)
    assert r.status_code == 422 and r.json()["error"]["code"] == "PRICE_CHANGED"
    p = custom(owner, bigger, expected_charge=pv["charge_now"]).json()
    assert p["limits"]["members"] == 7 and p["next_charge"]["total"] == 28 and p["scheduled_plan"] is None
    txs = sub_txs(org)
    assert len(txs) == 2 and Decimal("-8") <= txs[1].amount <= Decimal("-7.9") and txs[1].meta["prorated"] is True

    # Smaller: scheduled, nothing charged, current limits kept until the period ends.
    smaller = {"limits": {"members": 1}, "features": []}  # $4
    assert preview(owner, smaller).json()["action"] == "schedule"
    p = custom(owner, smaller).json()
    assert p["limits"]["members"] == 7 and p["scheduled_plan"] == "custom"
    assert p["custom"]["scheduled_items"] == smaller and p["custom"]["scheduled_price"] == 4
    assert p["next_charge"]["total"] == 4 and len(sub_txs(org)) == 2
    # Undo, then schedule again and let it renew.
    p = owner.post(f"{plan_url(owner)}/cancel-change").json()
    assert p["scheduled_plan"] is None and p["next_charge"]["total"] == 28
    custom(owner, smaller)
    end = period_end(org)
    assert renew(end + timedelta(minutes=1))["renewed"] == 1
    p = owner.get(plan_url(owner)).json()
    assert p["plan"] == "custom" and p["limits"]["members"] == 4 and p["custom"]["items"] == smaller
    assert p["scheduled_plan"] is None and sub_txs(org)[-1].amount == Decimal("-4")


def test_swap_that_costs_no_more_applies_now_free(owner):
    org = owner.org["id"]
    set_balance(org, "100")
    custom(owner, SMALL)  # $20
    swap = {"limits": {"members": 2}, "features": ["form_logic"]}  # $8 + $5 = $13, adds form logic
    pv = preview(owner, swap).json()
    assert pv["action"] == "apply" and pv["charge_now"] == 0
    custom(owner, swap)
    with SessionLocal() as db:
        assert plans.has_feature(db, org, "form_logic") and not plans.has_feature(db, org, "lead_scoring")
    assert len(sub_txs(org)) == 1 and owner.get(plan_url(owner)).json()["next_charge"]["total"] == 13


def test_custom_to_pro_credits_unused_time(owner):
    org = owner.org["id"]
    set_balance(org, "60")
    custom(owner, SMALL)  # $20, $40 left
    r = owner.post(plan_url(owner), json={"plan": "pro"})
    assert r.status_code == 200, r.text  # $40 + ~$20 credit covers $49
    p = r.json()
    assert p["plan"] == "pro" and p["custom"]["items"] is None and p["limits"]["members"] == 25
    amounts = [t.amount for t in sub_txs(org)]
    assert amounts[0] == Decimal("-20") and Decimal("19.9") <= amounts[1] <= Decimal("20") and amounts[2] == Decimal("-49")


def test_pro_to_custom_waits_for_period_end(owner):
    org = owner.org["id"]
    set_balance(org, "100")
    owner.post(plan_url(owner), json={"plan": "pro"})
    pv = preview(owner, SMALL).json()
    assert pv["action"] == "schedule" and pv["charge_now"] == 0
    p = custom(owner, SMALL).json()
    assert p["plan"] == "pro" and p["scheduled_plan"] == "custom" and p["next_charge"]["total"] == 20
    end = period_end(org)
    assert renew(end + timedelta(minutes=1))["renewed"] == 1
    p = owner.get(plan_url(owner)).json()
    assert p["plan"] == "custom" and p["limits"]["members"] == 5 and p["usage_discount"] == 0
    assert [t.amount for t in sub_txs(org)] == [Decimal("-49"), Decimal("-20")]


def test_custom_to_starter_past_due_and_limits(owner):
    org = owner.org["id"]
    set_balance(org, "20")
    custom(owner, {"limits": {"applications": 1}, "features": []})  # $3; Starter allows 2 applications
    with SessionLocal() as db:
        plans.check_limit(db, org, "applications", 2)  # the third is allowed now
        try:
            plans.check_limit(db, org, "applications", 3)
            raise AssertionError("expected PLAN_LIMIT")
        except Exception as e:  # noqa: BLE001
            assert "Custom plan" in str(e)
    p = owner.post(plan_url(owner), json={"plan": "starter"}).json()
    assert p["plan"] == "custom" and p["scheduled_plan"] == "starter" and p["next_charge"]["date"] is None
    owner.post(f"{plan_url(owner)}/cancel-change")
    set_balance(org, "0")
    end = period_end(org)
    assert renew(end + timedelta(minutes=1))["past_due"] == 1
    p = owner.get(plan_url(owner)).json()
    assert p["plan"] == "custom" and p["status"] == "past_due"
    assert renew(end + timedelta(days=plans.GRACE_DAYS, minutes=2))["expired"] == 1
    p = owner.get(plan_url(owner)).json()
    assert p["plan"] == "starter" and p["custom"]["items"] is None


def test_viewer_cannot_buy(owner):
    from tests.conftest import invite_and_join

    viewer = invite_and_join(owner, "v2@example.com", "viewer", [owner.app["id"]])
    viewer.org = owner.org
    assert custom(viewer, SMALL).status_code == 403
