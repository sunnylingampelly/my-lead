"""DPDP Act 2023 / DPDP Rules 2025 tooling: the consent ledger (forms incl. double opt-in, booking pages, manual edits,
unsubscribe links, suppression), purpose-specific consent checkboxes and the privacy notice, the public Manage my data
page (verification, summary, export, withdrawal, requests, rate limits), the privacy request queue and erasure
fulfilment (personal data removed, ledger kept pseudonymised), the retention job with its 48-hour notice, and tenant
isolation."""
import json
import re
from datetime import timedelta

import pytest
from sqlalchemy import select, update

from app.core.database import SessionLocal
from app.models import Contact, Notification
from app.models.privacy import ConsentEvent, PrivacyRequest, PrivacyRequestEvent, RetentionNotice
from app.utils.time import utcnow
from tests.conftest import Api, invite_and_join, mailbox
from tests.test_booking_pages import _book, _day, _ist, _page
from tests.test_email import campaign_mail, em, make_campaign  # noqa: F401 - `em` is a fixture
from tests.test_forms import _create, _publish, _submit, _update_draft

UA = "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 Chrome/120.0 Mobile Safari/537.36"
NOTICE = {"notice_url": "https://acme.example/privacy", "notice_text": "We use your details to answer you.",
          "notice_version": "2025-11", "contact_name": "Priya (Grievance Officer)",
          "contact_email": "privacy@acme.example"}


@pytest.fixture
def dp(owner):
    a = owner
    a.app_id = a.app["id"]
    a.base = f"/apps/{a.app_id}"
    a.f = f"{a.base}/forms"
    a.b = f"{a.base}/bookings"
    r = a.put(f"{a.base}/privacy/settings", json=NOTICE)
    assert r.status_code == 200, r.text
    a.privacy = r.json()
    a.key = a.privacy["public_key"]
    return a


def _ledger(contact_id: str) -> list[ConsentEvent]:
    with SessionLocal() as db:
        return list(db.scalars(select(ConsentEvent).where(ConsentEvent.contact_id == contact_id)
                               .order_by(ConsentEvent.created_at, ConsentEvent.id)))


def _contact(a, email="meera@example.com", **extra) -> str:
    r = a.post(f"{a.base}/contacts", json={"first_name": "Meera", "last_name": "Iyer", "email": email,
                                           "phone": "+919812345678", **extra})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _eligible(a, cid: str) -> bool:
    return a.get(f"{a.base}/contacts/{cid}").json()["eligibility"]["email"]["eligible"]


# ------------------------------------------------------------------ settings and notice


def test_settings_notice_version_bumps_and_due_days_capped(dp):
    a = dp
    assert a.privacy["notice_version"] == "2025-11" and a.privacy["request_due_days"] == 90
    assert a.privacy["manage_url"].endswith(f"/privacy/{a.key}") and a.privacy["retention_enabled"] is False
    r = a.put(f"{a.base}/privacy/settings", json={"notice_text": "Changed wording."})
    assert r.json()["notice_version"] == "2025-12"  # the notice changed, so its version moved on
    assert a.put(f"{a.base}/privacy/settings", json={"request_due_days": 91}).status_code == 422
    assert a.put(f"{a.base}/privacy/settings", json={"notice_url": "javascript:alert(1)"}).status_code == 422
    checklist = a.get(f"{a.base}/privacy/readiness").json()["items"]
    assert {i["key"]: i["done"] for i in checklist}["notice"] is True
    dpa = a.get(f"/organizations/{a.org['id']}/dpa-template")
    assert dpa.status_code == 200 and "Acme Corp" in dpa.text and "not legal advice" in dpa.text


def test_settings_created_by_a_concurrent_request_are_found(owner):
    """The Privacy tab asks for the settings and the readiness checklist at once on a new application: the request
    that loses the race to create the row must still find it (it was created after its snapshot began)."""
    from app.models.privacy import PrivacySettings
    from app.services.dpdp import settings as psettings

    app_id, org_id = owner.app["id"], owner.org["id"]
    with SessionLocal() as slow, SessionLocal() as fast:
        assert slow.get(PrivacySettings, app_id) is None  # starts this transaction's snapshot
        psettings.get_or_create(fast, org_id, app_id)
        fast.commit()
        s = psettings.get_or_create(slow, org_id, app_id)
        assert s is not None and s.application_id == app_id
        slow.rollback()


# ------------------------------------------------------------------ ledger from forms


def test_form_purpose_checkboxes_record_ledger_with_notice(dp):
    a = dp
    form = _create(a)

    def add(d):
        d["fields"] += [
            {"id": "wa", "type": "consent", "label": "Send me updates on WhatsApp.", "purpose": "whatsapp"},
            {"id": "svc", "type": "consent", "label": "Use my details to arrange a callback.",
             "purpose": "processing_for_service", "required": True},
        ]
    _update_draft(a, form, add)
    form = _publish(a, form)
    page = a.client.get(f"/embed/f/{form['public_id']}").text
    assert "We use your details to answer you." in page and "https://acme.example/privacy" in page
    assert 'name="svc"' in page and "checked" not in page.split('name="svc"')[1][:40]  # never pre-ticked
    values = {"first_name": "Asha", "email": "asha@example.com", "message": "Quote please", "consent": True,
              "svc": True, "wa": False}
    r = _submit(a, form, values, headers={"User-Agent": UA})
    assert r.status_code == 200, r.text
    with SessionLocal() as db:
        c = db.scalar(select(Contact).where(Contact.email == "asha@example.com"))
        assert c.email_consent is True
    events = {e.purpose: e for e in _ledger(c.id)}
    assert set(events) == {"marketing_email", "processing_for_service"}  # WhatsApp was not ticked
    email = events["marketing_email"]
    assert (email.action, email.source, email.source_ref, email.actor_type) == ("given", "form", form["id"], "contact")
    assert email.consent_text == "I agree to receive marketing emails. I can unsubscribe at any time."
    assert email.notice_version == "2025-11" and email.ip_hash and email.user_agent == "Chrome on Android"
    assert events["processing_for_service"].consent_text == "Use my details to arrange a callback."


def test_double_opt_in_records_consent_on_confirmation(dp):
    a = dp
    r = a.post(f"{a.base}/email/senders", json={"from_name": "Acme", "from_email": "hello@acme.example"})
    from app.models.email import EmailSender

    with SessionLocal() as db:
        db.get(EmailSender, r.json()["id"]).status = "verified"
        db.commit()
    form = _create(a, "newsletter", "Newsletter")
    _update_draft(a, form, lambda d: d["settings"].update(double_opt_in=True))
    form = _publish(a, form)
    assert _submit(a, form, {"first_name": "Meera", "email": "meera@example.com"}).json()["pending_confirmation"]
    with SessionLocal() as db:
        cid = db.scalar(select(Contact.id).where(Contact.email == "meera@example.com"))
    assert _ledger(cid) == []  # nothing until the person confirms
    token = re.search(r"/embed/forms/confirm\?token=([^\s\"&<]+)", mailbox("meera@example.com")[-1]["text"]).group(1)
    assert "confirmed" in a.client.get(f"/embed/forms/confirm?token={token}").text
    (ev,) = _ledger(cid)
    assert (ev.purpose, ev.action, ev.source) == ("marketing_email", "given", "form_double_opt_in")
    assert ev.consent_text.startswith("By subscribing you agree") and "confirmed by email" in ev.source_label


def test_booking_records_service_consent_and_optional_marketing(dp):
    a = dp
    page = _page(a, questions={"email": "required", "phone": "optional", "custom": [],
                               "marketing_consent": {"enabled": True, "text": "Email me offers."}})
    html = a.client.get(f"/embed/book/{page['slug']}").text
    assert "Email me offers." in html and "We use your details to answer you." in html
    r = _book(a, page, _ist(_day(), "09:00"), marketing_consent=True)
    assert r.status_code == 200, r.text
    with SessionLocal() as db:
        c = db.scalar(select(Contact).where(Contact.email == "ravi@example.com"))
    ev = {(e.purpose, e.source) for e in _ledger(c.id)}
    assert ev == {("processing_for_service", "booking"), ("marketing_email", "booking")} and c.email_consent


# ------------------------------------------------------------------ manual edits, unsubscribe, suppression


def test_manual_edit_withdrawal_flips_eligibility_and_shows_history(dp):
    a = dp
    cid = _contact(a)
    assert not _eligible(a, cid)
    r = a.post(f"{a.base}/contacts/{cid}/consent", json={"channel": "email", "status": "granted",
                                                         "source": "Phone call", "evidence": "Said yes on 2 Dec"})
    assert r.status_code == 200 and _eligible(a, cid)
    a.post(f"{a.base}/contacts/{cid}/consent", json={"channel": "email", "status": "revoked"})
    assert not _eligible(a, cid)  # immediately
    hist = a.get(f"{a.base}/contacts/{cid}/consent-ledger").json()
    assert [(h["action"], h["source"], h["actor_type"]) for h in hist] == [
        ("withdrawn", "manual", "staff"), ("given", "manual", "staff")]
    assert hist[1]["actor_name"] == "Olivia Owner" and hist[1]["consent_text"] == "Said yes on 2 Dec"
    # Changing the address drops consent for the old one, on the record.
    a.post(f"{a.base}/contacts/{cid}/consent", json={"channel": "email", "status": "granted", "source": "Call"})
    a.patch(f"{a.base}/contacts/{cid}", json={"email": "meera.new@example.com"})
    assert _ledger(cid)[-1].source == "identifier_changed"
    # A manual suppression for an unsubscribe is a withdrawal.
    cid2 = _contact(a, "other@example.com", phone="+919800000009", consent={"email": True, "source": "Form"})
    r = a.post(f"{a.base}/suppressions", json={"channel": "email", "value": "other@example.com",
                                               "reason": "unsubscribed"})
    assert r.status_code == 201, r.text
    assert _ledger(cid2)[-1].source == "suppression" and not _eligible(a, cid2)


def test_unsubscribe_link_is_recorded(em):  # noqa: F811
    c = make_campaign(em)
    em.post(f"{em.e}/campaigns/{c['id']}/send")
    unsub = re.search(r"/unsubscribe\?t=([^\"&]+)", campaign_mail("asha@example.com")["html"]).group(1)
    assert Api().post("/public/unsubscribe", json={"token": unsub}).json()["unsubscribed"] is True
    ev = _ledger(em.contacts["asha@example.com"])[-1]
    assert (ev.purpose, ev.action, ev.source, ev.actor_type) == (
        "marketing_email", "withdrawn", "unsubscribe_link", "contact")


# ------------------------------------------------------------------ Manage my data


def _verify(a, identifier="meera@example.com") -> str:
    anon = Api()
    r = anon.post(f"/public/privacy/{a.key}/start", json={"identifier": identifier})
    assert r.status_code == 200, r.text
    mail = mailbox(identifier)[-1]
    code = re.search(r"\b(\d{6})\b", mail["subject"]).group(1)
    assert f"/privacy/{a.key}?v=" in mail["text"]
    r = anon.post(f"/public/privacy/{a.key}/verify", json={"verification_id": r.json()["verification_id"],
                                                           "code": code})
    assert r.status_code == 200, r.text
    return r.json()["session"]


def test_manage_my_data_verify_export_withdraw_and_erasure(dp):
    a = dp
    cid = _contact(a, consent={"email": True, "voice": True, "source": "Website form"})
    a.post(f"{a.base}/crm/notes", json={"contact_id": cid, "body": "Internal: prefers mornings"})
    anon = Api()
    info = anon.get(f"/public/privacy/{a.key}").json()
    assert info["business"] == "Acme Corp" and info["contact_email"] == "privacy@acme.example"
    assert [p["key"] for p in info["purposes"]] == ["marketing_email", "marketing_calls", "whatsapp",
                                                    "processing_for_service"]
    # Unknown people get the same answer and no email.
    r = anon.post(f"/public/privacy/{a.key}/start", json={"identifier": "nobody@example.com"})
    assert r.status_code == 200 and r.json()["verification_id"] and mailbox("nobody@example.com") == []
    bad = anon.post(f"/public/privacy/{a.key}/verify", json={"verification_id": r.json()["verification_id"],
                                                             "code": "000000"})
    assert bad.status_code == 422
    assert anon.get(f"/public/privacy/{a.key}/me").status_code == 404  # no session

    s = _verify(a)
    h = {"X-Privacy-Session": s}
    me = anon.get(f"/public/privacy/{a.key}/me", headers=h).json()
    assert {"label": "Email", "value": "meera@example.com"} in me["profile"]
    assert {c["purpose"]: c["state"] for c in me["consents"]}["marketing_email"] == "given"
    exp = anon.get(f"/public/privacy/{a.key}/me/export", headers=h)
    assert exp.status_code == 200 and "attachment" in exp.headers["content-disposition"]
    data = json.loads(exp.text)
    assert data["profile"]["email"] == "meera@example.com" and data["consent_ledger"]
    assert "Internal: prefers mornings" not in exp.text  # the business's working notes stay internal

    # Withdrawal is immediate and stops sending.
    assert _eligible(a, cid)
    r = anon.post(f"/public/privacy/{a.key}/me/withdraw", json={"purpose": "marketing_email"}, headers=h)
    assert {c["purpose"]: c["state"] for c in r.json()["consents"]}["marketing_email"] == "withdrawn"
    assert not _eligible(a, cid)
    ev = _ledger(cid)[-1]
    assert (ev.action, ev.source, ev.actor_type) == ("withdrawn", "privacy_portal", "contact")

    # Requests: a correction needs words; an erasure request goes to the queue with a due date and alerts admins.
    assert anon.post(f"/public/privacy/{a.key}/me/requests", json={"kind": "correction"},
                     headers=h).status_code == 422
    r = anon.post(f"/public/privacy/{a.key}/me/requests", json={"kind": "erasure", "message": "Delete me"},
                  headers=h)
    assert r.status_code == 201, r.text
    rid = r.json()["id"]
    queue = a.get(f"{a.base}/privacy/requests", params={"status": "open"}).json()
    item = next(i for i in queue["items"] if i["id"] == rid)
    assert item["kind"] == "erasure" and item["subject_label"].startswith("me") and not item["overdue"]
    with SessionLocal() as db:
        due = db.get(PrivacyRequest, rid).due_at
        assert timedelta(days=89) < due - utcnow() <= timedelta(days=90)
        assert db.scalar(select(Notification).where(Notification.type == "privacy_request")) is not None

    # Fulfilment: personal data gone, the ledger kept under a pseudonym, the request closed with its trail.
    assert a.post(f"{a.base}/privacy/requests/{rid}/fulfil-erasure", json={"confirm": "no"}).status_code == 422
    r = a.post(f"{a.base}/privacy/requests/{rid}/fulfil-erasure", json={"confirm": "ERASE"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "completed" and [e["action"] for e in r.json()["events"]][-1] == "erased"
    with SessionLocal() as db:
        assert db.get(Contact, cid) is None
        rows = list(db.scalars(select(ConsentEvent).where(ConsentEvent.application_id == a.app_id)))
        assert rows and all(e.contact_id is None and e.subject_ref.startswith("erased:") for e in rows)
        assert len({e.subject_ref for e in rows}) == 1
        assert {e.action for e in rows if e.source == "erasure"} == {"withdrawn"}  # calls were still given
        req = db.get(PrivacyRequest, rid)
        assert req.message is None and req.subject_label is None and req.contact_id is None
        dump = " ".join(f"{e.consent_text} {e.source_label}" for e in rows)
        assert "meera" not in dump.lower()
    assert anon.get(f"/public/privacy/{a.key}/me", headers=h).status_code == 404  # session ends with the data


def test_portal_rate_limits_and_code_attempts(dp):
    a = dp
    _contact(a)
    anon = Api()
    start = f"/public/privacy/{a.key}/start"
    for _ in range(3):
        assert anon.post(start, json={"identifier": "meera@example.com"}).status_code == 200
    assert anon.post(start, json={"identifier": "meera@example.com"}).status_code == 429  # per address
    assert anon.post(start, json={"identifier": "x1@example.com"}).status_code == 200
    assert anon.post(start, json={"identifier": "x2@example.com"}).status_code == 429  # per IP (5 a minute)
    # Five wrong codes burn the verification, even for the right code afterwards.
    from app.core.rate_limit import reset_rate_limits

    reset_rate_limits()
    v = anon.post(start, json={"identifier": "+91 98123 45678"}).json()["verification_id"]
    code = re.search(r"\b(\d{6})\b", mailbox("meera@example.com")[-1]["subject"]).group(1)
    for _ in range(5):
        assert anon.post(f"/public/privacy/{a.key}/verify",
                         json={"verification_id": v, "code": "999999" if code != "999999" else "111111"}
                         ).status_code == 422
    assert anon.post(f"/public/privacy/{a.key}/verify", json={"verification_id": v, "code": code}).status_code == 422
    assert anon.get("/public/privacy/not-a-key").status_code == 404


def test_request_queue_status_trail_and_permissions(dp):
    a = dp
    cid = _contact(a)
    r = a.post(f"{a.base}/privacy/requests", json={"contact_id": cid, "kind": "grievance",
                                                   "message": "Called twice after I said stop"})
    assert r.status_code == 201, r.text
    rid = r.json()["id"]
    assert a.post(f"{a.base}/privacy/requests/{rid}/status", json={"status": "completed"}).status_code == 422
    a.post(f"{a.base}/privacy/requests/{rid}/notes", json={"note": "Spoke to the sales team"})
    r = a.post(f"{a.base}/privacy/requests/{rid}/status", json={"status": "completed", "note": "Apologised."})
    assert r.status_code == 200 and r.json()["resolved_at"]
    assert [e["action"] for e in r.json()["events"]] == ["created", "note", "status:completed"]
    rep = invite_and_join(a, "rep@example.com", "campaign_manager", [a.app_id])
    assert rep.get(f"{a.base}/privacy/requests").status_code == 403
    assert rep.put(f"{a.base}/privacy/settings", json={"notice_text": "x"}).status_code == 403


def test_tenant_isolation(dp, api_factory):
    a = dp
    cid = _contact(a)
    other = api_factory().register("other@example.com", "Other Owner")
    org = other.create_org("Other Co")
    app = other.create_app(org["id"], "Other App")
    other_key = other.get(f"/apps/{app['id']}/privacy/settings").json()["public_key"]
    assert other_key != a.key
    assert other.get(f"{a.base}/contacts/{cid}/consent-ledger").status_code in (403, 404)
    assert other.get(f"{a.base}/privacy/requests").status_code in (403, 404)
    assert other.get(f"/apps/{app['id']}/contacts/{cid}/consent-ledger").status_code == 404
    # The other application's Manage my data page doesn't know this person.
    Api().post(f"/public/privacy/{other_key}/start", json={"identifier": "meera@example.com"})
    assert mailbox("meera@example.com") == []


# ------------------------------------------------------------------ retention


def test_retention_notice_then_erasure(dp):
    from app.services.dpdp import retention
    from app.tasks.privacy import retention_tick

    a = dp
    stale = _contact(a, "stale@example.com")
    with_deal = _contact(a, "deal@example.com", phone="+919800000001")
    came_back = _contact(a, "back@example.com", phone="+919800000002")
    fresh = _contact(a, "fresh@example.com", phone="+919800000003")
    assert a.post(f"{a.base}/crm/deals", json={"title": "Open deal", "contact_id": with_deal}).status_code == 201
    old = utcnow() - timedelta(days=120)
    with SessionLocal() as db:
        db.execute(update(Contact).where(Contact.id.in_([stale, with_deal, came_back])).values(
            last_activity_at=old, created_at=old))
        db.commit()
    assert retention_tick()["notified"] == 0  # off by default
    a.put(f"{a.base}/privacy/settings", json={"retention_enabled": True, "retention_months": 2})
    out = retention_tick()
    assert out["notified"] == 2
    mail = mailbox("stale@example.com")[-1]
    assert "will be erased" in mail["subject"] and f"/privacy/{a.key}" in mail["text"]
    assert mailbox("deal@example.com") == [] and mailbox("fresh@example.com") == []
    with SessionLocal() as db:
        n = db.scalar(select(RetentionNotice).where(RetentionNotice.contact_id == stale))
        assert timedelta(hours=47) < n.erase_after - utcnow() <= timedelta(hours=48)
        assert retention.run(db)["erased"] == 0  # not before the 48 hours
        db.execute(update(Contact).where(Contact.id == came_back).values(last_activity_at=utcnow()))
        db.commit()
        out = retention.run(db, now=utcnow() + timedelta(hours=49))
    assert out["erased"] == 1 and out["cancelled"] == 1
    with SessionLocal() as db:
        assert db.get(Contact, stale) is None
        assert {db.get(Contact, x) is not None for x in (with_deal, came_back, fresh)} == {True}
        assert db.scalar(select(RetentionNotice)) is None
        assert db.scalar(select(PrivacyRequestEvent)) is None  # erasure by policy, not a request
