"""Pausing, archiving and restoring an agency's client (services/agency/lifecycle.py, docs/AGENCY_MODEL.md 6.1)."""
from datetime import timedelta

from sqlalchemy import select

from app.core.database import SessionLocal
from app.models import Application, Notification
from app.models.automation import Workflow
from app.models.email import EmailCampaign
from app.models.outreach import OutreachSequence
from app.services.agency import lifecycle
from app.utils.time import utcnow
from tests.conftest import invite_and_join
from tests.test_agency import _agency_on, add_client, clients_url, make_agency  # noqa: F401 - autouse fixture


def _act(a, client_id: str, action: str):
    return a.post(f"{clients_url(a)}/{client_id}/lifecycle/{action}")


def _rows(app_id: str, org_id: str) -> dict[str, str]:
    """A sending campaign, one paused by hand, one scheduled and due, an active workflow and sequence."""
    with SessionLocal() as db:
        t = {"organization_id": org_id, "application_id": app_id}
        rows = {"sending": EmailCampaign(name="Diwali offer", status="sending", launched_at=utcnow(), **t),
                "by_hand": EmailCampaign(name="Held", status="paused", **t),
                "scheduled": EmailCampaign(name="Later", status="scheduled",
                                           scheduled_at=utcnow() - timedelta(minutes=5), **t),
                "workflow": Workflow(name="Welcome", status="active", **t),
                "sequence": OutreachSequence(name="Cold", status="active", launched_at=utcnow(), **t)}
        db.add_all(rows.values())
        db.commit()
        return {k: v.id for k, v in rows.items()}


def _status(model, id_: str) -> str:
    with SessionLocal() as db:
        return db.get(model, id_).status


def test_pause_stops_what_runs_and_resume_restarts_only_that(owner):
    from app.services.email.engine import dispatch_due

    make_agency(owner.org["id"])
    c = add_client(owner, "Sharma Dental")
    ids = _rows(c["id"], owner.org["id"])

    r = _act(owner, c["id"], "pause")
    assert r.status_code == 200, r.text
    assert r.json()["client_status"] == "paused"
    assert r.json()["paused"] == {"email": 1, "workflows": 1, "outreach": 1}
    assert _status(EmailCampaign, ids["sending"]) == "paused"
    assert _status(Workflow, ids["workflow"]) == "paused"
    assert _status(OutreachSequence, ids["sequence"]) == "paused"
    assert _act(owner, c["id"], "pause").status_code == 409

    # Scheduled campaigns wait; nothing can be launched; leads and everyday work go on.
    dispatch_due()
    assert _status(EmailCampaign, ids["scheduled"]) == "scheduled"
    base = f"/apps/{c['id']}"
    r = owner.post(f"{base}/automation/workflows/{ids['workflow']}/resume")
    assert r.status_code == 403 and r.json()["error"]["code"] == "CLIENT_PAUSED", r.text
    assert owner.post(f"{base}/contacts", json={"first_name": "Asha", "email": "asha@example.com"}).status_code == 201
    row = next(x for x in owner.get(clients_url(owner)).json()["clients"] if x["id"] == c["id"])
    assert row["client_status"] == "paused" and [f["key"] for f in row["flags"]] == ["paused"]
    assert row["paused_at"]

    r = _act(owner, c["id"], "resume")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["client_status"] == "active"
    assert _status(EmailCampaign, ids["sending"]) != "paused"
    assert _status(Workflow, ids["workflow"]) == "active"
    # The cold sequence can't restart without a mailbox: reported, and left paused for the agency to fix.
    if _status(OutreachSequence, ids["sequence"]) == "paused":
        assert [x["id"] for x in body["not_resumed"]] == [ids["sequence"]]
    assert _status(EmailCampaign, ids["by_hand"]) == "paused"  # paused by hand before: stays paused
    dispatch_due()
    assert _status(EmailCampaign, ids["scheduled"]) != "scheduled"  # the late campaign goes out now


def test_archive_is_read_only_not_billed_and_restore_needs_room(owner):
    make_agency(owner.org["id"], clients=1)  # the agency's own workspace and one client
    a = add_client(owner, "Kumar Realty")
    r = owner.post(clients_url(owner), json={"name": "Patel Clinic"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "PLAN_LIMIT"

    # A published form, before archiving.
    base = f"/apps/{a['id']}"
    form = owner.post(f"{base}/forms", json={"name": "Enquiry", "template": "contact"}).json()
    assert owner.post(f"{base}/forms/{form['id']}/publish").status_code == 200
    public = f"/api/v1/public/forms/{form['public_id']}"
    assert owner.client.get(public).status_code == 200

    r = _act(owner, a["id"], "archive")
    assert r.status_code == 200, r.text
    assert r.json()["client_status"] == "archived" and r.json()["deletes_on"]
    # Read only: everything can be seen, nothing changed.
    assert owner.get(f"{base}/contacts").status_code == 200
    r = owner.post(f"{base}/contacts", json={"first_name": "Ravi", "email": "ravi@example.com"})
    assert r.status_code == 403 and r.json()["error"]["code"] == "CLIENT_ARCHIVED", r.text
    # Its form stops taking leads.
    assert owner.client.get(public).status_code == 404
    # It can't be handed over while archived.
    r = owner.post(f"{clients_url(owner)}/{a['id']}/handover", json={"email": "kumar@example.com"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "CLIENT_ON_HOLD"
    dash = owner.get(clients_url(owner)).json()
    assert [x["id"] for x in dash["archived"]] == [a["id"]] and all(x["id"] != a["id"] for x in dash["clients"])

    # Not counted: there's room for another client, and then none to restore the archived one.
    b = add_client(owner, "Patel Clinic")
    r = _act(owner, a["id"], "restore")
    assert r.status_code == 422 and r.json()["error"]["code"] == "PLAN_LIMIT"
    assert _act(owner, b["id"], "archive").status_code == 200
    r = _act(owner, a["id"], "restore")
    assert r.status_code == 200, r.text
    assert r.json()["client_status"] == "active" and r.json()["deletes_on"] is None
    assert owner.client.get(public).status_code == 200
    assert owner.post(f"{base}/contacts", json={"first_name": "Ravi", "email": "ravi@example.com"}).status_code == 201


def test_only_clients_and_only_owners_and_admins(owner):
    make_agency(owner.org["id"])
    assert _act(owner, owner.app["id"], "pause").status_code == 404  # the agency's own workspace
    c = add_client(owner, "Sharma Dental")
    assert _act(owner, c["id"], "resume").status_code == 409
    assert _act(owner, c["id"], "restore").status_code == 409
    manager = invite_and_join(owner, "manager@example.com", "application_manager", [c["id"]])
    manager.org = owner.org
    assert _act(manager, c["id"], "pause").status_code == 403
    client = invite_and_join(owner, "client@example.com", "client", [c["id"]])
    client.org = owner.org
    assert _act(client, c["id"], "pause").status_code in (403, 404)


def test_archived_clients_are_deleted_after_90_days_with_a_reminder(owner):
    make_agency(owner.org["id"])
    c = add_client(owner, "Old Client")
    assert _act(owner, c["id"], "archive").status_code == 200
    with SessionLocal() as db:
        app = db.get(Application, c["id"])
        app.archived_at = utcnow() - timedelta(days=lifecycle.ARCHIVE_DAYS - lifecycle.WARN_DAYS, hours=2)
        db.commit()
        assert lifecycle.purge_archived(db) == {"deleted": 0, "warned": 1}
        note = db.scalar(select(Notification).where(Notification.type == "client_archive_deleting"))
        assert note is not None and "Old Client" in note.title
        assert lifecycle.purge_archived(db, now=utcnow() + timedelta(days=1)) == {"deleted": 0, "warned": 0}
        app = db.get(Application, c["id"])
        app.archived_at = utcnow() - timedelta(days=lifecycle.ARCHIVE_DAYS, hours=1)
        db.commit()
        assert lifecycle.purge_archived(db) == {"deleted": 1, "warned": 0}
        db.expire_all()
        assert db.get(Application, c["id"]).deleted_at is not None
