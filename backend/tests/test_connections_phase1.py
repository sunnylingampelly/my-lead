"""Module connections, phase 1: deals given to someone or won tell their owner; a missed first response reaches the
people who manage the CRM (and an unowned lead reaches only them); an overdue task gets a second alert; alert times
are in the application's time zone; the new automation and AI-agent triggers exist; and the "move deals from
quotes" rule can be switched off."""
from datetime import timedelta

from sqlalchemy import select, update

from app.core.database import SessionLocal
from app.models import Contact, CrmTask, Notification
from app.services import email_alerts
from app.services.ai_team.runner import CRM_EVENTS
from app.services.automation.graph import CRM_TRIGGERS, TRIGGER_NAMES
from app.services.crm import leads
from app.utils.time import local_text, utcnow
from tests.conftest import invite_and_join
from tests.test_crm import _contact, crm  # noqa: F401 - `crm` is a fixture
from tests.test_quotes import ITEMS, SETTINGS, _deal, _public


def _notes(user_id: str, type_: str) -> list[Notification]:
    with SessionLocal() as db:
        return list(db.scalars(select(Notification).where(Notification.user_id == user_id,
                                                          Notification.type == type_)))


def test_deal_assigned_and_won_tell_the_owner(crm):  # noqa: F811
    a = crm
    rep = invite_and_join(a, "rep@example.com", "campaign_manager", [a.app_id])
    d = _deal(a)
    assert a.patch(f"{a.c}/deals/{d['id']}", json={"owner_id": rep.user["id"]}).status_code == 200
    [n] = _notes(rep.user["id"], "crm_deal_assigned")
    assert "Rooftop solar" in n.title and "150,000" in n.body and n.link.endswith(d["id"])
    a.post(f"{a.c}/deals/{d['id']}/close", json={"outcome": "won"})
    assert _notes(rep.user["id"], "crm_deal_won")
    assert not _notes(a.user["id"], "crm_deal_won")  # the person who won it isn't told


def test_missed_first_response_escalates_to_crm_managers(crm):  # noqa: F811
    a = crm
    rep = invite_and_join(a, "rep2@example.com", "campaign_manager", [a.app_id])
    owned = _contact(a, "Kiran")
    unowned = _contact(a, "Meena")
    past = utcnow() - timedelta(minutes=5)
    with SessionLocal() as db:
        db.execute(update(Contact).where(Contact.id == owned["id"]).values(owner_id=rep.user["id"], sla_due_at=past))
        db.execute(update(Contact).where(Contact.id == unowned["id"]).values(owner_id=None, sla_due_at=past))
        db.commit()
        leads.breach_slas(db, a.app_id)
        db.commit()
    assert _notes(rep.user["id"], "crm_sla_breached")
    esc = _notes(a.user["id"], "crm_sla_escalated")  # the org owner manages the CRM
    bodies = {n.title.split(": ", 1)[1]: n.body for n in esc}
    assert "hasn't responded yet" in bodies["Kiran"] and "Nobody owns this lead" in bodies["Meena"]
    assert not _notes(rep.user["id"], "crm_sla_escalated")


def test_overdue_task_gets_a_second_alert(crm):  # noqa: F811
    a = crm
    rep = invite_and_join(a, "rep3@example.com", "campaign_manager", [a.app_id])
    r = a.post(f"{a.c}/tasks", json={"title": "Call Ravi", "assignee_id": rep.user["id"],
                                     "due_at": (utcnow() + timedelta(minutes=10)).isoformat()})
    assert r.status_code == 201, r.text
    tid = r.json()["id"]
    [assigned] = _notes(rep.user["id"], "crm_task_assigned")
    assert assigned.body.startswith("Due ") and assigned.body.endswith("IST")  # the app's time zone, not UTC
    with SessionLocal() as db:
        leads.remind_tasks(db, a.app_id)  # due soon
        db.commit()
        db.execute(update(CrmTask).where(CrmTask.id == tid).values(due_at=utcnow() - timedelta(minutes=1)))
        db.commit()
        leads.remind_tasks(db, a.app_id)  # now overdue: once
        leads.remind_tasks(db, a.app_id)
        db.commit()
    assert [n.title for n in _notes(rep.user["id"], "crm_task_due")] == ["Due soon: Call Ravi"]
    got = _notes(rep.user["id"], "crm_task_overdue")
    assert len(got) == 1, [(n.title, n.created_at, n.link) for n in got]


def test_quote_rules_can_be_switched_off(crm):  # noqa: F811
    a = crm
    a.patch(f"{a.c}/quote-settings", json={**SETTINGS, "auto_deal_rules": False})
    assert a.get(f"{a.c}/quote-settings").json()["auto_deal_rules"] is False
    d = _deal(a)
    q = a.post(f"{a.c}/deals/{d['id']}/quotes", json={"items": ITEMS}).json()
    a.post(f"{a.c}/quotes/{q['id']}/send")
    token = q["public_url"].rsplit("/", 1)[1]
    _public(f"quotes/{token}/accept", method="POST", data={"name": "Ravi"})
    deal = a.get(f"{a.c}/deals/{d['id']}").json()
    assert deal["stage_id"] == d["stage_id"] and float(deal["amount"]) == 150000  # untouched


def test_new_triggers_and_alert_types():
    new = {"quote_sent", "quote_accepted", "quote_declined", "payment_received", "booking_no_show", "meeting_held",
           "meeting_notes_ready"}
    assert new <= set(CRM_TRIGGERS) and all(TRIGGER_NAMES.get(t) for t in new)
    assert {"quote_accepted", "payment_received", "booking_no_show", "deal_won"} <= set(CRM_EVENTS)
    for t in ("lead_received", "quote_accepted", "payment_reported", "meeting_guest_waiting", "crm_mention",
              "crm_deal_assigned", "crm_deal_won", "crm_sla_escalated", "crm_task_overdue", "campaign_failed"):
        assert t in email_alerts.ALERT_TYPES, t
    assert set(email_alerts.CATEGORIES) >= {"deals", "system"}
    assert local_text(utcnow().replace(hour=10, minute=0), "Asia/Kolkata").endswith("03:30 PM IST")
