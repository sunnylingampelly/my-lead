"""Outreach deliverability: A/B tested subject lines and the mailbox domain health check (SPF, DKIM, DMARC, MX)."""
from datetime import timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app.core.config import settings
from app.core.database import SessionLocal
from app.models.outreach import OutreachMessage
from app.services.email import domains as dns_checks
from app.services.outreach import dns
from app.services.outreach.service import step_template, step_variant
from app.utils.time import utcnow
from tests.test_outreach import add_prospect, connect, enroll, launch, mail, run_tick, sequence, window_now  # noqa: F401
from tests.test_outreach_results import _enroll, _people, _reply, _send


@pytest.fixture
def oa(owner, mail):  # noqa: F811
    owner.app_id = owner.app["id"]
    owner.o = f"/apps/{owner.app_id}/outreach"
    owner.mail = mail
    return owner


AB_STEPS = [{"subject": "Quick question, {{company}}", "subject_b": "Idea for {{company}}",
             "body": "Hi {{first_name|there}},\n\nWorth a chat?\n\n{{sender_name}}", "delay_days": 0},
            {"subject": "", "body": "Hi {{first_name|there}}, just bumping this up.", "delay_days": 3}]


def test_variant_is_stable_splits_people_and_follow_ups_reply_to_it():
    s = SimpleNamespace(id="seq1", steps=[dict(st) for st in AB_STEPS])
    people = [SimpleNamespace(id=f"e{i}", overrides=None) for i in range(200)]
    got = [step_variant(s, e, 0) for e in people]
    assert got == [step_variant(s, e, 0) for e in people]  # the same person always gets the same subject
    assert 60 < got.count("A") < 140 and got.count("A") + got.count("B") == 200
    for e, v in zip(people, got, strict=True):
        subject, _ = step_template(s, e, 0)
        assert subject == (AB_STEPS[0]["subject_b"] if v == "B" else AB_STEPS[0]["subject"])
        assert step_template(s, e, 1)[0] == f"Re: {subject}"  # the follow-up threads under the subject they got
        assert step_variant(s, e, 1) is None  # step 2 is not tested
    # A subject edited for one person during review is not part of the test.
    e = SimpleNamespace(id="e0", overrides={"0": {"subject": "Hello"}})
    assert step_variant(s, e, 0) is None and step_template(s, e, 0)[0] == "Hello"


def test_subject_b_is_validated_saved_and_used_when_sending(oa):
    mb = connect(oa, warmup=False)
    bad = oa.post(f"{oa.o}/sequences", json={"name": "Bad", "mailbox_ids": [mb["id"]],
                                             "steps": [{**AB_STEPS[0], "subject_b": "Hi {{nope}}"}]})
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "TEMPLATE_INVALID"
    s = sequence(oa, [mb["id"]], steps=AB_STEPS)
    assert s["steps"][0]["subject_b"] == "Idea for {{company}}" and "subject_b" not in s["steps"][1]
    pids = [add_prospect(oa, f"Clinic{i}", f"p{i}@clinic{i}.example")[1] for i in range(4)]
    launch(oa, s["id"])
    enroll(oa, s["id"], person_ids=pids)
    now = window_now(s["id"])
    for k in range(12):
        run_tick(now + timedelta(minutes=10 * k))
    assert len(oa.mail.sent) == 4
    with SessionLocal() as db:
        rows = list(db.scalars(select(OutreachMessage).where(OutreachMessage.sequence_id == s["id"])))
    assert len(rows) == 4
    for m in rows:
        company = m.to_email.split("@")[1].split(".")[0].title()
        want = f"Idea for {company}" if m.variant == "B" else f"Quick question, {company}"
        assert m.variant in ("A", "B") and m.subject == want


def test_results_compare_variants_and_pick_a_winner(oa):
    mb = connect(oa)["id"]
    sid = sequence(oa, [mb], steps=AB_STEPS)["id"]
    day = utcnow() - timedelta(days=1)
    people = _people(oa, 24, "ab")
    eids = _enroll(oa, sid, people)
    msgs = []
    for i, (eid, (_, _, email)) in enumerate(zip(eids, people, strict=True)):
        mid = _send(oa, sid, eid, email, 0, mb, day)
        with SessionLocal() as db:
            db.get(OutreachMessage, mid).variant = "A" if i < 12 else "B"
            db.commit()
        msgs.append(mid)
    for i in (0, 12, 13, 14):  # A: 1 of 12 replied, B: 3 of 12
        _reply(oa, mb, eids[i], msgs[i], day + timedelta(hours=1), label="interested")
    step = oa.get(f"{oa.o}/results", params={"days": 7, "sequence_id": sid}).json()["steps"][0]
    assert step["subject_b"] == "Idea for {{company}}"
    a, b = step["variants"]
    assert (a["variant"], a["sent"], a["replied"], a["winner"]) == ("A", 12, 1, False)
    assert (b["variant"], b["sent"], b["replied"], b["winner"]) == ("B", 12, 3, True)
    assert b["reply_rate"] == round(3 / 12, 4)


@pytest.fixture
def fake_dns(monkeypatch):
    zone: dict[tuple[str, str], list[str]] = {}

    def resolve(name, rtype):
        return zone.get((name, rtype), [])

    monkeypatch.setattr(dns_checks, "_resolve", resolve)
    monkeypatch.setattr(settings, "EMAIL_DNS_CHECKS_ENABLED", True)
    dns._cache.clear()
    yield zone
    dns._cache.clear()


def test_mailbox_domain_health(oa, fake_dns):
    mb = connect(oa)  # a Gmail preset on acme.example: Google Workspace
    url = f"{oa.o}/mailboxes/{mb['id']}/dns"
    r = oa.get(url).json()
    assert r["provider"] == "google" and r["status"] == "at_risk"
    by = {x["key"]: x for x in r["records"]}
    assert by["spf"]["status"] == "missing" and by["spf"]["expected"] == "v=spf1 include:_spf.google.com ~all"
    assert by["dkim"]["status"] == "missing" and by["dkim"]["host"] == "google._domainkey.acme.example"
    assert by["dmarc"]["status"] == "missing" and by["mx"]["status"] == "missing"

    fake_dns[("acme.example", "TXT")] = ["v=spf1 include:mailgun.org ~all"]
    fake_dns[("acme.example", "MX")] = ["1 smtp.google.com."]
    r = oa.get(url).json()
    assert r["status"] == "at_risk"  # cached for 10 minutes
    r = oa.get(url, params={"force": True}).json()
    by = {x["key"]: x for x in r["records"]}
    assert by["spf"]["status"] == "wrong" and by["spf"]["expected"] == \
        "v=spf1 include:mailgun.org include:_spf.google.com ~all"
    assert by["mx"]["status"] == "pass" and r["status"] == "at_risk"

    fake_dns[("acme.example", "TXT")] = ["v=spf1 include:_spf.google.com ~all"]
    fake_dns[("google._domainkey.acme.example", "TXT")] = ["v=DKIM1; k=rsa; p=MIIBIjANBg"]
    fake_dns[("_dmarc.acme.example", "TXT")] = ["v=DMARC1; p=quarantine"]
    r = oa.get(url, params={"force": True}).json()
    assert r["status"] == "healthy" and r["dmarc_policy"] == "quarantine"

    # A custom DKIM selector is checked when given; a malformed one is refused.
    r = oa.get(url, params={"force": True, "selector": "s2024"}).json()
    assert {x["key"]: x for x in r["records"]}["dkim"]["status"] == "missing" and r["status"] == "partial"
    assert oa.get(url, params={"selector": "bad selector!"}).status_code == 422

    free = connect(oa, email="sam@gmail.com")
    assert oa.get(f"{oa.o}/mailboxes/{free['id']}/dns").json()["status"] == "free_mail"


def test_provider_detection():
    assert dns.provider_of("custom", "password", "smtp.office365.com") == "microsoft"
    assert dns.provider_of("custom", "password", "smtp.zoho.in") == "zoho"
    assert dns.provider_of("hostinger", "password", None) == "hostinger"
    assert dns.provider_of("custom", "microsoft", None) == "microsoft"
    assert dns.provider_of("custom", "password", "mail.example.com") is None
