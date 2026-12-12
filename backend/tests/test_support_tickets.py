"""Help and support: a customer raises a ticket with a category, a description and an attachment; it's emailed to
support@leadorbit.si (customer as Reply-To) and confirmed to the customer; platform staff answer in the admin console
(replies email the customer, internal notes stay hidden); files are only for the ticket's owner and staff."""
import pytest

from app.cli import main as cli
from tests.conftest import mailbox

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 64


@pytest.fixture
def staff(api_factory):
    a = api_factory().register("root@example.com", "Platform Root")
    assert cli(["grant-admin", "root@example.com"]) == 0
    return a


def _raise(a, **extra):
    data = {"category": "billing", "subject": "Top-up not credited", "priority": "high",
            "description": "I paid ₹500 by UPI\nbut my wallet still shows ₹0.", "organization_id": a.org["id"],
            "application_id": a.app["id"], "page_url": "/orgs/x/billing", **extra.pop("data", {})}
    return a.post("/support/tickets", data=data, **extra)


def test_a_customer_raises_a_ticket_and_support_is_emailed(owner):
    a = owner
    cats = a.get("/support/categories").json()
    assert {"key": "billing", "label": "Billing, wallet and plans"} in cats["categories"]
    assert cats["max_files"] == 5 and "png" in cats["file_types"]

    r = _raise(a, files=[("files", ("screen.png", PNG, "image/png"))])
    assert r.status_code == 201, r.text
    t = r.json()
    assert t["ref"].startswith("LO-") and t["status"] == "open" and t["priority"] == "high"
    [first] = t["messages"]
    assert first["author_role"] == "customer" and "wallet still shows" in first["body"]
    assert first["attachments"][0]["filename"] == "screen.png"

    [to_support] = mailbox("support@leadorbit.si")
    assert to_support["subject"] == f"[{t['ref']}] Top-up not credited"
    assert "Acme Corp" in to_support["text"] and "screen.png" in to_support["text"]
    assert to_support["reply_to"] == "owner@example.com"
    [confirm] = mailbox("owner@example.com")[-1:]
    assert t["ref"] in confirm["subject"] and f"/support/{t['id']}" in confirm["text"]

    # Listed for its owner; the file downloads as an attachment.
    assert [x["id"] for x in a.get("/support/tickets").json()] == [t["id"]]
    f = a.get(f"/support/attachments/{first['attachments'][0]['id']}")
    assert f.status_code == 200 and f.content == PNG
    assert f.headers["content-disposition"].startswith("attachment;") and f.headers["x-content-type-options"] == "nosniff"


def test_bad_input_is_refused(owner):
    a = owner
    assert _raise(a, data={"category": "sms"}).json()["error"]["code"] == "INVALID_CATEGORY"
    assert _raise(a, data={"subject": "x"}).json()["error"]["code"] == "SUBJECT_REQUIRED"
    assert _raise(a, data={"description": "   "}).json()["error"]["code"] == "EMPTY_MESSAGE"
    r = _raise(a, files=[("files", ("run.exe", b"MZ", "application/octet-stream"))])
    assert r.json()["error"]["code"] == "FILE_TYPE_NOT_ALLOWED"
    six = [("files", (f"s{i}.png", PNG, "image/png")) for i in range(6)]
    assert _raise(a, files=six).json()["error"]["code"] == "TOO_MANY_FILES"
    assert a.get("/support/tickets").json() == []


def test_someone_else_cannot_see_the_ticket_or_its_files(owner, api_factory):
    t = _raise(owner, files=[("files", ("screen.png", PNG, "image/png"))]).json()
    other = api_factory().register("mallory@example.com", "Mallory")
    assert other.get(f"/support/tickets/{t['id']}").status_code == 404
    assert other.get(f"/support/attachments/{t['messages'][0]['attachments'][0]['id']}").status_code == 404
    assert other.post(f"/support/tickets/{t['id']}/messages", data={"body": "hi"}).status_code == 404
    assert other.get("/support/tickets").json() == []
    # An organization the person isn't in is not recorded with their ticket; nor can they reach the console.
    r = other.post("/support/tickets", data={"category": "other", "subject": "Hello there", "description": "A question",
                                             "organization_id": owner.org["id"], "application_id": owner.app["id"]})
    assert r.status_code == 201, r.text
    assert other.get("/admin/support-tickets").status_code == 403

def test_staff_answer_in_the_admin_console(owner, staff):
    a = owner
    t = _raise(a).json()
    lst = staff.get("/admin/support-tickets?status=active").json()
    assert lst["total"] == 1 and lst["unread"] == 1 and lst["items"][0]["organization"] == "Acme Corp"
    assert staff.get(f"/admin/support-tickets?q={t['ref']}").json()["total"] == 1
    d = staff.get(f"/admin/support-tickets/{t['id']}").json()
    assert d["requester"]["email"] == "owner@example.com" and d["page_url"] == "/orgs/x/billing"
    assert staff.get("/admin/support-tickets").json()["unread"] == 0  # opened: seen

    # An internal note stays hidden from the customer and sends nothing.
    before = len(mailbox("owner@example.com"))
    r = staff.post(f"/admin/support-tickets/{t['id']}/messages", data={"body": "Checking Cashfree", "internal": "true"})
    assert r.status_code == 200, r.text
    assert len(mailbox("owner@example.com")) == before
    assert [m["body"] for m in a.get(f"/support/tickets/{t['id']}").json()["messages"]] == [t["messages"][0]["body"]]

    # A reply emails the customer, shows in the app and waits on them.
    r = staff.post(f"/admin/support-tickets/{t['id']}/messages",
                   data={"body": "Credited now, sorry for the wait."},
                   files=[("files", ("receipt.pdf", b"%PDF-1.4 test", "application/pdf"))])
    d = r.json()
    assert d["status"] == "waiting" and d["assigned_to"]["name"] == "Platform Root"
    mail = mailbox("owner@example.com")[-1]
    assert "Credited now" in mail["text"] and t["ref"] in mail["subject"]
    mine = a.get("/support/tickets").json()[0]
    assert mine["unread"] is True and mine["status_label"] == "Waiting on you"
    seen = a.get(f"/support/tickets/{t['id']}").json()
    assert seen["messages"][-1]["author_name"] == "Lead Orbit support"
    pdf = seen["messages"][-1]["attachments"][0]
    assert a.get(f"/support/attachments/{pdf['id']}").content == b"%PDF-1.4 test"
    assert a.get("/support/tickets").json()[0]["unread"] is False

    # The customer replies (support is emailed again), then marks it resolved.
    n = len(mailbox("support@leadorbit.si"))
    assert a.post(f"/support/tickets/{t['id']}/messages", data={"body": "Thanks, all good"}).json()["status"] == "open"
    assert len(mailbox("support@leadorbit.si")) == n + 1
    assert a.post(f"/support/tickets/{t['id']}/resolve").json()["status"] == "resolved"

    # Staff change status, priority and assignee (only to platform staff).
    r = staff.patch(f"/admin/support-tickets/{t['id']}", json={"status": "closed", "priority": "low"})
    assert r.json()["status"] == "closed" and r.json()["priority"] == "low"
    assert staff.patch(f"/admin/support-tickets/{t['id']}",
                       json={"assigned_to_id": a.user["id"]}).json()["error"]["code"] == "NOT_STAFF"
    assert a.patch(f"/admin/support-tickets/{t['id']}", json={"status": "open"}).status_code == 403


def test_limits_names_and_verified_email(owner, staff, api_factory, monkeypatch):
    from app.core.config import settings

    a = owner
    # Only a verified address can raise a ticket (replies and the confirmation go there).
    unverified = api_factory().register("new@example.com", "New Person", verify=False)
    r = unverified.post("/support/tickets", data={"category": "other", "subject": "Hello there", "description": "Hi"})
    assert r.status_code == 403 and r.json()["error"]["code"] == "EMAIL_NOT_VERIFIED"

    # Too large: refused (before the body is parsed); the subject is kept on one line.
    monkeypatch.setattr(settings, "SUPPORT_UPLOAD_MAX_BYTES", 1024)
    r = _raise(a, files=[("files", ("big.png", b"0" * 3000, "image/png"))])
    assert r.json()["error"]["code"] in ("FILE_TOO_LARGE", "REQUEST_TOO_LARGE")
    r = _raise(a, files=[("files", ("big.png", b"0" * (5 * 1024 + 400_000), "image/png"))])
    assert r.json()["error"]["code"] == "REQUEST_TOO_LARGE"
    monkeypatch.undo()
    t = _raise(a, data={"subject": "Top-up\r\nBcc: x@example.com   failed"},
               files=[("files", ("स्क्रीनशॉट 10.30 AM.png", PNG, "image/png"))]).json()
    assert t["subject"] == "Top-up Bcc: x@example.com failed"
    f = a.get(f"/support/attachments/{t['messages'][0]['attachments'][0]['id']}")
    assert f.status_code == 200 and "filename*=UTF-8''" in f.headers["content-disposition"]

    # Files on an internal note stay hidden from the customer.
    r = staff.post(f"/admin/support-tickets/{t['id']}/messages", data={"body": "Bank screenshot", "internal": "true"},
                   files=[("files", ("bank.png", PNG, "image/png"))])
    note = r.json()["messages"][-1]
    assert note["internal"] and a.get(f"/support/attachments/{note['attachments'][0]['id']}").status_code == 404
    assert staff.get(f"/support/attachments/{note['attachments'][0]['id']}").status_code == 200


def test_an_organization_you_are_not_in_is_not_recorded(owner, staff, api_factory):
    other = api_factory().register("mallory@example.com", "Mallory")
    t = other.post("/support/tickets", data={"category": "other", "subject": "Hello there", "description": "Q",
                                             "organization_id": owner.org["id"],
                                             "application_id": owner.app["id"]}).json()
    d = staff.get(f"/admin/support-tickets/{t['id']}").json()
    assert d["organization"] is None and d["application"] is None
    assert "Acme Corp" not in mailbox("support@leadorbit.si")[-1]["text"]


def test_first_reply_time_saved_replies_and_cleanup(owner, staff):
    from datetime import timedelta

    from app.core.database import SessionLocal
    from app.models.support_tickets import SupportAttachment, SupportTicket
    from app.services import support_tickets as support
    from app.utils.time import utcnow

    a = owner
    t = _raise(a, files=[("files", ("screen.png", PNG, "image/png"))]).json()
    assert staff.get(f"/admin/support-tickets/{t['id']}").json()["first_response_minutes"] is None
    staff.post(f"/admin/support-tickets/{t['id']}/messages", data={"body": "A note", "internal": "true"})
    assert staff.get(f"/admin/support-tickets/{t['id']}").json()["first_response_minutes"] is None  # notes don't count
    staff.post(f"/admin/support-tickets/{t['id']}/messages", data={"body": "On it"})
    assert staff.get(f"/admin/support-tickets/{t['id']}").json()["first_response_minutes"] == 0
    fr = staff.get("/admin/support-tickets").json()["first_response"]
    assert fr == {"median_minutes": 0, "answered": 1}

    # Saved replies: any staff member adds, edits and deletes them; customers can't reach them.
    r = staff.post("/admin/support-tickets/saved-replies", json={"title": "Verify sender", "body": "Hi {first_name}, ..."})
    assert r.status_code == 201, r.text
    rid = r.json()["id"]
    assert staff.put(f"/admin/support-tickets/saved-replies/{rid}", json={"title": "Verify your sender",
                                                                         "body": "Hi {first_name}!"}).status_code == 200
    assert [x["title"] for x in staff.get("/admin/support-tickets/saved-replies").json()] == ["Verify your sender"]
    assert a.get("/admin/support-tickets/saved-replies").status_code == 403
    assert staff.delete(f"/admin/support-tickets/saved-replies/{rid}").status_code == 204

    # Retention: a closed ticket idle for over a year goes, with its files; open ones stay.
    staff.patch(f"/admin/support-tickets/{t['id']}", json={"status": "closed"})
    keep = _raise(a).json()
    with SessionLocal() as db:
        assert support.purge_closed(db) == 0  # not old enough
        later = utcnow() + timedelta(days=400)
        assert support.purge_closed(db, now=later) == 1
        db.commit()
        assert db.get(SupportTicket, t["id"]) is None and db.get(SupportTicket, keep["id"]) is not None
        assert db.query(SupportAttachment).filter(SupportAttachment.ticket_id == t["id"]).count() == 0
