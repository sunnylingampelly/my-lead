"""Lead form auto-reply: sent from the application's verified sender (simulation provider, never real email),
once per submission, after double opt-in confirmation, never for spam or without an email address, skipped
without a verified sender or wallet credit, merge fields escaped, charged like any other email."""
import re
import time

import pytest
from sqlalchemy import select

from app.core.database import SessionLocal
from app.models.billing import Wallet, WalletTransaction
from app.models.email import EmailCampaign, EmailMessage, EmailSender
from app.models.forms import LeadFormSubmission
from app.services.billing import wallet
from app.services.forms import autoreply, security
from tests.conftest import mailbox

SUBJECT = "Thanks {{first_name}}, we got it"
BODY = "Hi {{ first_name | default: \"there\" }},\n\nThanks for using {{form_name}}.\nWe reply within a day.\n\nTeam"
CONTACT = {"first_name": "Asha", "last_name": "Rao", "email": "asha@example.com",
           "phone": {"country": "IN", "number": "98765 43210"}, "message": "Need a quote"}


@pytest.fixture
def fa(owner):
    a = owner
    a.app_id = a.app["id"]
    a.f = f"/apps/{a.app_id}/forms"
    return a


def _sender(a, email="hello@acme.example", verified=True) -> str:
    r = a.post(f"/apps/{a.app_id}/email/senders", json={"from_name": "Acme Sales", "from_email": email})
    assert r.status_code == 201, r.text
    if verified:
        with SessionLocal() as db:
            db.get(EmailSender, r.json()["id"]).status = "verified"
            db.commit()
    return r.json()["id"]


def _form(a, template="contact", name="Contact us", publish=True, **settings) -> dict:
    r = a.post(a.f, json={"name": name, "template": template})
    assert r.status_code == 201, r.text
    form = r.json()
    d = form["draft"]
    d["settings"]["autoreply"] = {"enabled": True, "subject": SUBJECT, "body": BODY, "sender_id": None}
    d["settings"].update(settings)
    r = a.patch(f"{a.f}/{form['id']}", json={"draft": d})
    assert r.status_code == 200, r.text
    if publish:
        r = a.post(f"{a.f}/{form['id']}/publish")
        assert r.status_code == 200, r.text
    return r.json()


def _submit(a, form, values, client_id="client-0001", **extra):
    body = {"client_id": client_id, "values": values,
            "render_token": security.render_token(form["public_id"], now=time.time() - 10), **extra}
    r = a.client.post(f"/api/v1/public/forms/{form['public_id']}/submit", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def _sub_id(client_id="client-0001") -> str:
    with SessionLocal() as db:
        return db.scalar(select(LeadFormSubmission.id).where(LeadFormSubmission.client_id == client_id))


def test_sent_once_escaped_from_own_sender_and_charged(fa):
    a = fa
    _sender(a)
    form = _form(a)
    _submit(a, form, {**CONTACT, "first_name": "<b>Asha</b>"})
    mails = mailbox("asha@example.com")
    assert len(mails) == 1
    m = mails[0]
    assert m["from"].endswith("<hello@acme.example>") and "Acme Sales" in m["from"]
    assert m["subject"] == "Thanks <b>Asha</b>, we got it"  # subjects are plain text
    assert "&lt;b&gt;Asha&lt;/b&gt;" in m["html"] and "<b>Asha" not in m["html"]
    assert "Thanks for using Contact us." in m["text"] and "Hi <b>Asha</b>," in m["text"]
    assert "<br>We reply within a day." in m["html"]

    # Once per submission: a retried submit, a re-run task and a second send are all no-ops.
    _submit(a, form, {**CONTACT, "first_name": "<b>Asha</b>"})
    sid = _sub_id()
    with SessionLocal() as db:
        assert autoreply.send(db, sid) == "already"
    from app.tasks.email import send_form_autoreply

    assert send_form_autoreply.apply(args=[sid]).get() == "already"
    assert len(mailbox("asha@example.com")) == 1

    # The same person submitting again gets a reply to the new submission too (once each).
    _submit(a, form, CONTACT, client_id="client-0002")
    assert len(mailbox("asha@example.com")) == 2

    with SessionLocal() as db:
        c = db.get(EmailCampaign, autoreply.campaign_id(form["id"]))
        assert c.status == "automation" and c.campaign_type == "transactional" and c.from_email == "hello@acme.example"
        msgs = list(db.scalars(select(EmailMessage).where(EmailMessage.campaign_id == c.id)))
        assert len(msgs) == 2 and all(x.accepted_at and x.status == "delivered" for x in msgs)
        assert {x.id for x in msgs} == {autoreply.message_id(sid), autoreply.message_id(_sub_id("client-0002"))}
        # Charged like any other email, from the organization's wallet.
        w = db.scalar(select(Wallet).where(Wallet.organization_id == a.org["id"]))
        before = wallet.dec(w.balance)
        wallet.settle_usage(db)
        db.commit()
        tx = db.scalar(select(WalletTransaction).where(WalletTransaction.reference_id == c.id))
        price, cur = wallet.email_price(a.app.get("default_country"))
        assert tx.type == "usage" and tx.channel == "email" and tx.meta["units"] == 2
        assert tx.amount == -wallet.convert(price * 2, cur, w.currency) and tx.description.startswith("Email usage")
        db.refresh(w)
        assert wallet.dec(w.balance) == before + tx.amount
    # Hidden from the campaigns list.
    items = a.get(f"/apps/{a.app_id}/email/campaigns").json()["items"]
    assert all(i["id"] != autoreply.campaign_id(form["id"]) for i in items)


def test_waits_for_double_opt_in_confirmation(fa):
    a = fa
    _sender(a)
    form = _form(a, "newsletter", "Newsletter", double_opt_in=True)
    assert _submit(a, form, {"first_name": "Meera", "email": "meera@example.com"})["pending_confirmation"] is True
    mails = mailbox("meera@example.com")
    assert len(mails) == 1 and "confirm" in mails[0]["subject"].lower()  # only the confirmation email
    with SessionLocal() as db:
        assert autoreply.send(db, _sub_id()) == "pending"
    token = re.search(r"/embed/forms/confirm\?token=([^\s\"&<]+)", mails[0]["text"]).group(1)
    assert a.client.get(f"/embed/forms/confirm?token={token}").status_code == 200
    mails = mailbox("meera@example.com")
    assert len(mails) == 2 and mails[-1]["subject"] == "Thanks Meera, we got it"
    assert "Subscribe to our newsletter" in mails[-1]["text"]  # {{form_name}} is the form's title
    a.client.get(f"/embed/forms/confirm?token={token}")  # a second click sends nothing more
    assert len(mailbox("meera@example.com")) == 2


def test_never_for_spam_or_without_email(fa):
    a = fa
    _sender(a)
    form = _form(a)
    _submit(a, form, CONTACT, client_id="bot-00001", hp="http://spam.example")  # honeypot
    assert mailbox("asha@example.com") == []
    with SessionLocal() as db:
        assert autoreply.send(db, _sub_id("bot-00001")) == "spam"
    # Marked as spam by the team before the reply went out.
    _submit(a, form, CONTACT, client_id="client-0001")
    sid = _sub_id()
    with SessionLocal() as db:
        db.delete(db.get(EmailMessage, autoreply.message_id(sid)))
        db.get(LeadFormSubmission, sid).status = "spam"
        db.commit()
        assert autoreply.send(db, sid) == "spam"
    # A phone-only form has no address to reply to.
    callback = _form(a, "callback", "Callback")
    _submit(a, callback, {"first_name": "Ravi", "phone": {"country": "IN", "number": "98765 43211"},
                       "best_time": "Morning", "consent": True},
            client_id="client-0003")
    with SessionLocal() as db:
        assert autoreply.send(db, _sub_id("client-0003")) == "no_email"
        assert db.scalar(select(EmailMessage).where(
            EmailMessage.campaign_id == autoreply.campaign_id(callback["id"]))) is None


def test_skips_without_verified_sender_suppressed_or_without_credit(fa):
    a = fa
    _sender(a, verified=False)
    form = _form(a)
    _submit(a, form, CONTACT)
    assert mailbox("asha@example.com") == []
    with SessionLocal() as db:
        assert autoreply.send(db, _sub_id()) == "no_sender"
        assert db.get(EmailMessage, autoreply.message_id(_sub_id())) is None
    meta = a.get(f"{a.f}/meta").json()
    assert meta["senders"] == [] and meta["email_price"]["amount"] > 0

    # Suppressed addresses are skipped (recorded, not sent).
    _sender(a, "team@acme.example")
    from app.models import SuppressionEntry
    from app.utils.contact_normalize import identifier_hash

    with SessionLocal() as db:
        db.add(SuppressionEntry(organization_id=a.org["id"], application_id=a.app_id, channel="email",
                                value_hash=identifier_hash("bounced@example.com"), value_masked="b***@example.com",
                                reason="bounced", source="test"))
        db.commit()
    _submit(a, form, {**CONTACT, "email": "bounced@example.com"}, client_id="client-0002")
    assert mailbox("bounced@example.com") == []
    with SessionLocal() as db:
        m = db.get(EmailMessage, autoreply.message_id(_sub_id("client-0002")))
        assert m.status == "skipped" and "suppression" in m.error_message

    # No wallet credit: skipped with the reason, never sent unpaid.
    with SessionLocal() as db:
        w = wallet.get_wallet(db, a.org["id"])
        wallet.post(db, w, "adjustment", -wallet.dec(w.balance), description="Empty", idempotency_key="empty")
        db.commit()
    _submit(a, form, {**CONTACT, "email": "broke@example.com"}, client_id="client-0004")
    assert mailbox("broke@example.com") == []
    with SessionLocal() as db:
        m = db.get(EmailMessage, autoreply.message_id(_sub_id("client-0004")))
        assert m.status == "skipped" and m.error_message == "Not enough wallet credit"


def test_disabled_by_default_and_publish_checks(fa):
    a = fa
    _sender(a)
    r = a.post(a.f, json={"name": "Plain", "template": "contact"})
    plain = r.json()
    assert plain["draft"]["settings"]["autoreply"]["enabled"] is False
    plain = a.post(f"{a.f}/{plain['id']}/publish").json()
    _submit(a, plain, CONTACT)
    assert mailbox("asha@example.com") == []

    form = _form(a, publish=False)
    d = form["draft"]
    d["settings"]["autoreply"]["body"] = "Hi {{nickname}}"  # drafts save as typed...
    assert a.patch(f"{a.f}/{form['id']}", json={"draft": d}).status_code == 200
    r = a.post(f"{a.f}/{form['id']}/publish")  # ...publishing checks the merge fields
    assert r.status_code == 422 and r.json()["error"]["code"] == "AUTOREPLY_MERGE_FIELD"
    assert "{{nickname}}" in r.json()["error"]["message"]
    d["settings"]["autoreply"].update(body="Hi {{first_name}}", sender_id="00000000-0000-0000-0000-000000000000")
    a.patch(f"{a.f}/{form['id']}", json={"draft": d})
    assert a.post(f"{a.f}/{form['id']}/publish").json()["error"]["code"] == "INVALID_REFERENCE"


def test_preview_escapes_and_names_the_sender(fa):
    a = fa
    form = _form(a, publish=False)
    body = {"subject": "Hi {{first_name}}", "body": "<script>x</script> {{form_name}}\n\n{{oops}}"}
    p = a.post(f"{a.f}/{form['id']}/autoreply-preview", json=body).json()
    assert p["subject"] == "Hi Asha" and p["sender"] is None
    assert "&lt;script&gt;x&lt;/script&gt; Contact us" in p["html"] and "<script>" not in p["html"]
    assert p["issues"] == ["Unknown merge field {{oops}}"]
    _sender(a)
    p = a.post(f"{a.f}/{form['id']}/autoreply-preview", json=body).json()
    assert p["sender"] == {"from_name": "Acme Sales", "from_email": "hello@acme.example"}
