"""Owner email alerts: important notifications are also emailed (after the commit), per-user categories turn
them off, and throttling keeps a burst of events from flooding the inbox."""
import shutil
from datetime import timedelta

from sqlalchemy import update

from app.core.config import settings
from app.core.database import SessionLocal
from app.models import EmailAlertSend, User
from app.services.notification_service import notify
from app.utils.time import utcnow
from tests.conftest import Api, invite_and_join, mailbox


def _alerts(to: str) -> list[dict]:
    return [m for m in mailbox(to) if any(t.startswith("system:alert_") for t in m["tags"])]


def _clear_mailbox() -> None:
    shutil.rmtree(settings.SIMULATION_MAILBOX_PATH, ignore_errors=True)


def _send(user_id: str, *, type_: str = "crm_hot_lead", link: str = "/apps/x/audience/contacts/1",
          title: str = "Hot lead: Asha scored 80", org_id: str | None = None, commit: bool = True) -> None:
    with SessionLocal() as db:
        notify(db, user_id, type_=type_, title=title, body="Follow up today", link=link, organization_id=org_id)
        if commit:
            db.commit()
        else:
            db.rollback()


def test_task_assigned_emails_the_assignee(owner):
    a = owner
    app_id = a.app["id"]
    rep = invite_and_join(a, "rep@example.com", "campaign_manager", [app_id])
    t = a.post(f"/apps/{app_id}/crm/tasks", json={"title": "Call Asha", "assignee_id": rep.user["id"]})
    assert t.status_code == 201, t.text

    mails = _alerts("rep@example.com")
    assert len(mails) == 1
    m = mails[0]
    assert m["subject"] == "New task: Call Asha" and "system:alert_crm_task_assigned" in m["tags"]
    url = f"{settings.FRONTEND_URL.rstrip('/')}/apps/{app_id}/crm/tasks?task={t.json()['id']}"
    assert url in m["text"] and "Open task" in m["html"] and "Lead Orbit" in m["html"]
    assert "Acme Corp" in m["text"] and "/account#email-alerts" in m["text"]
    assert _alerts("owner@example.com") == []  # the person who did it isn't told about it


def test_preferences_api_and_category_off_stops_emails(owner):
    a = owner
    app_id = a.app["id"]
    rep = invite_and_join(a, "rep@example.com", "campaign_manager", [app_id])

    prefs = rep.get("/users/me/email-alerts").json()["categories"]
    assert [c["key"] for c in prefs] == ["leads", "deals", "tasks", "chat", "privacy", "billing", "system"] and all(c["enabled"] for c in prefs)
    assert rep.put("/users/me/email-alerts", json={"sms": False}).status_code == 422
    r = rep.put("/users/me/email-alerts", json={"tasks": False})
    assert r.status_code == 200, r.text
    assert {c["key"]: c["enabled"] for c in r.json()["categories"]} == {
        "leads": True, "deals": True, "tasks": False, "chat": True, "privacy": True, "billing": True, "system": True}
    assert {c["key"]: c["enabled"] for c in rep.get("/users/me/email-alerts").json()["categories"]}["tasks"] is False

    a.post(f"/apps/{app_id}/crm/tasks", json={"title": "Call Asha", "assignee_id": rep.user["id"]})
    assert _alerts("rep@example.com") == []
    notes = rep.get("/notifications").json()["items"]  # the bell still has it
    assert any(n["type"] == "crm_task_assigned" for n in notes)

    # Other categories still email.
    _send(rep.user["id"], org_id=a.org["id"])
    assert len(_alerts("rep@example.com")) == 1

    rep.put("/users/me/email-alerts", json={"tasks": True})
    a.post(f"/apps/{app_id}/crm/tasks", json={"title": "Send quote", "assignee_id": rep.user["id"]})
    assert [m["subject"] for m in _alerts("rep@example.com")][-1] == "New task: Send quote"


def test_throttle_per_target_and_hourly_cap(owner, monkeypatch):
    uid, org = owner.user["id"], owner.org["id"]
    _send(uid, org_id=org)
    _send(uid, org_id=org)  # same lead again within the window: no second email
    assert len(_alerts("owner@example.com")) == 1
    _send(uid, org_id=org, link="/apps/x/audience/contacts/2")  # a different lead is a different alert
    assert len(_alerts("owner@example.com")) == 2

    # Once the window has passed, the same target emails again.
    with SessionLocal() as db:
        db.execute(update(EmailAlertSend).values(
            sent_at=utcnow() - timedelta(minutes=max(settings.EMAIL_ALERT_THROTTLE_MINUTES, 60) + 1)))
        db.commit()
    _send(uid, org_id=org)
    assert len(_alerts("owner@example.com")) == 3

    # At most EMAIL_ALERT_MAX_PER_HOUR per user and type, whatever the targets.
    monkeypatch.setattr(settings, "EMAIL_ALERT_MAX_PER_HOUR", 3)
    for i in range(5):
        _send(uid, org_id=org, link=f"/apps/x/audience/contacts/burst-{i}")
    assert len(_alerts("owner@example.com")) == 3 + 2  # one send in the last hour leaves room for two
    _send(uid, org_id=org, type_="crm_sla_breached", title="Response overdue: Asha")  # another type has its own cap
    assert len(_alerts("owner@example.com")) == 6


def test_no_email_without_commit_or_for_trivial_types_or_inactive_users(owner):
    uid, org = owner.user["id"], owner.org["id"]
    _send(uid, org_id=org, commit=False)  # rolled back: nothing happened, nothing is emailed
    _send(uid, org_id=org, type_="campaign_sent", title="Campaign sent")  # bell only
    assert _alerts("owner@example.com") == []

    with SessionLocal() as db:  # a notification inside a savepoint that was rolled back isn't sent; others are
        notify(db, uid, type_="crm_hot_lead", title="Kept", link="/keep", organization_id=org)
        sp = db.begin_nested()
        notify(db, uid, type_="crm_hot_lead", title="Undone", link="/undone", organization_id=org)
        sp.rollback()
        db.commit()
    assert [m["subject"] for m in _alerts("owner@example.com")] == ["Kept"]
    _clear_mailbox()

    other_org = Api().register("other@example.com").create_org("Other Co")["id"]
    _send(uid, org_id=other_org)  # not (or no longer) a member of that organization
    assert _alerts("owner@example.com") == []

    with SessionLocal() as db:
        db.execute(update(User).where(User.id == uid).values(is_active=False))
        db.commit()
    _send(uid, org_id=org)
    assert _alerts("owner@example.com") == []


def test_low_balance_alert_goes_to_owner(owner):
    from app.services.billing import wallet as wl

    with SessionLocal() as db:
        w = wl.get_wallet(db, owner.org["id"])
        wl._low_balance(db, w)
        db.commit()
    mails = _alerts("owner@example.com")
    assert len(mails) == 1 and mails[0]["subject"] == "Wallet balance is low"
    assert f"/orgs/{owner.org['id']}/billing" in mails[0]["text"] and "Add credit" in mails[0]["html"]
