"""Merging duplicate contacts: the duplicate finder, references re-pointed in every related table (found from
the metadata), unique-key collisions, field choices, tags/attributes, opt-outs kept, and tenant isolation."""
from datetime import timedelta

import pytest
from sqlalchemy import func, select

from app.core.database import SessionLocal
from app.models import (
    ChatBot,
    ChatConversation,
    ChatVisitor,
    Contact,
    ContactListMember,
    ContactTag,
    CrmEvent,
    CrmNote,
    CrmTask,
    Deal,
    DealContact,
    EmailCampaign,
    EmailEvent,
    EmailMessage,
    LeadForm,
    LeadFormSubmission,
    Pipeline,
    PipelineStage,
)
from app.services.audience.merge import contact_references
from app.utils.time import utcnow
from tests.conftest import invite_and_join


@pytest.fixture
def a(owner):
    owner.app_id = owner.app["id"]
    owner.base = f"/apps/{owner.app_id}"
    return owner


def _contact(a, **body) -> str:
    r = a.post(f"{a.base}/contacts", json=body)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _insert_contact(a, **kw) -> str:
    """A contact written straight to the database (to make duplicates the API would refuse)."""
    with SessionLocal() as db:
        c = Contact(organization_id=a.org["id"], application_id=a.app_id, attributes={}, **kw)
        db.add(c)
        db.commit()
        return c.id


def test_references_are_discovered_from_metadata():
    tables = {t.name for t, _ in contact_references()}
    for name in ("crm_deals", "crm_deal_contacts", "crm_tasks", "crm_notes", "crm_activities", "contact_tags",
                 "contact_lists", "contact_activities", "consent_records", "lead_form_submissions", "chat_visitors",
                 "chat_conversations", "email_messages", "email_events", "voice_calls", "workflow_runs",
                 "prospect_people", "crm_events"):
        assert name in tables, name
    assert "contacts" not in tables


def test_find_duplicates(a):
    p = _contact(a, first_name="Asha", last_name="Rao", email="asha@example.com", company="Acme")
    d1 = _insert_contact(a, first_name="A", email="ASHA@example.com")  # same email, other case
    d2 = _contact(a, first_name="Asha", last_name="Rao", email="asha.rao@other.com", company=" acme ")
    ph1 = _contact(a, first_name="Ravi", phone="+919876543210")
    ph2 = _insert_contact(a, first_name="Ravi K", phone="+919876543210")
    _contact(a, first_name="Lonely", email="lonely@example.com")

    r = a.get(f"{a.base}/contacts/duplicates")
    assert r.status_code == 200, r.text
    groups = r.json()["groups"]
    assert len(groups) == 2 and r.json()["total_groups"] == 2
    by_ids = {frozenset(c["id"] for c in g["contacts"]): g for g in groups}
    g1 = by_ids[frozenset({p, d1, d2})]
    assert g1["reasons"] == ["email", "name_company"]
    assert by_ids[frozenset({ph1, ph2})]["reasons"] == ["phone"]
    # One contact's matches
    one = a.get(f"{a.base}/contacts/duplicates", params={"contact_id": ph2}).json()["groups"]
    assert len(one) == 1 and {c["id"] for c in one[0]["contacts"]} == {ph1, ph2}
    assert a.get(f"{a.base}/contacts/duplicates", params={"contact_id": "nope"}).status_code == 404


def test_merge_repoints_everything_and_resolves_collisions(a):
    org_id, app_id = a.org["id"], a.app_id
    t = dict(organization_id=org_id, application_id=app_id)
    primary = _contact(a, first_name="Asha", email="asha@example.com", company="Acme",
                       consent={"email": True, "source": "Signup"})
    dup = _contact(a, first_name="", last_name="Rao", email="asha.rao@example.com", phone="+919876543210",
                   city="Pune", consent={"email": True, "sms": True, "source": "Event"})
    dup2 = _insert_contact(a, first_name="Asha R", email="ASHA@example.com", status="active")

    # Tags and lists: one shared (collision), one only on the duplicate (moves).
    t1 = a.post(f"{a.base}/tags", json={"name": "VIP"}).json()["id"]
    t2 = a.post(f"{a.base}/tags", json={"name": "Expo"}).json()["id"]
    for cid in (primary, dup, dup2):
        assert a.post(f"{a.base}/contacts/{cid}/tags/{t1}").status_code == 204
    assert a.post(f"{a.base}/contacts/{dup}/tags/{t2}").status_code == 204
    l1 = a.post(f"{a.base}/lists", json={"name": "Newsletter"}).json()["id"]
    assert a.post(f"{a.base}/lists/{l1}/contacts", json={"contact_ids": [primary, dup, dup2]}).status_code == 200

    with SessionLocal() as db:
        ec = EmailCampaign(name="Diwali", subject="Hi", **t)
        ec2 = EmailCampaign(name="Holi", subject="Hi", **t)
        bot = ChatBot(public_key="pk-merge", name="Helper", **t)
        form = LeadForm(public_id="pf-merge", name="Contact us", draft={}, **t)
        pipe = Pipeline(name="Sales", **t)
        db.add_all([ec, ec2, bot, form, pipe])
        db.flush()
        stage = PipelineStage(pipeline_id=pipe.id, application_id=app_id, name="New")
        db.add(stage)
        db.flush()
        # Both were sent the Diwali campaign (unique campaign+contact): the duplicate's message is kept, unlinked.
        db.add(EmailMessage(campaign_id=ec.id, contact_id=primary, to_email="asha@example.com", **t))
        dm = EmailMessage(campaign_id=ec.id, contact_id=dup, to_email="asha.rao@example.com", **t)
        dm2 = EmailMessage(campaign_id=ec2.id, contact_id=dup, to_email="asha.rao@example.com", **t)
        db.add_all([dm, dm2])
        db.flush()
        db.add(EmailEvent(campaign_id=ec2.id, message_id=dm2.id, contact_id=dup, type="opened", **t))
        deal = Deal(title="Big order", pipeline_id=pipe.id, stage_id=stage.id, contact_id=dup, amount=5000, **t)
        deal2 = Deal(title="Renewal", pipeline_id=pipe.id, stage_id=stage.id, contact_id=primary, amount=10, **t)
        db.add_all([deal, deal2])
        db.flush()
        # Both on the same deal (composite primary key): the duplicate's row goes.
        db.add_all([DealContact(deal_id=deal2.id, contact_id=primary, application_id=app_id),
                    DealContact(deal_id=deal2.id, contact_id=dup, application_id=app_id),
                    DealContact(deal_id=deal.id, contact_id=dup2, application_id=app_id)])
        db.add(CrmTask(title="Call back", contact_id=dup, **t))
        db.add(CrmNote(body="Met at the expo", contact_id=dup2, **t))
        db.add(CrmEvent(kind="deal_created", contact_id=dup, deal_id=deal.id, data={}, **t))
        visitor = ChatVisitor(bot_id=bot.id, contact_id=dup, attributes={}, pages=[], utm={}, **t)
        db.add(visitor)
        db.flush()
        db.add(ChatConversation(bot_id=bot.id, visitor_id=visitor.id, contact_id=dup, tags=[], **t))
        db.add(LeadFormSubmission(form_id=form.id, client_id="c1", contact_id=dup2, values={}, utm={}, **t))
        dup_row = db.get(Contact, dup)
        dup_row.attributes = {"plan": "gold", "size": "10"}
        dup_row.lead_score = 40
        prim_row = db.get(Contact, primary)
        prim_row.attributes = {"size": "50"}
        prim_row.created_at = utcnow() - timedelta(days=1)
        db.commit()
        deal_id, deal2_id = deal.id, deal2.id

    # The duplicate unsubscribes from email: the merged contact must stay unsubscribed.
    r = a.post(f"{a.base}/contacts/{dup}/consent", json={"channel": "email", "status": "revoked"})
    assert r.status_code == 200, r.text

    r = a.post(f"{a.base}/contacts/merge", json={"primary_id": primary, "duplicate_ids": [dup, dup2],
                                                 "fields": {"email": dup, "attributes.size": dup}})
    assert r.status_code == 200, r.text
    m = r.json()
    assert m["id"] == primary
    assert m["first_name"] == "Asha"  # primary's non-empty value
    assert m["last_name"] == "Rao" and m["city"] == "Pune" and m["phone"] == "+919876543210"  # filled from dups
    assert m["email"] == "asha.rao@example.com"  # chosen
    assert m["company"] == "Acme"
    assert m["attributes"] == {"plan": "gold", "size": "10"}
    assert m["email_unsubscribed"] is True and m["email_consent"] is False
    assert m["sms_consent"] is True  # phone came from the duplicate, which had SMS consent
    assert m["lead_score"] == 40
    assert sorted(tg["name"] for tg in m["tags"]) == ["Expo", "VIP"]
    assert [li["id"] for li in m["lists"]] == [l1]

    assert a.get(f"{a.base}/contacts/{dup}").status_code == 404
    assert a.get(f"{a.base}/contacts/{dup2}").status_code == 404
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(Contact).where(Contact.id.in_([dup, dup2]))) == 0
        assert db.get(Deal, deal_id).contact_id == primary
        assert db.scalar(select(CrmTask.contact_id)) == primary
        assert db.scalar(select(CrmNote.contact_id)) == primary
        assert db.scalar(select(CrmEvent.contact_id)) == primary  # plain column, no foreign key
        assert db.scalar(select(ChatVisitor.contact_id)) == primary
        assert db.scalar(select(ChatConversation.contact_id)) == primary
        assert db.scalar(select(LeadFormSubmission.contact_id)) == primary
        assert db.scalar(select(EmailEvent.contact_id)) == primary
        msgs = dict(db.execute(select(EmailMessage.campaign_id, EmailMessage.contact_id)
                               .where(EmailMessage.contact_id.is_not(None))).all())
        assert set(msgs.values()) == {primary} and len(msgs) == 2
        assert db.scalar(select(func.count()).select_from(EmailMessage)) == 3  # the clashing one kept, unlinked
        assert db.get(EmailMessage, dm.id).contact_id is None
        assert sorted(db.scalars(select(ContactTag.tag_id).where(ContactTag.contact_id == primary))) == sorted([t1, t2])
        assert db.scalar(select(func.count()).select_from(ContactListMember)) == 1
        dc = set(db.execute(select(DealContact.deal_id, DealContact.contact_id)).all())
        assert dc == {(deal2_id, primary), (deal_id, primary)}
        assert db.get(Contact, primary).created_at < utcnow() - timedelta(hours=20)

    acts = a.get(f"{a.base}/contacts/{primary}/activity").json()["items"]
    assert any(x["type"] == "merged" for x in acts)
    # The duplicate's own history came along too (its "created" entry).
    assert sum(1 for x in acts if x["type"] == "created") == 2
    logs = a.get(f"/organizations/{org_id}/audit-logs").json()
    items = logs["items"] if isinstance(logs, dict) else logs
    assert any(x["action"] == "contacts.merged" for x in items)


def test_safest_status_and_dncr(a):
    p = _contact(a, first_name="P", email="p@example.com", phone="+919800000001")
    d = _insert_contact(a, first_name="D", phone="+919800000002", status="blocked", dncr_registered=True,
                        voice_unsubscribed_at=utcnow())
    r = a.post(f"{a.base}/contacts/merge", json={"primary_id": p, "duplicate_ids": [d]})
    assert r.status_code == 200, r.text
    m = r.json()
    assert m["status"] == "blocked" and m["dncr_registered"] is True and m["voice_unsubscribed"] is True
    assert m["phone"] == "+919800000001"


def test_merge_validation_and_permissions(a):
    p = _contact(a, first_name="P", email="p@example.com")
    d = _contact(a, first_name="D", email="d@example.com")
    url = f"{a.base}/contacts/merge"
    assert a.post(url, json={"primary_id": p, "duplicate_ids": [p]}).json()["error"]["code"] == "MERGE_SELF"
    assert a.post(url, json={"primary_id": p, "duplicate_ids": [d], "fields": {"password": d}}).status_code == 422
    assert a.post(url, json={"primary_id": p, "duplicate_ids": [d], "fields": {"email": "x"}}).status_code == 422
    # An empty value can be chosen (clearing the email) as long as the contact keeps an identifier.
    q = _insert_contact(a, first_name="Q", phone="+919811111111")
    r = a.post(url, json={"primary_id": p, "duplicate_ids": [q], "fields": {"email": q}})
    assert r.status_code == 200, r.text
    assert r.json()["email"] is None and r.json()["phone"] == "+919811111111"
    # ...but not when nothing would be left to identify the contact.
    e = _insert_contact(a, first_name="E")
    r = a.post(url, json={"primary_id": d, "duplicate_ids": [e], "fields": {"email": e}})
    assert r.status_code == 422 and r.json()["error"]["code"] == "IDENTIFIER_REQUIRED"
    viewer = invite_and_join(a, "viewer@example.com", "viewer", [a.app_id])
    assert viewer.post(url, json={"primary_id": p, "duplicate_ids": [d]}).status_code == 403
    assert viewer.get(f"{a.base}/contacts/duplicates").status_code == 200


def test_tenant_isolation(a, api_factory):
    p = _contact(a, first_name="P", email="p@example.com")
    other = api_factory().register("other@example.com", "Other")
    other.org = other.create_org("Other Co")
    other.app = other.create_app(other.org["id"])
    ob = f"/apps/{other.app['id']}"
    foreign = other.post(f"{ob}/contacts", json={"first_name": "F", "email": "p@example.com"}).json()["id"]
    # A contact of another organization can't be merged in, either way round.
    assert a.post(f"{a.base}/contacts/merge", json={"primary_id": p, "duplicate_ids": [foreign]}).status_code == 404
    assert other.post(f"{ob}/contacts/merge", json={"primary_id": foreign, "duplicate_ids": [p]}).status_code == 404
    # ...nor through the other application's URL.
    assert a.post(f"{ob}/contacts/merge", json={"primary_id": foreign, "duplicate_ids": [p]}).status_code in (403, 404)
    # Duplicates never span organizations.
    assert a.get(f"{a.base}/contacts/duplicates").json()["groups"] == []
    assert a.get(f"{a.base}/contacts/{p}").status_code == 200
    assert other.get(f"{ob}/contacts/{foreign}").status_code == 200
