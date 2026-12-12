"""AI-suggested replies in the chat inbox, automatic resend to people who didn't open a campaign, and where people
stop filling in a form."""
from datetime import timedelta
from types import SimpleNamespace

from sqlalchemy import select, update

from app.core.config import settings
from app.core.database import SessionLocal
from app.models.billing import WalletTransaction
from app.models.email import EmailCampaign, EmailMessage
from tests.conftest import mailbox
from tests.test_chat import Visitor, add_faq, chat, new_bot, set_balance  # noqa: F401 - `chat` is a fixture
from tests.test_email import em, make_campaign  # noqa: F401 - `em` is a fixture
from tests.test_forms import _create, _publish, fa  # noqa: F401 - `fa` is a fixture


def _visitor_asks(a, bot, question: str) -> str:
    v = Visitor(bot["public_key"])
    v.hello()
    v.start()
    assert v.say(question).status_code == 200
    return v.conv


def test_suggest_reply_drafts_from_the_knowledge(chat, monkeypatch):  # noqa: F811
    a = chat
    bot = new_bot(a)
    add_faq(a, bot["id"], "What are your opening hours?", "We're open 9 to 6, Monday to Friday.")
    conv = _visitor_asks(a, bot, "What are your opening hours?")
    url = f"{a.c}/inbox/conversations/{conv}/suggest"
    # No AI key: a free, labelled simulation from the knowledge.
    r = a.post(url)
    assert r.status_code == 200, r.text
    assert r.json()["simulated"] is True and "9 to 6" in r.json()["text"]

    # With AI: the draft comes from the model, markers are stripped, and it's charged from the wallet.
    from app.services import ai_client

    seen = {}

    class FakeResponses:
        def create(self, **req):
            seen.update(req)
            return SimpleNamespace(output_text="Hi! We're open 9 to 6 on weekdays. [UNANSWERED]", usage=None)

    monkeypatch.setattr(settings, "OPENROUTER_API_KEY", "k")
    monkeypatch.setattr(ai_client, "client", lambda **kw: SimpleNamespace(responses=FakeResponses()))
    set_balance(a.org["id"], "100")
    r = a.post(url)
    assert r.status_code == 200, r.text
    assert r.json() == {"text": "Hi! We're open 9 to 6 on weekdays.", "simulated": False}
    assert "drafting the next reply" in seen["instructions"]
    with SessionLocal() as db:
        tx = db.scalars(select(WalletTransaction).where(WalletTransaction.type == "usage")).all()
        assert any((t.meta or {}).get("suggestion") for t in tx)
    # An empty wallet: no AI suggestion.
    set_balance(a.org["id"], "0")
    assert a.post(url).json()["error"]["code"] == "NO_CREDIT"


def test_resend_to_people_who_did_not_open(em):  # noqa: F811
    from app.services.email import resend

    a = em
    # Needs open tracking.
    c0 = make_campaign(a)
    r = a.patch(f"{a.e}/campaigns/{c0['id']}", json={"track_opens": False, "resend": {"enabled": True}})
    assert r.json()["error"]["code"] == "RESEND_NEEDS_OPENS"
    c = make_campaign(a, resend={"enabled": True, "after_hours": 24, "subject": "Last chance: the sale ends soon"})
    assert c["resend"]["enabled"] is True and c["resend"]["after_hours"] == 24
    assert a.post(f"{a.e}/campaigns/{c['id']}/send").status_code == 200
    with SessionLocal() as db:  # Asha opened it; Ravi didn't; the bounce is left out
        db.execute(update(EmailMessage).where(EmailMessage.campaign_id == c["id"],
                                              EmailMessage.to_email == "asha@example.com")
                   .values(first_opened_at=EmailMessage.accepted_at))
        db.commit()
        done = db.get(EmailCampaign, c["id"]).completed_at
        assert resend.run_due(db, now=done + timedelta(hours=2)) == 0  # not yet
        assert resend.run_due(db, now=done + timedelta(hours=25)) == 1
        assert resend.run_due(db, now=done + timedelta(hours=26)) == 0  # only once
        child_id = db.get(EmailCampaign, c["id"]).resend["child_id"]
    child = a.get(f"{a.e}/campaigns/{child_id}").json()
    assert child["name"] == "Diwali Sale (resend to non-openers)" and child["recipient_count"] == 1
    assert [m["subject"] for m in mailbox("ravi@example.com")][-1] == "Last chance: the sale ends soon"
    assert all("Last chance" not in m["subject"] for m in mailbox("asha@example.com"))


def test_where_people_stop_on_a_form(fa):  # noqa: F811
    a = fa
    form = _publish(a, _create(a))
    pub = f"/api/v1/public/forms/{form['public_id']}/event"
    fields = [f for f in form["draft"]["fields"] if f["type"] != "hidden"]
    first, second = fields[0], fields[1]
    for field in (second["id"], second["id"], first["id"], "made-up-field", None):
        assert a.client.post(pub, json={"type": "abandon", "field": field}).status_code == 204
    rows = a.get(f"{a.f}/{form['id']}/analytics?days=7").json()["dropoffs"]
    assert rows == [{"value": second["label"], "count": 2}, {"value": first["label"], "count": 1}]


def test_send_at_each_persons_best_time(em):  # noqa: F811
    from app.services.email import engine
    from app.utils.time import utcnow

    a = em
    # Can't be combined with a subject A/B test.
    c0 = make_campaign(a)
    r = a.patch(f"{a.e}/campaigns/{c0['id']}", json={"smart_send": True, "ab_test": {
        "enabled": True, "variants": [{"subject": "B subject"}]}})
    assert r.json()["error"]["code"] in ("SMART_SEND_WITH_AB_TEST", "PLAN_FEATURE")

    # History: Asha opened the first campaign at a set hour (a few hours from now); Ravi has no opens.
    first = make_campaign(a)
    assert a.post(f"{a.e}/campaigns/{first['id']}/send").status_code == 200
    now = utcnow()
    her_hour = (now + timedelta(hours=3)).replace(minute=5, second=0, microsecond=0)
    with SessionLocal() as db:
        db.execute(update(EmailMessage).where(EmailMessage.campaign_id == first["id"],
                                              EmailMessage.to_email == "asha@example.com")
                   .values(first_opened_at=her_hour - timedelta(days=1)))
        db.commit()
    before_asha, before_ravi = len(mailbox("asha@example.com")), len(mailbox("ravi@example.com"))

    c = make_campaign(a, smart_send=True, subject="Best time test")
    assert c["smart_send"] is True
    assert a.post(f"{a.e}/campaigns/{c['id']}/send").status_code == 200
    assert len(mailbox("ravi@example.com")) == before_ravi + 1  # no history: straight away
    assert len(mailbox("asha@example.com")) == before_asha  # held until her usual hour
    with SessionLocal() as db:
        m = db.scalar(select(EmailMessage).where(EmailMessage.campaign_id == c["id"],
                                                 EmailMessage.to_email == "asha@example.com"))
        assert m.status == "queued" and m.next_attempt_at.hour == her_hour.hour
        assert now < m.next_attempt_at <= now + timedelta(hours=24)
        assert db.get(EmailCampaign, c["id"]).status == "sending"
        # Her hour comes: the campaign finishes.
        m.next_attempt_at = utcnow() - timedelta(minutes=1)
        db.commit()
    assert engine.send(c["id"]) == "completed"
    assert len(mailbox("asha@example.com")) == before_asha + 1
