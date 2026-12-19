"""Agencies (docs/AGENCY_MODEL.md, Phase 1): the Agency plan, client workspaces, client logins, budgets, the Clients
dashboard, and a sweep proving a client login can't see another client."""
import re
from datetime import timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.core.config import settings
from app.core.database import SessionLocal
from app.main import app as fastapi_app
from app.models import Application, AuditLog, Notification
from app.services.agency import budgets
from app.services.billing import plans, subscriptions
from app.services.billing import wallet as wl
from app.utils.time import utcnow
from tests.conftest import invite_and_join, make_pro, token_from_last_email
from tests.test_billing import set_balance
from tests.test_plans import period_end, plan_url, renew, sub_txs

pytestmark = pytest.mark.real_plans


@pytest.fixture(autouse=True)
def _agency_on(monkeypatch):
    monkeypatch.setattr(settings, "AGENCY_ENABLED", True)


def agency(a, clients=10, **kw):
    return a.post(f"{plan_url(a)}/agency", json={"items": {"clients": clients}, **kw})


def make_agency(org_id: str, clients: int = 10) -> None:
    """Put an organization on the Agency plan for a month without charging the wallet."""
    with SessionLocal() as db:
        from app.models.billing import Subscription

        sub = subscriptions.get(db, org_id) or Subscription(organization_id=org_id)
        now = utcnow().replace(microsecond=0)
        sub.plan, sub.status, sub.custom_items = "agency", "active", {"clients": clients}
        sub.scheduled_plan, sub.cancel_at_period_end = None, False
        sub.current_period_start, sub.current_period_end = now, now + timedelta(days=30)
        db.add(sub)
        db.commit()


def clients_url(a) -> str:
    return f"/organizations/{a.org['id']}/agency/clients"


def add_client(a, name, **kw):
    r = a.post(clients_url(a), json={"name": name, **kw})
    assert r.status_code == 201, r.text
    return r.json()


# ------------------------------------------------------------------ the plan


def test_agency_plan_start_upgrade_schedule_and_renew(owner):
    org = owner.org["id"]
    p = owner.get(plan_url(owner)).json()
    cat = p["agency"]["catalogue"]
    assert p["agency"]["enabled"] is True and p["agency"]["items"] is None
    assert cat["base_price"] == 99 and cat["included_clients"] == 10 and cat["extra_client_price"] == 8
    assert {"key": "client_logins", "label": "client logins", "amount": 5} in cat["per_client"]

    set_balance(org, "500")
    pv = owner.post(f"{plan_url(owner)}/agency/preview", json={"items": {"clients": 12}}).json()
    assert pv["action"] == "start" and pv["price"] == 115 and pv["charge_now"] == 115
    assert pv["limits"]["applications"] == 13 and pv["limits"]["client_logins"] == 60
    assert sub_txs(org) == []

    r = agency(owner, 12, expected_charge=115)
    assert r.status_code == 200, r.text
    p = r.json()
    assert p["plan"] == "agency" and p["name"] == "Agency" and p["agency"]["items"] == {"clients": 12}
    assert p["agency"]["price"] == 115 and p["limits"]["chatbots"] == 36 and p["limits"]["members"] == 37
    assert p["next_charge"]["total"] == 115
    with SessionLocal() as db:
        assert plans.has_feature(db, org, "agency") and plans.has_feature(db, org, "ai_agents")
        assert plans.usage_multiplier(db, org) == Decimal("0.80")
        assert db.scalar(select(AuditLog.id).where(AuditLog.action == "billing.agency_plan_start"))

    # More clients mid-period: the difference for the rest of the period, now.
    r = agency(owner, 15)
    assert r.status_code == 200, r.text
    txs = sub_txs(org)
    assert len(txs) == 2 and txs[1].meta["prorated"] and Decimal("24") >= -txs[1].amount > Decimal("23")
    # Fewer clients: scheduled for the period end, nothing charged or refunded.
    p = agency(owner, 10).json()
    assert p["scheduled_plan"] == "agency" and p["agency"]["scheduled_items"] == {"clients": 10}
    assert p["agency"]["items"] == {"clients": 15} and len(sub_txs(org)) == 2
    assert p["next_charge"]["total"] == 99

    out = renew(period_end(org) + timedelta(seconds=1))
    assert out["renewed"] == 1
    with SessionLocal() as db:
        sub = subscriptions.get(db, org)
        assert sub.plan == "agency" and sub.custom_items == {"clients": 10} and sub.scheduled_plan is None
    assert sub_txs(org)[-1].amount == Decimal("-99")


def test_agency_plan_checks(owner, monkeypatch):
    set_balance(owner.org["id"], "50")
    for n in (9, 201, "ten"):
        r = agency(owner, n)
        assert r.status_code == 422, (n, r.text)
    r = agency(owner, 10)
    assert r.status_code == 422 and r.json()["error"]["code"] == "INSUFFICIENT_BALANCE"
    monkeypatch.setattr(settings, "AGENCY_ENABLED", False)
    set_balance(owner.org["id"], "500")
    r = agency(owner, 10)
    assert r.status_code == 422 and r.json()["error"]["code"] == "AGENCY_DISABLED"
    assert owner.get(plan_url(owner)).json()["agency"]["enabled"] is False


def test_pro_to_agency_credits_unused_pro_and_back_to_pro_credits_agency(owner):
    org = owner.org["id"]
    set_balance(org, "500")
    assert owner.post(plan_url(owner), json={"plan": "pro"}).status_code == 200  # $49
    pv = owner.post(f"{plan_url(owner)}/agency/preview", json={"items": {"clients": 10}}).json()
    assert pv["action"] == "switch" and 48 < pv["credit"] <= 49 and 50 <= pv["charge_now"] < 51
    r = agency(owner, 10)
    assert r.status_code == 200, r.text
    with SessionLocal() as db:
        w = wl.get_wallet(db, org)
        assert Decimal("400") < wl.dec(w.balance) <= Decimal("401")  # 500 - 49 + ~49 - 99
    credit = [t for t in sub_txs(org) if t.amount > 0]
    assert len(credit) == 1 and "Unused Pro plan time" in credit[0].description

    # Agency to Pro starts Pro now and credits the unused Agency month.
    r = owner.post(plan_url(owner), json={"plan": "pro"})
    assert r.status_code == 200, r.text
    assert r.json()["plan"] == "pro"
    assert "Unused Agency plan time" in [t for t in sub_txs(org) if t.amount > 0][-1].description


def test_switching_back_and_forth_in_one_second_still_charges_each_plan(owner, monkeypatch):
    """Starter -> Agency -> Pro -> Agency in the same second: each new month is paid for. (With one key per period
    the last switch found the first Agency charge, skipped its own, and the 200-client plan came free.)"""
    org = owner.org["id"]
    set_balance(org, "5000")
    fixed = utcnow().replace(microsecond=0)
    monkeypatch.setattr(subscriptions, "utcnow", lambda: fixed)
    assert agency(owner, 10).status_code == 200                                    # -99
    assert owner.post(plan_url(owner), json={"plan": "pro"}).status_code == 200    # +99 unused Agency, -49
    r = agency(owner, 200)                                                         # +49 unused Pro, -1619
    assert r.status_code == 200, r.text
    with SessionLocal() as db:
        assert Decimal("3380") <= wl.dec(wl.get_wallet(db, org).balance) <= Decimal("3382")
        assert subscriptions.get(db, org).custom_items == {"clients": 200}


def test_agency_to_custom_and_starter_wait_for_period_end(owner):
    org = owner.org["id"]
    make_agency(org)
    r = owner.post(f"{plan_url(owner)}/custom", json={"items": {"limits": {"members": 1}, "features": []}})
    assert r.status_code == 200 and r.json()["scheduled_plan"] == "custom" and r.json()["plan"] == "agency"
    r = owner.post(plan_url(owner), json={"plan": "starter"})
    assert r.json()["scheduled_plan"] == "starter" and r.json()["plan"] == "agency"


# ------------------------------------------------------------------ clients, logins and the dashboard


def test_client_role_needs_agency_and_has_its_own_seats(owner):
    org = owner.org["id"]
    make_pro(org)
    url = f"/organizations/{org}/invitations"
    r = owner.post(url, json={"email": "c1@example.com", "role": "client", "application_ids": [owner.app["id"]]})
    assert r.status_code == 422 and r.json()["error"]["code"] == "PLAN_FEATURE"
    assert "Agency plan" in r.json()["error"]["message"]
    assert owner.post(clients_url(owner), json={"name": "Alpha"}).status_code == 422  # not an agency yet

    make_agency(org)
    alpha = add_client(owner, "Alpha Dental", client_company="Alpha Dental Pvt Ltd",
                       client_contact_email="Boss@Alpha.example", invite=True)
    assert alpha["invitation"]["role"] == "client"
    token = token_from_last_email("boss@alpha.example", "/invite")
    from tests.conftest import Api

    boss = Api().register("boss@alpha.example", "Alpha Boss", invitation_token=token)
    with SessionLocal() as db:
        assert plans.count_usage(db, org, "members") == 1  # the owner; the client login doesn't take a team seat
        assert plans.count_usage(db, org, "client_logins") == 1
        app = db.get(Application, alpha["id"])
        assert app.kind == "client" and app.client_contact_email == "boss@alpha.example"
    apps = boss.get("/applications", params={"organization_id": org}).json()
    assert [a["id"] for a in apps] == [alpha["id"]] and apps[0]["role"] == "client" and apps[0]["kind"] == "client"
    perms = set(apps[0]["permissions"])
    assert {"crm.write", "chat.reply", "analytics.read"} <= perms
    assert not perms & {"settings.write", "campaigns.write", "automation.write", "members.read", "billing.read",
                        "outreach.write", "prospects.write", "ai.use", "audience.export", "agency.read"}
    # Client logins can't open the dashboard or change budgets.
    assert boss.get(clients_url(owner)).status_code == 403
    assert boss.patch(f"{clients_url(owner)}/{alpha['id']}", json={"budget_monthly": 1}).status_code == 403


def test_client_login_limit(owner, monkeypatch):
    org = owner.org["id"]
    make_agency(org, clients=10)
    monkeypatch.setitem(plans.AGENCY_PER_CLIENT, "client_logins", 0)  # no client logins at all
    a = add_client(owner, "Alpha")
    url = f"/organizations/{org}/invitations"
    r = owner.post(url, json={"email": "c1@example.com", "role": "client", "application_ids": [a["id"]]})
    assert r.status_code == 422 and r.json()["error"]["code"] == "PLAN_LIMIT"
    assert "client logins" in r.json()["error"]["message"]
    # Team seats are counted apart: a team member can still be invited.
    ok = owner.post(url, json={"email": "t1@example.com", "role": "viewer", "application_ids": [a["id"]]})
    assert ok.status_code == 201, ok.text


def test_dashboard_figures_visibility_and_statement(owner):
    org = owner.org["id"]
    make_agency(org)
    alpha = add_client(owner, "Alpha", budget_monthly="100", budget_mode="warn")
    beta = add_client(owner, "Beta")
    r = owner.post(f"/apps/{alpha['id']}/contacts", json={"email": "lead@x.example", "first_name": "Lead"})
    assert r.status_code == 201, r.text
    with SessionLocal() as db:
        w = wl.get_wallet(db, org)
        wl.post(db, w, "usage", Decimal("-30"), description="Calls", idempotency_key="u1", application_id=alpha["id"],
                channel="voice")
        wl.post(db, w, "usage", Decimal("-5"), description="Email", idempotency_key="u2", application_id=beta["id"],
                channel="email")
        db.commit()
    d = owner.get(clients_url(owner)).json()
    assert d["plan"] == "agency" and d["can_manage"] is True
    assert [c["name"] for c in d["clients"]] == ["Alpha", "Beta"] and [o["name"] for o in d["own"]] == ["Acme Main"]
    a = d["clients"][0]
    assert a["leads_7d"] == 1 and a["spend_month"] == 30 and a["budget"]["percent"] == 30
    assert {"key": "no_login", "level": "info", "label": "Client hasn't been invited"} in a["flags"]
    assert d["totals"]["clients"] == 2 and d["totals"]["spend_month"] == 35 and d["totals"]["leads_7d"] == 1

    s = owner.get(f"/organizations/{org}/agency/statement", params={"month": f"{utcnow():%Y-%m}"}).json()
    assert s["total"] == 35 and s["rows"][0]["by_channel"] == {"voice": 30.0}

    # An invited client who hasn't joined yet is told apart from one never invited.
    gamma = add_client(owner, "Gamma", client_contact_email="gamma@x.example", invite=True)
    g = next(c for c in owner.get(clients_url(owner)).json()["clients"] if c["id"] == gamma["id"])
    assert g["invitations_pending"] == 1 and g["client_logins"] == 0
    assert {"key": "no_login", "level": "info", "label": "Invitation not accepted yet"} in g["flags"]

    # An account manager sees only the clients they belong to.
    mgr = invite_and_join(owner, "mgr@example.com", "application_manager", [beta["id"]])
    d = mgr.get(clients_url(owner)).json()
    assert [c["name"] for c in d["clients"]] == ["Beta"] and d["can_manage"] is False
    assert mgr.post(clients_url(owner), json={"name": "Gamma"}).status_code == 403

    # Changing a client: kind, details and budget, audited.
    r = owner.patch(f"{clients_url(owner)}/{beta['id']}", json={"budget_monthly": "50", "budget_mode": "stop",
                                                              "client_company": "Beta LLP"})
    assert r.status_code == 200 and r.json()["budget_mode"] == "stop" and r.json()["budget_monthly"] == 50
    assert owner.patch(f"{clients_url(owner)}/{beta['id']}", json={"budget_monthly": "-1"}).status_code == 422
    r = owner.patch(f"{clients_url(owner)}/{owner.app['id']}", json={"kind": "client"})
    assert r.json()["kind"] == "client"
    with SessionLocal() as db:
        assert db.scalar(select(AuditLog.id).where(AuditLog.action == "agency.client_updated"))


def test_only_owners_give_a_client_login_another_workspace_and_counts_stay_private(owner):
    org = owner.org["id"]
    make_agency(org)
    add_client(owner, "Alpha", client_contact_email="boss@alpha.example", invite=True)
    beta = add_client(owner, "Beta")
    from tests.conftest import Api

    boss = Api().register("boss@alpha.example", "Alpha Boss",
                          invitation_token=token_from_last_email("boss@alpha.example", "/invite"))
    # The client sees one workspace, not how many clients the agency has.
    mine = next(o for o in boss.get("/organizations").json() if o["id"] == org)
    assert mine["role"] == "client" and mine["application_count"] == 1
    # An account manager of Beta can't let Alpha's login into Beta; an owner can.
    mgr = invite_and_join(owner, "mgr@example.com", "application_manager", [beta["id"]])
    r = mgr.post(f"/applications/{beta['id']}/members", json={"user_id": boss.user["id"]})
    assert r.status_code == 403 and r.json()["error"]["code"] == "CLIENT_ACCESS_OWNER_ONLY", r.text
    assert owner.post(f"/applications/{beta['id']}/members", json={"user_id": boss.user["id"]}).status_code == 204


# ------------------------------------------------------------------ budgets


def test_stop_budget_blocks_only_that_client_and_alerts_once(owner):
    org = owner.org["id"]
    make_agency(org)
    set_balance(org, "1000")
    alpha = add_client(owner, "Alpha", budget_monthly="100", budget_mode="stop")
    beta = add_client(owner, "Beta")
    with SessionLocal() as db:
        w = wl.get_wallet(db, org)
        assert wl.available(db, w, alpha["id"]) == 100 and wl.available(db, w, beta["id"]) == 1000
        wl.post(db, w, "usage", Decimal("-85"), description="Calls", idempotency_key="a1", application_id=alpha["id"])
        db.commit()
        assert wl.available(db, w, alpha["id"]) == 15
        alerts = db.scalars(select(Notification).where(Notification.type == "client_budget_alert")).all()
        assert len(alerts) == 1 and "80%" in alerts[0].title
        # A campaign needing more than what's left is refused with a clear reason; the other client is unaffected.
        with pytest.raises(Exception) as exc:
            wl.place_hold(db, org, alpha["id"], "email_campaign", "c1", Decimal("20"), w.currency, "Campaign")
        assert getattr(exc.value, "code", None) == "BUDGET_REACHED"
        wl.place_hold(db, org, beta["id"], "email_campaign", "c2", Decimal("20"), w.currency, "Campaign")
        wl.post(db, w, "usage", Decimal("-20"), description="Calls", idempotency_key="a2", application_id=alpha["id"])
        wl.post(db, w, "usage", Decimal("-1"), description="Calls", idempotency_key="a3", application_id=alpha["id"])
        db.commit()
        assert wl.available(db, w, alpha["id"]) == 0 and not wl.can_spend(db, org, alpha["id"])
        assert wl.can_spend(db, org, beta["id"]) and wl.can_spend(db, org)
        reached = db.scalars(select(Notification).where(Notification.type == "client_budget_reached")).all()
        assert len(reached) == 1 and "paused" in reached[0].body  # once, not on every charge
        with pytest.raises(Exception) as exc:
            budgets.require(db, org, alpha["id"])
        assert exc.value.code == "BUDGET_REACHED"

    # Raising the budget lets spending continue straight away.
    owner.patch(f"{clients_url(owner)}/{alpha['id']}", json={"budget_monthly": "200"})
    with SessionLocal() as db:
        assert wl.available(db, wl.get_wallet(db, org), alpha["id"]) == 94


def test_running_campaign_counts_once_and_budget_lapses_off_the_agency_plan(owner):
    from app.models.billing import UsageSettlement, WalletHold

    org = owner.org["id"]
    make_agency(org)
    set_balance(org, "5000")
    alpha = add_client(owner, "Alpha", budget_monthly="1000", budget_mode="stop")
    with SessionLocal() as db:
        w = wl.get_wallet(db, org)
        # A launched campaign's hold of 600 (added directly, so the plan's usage discount doesn't change it).
        db.add(WalletHold(wallet_id=w.id, application_id=alpha["id"], reference_type="email_campaign",
                          reference_id="camp1", description="Campaign", amount=Decimal("600")))
        db.flush()
        assert wl.available(db, w, alpha["id"]) == 400
        # The campaign has run part-way: 400 of its 600 hold is charged. 400 spent + 200 still held, not 400 + 600.
        db.add(UsageSettlement(wallet_id=w.id, channel="email", campaign_id="camp1", charged=Decimal("400")))
        wl.post(db, w, "usage", Decimal("-400"), description="Email usage", idempotency_key="camp1:400",
                application_id=alpha["id"], channel="email", reference_type="email_campaign", reference_id="camp1")
        db.commit()
        assert budgets.cap(db, org, alpha["id"]) == 400
    a = next(c for c in owner.get(clients_url(owner)).json()["clients"] if c["id"] == alpha["id"])
    assert a["spend_month"] == 600 and a["budget"]["percent"] == 60 and not a["budget"]["reached"]

    # Off the Agency plan there is no Clients page to raise a budget from, so a "stop" budget no longer blocks.
    with SessionLocal() as db:
        wl.post(db, wl.get_wallet(db, org), "usage", Decimal("-400"), description="More", idempotency_key="more",
                application_id=alpha["id"])
        db.commit()
        assert budgets.cap(db, org, alpha["id"]) == 0
        sub = subscriptions.get(db, org)
        sub.plan, sub.custom_items = "starter", None
        db.commit()
        assert budgets.cap(db, org, alpha["id"]) is None
        budgets.require(db, org, alpha["id"], 50)  # no error


def test_warn_budget_never_blocks(owner):
    org = owner.org["id"]
    make_agency(org)
    set_balance(org, "1000")
    alpha = add_client(owner, "Alpha", budget_monthly="10", budget_mode="warn")
    with SessionLocal() as db:
        w = wl.get_wallet(db, org)
        wl.post(db, w, "usage", Decimal("-50"), description="Calls", idempotency_key="a1", application_id=alpha["id"])
        db.commit()
        assert wl.available(db, w, alpha["id"]) == 950
        budgets.require(db, org, alpha["id"], 100)  # no error
        n = db.scalars(select(Notification).where(Notification.type == "client_budget_reached")).all()
        assert len(n) == 1 and "only warns" in n[0].body


# ------------------------------------------------------------------ isolation between clients

SECRET_NAME = "Rival Clinic Zeta"
SECRET_LEAD = "zeta-secret-lead@rival.example"


def _fill(path: str, values: dict) -> str | None:
    """The path with its parameters filled in, or None if it has one we have no value for."""
    for name in re.findall(r"{(\w+)(?::\w+)?}", path):
        if name not in values:
            return None
        path = re.sub(r"{" + name + r"(?::\w+)?}", values[name], path)
    return path


def _get_paths() -> list[str]:
    return sorted({r.path for r in fastapi_app.routes if "GET" in getattr(r, "methods", set())
                   and r.path.startswith("/api/v1/")})


def test_client_login_sees_nothing_of_another_client(owner):
    org = owner.org["id"]
    make_agency(org)
    alpha = add_client(owner, "Alpha Dental", client_contact_email="boss@alpha.example", invite=True)
    rival = add_client(owner, SECRET_NAME, client_company="Zeta Holdings")
    r = owner.post(f"/apps/{rival['id']}/contacts", json={"email": SECRET_LEAD, "first_name": "Zeta"})
    assert r.status_code == 201, r.text
    from tests.conftest import Api

    boss = Api().register("boss@alpha.example", "Alpha Boss",
                          invitation_token=token_from_last_email("boss@alpha.example", "/invite"))
    secrets = (rival["id"], SECRET_NAME, "Zeta Holdings", SECRET_LEAD)

    checked_org = checked_app = 0
    for path in _get_paths():
        url = path.removeprefix("/api/v1")
        if url.startswith(("/admin", "/health")):  # ops checks: no tenant data, and 503 on a stale test backup
            continue
        # Organization-level and personal endpoints: whatever they answer must not mention the other client.
        if "{app_id}" not in url and "{application_id}" not in url:
            filled = _fill(url, {"organization_id": org, "org_id": org})
            if filled is None:
                continue
            r = boss.get(filled)
            assert r.status_code < 500, (filled, r.status_code, r.text[:300])
            if r.status_code == 200:
                body = r.text
                leaked = [s for s in secrets if s in body]
                assert not leaked, f"{filled} shows another client: {leaked}"
            checked_org += 1
            continue
        # The other client's own endpoints: refused.
        filled = _fill(url, {"organization_id": org, "org_id": org, "app_id": rival["id"],
                             "application_id": rival["id"]})
        if filled is None:
            continue
        r = boss.get(filled)
        assert r.status_code in (401, 403, 404, 422), (filled, r.status_code, r.text[:300])
        assert not any(s in r.text for s in secrets[1:]), filled
        checked_app += 1
    assert checked_org > 20 and checked_app > 100, (checked_org, checked_app)
    # And their own workspace works.
    assert boss.get(f"/apps/{alpha['id']}/contacts").status_code == 200
