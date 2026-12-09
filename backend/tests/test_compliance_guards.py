"""Compliance guards: parent/guardian consent for under-18s (DPDP s.9) with the form Age check field, the TRAI 7-day
post-inquiry window on Indian contacts, privacy request reminders, the 72-hour breach register and the readiness
checklist items for them."""
import re
from datetime import timedelta

from sqlalchemy import select, update

from app.core.database import SessionLocal
from app.models import Contact, Notification
from app.models.privacy import ConsentEvent, PrivacyBreach, PrivacyRequest, PrivacyRequestEvent
from app.utils.time import utcnow
from tests.conftest import Api, invite_and_join, mailbox
from tests.test_dpdp import _contact, dp  # noqa: F401 - `dp` is a fixture
from tests.test_forms import CONTACT, _create, _publish, _submit, _update_draft

AGE = {"id": "age", "type": "age_check", "label": "Your age", "required": True, "width": "full", "placeholder": "",
       "step": 0}


def _age_form(a) -> dict:
    form = _create(a)
    _update_draft(a, form, lambda d: d["fields"].insert(len(d["fields"]) - 1, dict(AGE)))
    return _publish(a, form)


def _guardian_token(to: str) -> str:
    mails = mailbox(to)
    assert mails, f"no email sent to {to}"
    m = re.search(r"/public/guardian/([^\s\"<&]+)", mails[-1]["text"])
    assert m, "no guardian link in the email"
    return m.group(1)


def _reasons(a, cid: str) -> list[str]:
    return a.get(f"{a.base}/contacts/{cid}").json()["eligibility"]["email"]["reasons"]


def _set(cid: str, **values) -> None:
    with SessionLocal() as db:
        db.execute(update(Contact).where(Contact.id == cid).values(**values))
        db.commit()


def test_age_check_blocks_marketing_until_a_guardian_agrees(dp):  # noqa: F811
    a = dp
    form = _age_form(a)
    # Under 18 without a parent's email: refused.
    r = _submit(a, form, {**CONTACT, "age": {"minor": "yes", "guardian_email": ""}}, client_id="client-age-1")
    assert r.status_code == 422, r.text
    assert "parent or guardian" in r.text
    r = _submit(a, form, {**CONTACT, "age": {"minor": "yes", "guardian_email": "Parent@Example.com"}},
                client_id="client-age-2")
    assert r.status_code == 200, r.text
    cid = a.get(f"{a.base}/contacts", params={"search": "asha@example.com"}).json()["items"][0]["id"]
    c = a.get(f"{a.base}/contacts/{cid}").json()
    assert c["is_minor"] is True and c["guardian_email"] == "parent@example.com" and c["guardian_consent_at"] is None
    assert "Under 18: needs parent/guardian consent" in _reasons(a, cid)
    pending = a.get(f"{a.base}/contacts", params={"guardian_pending": True}).json()["items"]
    assert [x["id"] for x in pending] == [cid]
    eligible = a.get(f"{a.base}/contacts", params={"eligible_for": "email"}).json()["items"]
    assert cid not in [x["id"] for x in eligible]
    sub = a.get(f"{a.f}/{form['id']}/submissions").json()["items"][0]
    assert sub["values"]["age"]["minor"] is True

    token = _guardian_token("parent@example.com")
    anon = Api()
    page = anon.client.get(f"/api/v1/public/guardian/{token}")
    assert page.status_code == 200 and "I agree" in page.text and "Asha" in page.text
    assert a.get(f"{a.base}/contacts/{cid}").json()["guardian_consent_at"] is None  # GET never answers
    r = anon.client.post(f"/api/v1/public/guardian/{token}", data={"answer": "agree"})
    assert r.status_code == 200 and "Thank you" in r.text
    c = a.get(f"{a.base}/contacts/{cid}").json()
    assert c["guardian_consent_at"] and "Under 18: needs parent/guardian consent" not in _reasons(a, cid)
    eligible = a.get(f"{a.base}/contacts", params={"eligible_for": "email"}).json()["items"]
    assert cid in [x["id"] for x in eligible]
    with SessionLocal() as db:
        ev = db.scalar(select(ConsentEvent).where(ConsentEvent.contact_id == cid,
                                                  ConsentEvent.purpose == "guardian_consent"))
        assert ev.action == "given" and ev.source == "guardian_link" and ev.actor_type == "guardian"
    assert anon.client.get("/api/v1/public/guardian/not-a-token").status_code == 404


def test_eighteen_or_older_is_not_a_minor_and_never_clears_a_flag(dp):  # noqa: F811
    a = dp
    form = _age_form(a)
    r = _submit(a, form, {**CONTACT, "age": {"minor": "no"}}, client_id="client-age-3")
    assert r.status_code == 200, r.text
    cid = a.get(f"{a.base}/contacts", params={"search": "asha@example.com"}).json()["items"][0]["id"]
    assert a.get(f"{a.base}/contacts/{cid}").json()["is_minor"] is False
    _set(cid, is_minor=True)
    _submit(a, form, {**CONTACT, "age": {"minor": "no"}}, client_id="client-age-4")
    assert a.get(f"{a.base}/contacts/{cid}").json()["is_minor"] is True
    assert _submit(a, form, {**CONTACT}, client_id="client-age-5").status_code == 422  # required


def test_staff_mark_minor_send_request_and_guardian_declines(dp):  # noqa: F811
    a = dp
    cid = _contact(a, consent={"email": True, "source": "Signed up at the counter"})
    r = a.put(f"{a.base}/contacts/{cid}/minor", json={"is_minor": True, "send_request": True})
    assert r.status_code == 422 and "guardian" in r.text  # no guardian email yet
    r = a.put(f"{a.base}/contacts/{cid}/minor", json={"is_minor": True, "guardian_email": "meera@example.com"})
    assert r.status_code == 422  # the child's own address
    r = a.put(f"{a.base}/contacts/{cid}/minor",
              json={"is_minor": True, "guardian_email": "dad@example.com", "send_request": True})
    assert r.status_code == 200, r.text
    assert r.json()["guardian_requested_at"] and not r.json()["eligibility"]["email"]["eligible"]
    token = _guardian_token("dad@example.com")
    r = Api().client.post(f"/api/v1/public/guardian/{token}", data={"answer": "decline"})
    assert r.status_code == 200 and "do not agree" in r.text
    c = a.get(f"{a.base}/contacts/{cid}").json()
    assert c["email_consent"] is False and c["guardian_consent_at"] is None
    # A new guardian address makes the old link useless.
    a.put(f"{a.base}/contacts/{cid}/minor", json={"is_minor": True, "guardian_email": "mum@example.com"})
    assert Api().client.get(f"/api/v1/public/guardian/{token}").status_code == 404
    rep = invite_and_join(a, "viewer@example.com", "viewer", [a.app_id])
    assert rep.put(f"{a.base}/contacts/{cid}/minor", json={"is_minor": False}).status_code == 403


def test_inquiry_window_on_indian_contacts(dp):  # noqa: F811
    a = dp
    form = _publish(a, _create(a))
    assert _submit(a, form, dict(CONTACT), client_id="client-inq-1").status_code == 200
    cid = a.get(f"{a.base}/contacts", params={"search": "asha@example.com"}).json()["items"][0]["id"]
    c = a.get(f"{a.base}/contacts/{cid}").json()
    assert c["inquiry_at"] and c["inquiry_window_until"]
    ids = lambda w: [x["id"] for x in a.get(f"{a.base}/contacts", params={"inquiry_window": w}).json()["items"]]  # noqa: E731
    assert cid in ids("open") and cid not in ids("closing")
    _set(cid, inquiry_at=utcnow() - timedelta(days=6))
    assert cid in ids("open") and cid in ids("closing")
    _set(cid, inquiry_at=utcnow() - timedelta(days=8))
    assert cid not in ids("open")
    _set(cid, voice_consent=True, inquiry_at=utcnow())
    assert a.get(f"{a.base}/contacts/{cid}").json()["inquiry_window_until"] is None  # consent: no window needed
    other = _contact(a, email="us@example.com", phone="+12025550147")
    _set(other, inquiry_at=utcnow())
    assert a.get(f"{a.base}/contacts/{other}").json()["inquiry_window_until"] is None  # not an Indian number


def test_privacy_request_reminders_are_sent_once_each(dp):  # noqa: F811
    from app.services.dpdp import requests as preq

    a = dp
    cid = _contact(a)
    rid = a.post(f"{a.base}/privacy/requests", json={"contact_id": cid, "kind": "access"}).json()["id"]

    def run(due_in: timedelta) -> int:
        with SessionLocal() as db:
            db.execute(update(PrivacyRequest).where(PrivacyRequest.id == rid).values(due_at=utcnow() + due_in))
            n = preq.remind(db)
            db.commit()
            return n

    assert run(timedelta(days=40)) == 0
    assert run(timedelta(days=10)) == 1 and run(timedelta(days=10)) == 0
    assert a.get(f"{a.base}/privacy/requests/{rid}").json()["days_left"] in (9, 10)
    assert run(timedelta(days=2)) == 1 and run(timedelta(days=2)) == 0
    assert run(timedelta(hours=-1)) == 1 and run(timedelta(hours=-1)) == 0
    with SessionLocal() as db:
        actions = list(db.scalars(select(PrivacyRequestEvent.action).where(PrivacyRequestEvent.request_id == rid)
                                  .order_by(PrivacyRequestEvent.seq)))
        assert actions == ["created", "reminder_14d", "reminder_3d", "overdue"]
        assert db.scalar(select(Notification).where(Notification.type == "privacy_request_due")) is not None
    assert a.get(f"{a.base}/privacy/requests/{rid}").json()["overdue"] is True


def test_breach_register_deadline_reminders_and_reports(dp):  # noqa: F811
    from app.services.dpdp import breaches

    a = dp
    r = a.post(f"{a.base}/privacy/breaches", json={
        "title": "Leads sheet shared publicly", "description": "A sheet of 120 leads was shared with a public link.",
        "data_categories": ["contact", "phone", "phone"], "people_affected": 120})
    assert r.status_code == 201, r.text
    b = r.json()
    bid = b["id"]
    assert b["status"] == "open" and b["data_categories"] == ["contact", "phone"] and 71 < b["hours_left"] <= 72
    assert "A sheet of 120 leads" in b["board_report"] and "privacy@acme.example" in b["board_report"]
    assert "Names and contact details" in b["people_notice"]
    assert a.post(f"{a.base}/privacy/breaches", json={"title": "x", "detected_at": (
        utcnow() + timedelta(days=2)).isoformat()}).status_code == 422
    assert a.post(f"{a.base}/privacy/breaches/{bid}/steps", json={"step": "closed"}).status_code == 422

    def remind(hours_ago: int) -> int:
        with SessionLocal() as db:
            db.execute(update(PrivacyBreach).where(PrivacyBreach.id == bid)
                       .values(detected_at=utcnow() - timedelta(hours=hours_ago)))
            n = breaches.remind(db)
            db.commit()
            return n

    assert remind(10) == 0
    assert remind(50) == 1 and remind(50) == 0
    assert remind(80) == 1 and remind(80) == 0
    items = {i["key"]: i for i in a.get(f"{a.base}/privacy/readiness").json()["items"]}
    assert items["breach"]["done"] is False and items["logs"]["done"] is True
    r = a.patch(f"{a.base}/privacy/breaches/{bid}", json={"measures": "Link removed; sheet access reviewed."})
    assert "Link removed" in r.json()["board_report"]
    for step in ("contained", "principals_notified", "board_notified", "board_report"):
        r = a.post(f"{a.base}/privacy/breaches/{bid}/steps", json={"step": step})
        assert r.status_code == 200, r.text
    assert r.json()["status"] == "reported" and r.json()["overdue"] is False
    r = a.post(f"{a.base}/privacy/breaches/{bid}/steps", json={"step": "closed"})
    assert r.json()["status"] == "closed"
    assert a.get(f"{a.base}/privacy/breaches").json()["items"][0]["id"] == bid
    items = {i["key"]: i for i in a.get(f"{a.base}/privacy/readiness").json()["items"]}
    assert items["breach"]["done"] is None
    rep = invite_and_join(a, "rep@example.com", "campaign_manager", [a.app_id])
    assert rep.get(f"{a.base}/privacy/breaches").status_code == 403
