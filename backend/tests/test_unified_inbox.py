"""Unified inbox: replies to email we sent come back (reply token in Reply-To, or In-Reply-To / References), land
in the inbox next to chats, on the contact timeline and in an alert; auto-replies, bounces and spam are ignored;
workflows with "stop on reply" skip the remaining email steps and "Email reply received" starts journeys; replies
from the inbox are threaded; tenants and sales reps only see their own conversations; webhooks check secrets and
signatures. Nothing touches the network."""
import hashlib
import hmac
import json

import pytest
from sqlalchemy import select

from app.core.config import settings
from app.core.database import SessionLocal
from app.models import ContactTag, Notification
from app.models.automation import WorkflowStep
from app.models.email import EmailMessage, EmailSender
from app.models.inbox import EmailThread, EmailThreadMessage, InboundEmail
from app.services import email_alerts
from app.services.automation import engine
from app.services.inbox import inbound as inbound_svc
from app.services.inbox.parsing import Parsed, classify, from_mime, strip_quoted
from tests.conftest import Api, invite_and_join, mailbox
from tests.test_automation import add_to_list, auto, edge, node, wake_all  # noqa: F401 - fixture

DOMAIN = "reply.leadorbit.test"
SECRET = "inbound-s3cret"


@pytest.fixture(autouse=True)
def _inbound(monkeypatch):
    monkeypatch.setattr(settings, "INBOUND_EMAIL_DOMAIN", DOMAIN)
    monkeypatch.setattr(settings, "INBOUND_EMAIL_WEBHOOK_SECRET", SECRET)
    monkeypatch.setattr(settings, "INBOUND_EMAIL_SNS_TOPIC_ARN", None)


@pytest.fixture
def mail(owner):
    a = owner
    a.app_id = a.app["id"]
    a.base = f"/apps/{a.app_id}"
    a.inbox = f"{a.base}/chat/inbox"
    r = a.post(f"{a.base}/email/senders", json={"from_name": "Asha at Acme", "from_email": "asha@acme.example"})
    assert r.status_code == 201, r.text
    with SessionLocal() as db:
        db.get(EmailSender, r.json()["id"]).status = "verified"
        db.commit()
    a.sender_id = r.json()["id"]
    return a


def contact(a, email: str, first: str = "Ravi", **kw) -> str:
    r = a.post(f"{a.base}/contacts", json={"first_name": first, "email": email, **kw})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def send(a, cid: str, subject: str = "Your quote") -> str:
    r = a.post(f"{a.base}/crm/contacts/{cid}/email", json={"sender_id": a.sender_id, "subject": subject,
                                                            "body": "Hi {{first_name}},\n\nHere is the quote."})
    assert r.status_code == 201, r.text
    return r.json()["message_id"]


def post_inbound(payload: dict, headers: dict | None = None):
    return Api().client.post("/api/v1/webhooks/email/inbound", content=json.dumps(payload),
                             headers={"Content-Type": "application/json", "X-Inbound-Secret": SECRET,
                                      **(headers or {})})


def reply_payload(to: str, *, sender: str = "ravi@example.com", subject: str = "Re: Your quote",
                  text: str = "Yes, please go ahead.\n\nOn Mon, 1 Dec 2026 at 10:00, Asha <asha@acme.example> wrote:\n"
                              "> Here is the quote.", headers: dict | None = None, mid: str = "<r1@mail.example>",
                  **extra) -> dict:
    return {"from": f"Ravi Kumar <{sender}>", "to": [to], "subject": subject, "text": text, "message_id": mid,
            "headers": headers or {}, **extra}


def inbound_rows() -> list[InboundEmail]:
    with SessionLocal() as db:
        return list(db.scalars(select(InboundEmail).order_by(InboundEmail.received_at)))


# ------------------------------------------------------------------ parsing


def test_quote_stripping_and_classification():
    assert strip_quoted("Sounds good!\n\nOn Tue, Dec 1, 2026 at 9:00 AM Asha <a@x.in>\nwrote:\n> old") == "Sounds good!"
    outlook = "Thanks, call me.\n\nFrom: Asha <a@x.in>\nSent: Monday\nTo: Ravi\nSubject: Quote\n\nold text"
    assert strip_quoted(outlook) == "Thanks, call me."
    assert strip_quoted("Ok\n-- \nRavi Kumar\nCEO") == "Ok"
    assert strip_quoted("Ok\n\nSent from my iPhone") == "Ok"
    assert strip_quoted("> only quoted") == "> only quoted"  # nothing new: keep everything

    def p(**kw) -> Parsed:
        return Parsed(**{"from_email": "ravi@example.com", "subject": "Re: Quote", **kw})

    assert classify(p()) == "reply"
    assert classify(p(headers={"auto-submitted": "auto-replied"})) == "auto_reply"
    assert classify(p(headers={"auto-submitted": "no"})) == "reply"
    assert classify(p(headers={"x-autoreply": "yes"})) == "auto_reply"
    assert classify(p(headers={"precedence": "bulk"})) == "auto_reply"
    assert classify(p(subject="Out of Office: back Monday")) == "auto_reply"
    assert classify(p(subject="Automatic reply: Quote")) == "auto_reply"
    assert classify(p(from_email="mailer-daemon@mx.example")) == "bounce"
    assert classify(p(subject="Undeliverable: Quote")) == "bounce"
    assert classify(p(spam=True)) == "spam"

    raw = (b"From: Ravi <ravi@example.com>\r\nTo: r+abc@reply.test\r\nSubject: Re: Quote\r\n"
           b"Message-ID: <m1@example.com>\r\nIn-Reply-To: <sim-1>\r\nReferences: <a@x> <sim-1>\r\n"
           b"Content-Type: text/plain; charset=utf-8\r\n\r\nHello there\r\n")
    m = from_mime(raw)
    assert (m.from_email, m.subject, m.message_id, m.in_reply_to, m.references) == (
        "ravi@example.com", "Re: Quote", "m1@example.com", ["sim-1"], ["a@x", "sim-1"])
    assert m.text.strip() == "Hello there" and "r+abc@reply.test" in m.recipients


def test_reply_tokens_are_signed():
    mid = "6f1c2b8e-1d4a-4c1e-9b7a-2f3e4d5c6b7a"
    addr = inbound_svc.reply_address(mid)
    assert addr.startswith("r+") and addr.endswith(f"@{DOMAIN}") and addr == addr.lower()
    assert inbound_svc.read_token(addr) == mid
    assert inbound_svc.read_token(addr.upper()) == mid  # mail systems may change the case
    tampered = addr.replace(addr[2:4], "00" if addr[2:4] != "00" else "11")
    assert inbound_svc.read_token(tampered) is None


# ------------------------------------------------------------------ matching and side effects


def test_reply_matched_by_token_lands_in_inbox_timeline_and_alert(mail):
    a = mail
    cid = contact(a, "ravi@example.com", owner_id=a.user["id"])
    mid = send(a, cid)
    sent = mailbox("ravi@example.com")[-1]
    assert sent["reply_to"] == inbound_svc.reply_address(mid)

    r = post_inbound(reply_payload(sent["reply_to"]))
    assert r.status_code == 200 and r.json() == {"received": True, "duplicate": False}
    assert post_inbound(reply_payload(sent["reply_to"])).json()["duplicate"] is True  # provider retry

    [row] = inbound_rows()
    assert (row.status, row.kind, row.matched_by, row.contact_id, row.email_message_id) == (
        "replied", "reply", "token", cid, mid)
    with SessionLocal() as db:
        assert db.get(EmailMessage, mid).replied_at is not None
        notes = db.scalars(select(Notification).where(Notification.type == "email_reply")).all()
        assert len(notes) == 1 and notes[0].user_id == a.user["id"] and "replied" in notes[0].title
        assert notes[0].link == f"/apps/{a.app_id}/chat/inbox?e={row.thread_id}"
    assert email_alerts.ALERT_TYPES["email_reply"][0] == "leads"

    items = a.get(f"{a.inbox}/items", params={"channel": "email"}).json()
    assert items["total"] == 1 and items["counts"]["open"] == 1
    t = items["items"][0]
    assert t["channel"] == "email" and t["subject"] == "Your quote" and t["unread"] == 1 and t["contact_id"] == cid
    assert t["assignee"]["id"] == a.user["id"]  # the contact's owner
    d = a.get(f"{a.inbox}/email/{t['id']}").json()
    [msg] = d["messages"]
    assert msg["direction"] == "in" and msg["body"] == "Yes, please go ahead."
    assert "> Here is the quote." in msg["body_full"]

    tl = a.get(f"{a.base}/crm/timeline", params={"contact_id": cid}).json()
    assert any(i["type"] == "email" and i["title"] == "Email reply: Re: Your quote" for i in tl)

    # A second reply in the same conversation joins the thread and reopens it after closing.
    assert a.post(f"{a.inbox}/email/{t['id']}/close").json()["status"] == "closed"
    post_inbound(reply_payload(sent["reply_to"], text="One more thing.", mid="<r2@mail.example>"))
    d = a.get(f"{a.inbox}/email/{t['id']}").json()
    assert d["status"] == "open" and [m["body"] for m in d["messages"]] == ["Yes, please go ahead.", "One more thing."]


def test_reply_matched_by_in_reply_to(mail, monkeypatch):
    a = mail
    monkeypatch.setattr(settings, "INBOUND_EMAIL_DOMAIN", "")  # no reply routing: Reply-To stays the sender's
    cid = contact(a, "ravi@example.com")
    mid = send(a, cid)
    assert mailbox("ravi@example.com")[-1]["reply_to"] is None
    with SessionLocal() as db:
        pid = db.get(EmailMessage, mid).provider_message_id
    r = post_inbound(reply_payload("asha@acme.example", in_reply_to=f"<{pid}>"))
    assert r.status_code == 200
    [row] = inbound_rows()
    assert (row.status, row.matched_by, row.contact_id) == ("replied", "in_reply_to", cid)

    # SES writes Message-ID <id@region.amazonses.com>: the stored SES id is its local part.
    mid2 = send(a, cid, subject="Second")
    with SessionLocal() as db:
        db.get(EmailMessage, mid2).provider_message_id = "0109018c-ses-id-000000"
        db.commit()
    post_inbound(reply_payload("asha@acme.example", subject="Re: Second", mid="<r9@mail.example>",
                               references="<x@y> <0109018c-ses-id-000000@eu-west-1.amazonses.com>"))
    row = inbound_rows()[-1]
    assert (row.status, row.matched_by, row.email_message_id) == ("replied", "in_reply_to", mid2)


def test_auto_replies_bounces_spam_and_strangers_are_ignored(mail):
    a = mail
    cid = contact(a, "ravi@example.com")
    mid = send(a, cid)
    to = mailbox("ravi@example.com")[-1]["reply_to"]
    post_inbound(reply_payload(to, mid="<a1@x>", headers={"Auto-Submitted": "auto-replied"}))
    post_inbound(reply_payload(to, mid="<a2@x>", subject="Out of Office: back on Monday"))
    post_inbound(reply_payload(to, mid="<a3@x>", headers={"Precedence": "auto_reply"}))
    post_inbound(reply_payload(to, mid="<a4@x>", sender="MAILER-DAEMON@mx.example", subject="Delivery Status Notification"))
    raw = ("From: Ravi <ravi@example.com>\r\nTo: " + to + "\r\nSubject: Re: Your quote\r\nMessage-ID: <a5@x>\r\n"
           "Content-Type: multipart/report; report-type=delivery-status; boundary=b\r\n\r\n--b\r\n"
           "Content-Type: text/plain\r\n\r\nCould not deliver\r\n--b--\r\n")
    post_inbound({"raw": raw})
    # Not ours: a forged token and an unknown In-Reply-To.
    post_inbound(reply_payload(to.replace(to[2:6], "ffff"), mid="<a6@x>"))
    post_inbound(reply_payload("someone@acme.example", mid="<a7@x>", in_reply_to="<unknown@x>"))

    rows = inbound_rows()
    assert [(r.status, r.kind) for r in rows] == [
        ("ignored", "auto_reply"), ("ignored", "auto_reply"), ("ignored", "auto_reply"), ("ignored", "bounce"),
        ("ignored", "bounce"), ("unmatched", "reply"), ("unmatched", "reply")]
    with SessionLocal() as db:
        assert db.get(EmailMessage, mid).replied_at is None
        assert not db.scalars(select(EmailThread)).all()
        assert not db.scalars(select(Notification).where(Notification.type == "email_reply")).all()
    assert a.get(f"{a.inbox}/items", params={"channel": "email", "filter": "all"}).json()["total"] == 0


# ------------------------------------------------------------------ automation


def test_stop_on_reply_and_email_replied_trigger(auto):  # noqa: F811
    a = auto
    seq = a.post(f"{a.a}/workflows", json={"name": "Follow-up sequence"}).json()
    assert seq["stop_on_reply"] is True
    g = {"nodes": [node("t", "trigger", kind="added_to_list", list_id=a.list_id),
                   node("e1", "send_email", sender_id=a.sender_id, template_id=a.template_id),
                   node("w", "wait", amount=1, unit="days"),
                   node("e2", "send_email", sender_id=a.sender_id, template_id=a.template_id, subject="Following up"),
                   node("end", "end")],
         "edges": [edge("t", "e1"), edge("e1", "w"), edge("w", "e2"), edge("e2", "end")]}
    a.patch(f"{a.a}/workflows/{seq['id']}", json={"graph": g})
    assert a.post(f"{a.a}/workflows/{seq['id']}/publish", json={"activate": True}).status_code == 200
    # A second journey started by the reply itself.
    trig = a.post(f"{a.a}/workflows", json={"name": "Replied"}).json()
    a.patch(f"{a.a}/workflows/{trig['id']}", json={"graph": {
        "nodes": [node("t", "trigger", kind="email_replied"),
                  node("tag", "update_contact", action="add_tag", tag_id=a.tag_id), node("end", "end")],
        "edges": [edge("t", "tag"), edge("tag", "end")]}})
    r = a.post(f"{a.a}/workflows/{trig['id']}/publish", json={"activate": True})
    assert r.status_code == 200, r.text

    add_to_list(a, "Asha", "Ravi")
    engine.tick()
    asha_to = mailbox("asha@example.com")[-1]["reply_to"]
    ravi_to = mailbox("ravi@example.com")[-1]["reply_to"]
    assert asha_to.startswith("r+") and ravi_to.startswith("r+")
    # Asha really replies; Ravi's mailbox sends an out-of-office.
    post_inbound(reply_payload(asha_to, sender="asha@example.com", text="Interested, call me", mid="<as@x>"))
    post_inbound(reply_payload(ravi_to, mid="<rv@x>", subject="Automatic reply: Welcome",
                               headers={"Auto-Submitted": "auto-replied"}))
    wake_all(seq["id"])
    engine.tick()

    assert len(mailbox("asha@example.com")) == 1  # the follow-up was not sent
    assert len(mailbox("ravi@example.com")) == 2  # an auto-reply doesn't stop the sequence
    with SessionLocal() as db:
        step = db.scalar(select(WorkflowStep).where(WorkflowStep.workflow_id == seq["id"], WorkflowStep.node_id == "e2",
                                                    WorkflowStep.outcome == "skipped"))
        assert step is not None and "replied" in step.detail
        tagged = set(db.scalars(select(ContactTag.contact_id).where(ContactTag.tag_id == a.tag_id)))
    assert tagged == {a.contacts["Asha"]}  # the email_replied trigger fired for Asha only
    runs = a.get(f"{a.a}/workflows/{seq['id']}/runs").json()["items"]
    assert {r["status"] for r in runs} == {"completed"}

    # The option can be turned off per workflow.
    r = a.patch(f"{a.a}/workflows/{seq['id']}", json={"stop_on_reply": False})
    assert r.status_code == 200 and r.json()["stop_on_reply"] is False


# ------------------------------------------------------------------ inbox


def test_inbox_lists_chats_and_email_and_replies_threaded(mail):
    a = mail
    from tests.test_chat import Visitor, new_bot

    a.c = f"{a.base}/chat"
    bot = new_bot(a)
    v = Visitor(bot["public_key"])
    v.hello()
    v.start()
    v.say("Hello there")
    cid = contact(a, "ravi@example.com")
    send(a, cid)
    post_inbound(reply_payload(mailbox("ravi@example.com")[-1]["reply_to"]))

    both = a.get(f"{a.inbox}/items", params={"channel": "all", "filter": "all"}).json()
    assert sorted(i["channel"] for i in both["items"]) == ["chat", "email"] and both["total"] == 2
    assert [i["channel"] for i in a.get(f"{a.inbox}/items", params={"channel": "chat", "filter": "all"})
            .json()["items"]] == ["chat"]
    email_only = a.get(f"{a.inbox}/items", params={"channel": "email", "filter": "unassigned"}).json()
    assert email_only["total"] == 1
    assert a.get(f"{a.inbox}/items", params={"channel": "email", "q": "go ahead", "filter": "all"}).json()["total"] == 1
    assert a.get(f"{a.inbox}/items", params={"channel": "email", "q": "nothing-like-this"}).json()["total"] == 0
    assert a.get(f"{a.inbox}/items", params={"channel": "fax"}).status_code == 422
    tid = email_only["items"][0]["id"]

    d = a.get(f"{a.inbox}/email/{tid}").json()
    assert d["can_reply"] and d["blocked"] is None and d["default_sender_id"] == a.sender_id
    r = a.post(f"{a.inbox}/email/{tid}/messages", json={"body": "Great, sending the contract today."})
    assert r.status_code == 201, r.text
    assert r.json()["direction"] == "out"
    out = mailbox("ravi@example.com")[-1]
    assert out["subject"] == "Re: Your quote" and "sending the contract" in out["text"]
    assert out["headers"]["In-Reply-To"] == "<r1@mail.example>" and "<r1@mail.example>" in out["headers"]["References"]
    assert out["reply_to"].startswith("r+")
    d = a.get(f"{a.inbox}/email/{tid}").json()
    assert [m["direction"] for m in d["messages"]] == ["in", "out"] and d["assignee"]["id"] == a.user["id"]
    assert d["unread"] == 0

    # The lead answers the inbox reply: matched to it and threaded.
    post_inbound(reply_payload(out["reply_to"], text="Received, thanks", mid="<r3@mail.example>",
                               subject="Re: Your quote"))
    d = a.get(f"{a.inbox}/email/{tid}").json()
    assert [m["direction"] for m in d["messages"]] == ["in", "out", "in"]

    assert a.post(f"{a.inbox}/email/{tid}/assign", json={"user_id": None}).json()["assignee"] is None
    assert a.post(f"{a.inbox}/email/{tid}/close").json()["status"] == "closed"
    assert a.get(f"{a.inbox}/items", params={"channel": "email", "filter": "closed"}).json()["total"] == 1
    assert a.get(f"{a.inbox}/items", params={"channel": "email"}).json()["total"] == 0
    assert a.post(f"{a.inbox}/email/{tid}/reopen").json()["status"] == "open"
    with SessionLocal() as db:
        assert db.scalar(select(EmailThreadMessage).where(EmailThreadMessage.direction == "out")).author_id == \
            a.user["id"]


def test_tenant_isolation(mail):
    a = mail
    cid = contact(a, "ravi@example.com")
    send(a, cid)
    post_inbound(reply_payload(mailbox("ravi@example.com")[-1]["reply_to"]))
    tid = a.get(f"{a.inbox}/items", params={"channel": "email"}).json()["items"][0]["id"]

    other = Api().register("other@example.com", "Other Owner")
    other.org = other.create_org("Other Co")
    other.app = other.create_app(other.org["id"], "Other App")
    ob = f"/apps/{other.app['id']}/chat/inbox"
    assert other.get(f"{ob}/items", params={"filter": "all"}).json()["total"] == 0
    assert other.get(f"{ob}/email/{tid}").status_code == 404
    assert other.post(f"{ob}/email/{tid}/messages", json={"body": "hi"}).status_code == 404
    assert other.get(f"{a.inbox}/email/{tid}").status_code in (403, 404)


def test_sales_rep_sees_only_their_conversations(mail):
    a = mail
    rep = invite_and_join(a, "rep@example.com", "sales_rep", [a.app_id])
    mine = contact(a, "mira@example.com", "Mira", owner_id=rep.user["id"])
    theirs = contact(a, "tara@example.com", "Tara")
    for cid, email in ((mine, "mira@example.com"), (theirs, "tara@example.com")):
        send(a, cid)
        post_inbound(reply_payload(mailbox(email)[-1]["reply_to"], sender=email, mid=f"<{cid}@x>"))
    items = a.get(f"{a.inbox}/items", params={"channel": "email"}).json()["items"]
    by_contact = {i["contact_id"]: i["id"] for i in items}
    assert set(by_contact) == {mine, theirs}

    rb = f"/apps/{a.app_id}/chat/inbox"
    seen = rep.get(f"{rb}/items", params={"channel": "all", "filter": "all"}).json()
    assert [i["contact_id"] for i in seen["items"]] == [mine] and seen["total"] == 1
    assert rep.get(f"{rb}/email/{by_contact[mine]}").status_code == 200
    assert rep.get(f"{rb}/email/{by_contact[theirs]}").status_code == 404
    assert rep.post(f"{rb}/email/{by_contact[theirs]}/messages", json={"body": "hi"}).status_code == 404
    r = rep.post(f"{rb}/email/{by_contact[mine]}/messages", json={"body": "Hi Mira, happy to help."})
    assert r.status_code == 201, r.text
    with SessionLocal() as db:
        # The reply alert went to the rep (the contact's owner); the other thread's alert didn't.
        rep_notes = db.scalars(select(Notification).where(Notification.type == "email_reply",
                                                          Notification.user_id == rep.user["id"])).all()
        assert len(rep_notes) == 1
    # Assigning a thread to the rep makes it visible to them.
    a.post(f"{a.inbox}/email/{by_contact[theirs]}/assign", json={"user_id": rep.user["id"]})
    assert rep.get(f"{rb}/email/{by_contact[theirs]}").status_code == 200


# ------------------------------------------------------------------ webhooks


def test_webhook_secrets_and_signatures(mail, monkeypatch):
    a = mail
    cid = contact(a, "ravi@example.com")
    send(a, cid)
    to = mailbox("ravi@example.com")[-1]["reply_to"]
    url = "/api/v1/webhooks/email/inbound"
    client = Api().client
    body = json.dumps(reply_payload(to)).encode()
    assert client.post(url, content=body).status_code == 401
    assert client.post(url, content=body, headers={"X-Inbound-Secret": "wrong"}).status_code == 401
    sig = hmac.new(SECRET.encode(), body, hashlib.sha256).hexdigest()
    assert client.post(url, content=body, headers={"X-Signature": "0" * 64}).status_code == 401
    r = client.post(url, content=body, headers={"X-Signature": sig})
    assert r.status_code == 200 and inbound_rows()[0].status == "replied"

    # Brevo inbound parsing: token in the URL.
    item = {"Uuid": ["b-1"], "MessageId": "brevo-1@mail.example", "From": {"Name": "Ravi", "Address": "ravi@example.com"},
            "To": [{"Address": to}], "Subject": "Re: Your quote", "RawTextBody": "Brevo reply\n> quoted",
            "ExtractedMarkdownMessage": "Brevo reply", "Headers": {}}
    burl = "/api/v1/webhooks/email/inbound/brevo"
    assert client.post(burl, params={"token": "nope"}, json={"items": [item]}).status_code == 401
    r = client.post(burl, params={"token": SECRET}, json={"items": [item]})
    assert r.status_code == 200 and r.json()["stored"] == 1
    assert inbound_rows()[-1].status == "replied"

    # SES via SNS: the signature is verified (an untrusted certificate URL fails before any download).
    surl = "/api/v1/webhooks/email/inbound/ses"
    raw = (f"From: Ravi <ravi@example.com>\r\nTo: {to}\r\nSubject: Re: Your quote\r\nMessage-ID: <ses-1@x>\r\n"
           "Content-Type: text/plain\r\n\r\nSES reply\r\n")
    note = {"notificationType": "Received", "mail": {"messageId": "ses-msg-1", "destination": [to]},
            "receipt": {"recipients": [to], "spamVerdict": {"status": "PASS"}, "virusVerdict": {"status": "PASS"}},
            "content": raw}
    sns = {"Type": "Notification", "MessageId": "sns-1", "TopicArn": "arn:aws:sns:ap-south-1:1:inbound",
           "Message": json.dumps(note), "Signature": "x", "SigningCertURL": "https://evil.example/cert.pem"}
    assert client.post(surl, json=sns).status_code == 401
    monkeypatch.setattr(settings, "SES_VERIFY_SNS_SIGNATURES", False)
    monkeypatch.setattr(settings, "INBOUND_EMAIL_SNS_TOPIC_ARN", "arn:aws:sns:ap-south-1:1:other")
    assert client.post(surl, json=sns).status_code == 401
    monkeypatch.setattr(settings, "INBOUND_EMAIL_SNS_TOPIC_ARN", "arn:aws:sns:ap-south-1:1:inbound")
    assert client.post(surl, json=sns).json()["duplicate"] is False
    row = inbound_rows()[-1]
    assert (row.provider, row.status) == ("ses", "replied")
    spam = {**note, "mail": {"messageId": "ses-msg-2"}, "receipt": {**note["receipt"], "spamVerdict": {"status": "FAIL"}},
            "content": raw.replace("ses-1@x", "ses-2@x")}
    client.post(surl, json={**sns, "MessageId": "sns-2", "Message": json.dumps(spam)})
    assert (inbound_rows()[-1].status, inbound_rows()[-1].kind) == ("ignored", "spam")

    # Not configured: refused.
    monkeypatch.setattr(settings, "INBOUND_EMAIL_WEBHOOK_SECRET", None)
    assert client.post(url, content=body, headers={"X-Inbound-Secret": SECRET}).status_code == 503
    assert client.post(burl, params={"token": SECRET}, json={"items": [item]}).status_code == 503
