"""Sales rep role: record-level visibility ("own records only"). A rep sees and changes only the contacts and deals
they own, the tasks assigned to them, companies linked to those, and chats assigned to them, everywhere: lists, ids,
updates, search, dashboard and report numbers, the AI assistant's tools. They can't export, import, bulk-delete or
manage CRM settings, and the role is Pro (existing reps keep working after a downgrade)."""
import secrets

import pytest
from sqlalchemy import select

from app.core.database import SessionLocal
from app.core.permissions import Perm, Role, can_assign, permissions_for
from app.models import Contact, Deal, User
from app.models.chat import ChatBot, ChatConversation, ChatVisitor
from app.services.ai_team import tools
from app.services.ai_team.registry import ToolError
from app.services.billing import plans
from app.services.tenancy import resolve_app_context
from app.services.visibility import ownership_scope
from tests.conftest import invite_and_join, make_pro


@pytest.fixture
def team(owner):
    """Owner (sees everything) and two sales reps in one application, with records owned by each of them."""
    a = owner
    a.app_id = a.app["id"]
    a.base = f"/apps/{a.app_id}"
    a.c = f"{a.base}/crm"
    rep = invite_and_join(a, "rep@example.com", "sales_rep", [a.app_id])
    rep2 = invite_and_join(a, "rep2@example.com", "sales_rep", [a.app_id])
    for x in (rep, rep2):
        x.app_id, x.base, x.c = a.app_id, a.base, a.c
    a.rep, a.rep2 = rep, rep2
    a.mine = contact(a, "Mira", owner_id=rep.user["id"])
    a.theirs = contact(a, "Tara", owner_id=rep2.user["id"])
    a.unowned = contact(a, "Uma")
    a.co_mine = company(a, "Mira Exports")
    a.co_other = company(a, "Other Traders")
    assert a.patch(f"{a.c}/contacts/{a.mine['id']}", json={"company_id": a.co_mine["id"]}).status_code == 200
    a.deal_mine = deal(a, "Mira order", rep.user["id"], a.mine["id"], 50_000)
    a.deal_theirs = deal(a, "Tara order", rep2.user["id"], a.theirs["id"], 70_000)
    a.task_mine = task(a, "Call Mira", rep.user["id"], contact_id=a.mine["id"])
    a.task_theirs = task(a, "Call Tara", rep2.user["id"], contact_id=a.theirs["id"])
    return a


def contact(a, first: str, **kw) -> dict:
    r = a.post(f"{a.base}/contacts", json={"first_name": first, "email": f"{first.lower()}@example.com", **kw})
    assert r.status_code == 201, r.text
    return r.json()


def company(a, name: str) -> dict:
    r = a.post(f"{a.c}/companies", json={"name": name, "allow_duplicate": True})
    assert r.status_code == 201, r.text
    return r.json()


def deal(a, title: str, owner_id: str, contact_id: str, amount: int) -> dict:
    r = a.post(f"{a.c}/deals", json={"title": title, "owner_id": owner_id, "contact_id": contact_id,
                                     "amount": amount})
    assert r.status_code == 201, r.text
    return r.json()


def task(a, title: str, assignee_id: str, **kw) -> dict:
    r = a.post(f"{a.c}/tasks", json={"title": title, "assignee_id": assignee_id, **kw})
    assert r.status_code == 201, r.text
    return r.json()


def ids(page: dict) -> set[str]:
    return {x["id"] for x in page["items"]}


def ctx_for(user_id: str, app_id: str, db):
    return resolve_app_context(db, db.get(User, user_id), app_id)


# ------------------------------------------------------------------ the role


def test_role_definition_and_hierarchy():
    perms = permissions_for(Role.SALES_REP)
    assert {Perm.CRM_READ, Perm.CRM_WRITE, Perm.AUDIENCE_READ, Perm.AUDIENCE_WRITE, Perm.CHAT_REPLY} <= perms
    assert not perms & {Perm.AUDIENCE_EXPORT, Perm.CRM_MANAGE, Perm.CAMPAIGNS_READ, Perm.AUTOMATION_READ,
                        Perm.FORMS_READ, Perm.ANALYTICS_READ, Perm.BILLING_READ, Perm.MEMBERS_READ,
                        Perm.SETTINGS_READ, Perm.CHAT_WRITE, Perm.PRIVACY_MANAGE, Perm.AI_MANAGE}
    assert can_assign(Role.ADMIN, Role.SALES_REP) and can_assign(Role.OWNER, Role.SALES_REP)
    assert not can_assign(Role.SALES_REP, Role.SALES_REP) and not can_assign(Role.VIEWER, Role.SALES_REP)
    assert "sales_rep_role" in plans.FEATURES and "sales_rep_role" in plans.PLANS[plans.PRO]["includes"]


def test_role_is_seeded_and_listed(owner):
    roles = {r["key"]: r for r in owner.get(f"/organizations/{owner.org['id']}/roles").json()}
    rep = roles["sales_rep"]
    assert rep["name"] == "Sales rep" and not rep["is_org_wide"] and rep["assignable"]
    assert "crm.write" in rep["permissions"] and "audience.export" not in rep["permissions"]


# ------------------------------------------------------------------ lists, ids, updates


def test_rep_lists_only_their_own_records(team):
    a, rep = team, team.rep
    assert ids(rep.get(f"{a.base}/contacts").json()) == {a.mine["id"]}
    assert ids(rep.get(f"{a.c}/leads").json()) == {a.mine["id"]}
    assert ids(rep.get(f"{a.c}/deals").json()) == {a.deal_mine["id"]}
    assert ids(rep.get(f"{a.c}/tasks", params={"status": "all"}).json()) == {a.task_mine["id"]}
    assert ids(rep.get(f"{a.c}/companies").json()) == {a.co_mine["id"]}
    board = rep.get(f"{a.c}/board").json()
    on_board = {d["id"] for col in board["columns"] for d in col["deals"]}
    assert on_board == {a.deal_mine["id"]}
    assert sum(col["count"] for col in board["columns"]) == 1 and float(board["open_total"]) == 50_000
    # Search never reaches past their own records.
    assert rep.get(f"{a.base}/contacts", params={"search": "tara"}).json()["total"] == 0
    assert rep.get(f"{a.c}/deals", params={"search": "Tara"}).json()["total"] == 0
    # The owner still sees everything.
    assert len(ids(a.get(f"{a.base}/contacts").json())) == 3
    assert len(ids(a.get(f"{a.c}/deals").json())) == 2


def test_rep_gets_404_for_others_records(team):
    a, rep = team, team.rep
    for url in (f"{a.base}/contacts/{a.theirs['id']}", f"{a.base}/contacts/{a.unowned['id']}",
                f"{a.c}/contacts/{a.theirs['id']}", f"{a.base}/contacts/{a.theirs['id']}/activity",
                f"{a.c}/deals/{a.deal_theirs['id']}", f"{a.c}/tasks/{a.task_theirs['id']}",
                f"{a.c}/companies/{a.co_other['id']}"):
        assert rep.get(url).status_code == 404, url
    r = rep.get(f"{a.c}/timeline", params={"contact_id": a.theirs["id"]})
    assert r.status_code == 404
    assert rep.get(f"{a.base}/contacts/{a.mine['id']}").status_code == 200
    assert rep.get(f"{a.c}/deals/{a.deal_mine['id']}").status_code == 200
    assert rep.get(f"{a.c}/companies/{a.co_mine['id']}").status_code == 200
    assert rep.get(f"{a.c}/timeline", params={"contact_id": a.mine["id"]}).status_code == 200


def test_rep_cannot_change_others_records(team):
    a, rep = team, team.rep
    assert rep.patch(f"{a.base}/contacts/{a.theirs['id']}", json={"city": "Pune"}).status_code == 404
    assert rep.patch(f"{a.c}/deals/{a.deal_theirs['id']}", json={"amount": 1}).status_code == 404
    assert rep.post(f"{a.c}/deals/{a.deal_theirs['id']}/close",
                    json={"outcome": "won"}).status_code == 404
    assert rep.patch(f"{a.c}/tasks/{a.task_theirs['id']}", json={"status": "done"}).status_code == 404
    assert rep.delete(f"{a.base}/contacts/{a.theirs['id']}").status_code == 404
    assert rep.post(f"{a.c}/notes", json={"body": "hi", "contact_id": a.theirs["id"]}).status_code == 404
    # A linked company they don't own can be read but not edited.
    assert rep.patch(f"{a.c}/companies/{a.co_mine['id']}", json={"city": "Pune"}).status_code == 403
    # Bulk actions by id only touch their own contacts.
    tag = a.post(f"{a.base}/tags", json={"name": "VIP"}).json()
    r = rep.post(f"{a.base}/contacts/bulk", json={"action": "add_tag", "tag_id": tag["id"],
                                                  "contact_ids": [a.mine["id"], a.theirs["id"]]})
    assert r.status_code == 200 and r.json() == {"matched": 1, "affected": 1}
    # Their own records stay editable.
    assert rep.patch(f"{a.base}/contacts/{a.mine['id']}", json={"city": "Pune"}).status_code == 200
    assert rep.patch(f"{a.c}/deals/{a.deal_mine['id']}", json={"amount": 60_000}).status_code == 200
    assert rep.patch(f"{a.c}/tasks/{a.task_mine['id']}", json={"status": "done"}).status_code == 200
    with SessionLocal() as db:
        assert db.get(Contact, a.theirs["id"]).city is None
        assert float(db.get(Deal, a.deal_theirs["id"]).amount) == 70_000


def test_creating_as_rep_makes_them_the_owner(team):
    a, rep = team, team.rep
    c = contact(rep, "Neha")
    assert c["owner_id"] == rep.user["id"]
    r = rep.post(f"{a.c}/deals", json={"title": "Neha order", "contact_id": c["id"], "amount": 1000})
    assert r.status_code == 201 and r.json()["owner"]["id"] == rep.user["id"]
    t = rep.post(f"{a.c}/tasks", json={"title": "Follow up", "contact_id": c["id"]})
    assert t.status_code == 201 and t.json()["assignee"]["id"] == rep.user["id"]
    assert c["id"] in ids(rep.get(f"{a.base}/contacts").json())
    # Linking a deal to someone else's contact is refused (the contact doesn't exist for them).
    r = rep.post(f"{a.c}/deals", json={"title": "Grab", "contact_id": a.theirs["id"]})
    assert r.status_code == 404
    # A duplicate of a teammate's contact doesn't reveal which contact it is.
    dup = rep.post(f"{a.base}/contacts", json={"first_name": "T", "email": "tara@example.com"})
    assert dup.status_code == 409 and "contact_id" not in (dup.json()["error"].get("details") or {})


def test_rep_cannot_export_import_bulk_delete_or_manage_settings(team):
    a, rep = team, team.rep
    assert rep.get(f"{a.base}/contacts/export").status_code == 403
    r = rep.post(f"{a.base}/contacts/import", files={"file": ("c.csv", b"email\nx@example.com\n", "text/csv")})
    assert r.status_code == 403
    assert rep.get(f"{a.base}/imports").status_code == 403
    r = rep.post(f"{a.base}/contacts/bulk", json={"action": "delete", "contact_ids": [a.mine["id"]]})
    assert r.status_code == 403
    r = rep.post(f"{a.base}/contacts/bulk", json={"action": "add_tag", "tag_id": "x", "filters": {}})
    assert r.status_code == 403
    assert rep.get(f"{a.base}/contacts/duplicates").status_code == 403
    assert rep.post(f"{a.base}/lists", json={"name": "Mine"}).status_code == 403
    assert rep.post(f"{a.base}/tags", json={"name": "Hot"}).status_code == 403
    assert rep.post(f"{a.c}/pipelines", json={"name": "Second"}).status_code == 403
    assert rep.patch(f"{a.c}/settings", json={"sla_enabled": True}).status_code == 403
    assert rep.post(f"{a.c}/deal-fields", json={"key": "po", "label": "PO", "data_type": "text"}).status_code == 403
    assert rep.get(f"{a.base}/prospects/searches").status_code == 403
    assert rep.get(f"{a.base}/email/campaigns").status_code == 403
    assert rep.get(f"{a.base}/automation/workflows").status_code in (403, 404)
    assert rep.get(f"{a.base}/forms").status_code == 403
    assert rep.get(f"{a.base}/analytics").status_code == 403
    assert rep.get(f"{a.base}/chat/analytics").status_code == 403
    assert rep.get(f"/organizations/{a.org['id']}/members").status_code == 403
    assert rep.get(f"{a.c}/reports/lead-sources/export.csv").status_code == 403


# ------------------------------------------------------------------ numbers


def test_reports_and_dashboard_count_only_their_own(team):
    a, rep = team, team.rep
    ov = rep.get(f"{a.c}/reports/overview").json()
    assert ov["open_deals"] == 1 and float(ov["open_amount"]) == 50_000
    assert a.get(f"{a.c}/reports/overview").json()["open_deals"] == 2
    lb = rep.get(f"{a.c}/reports/leaderboard").json()["rows"]
    assert [r["owner"]["id"] for r in lb] == [rep.user["id"]]
    fc = rep.get(f"{a.c}/reports/forecast").json()
    assert fc["no_close_date"]["deals"] == 1
    src = rep.get(f"{a.c}/reports/lead-sources").json()
    assert src["totals"]["leads"] == 1
    aud = rep.get(f"{a.base}/audience/overview").json()
    assert aud["total"] == 1 and aud["recent_imports"] == []
    dash = rep.get(f"{a.base}/dashboard")
    assert dash.status_code == 200, dash.text
    d = dash.json()
    assert d["audience"]["total"] == 1 and d["channels"]["audience"]["count_30d"] == 1
    assert d["your_role"] == "sales_rep"
    # Recent activity shows only what the rep did, not the owner's work on every record.
    assert all(x["actor_name"] in (None, "Rep") for x in d["recent_activity"])
    assert rep.get(f"{a.c}/contacts/{a.mine['id']}").json()["open_deals"] == 1
    tags = a.post(f"{a.base}/tags", json={"name": "Hot"}).json()
    a.post(f"{a.base}/contacts/bulk", json={"action": "add_tag", "tag_id": tags["id"],
                                            "contact_ids": [a.mine["id"], a.theirs["id"], a.unowned["id"]]})
    counts = {t["id"]: t["contact_count"] for t in rep.get(f"{a.base}/tags").json()}
    assert counts[tags["id"]] == 1
    assert {t["id"]: t["contact_count"] for t in a.get(f"{a.base}/tags").json()}[tags["id"]] == 3


def test_company_counts_and_contacts_are_scoped(team):
    a, rep = team, team.rep
    # A teammate's contact at the same company.
    assert a.patch(f"{a.c}/contacts/{a.theirs['id']}", json={"company_id": a.co_mine["id"]}).status_code == 200
    co = rep.get(f"{a.c}/companies/{a.co_mine['id']}").json()
    assert co["contact_count"] == 1
    people = rep.get(f"{a.c}/companies/{a.co_mine['id']}/contacts").json()
    assert [p["id"] for p in people] == [a.mine["id"]]
    assert a.get(f"{a.c}/companies/{a.co_mine['id']}").json()["contact_count"] == 2


# ------------------------------------------------------------------ chat


def test_rep_sees_only_chats_assigned_to_them(team):
    a, rep = team, team.rep
    with SessionLocal() as db:
        bot = ChatBot(organization_id=a.org["id"], application_id=a.app_id, public_key=secrets.token_hex(8),
                      name="Site bot")
        db.add(bot)
        db.flush()
        convs = {}
        for key, assignee in (("mine", rep.user["id"]), ("other", a.user["id"]), ("waiting", None)):
            v = ChatVisitor(organization_id=a.org["id"], application_id=a.app_id, bot_id=bot.id, name=key)
            db.add(v)
            db.flush()
            c = ChatConversation(organization_id=a.org["id"], application_id=a.app_id, bot_id=bot.id,
                                 visitor_id=v.id, status="waiting" if assignee is None else "open",
                                 assignee_id=assignee)
            db.add(c)
            db.flush()
            convs[key] = c.id
        db.commit()
    page = rep.get(f"{a.base}/chat/inbox/conversations", params={"filter": "all"})
    assert page.status_code == 200, page.text
    assert {x["id"] for x in page.json()["items"]} == {convs["mine"]}
    assert rep.get(f"{a.base}/chat/inbox/conversations/{convs['mine']}").status_code == 200
    assert rep.get(f"{a.base}/chat/inbox/conversations/{convs['other']}").status_code == 404
    assert rep.get(f"{a.base}/chat/inbox/conversations/{convs['waiting']}").status_code == 404
    assert len(a.get(f"{a.base}/chat/inbox/conversations", params={"filter": "all"}).json()["items"]) == 3


# ------------------------------------------------------------------ AI assistant


def test_assistant_tools_respect_the_same_scope(team):
    a, rep = team, team.rep
    with SessionLocal() as db:
        rctx = ctx_for(rep.user["id"], a.app_id, db)
        out = tools.run_read(db, rctx, "search_contacts", {"query": ""})
        assert {c["id"] for c in out["data"]["contacts"]} == {a.mine["id"]}
        assert tools.run_read(db, rctx, "search_contacts", {"query": "Tara"})["data"]["total"] == 0
        with pytest.raises(ToolError) as exc:
            tools.run_read(db, rctx, "get_contact", {"contact_id": a.theirs["id"]})
        assert exc.value.code == "NOT_FOUND"
        with pytest.raises(ToolError):
            tools.run_read(db, rctx, "get_contact", {"query": "Tara"})
        assert tools.run_read(db, rctx, "get_contact", {"query": "Mira"})["data"]["id"] == a.mine["id"]
        deals = tools.run_read(db, rctx, "crm_deals", {})["data"]
        assert sum(s["count"] for s in deals["stages"]) == 1
        tasks = tools.run_read(db, rctx, "crm_tasks", {"due": "all", "assignee": "all"})["data"]
        assert {t["id"] for t in tasks["tasks"]} == {a.task_mine["id"]}
        with pytest.raises(ToolError) as exc:
            tools.prepare(db, rctx, "create_note", {"body": "x", "deal_query": "Tara order"})
        assert exc.value.code == "NOT_FOUND"
        # The owner's assistant still sees everyone.
        octx = ctx_for(a.user["id"], a.app_id, db)
        assert tools.run_read(db, octx, "search_contacts", {"query": ""})["data"]["total"] == 3


def test_scope_helper_is_none_for_full_access_roles(team):
    with SessionLocal() as db:
        octx = ctx_for(team.user["id"], team.app_id, db)
        rctx = ctx_for(team.rep.user["id"], team.app_id, db)
        assert ownership_scope(octx, Contact) is None and ownership_scope(octx, Deal) is None
        assert ownership_scope(rctx, Contact) is not None
        # Nothing hides from the background/system context (no user).
        mine = db.scalars(select(Contact.id).where(ownership_scope(rctx, Contact))).all()
        assert set(mine) == {team.mine["id"]}


def test_mentions_only_notify_people_who_can_see_the_record(team):
    from app.models import Notification

    a, rep, rep2 = team, team.rep, team.rep2
    body = f"@[Rep]({rep.user['id']}) and @[Rep2]({rep2.user['id']}) please look"
    assert a.post(f"{a.c}/notes", json={"body": body, "contact_id": a.mine["id"]}).status_code == 201
    with SessionLocal() as db:
        told = set(db.scalars(select(Notification.user_id).where(Notification.type == "crm_mention")))
    assert told == {rep.user["id"]}


# ------------------------------------------------------------------ plan gate


@pytest.mark.real_plans
def test_starter_cannot_invite_or_assign_sales_reps(owner):
    a = owner
    app_id = a.app["id"]
    r = a.post(f"/organizations/{a.org['id']}/invitations",
               json={"email": "rep@example.com", "role": "sales_rep", "application_ids": [app_id]})
    assert r.status_code == 422 and r.json()["error"]["code"] == "PLAN_FEATURE"
    assert r.json()["error"]["details"]["feature"] == "sales_rep_role"
    viewer = invite_and_join(a, "v@example.com", "campaign_manager", [app_id])
    members = a.get(f"/organizations/{a.org['id']}/members").json()["items"]
    mid = next(m["id"] for m in members if m["user"]["id"] == viewer.user["id"])
    r = a.patch(f"/organizations/{a.org['id']}/members/{mid}", json={"role": "sales_rep"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "PLAN_FEATURE"
    r = a.post(f"/applications/{app_id}/members", json={"user_id": viewer.user["id"], "role": "sales_rep"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "PLAN_FEATURE"


@pytest.mark.real_plans
def test_downgrade_keeps_existing_sales_reps(owner):
    a = owner
    app_id = a.app["id"]
    make_pro(a.org["id"])
    rep = invite_and_join(a, "rep@example.com", "sales_rep", [app_id])
    from app.models.billing import Subscription

    with SessionLocal() as db:  # back to Starter
        db.delete(db.scalar(select(Subscription).where(Subscription.organization_id == a.org["id"])))
        db.commit()
    with SessionLocal() as db:
        assert plans.current_plan(db, a.org["id"])["key"] == plans.STARTER
    # The rep still works their own leads...
    rep.base = f"/apps/{app_id}"
    r = rep.post(f"{rep.base}/contacts", json={"first_name": "Ravi", "email": "ravi@example.com"})
    assert r.status_code == 201 and r.json()["owner_id"] == rep.user["id"]
    assert rep.get(f"{rep.base}/contacts").json()["total"] == 1
    # ...an admin can still edit them (keeping the role) but can't make anyone new a sales rep.
    members = a.get(f"/organizations/{a.org['id']}/members").json()["items"]
    mid = next(m["id"] for m in members if m["user"]["id"] == rep.user["id"])
    assert a.patch(f"/organizations/{a.org['id']}/members/{mid}",
                   json={"role": "sales_rep", "application_ids": [app_id]}).status_code == 200
    r = a.post(f"/organizations/{a.org['id']}/invitations",
               json={"email": "rep2@example.com", "role": "sales_rep", "application_ids": [app_id]})
    assert r.status_code == 422 and r.json()["error"]["code"] == "PLAN_FEATURE"


def test_app_role_cannot_lift_own_records_scope(team):
    """An org-level sales rep given a lower app-level role (viewer) must not start seeing every record."""
    a, rep = team, team.rep
    r = a.post(f"/applications/{a.app_id}/members", json={"user_id": rep.user["id"], "role": "viewer"})
    assert r.status_code == 204, r.text
    assert ids(rep.get(f"{a.base}/contacts").json()) == {a.mine["id"]}
