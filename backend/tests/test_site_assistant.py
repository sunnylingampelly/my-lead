"""Lead Orbit's own website assistant: a super admin opening Platform admin > Website assistant sets up the internal
workspace (Pro, no fee, no wallet charges) and the bot with built-in knowledge (products and live prices), kept in
sync; only super admins reach it; the marketing site gets the install details once it's live."""
from decimal import Decimal

import pytest

from app.cli import main as cli
from app.core.database import SessionLocal
from app.models import Organization, OrganizationMember
from app.models.chat import ChatBot, ChatKnowledgeSource
from app.services import platform_assistant as pa
from app.services.billing import plans


@pytest.fixture
def root(api_factory):
    a = api_factory().register("root@example.com", "Platform Root")
    assert cli(["grant-admin", "root@example.com"]) == 0
    return a


def test_setup_knowledge_and_access(root, owner, api_factory):
    r = root.get("/admin/site-assistant")
    assert r.status_code == 200, r.text
    o = r.json()
    assert o["status"] == "draft" and "leadorbit.si" in o["allowed_domains"]
    titles = [k["title"] for k in o["builtin_knowledge"]]
    assert "Lead Orbit · Plans and prices" in titles and "Lead Orbit · Lead forms" in titles
    # A second visit reuses everything and changes nothing.
    again = root.get("/admin/site-assistant").json()
    assert again["bot_id"] == o["bot_id"] and again["application_id"] == o["application_id"]
    assert root.post("/admin/site-assistant/sync").json()["sync"] == {"added": 0, "updated": 0, "removed": 0}
    with SessionLocal() as db:
        org = db.get(Organization, o["organization_id"])
        assert org.is_platform and plans.current_plan(db, org.id)["key"] == "pro"
        assert plans.current_plan(db, org.id)["price"]["INR"] == 0
        assert db.query(OrganizationMember).filter_by(organization_id=org.id, user_id=root.user["id"]).count() == 1
        bot = db.get(ChatBot, o["bot_id"])
        from app.services.chat import billing

        assert billing.can_afford(db, bot) is True  # never paused for an empty wallet
        # It starts with the welcome popup on and the "Ask AI" launcher.
        assert bot.proactive["enabled"] is True and bot.proactive["delay_seconds"] == 6
        assert bot.appearance["launcher_icon"] == "sparkles" and bot.appearance["launcher_text"] == "Ask AI"
        pricing = db.query(ChatKnowledgeSource).filter_by(bot_id=bot.id, title="Lead Orbit · Plans and prices").one()
        assert "4,999" in pricing.content and "Starter is free" in pricing.content
    # Customers and read-only support staff can't reach it.
    assert owner.get("/admin/site-assistant").status_code == 403
    helper = api_factory().register("helper@example.com", "Helper")
    assert cli(["grant-support", "helper@example.com"]) == 0
    assert helper.get("/admin/site-assistant").status_code == 403


def test_knowledge_follows_changes_and_the_site_gets_it_when_live(root, monkeypatch):
    o = root.get("/admin/site-assistant").json()
    pub = root.client.get("/api/v1/public/site-assistant").json()
    assert pub == {"enabled": False}
    # A product dropped from the pack disappears; a changed one is updated; staff sources are left alone.
    keep = [b for b in pa._builtin() if not b[0].endswith("analytics")]
    changed = [(k, t, txt + "\nNew line." if k == "pricing" else txt) for k, t, txt in keep]
    monkeypatch.setattr(pa, "_builtin", lambda: changed)
    root.post(f"/apps/{o['application_id']}/chat/bots/{o['bot_id']}/sources",
              json={"kind": "faq", "question": "Do you offer a discount for NGOs?", "content": "Ask our team."})
    s = root.post("/admin/site-assistant/sync").json()["sync"]
    assert s == {"added": 0, "updated": 1, "removed": 1}
    with SessionLocal() as db:
        assert db.query(ChatKnowledgeSource).filter_by(bot_id=o["bot_id"], kind="faq").count() == 1
    # Published: the marketing site gets the bot key and script.
    r = root.post(f"/apps/{o['application_id']}/chat/bots/{o['bot_id']}/publish")
    assert r.status_code == 200, r.text
    pub = root.client.get("/api/v1/public/site-assistant").json()
    assert pub["enabled"] and pub["bot"] == o["public_key"] and pub["script"].endswith("/embed/chat.js")


def test_platform_replies_record_cost_instead_of_charging(root):
    from app.models.billing import WalletTransaction
    from app.models.chat import ChatConversation, ChatMessage, ChatVisitor
    from app.services.chat import billing
    from app.utils.time import utcnow

    o = root.get("/admin/site-assistant").json()
    with SessionLocal() as db:
        bot = db.get(ChatBot, o["bot_id"])
        v = ChatVisitor(organization_id=bot.organization_id, application_id=bot.application_id, bot_id=bot.id,
                        first_seen_at=utcnow(), last_seen_at=utcnow())
        db.add(v)
        db.flush()
        c = ChatConversation(organization_id=bot.organization_id, application_id=bot.application_id, bot_id=bot.id,
                             visitor_id=v.id, status="bot", last_message_at=utcnow(), created_at=utcnow())
        db.add(c)
        db.flush()
        m = ChatMessage(organization_id=bot.organization_id, application_id=bot.application_id, conversation_id=c.id,
                        role="bot", body="Hi", created_at=utcnow())
        db.add(m)
        db.flush()
        assert billing.charge_reply(db, bot, c.id, m.id, {"input": 1000, "output": 200}) is None
        assert m.meta["cost_usd"] > 0
        assert db.query(WalletTransaction).filter(WalletTransaction.idempotency_key == f"chat:{m.id}").count() == 0
        db.commit()
    assert Decimal(str(root.get("/admin/site-assistant").json()["last_30_days"]["ai_cost_usd"])) > 0
