"""Quick wins: a chatbot's monthly AI spend cap (AI stops, the wallet-empty fallback is used, owners told once),
deal custom fields (definitions and values through the API), and one-off email from a contact (sent from a
verified sender through the simulation provider, charged like other email, on the timeline, never to an
unsubscribed or suppressed address)."""
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.core.database import SessionLocal
from app.models import CrmActivity, Notification
from app.models.billing import Wallet, WalletTransaction
from app.models.email import EmailMessage, EmailSender
from app.services import email_alerts
from app.services.billing import wallet as wl
from app.services.chat import billing
from app.services.crm import one_off_email
from tests.conftest import mailbox
from tests.test_chat import Visitor, balance, chat, new_bot, openai_chat, set_balance  # noqa: F401 - fixtures

# ------------------------------------------------------------------ 2. chatbot monthly spend cap


def test_chatbot_monthly_spend_cap_stops_ai_and_notifies_once(chat, openai_chat):  # noqa: F811
    calls, _ = openai_chat
    set_balance(chat.org["id"], "500")
    bot = new_bot(chat)
    assert bot["spend"]["monthly_spend_cap"] is None and bot["spend"]["spent_this_month"] == 0

    # A tiny cap: the first reply is allowed (nothing spent yet) and reaches it.
    with SessionLocal() as db:
        from app.models.chat import ChatBot

        price, _, _ = billing.reply_price(db, db.get(ChatBot, bot["id"]))
    assert price >= Decimal("0.01")
    r = chat.patch(f"{chat.c}/bots/{bot['id']}", json={"monthly_spend_cap": "0.01"})
    assert r.status_code == 200, r.text
    assert r.json()["spend"]["monthly_spend_cap"] == 0.01 and r.json()["spend"]["cap_reached"] is False
    assert chat.patch(f"{chat.c}/bots/{bot['id']}", json={"monthly_spend_cap": -1}).status_code == 422

    v = Visitor(bot["public_key"])
    v.hello()
    v.start()
    before = balance(chat.org["id"])
    first = v.say("How long is the warranty?").json()["messages"][-1]
    assert first["meta"]["simulated"] is False and balance(chat.org["id"]) == before - price
    spend = chat.get(f"{chat.c}/bots/{bot['id']}").json()["spend"]
    assert Decimal(str(spend["spent_this_month"])) == price and spend["cap_reached"] is True

    # Cap reached: no AI call, nothing charged, the same fallback as an empty wallet; owners told once.
    n_calls = len(calls)
    for q in ("And the price?", "Hello?"):
        m = v.say(q).json()["messages"][-1]
        assert m["meta"]["form"] == "lead" and m["meta"]["offer_human"] is True and "simulated" not in m["meta"]
    assert len(calls) == n_calls and balance(chat.org["id"]) == before - price
    with SessionLocal() as db:
        notes = db.scalars(select(Notification).where(Notification.type == "chat_spend_cap")).all()
        assert len(notes) == 1 and "monthly spend cap" in notes[0].title
        assert not db.scalars(select(Notification).where(Notification.type == "chat_wallet_empty")).all()
    assert email_alerts.ALERT_TYPES["chat_spend_cap"][0] == "billing"

    # Removing the cap turns AI replies back on.
    r = chat.patch(f"{chat.c}/bots/{bot['id']}", json={"monthly_spend_cap": None})
    assert r.status_code == 200 and r.json()["spend"]["monthly_spend_cap"] is None
    m = v.say("Still there?").json()["messages"][-1]
    assert m["meta"].get("simulated") is False and len(calls) == n_calls + 1


# ------------------------------------------------------------------ 3. deal custom fields


def test_deal_custom_fields_round_trip(owner):
    base = f"/apps/{owner.app['id']}/crm"
    r = owner.post(f"{base}/deal-fields", json={"key": "region", "label": "Region", "data_type": "select",
                                                "options": ["North", "South"]})
    assert r.status_code == 201, r.text
    region = r.json()
    assert owner.post(f"{base}/deal-fields", json={"key": "seats", "label": "Seats",
                                                   "data_type": "number"}).status_code == 201
    assert owner.post(f"{base}/deal-fields", json={"key": "region", "label": "Again",
                                                   "data_type": "text"}).status_code == 409
    assert owner.post(f"{base}/deal-fields", json={"key": "amount", "label": "Amount",
                                                   "data_type": "number"}).status_code == 422
    assert [f["key"] for f in owner.get(f"{base}/deal-fields").json()] == ["region", "seats"]

    r = owner.post(f"{base}/deals", json={"title": "Big order", "attributes": {"region": "south", "seats": "1,200"}})
    assert r.status_code == 201, r.text
    deal = r.json()
    assert deal["attributes"] == {"region": "South", "seats": 1200}
    assert owner.get(f"{base}/deals/{deal['id']}").json()["attributes"] == {"region": "South", "seats": 1200}

    bad = owner.patch(f"{base}/deals/{deal['id']}", json={"attributes": {"region": "East"}})
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "INVALID_FIELD_VALUE"
    r = owner.patch(f"{base}/deals/{deal['id']}", json={"attributes": {"region": "North", "seats": None}})
    assert r.status_code == 200 and r.json()["attributes"] == {"region": "North"}

    r = owner.patch(f"{base}/deal-fields/{region['id']}", json={"label": "Sales region",
                                                                "options": ["North", "South", "East"]})
    assert r.status_code == 200 and r.json()["options"] == ["North", "South", "East"]
    assert owner.delete(f"{base}/deal-fields/{region['id']}").status_code == 204
    assert [f["key"] for f in owner.get(f"{base}/deal-fields").json()] == ["seats"]


# ------------------------------------------------------------------ 4. one-off email from a contact


@pytest.fixture
def crm_mail(owner):
    a = owner
    a.app_id = a.app["id"]
    r = a.post(f"/apps/{a.app_id}/email/senders", json={"from_name": "Asha at Acme", "from_email": "asha@acme.example"})
    assert r.status_code == 201, r.text
    with SessionLocal() as db:
        db.get(EmailSender, r.json()["id"]).status = "verified"
        db.commit()
    a.sender_id = r.json()["id"]
    return a


def _contact(a, email: str, first: str = "Ravi") -> str:
    r = a.post(f"/apps/{a.app_id}/contacts", json={"first_name": first, "email": email})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_one_off_email_sent_metered_and_on_the_timeline(crm_mail):
    a = crm_mail
    cid = _contact(a, "ravi@example.com")
    opts = a.get(f"/apps/{a.app_id}/crm/contacts/{cid}/email").json()
    assert opts["blocked"] is None and [s["id"] for s in opts["senders"]] == [a.sender_id]
    deal = a.post(f"/apps/{a.app_id}/crm/deals", json={"title": "Ravi's order", "contact_id": cid}).json()

    r = a.post(f"/apps/{a.app_id}/crm/contacts/{cid}/email", json={
        "sender_id": a.sender_id, "subject": "Quote for {{first_name}}", "deal_id": deal["id"],
        "body": "Hi {{first_name}},\n\nHere is the <b>quote</b>: https://acme.example/q/1\n\nAsha"})
    assert r.status_code == 201, r.text
    out = r.json()
    mails = mailbox("ravi@example.com")
    assert len(mails) == 1
    m = mails[0]
    assert m["subject"] == "Quote for Ravi" and m["from"].endswith("<asha@acme.example>")
    assert "&lt;b&gt;quote&lt;/b&gt;" in m["html"] and '<a href="https://acme.example/q/1"' in m["html"]
    assert "Hi Ravi," in m["text"] and "Unsubscribe" in m["text"]

    with SessionLocal() as db:
        msg = db.get(EmailMessage, out["message_id"])
        assert msg.campaign_id == one_off_email.campaign_id(a.app_id) and msg.accepted_at is not None
        act = db.get(CrmActivity, out["activity_id"])
        assert act.type == "email" and act.contact_id == cid and act.deal_id == deal["id"]
        # Metered like any other email.
        w = db.scalar(select(Wallet).where(Wallet.organization_id == a.org["id"]))
        before = wl.dec(w.balance)
        wl.settle_usage(db)
        db.commit()
        tx = db.scalar(select(WalletTransaction).where(WalletTransaction.reference_id == msg.campaign_id))
        price, cur = wl.email_price(a.app.get("default_country"))
        assert tx.type == "usage" and tx.channel == "email" and tx.meta["units"] == 1
        assert tx.amount == -wl.convert(price, cur, w.currency)
        db.refresh(w)
        assert wl.dec(w.balance) == before + tx.amount

    items = a.get(f"/apps/{a.app_id}/crm/timeline", params={"contact_id": cid}).json()
    assert any(i["type"] == "email" and i["title"] == "Email: Quote for Ravi" for i in items)
    items = a.get(f"/apps/{a.app_id}/crm/timeline", params={"deal_id": deal["id"]}).json()
    assert any(i["type"] == "email" for i in items)
    # Hidden from the campaigns list.
    camps = a.get(f"/apps/{a.app_id}/email/campaigns").json()["items"]
    assert all(c["id"] != one_off_email.campaign_id(a.app_id) for c in camps)


def test_one_off_email_blocked_for_suppressed_and_unsubscribed(crm_mail):
    a = crm_mail
    send = {"sender_id": a.sender_id, "subject": "Hello", "body": "Hi there"}

    sup = _contact(a, "gone@example.com", "Gone")
    r = a.post(f"/apps/{a.app_id}/suppressions", json={"channel": "email", "value": "gone@example.com"})
    assert r.status_code == 201, r.text
    assert a.get(f"/apps/{a.app_id}/crm/contacts/{sup}/email").json()["blocked"]["code"] == "SUPPRESSED"
    r = a.post(f"/apps/{a.app_id}/crm/contacts/{sup}/email", json=send)
    assert r.status_code == 422 and r.json()["error"]["code"] == "SUPPRESSED"
    assert "suppression list" in r.json()["error"]["message"]

    uns = _contact(a, "unsub@example.com", "Una")
    r = a.post(f"/apps/{a.app_id}/contacts/{uns}/consent", json={"channel": "email", "status": "revoked"})
    assert r.status_code == 200, r.text
    r = a.post(f"/apps/{a.app_id}/crm/contacts/{uns}/email", json=send)
    assert r.status_code == 422 and r.json()["error"]["code"] == "UNSUBSCRIBED"

    # An unverified sender is refused too.
    ok = _contact(a, "ok@example.com", "Okay")
    with SessionLocal() as db:
        db.get(EmailSender, a.sender_id).status = "pending"
        db.commit()
    r = a.post(f"/apps/{a.app_id}/crm/contacts/{ok}/email", json=send)
    assert r.status_code == 422 and r.json()["error"]["code"] == "SENDER_NOT_VERIFIED"

    assert not mailbox("gone@example.com") and not mailbox("unsub@example.com") and not mailbox("ok@example.com")
    with SessionLocal() as db:
        assert not db.scalars(select(EmailMessage).where(
            EmailMessage.campaign_id == one_off_email.campaign_id(a.app_id))).all()


def test_one_off_email_needs_crm_write(crm_mail):
    from tests.conftest import invite_and_join

    a = crm_mail
    cid = _contact(a, "viewer-target@example.com")
    viewer = invite_and_join(a, "viewer@example.com", "viewer", [a.app_id])
    r = viewer.post(f"/apps/{a.app_id}/crm/contacts/{cid}/email",
                    json={"sender_id": a.sender_id, "subject": "Hi", "body": "Hello"})
    assert r.status_code == 403
