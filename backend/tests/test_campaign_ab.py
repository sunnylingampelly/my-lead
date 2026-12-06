"""Email subject A/B tests at campaign level (Pro): the split, waiting, picking the winner by opens or clicks,
sending it once to the rest, the small-audience path, the Starter gate and the per-variant report."""
from collections import Counter
from datetime import timedelta

import pytest
from sqlalchemy import select, update

from app.core.database import SessionLocal
from app.models.email import EmailCampaign, EmailMessage
from app.services.email import ab_test, engine
from app.utils.time import utcnow
from tests.conftest import Api, mailbox, token_from_last_email

HTML = '<html><body><p>Hello {{first_name | default: "there"}}</p><a href="https://shop.example.com">Shop</a></body></html>'


def setup_app(owner, n: int) -> Api:
    r = owner.post("/applications", json={"organization_id": owner.org["id"], "name": "AB App",
                                           "default_country": "IN", "timezone": "Asia/Kolkata"})
    owner.app_id = r.json()["id"]
    owner.base = f"/apps/{owner.app_id}"
    owner.e = f"{owner.base}/email"
    s = owner.post(f"{owner.e}/senders", json={"from_name": "Acme", "from_email": "news@acme.example"})
    tok = token_from_last_email("news@acme.example", "/verify-sender")
    assert Api().post("/public/email-senders/verify", json={"token": tok}).json()["status"] == "verified"
    owner.sender_id = s.json()["id"]
    for i in range(n):
        r = owner.post(f"{owner.base}/contacts", json={"email": f"person{i:03d}@example.com", "first_name": f"P{i}",
                                                       "consent": {"email": True, "source": "Website form"}})
        assert r.status_code == 201, r.text
    return owner


def ab_campaign(a, **ab) -> dict:
    c = a.post(f"{a.e}/campaigns", json={"name": "Festive"}).json()
    cfg = {"enabled": True, "variants": [{"subject": "Variant B subject", "preheader": "B preview"}],
           "test_percent": 40, "metric": "opens", "wait_hours": 2, **ab}
    r = a.patch(f"{a.e}/campaigns/{c['id']}", json={
        "sender_id": a.sender_id, "subject": "Variant A subject", "preheader": "A preview", "editor": "html",
        "html": HTML, "audience": {"all": True}, "ab_test": cfg})
    assert r.status_code == 200, r.text
    assert r.json()["ab_test"]["enabled"] is True
    return r.json()


def messages(cid: str) -> list[EmailMessage]:
    with SessionLocal() as db:
        return list(db.scalars(select(EmailMessage).where(EmailMessage.campaign_id == cid)))


def mark(cid: str, variant: int, n: int, field: str) -> None:
    """Record unique opens or clicks for `n` test recipients of one variant."""
    with SessionLocal() as db:
        ids = list(db.scalars(select(EmailMessage.id).where(EmailMessage.campaign_id == cid,
                                                            EmailMessage.ab_variant == variant).limit(n)))
        db.execute(update(EmailMessage).where(EmailMessage.id.in_(ids)).values(**{field: utcnow()}))
        db.commit()


def make_due(cid: str) -> None:
    with SessionLocal() as db:
        c = db.get(EmailCampaign, cid)
        cfg = dict(c.ab_test)
        cfg["state"] = {**cfg["state"], "decide_at": (utcnow() - timedelta(minutes=1)).isoformat()}
        c.ab_test = cfg
        db.commit()


def subjects_by_address() -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for m in mailbox():
        if m["to"].startswith("person"):
            out.setdefault(m["to"], []).append(m["subject"])
    return out


@pytest.fixture
def big(owner, monkeypatch):
    monkeypatch.setattr(ab_test, "MIN_AUDIENCE", 10)  # "large enough" for a test without creating 200 contacts
    return setup_app(owner, 20)


def test_split_wait_and_winner_by_opens_sent_once(big):
    a = big
    c = ab_campaign(a)
    assert a.post(f"{a.e}/campaigns/{c['id']}/send").status_code == 200
    msgs = messages(c["id"])
    assert len(msgs) == 20
    test = [m for m in msgs if m.ab_variant is not None]
    held = [m for m in msgs if m.status == "held"]
    assert len(test) == 8 and len(held) == 12  # 40% of 20, split evenly between A and B
    assert Counter(m.ab_variant for m in test) == {0: 4, 1: 4}
    assert all(m.accepted_at is not None for m in test) and all(m.ab_variant is None for m in held)
    sent = subjects_by_address()
    assert len(sent) == 8 and Counter(s[0] for s in sent.values()) == {"Variant A subject": 4,
                                                                         "Variant B subject": 4}
    # Waiting for the winner: still sending, nothing decided before the wait is over.
    camp = a.get(f"{a.e}/campaigns/{c['id']}").json()
    assert camp["status"] == "sending" and camp["ab_test"]["state"]["phase"] == "waiting"
    assert ab_test.decide_due() == 0

    mark(c["id"], 1, 3, "first_opened_at")  # B: 3 of 4 opened
    mark(c["id"], 0, 1, "first_opened_at")  # A: 1 of 4
    make_due(c["id"])
    assert ab_test.decide_due() == 1
    assert ab_test.decide_due() == 0  # decided once
    engine.send(c["id"])  # a redelivered continue task sends nothing twice
    done = a.get(f"{a.e}/campaigns/{c['id']}").json()
    assert done["status"] == "completed" and done["ab_test"]["state"]["winner"] == 1
    sent = subjects_by_address()
    assert len(sent) == 20 and all(len(s) == 1 for s in sent.values())  # everybody got exactly one email
    assert Counter(s[0] for s in sent.values()) == {"Variant A subject": 4, "Variant B subject": 16}
    msgs = messages(c["id"])
    assert not [m for m in msgs if m.status == "held"]
    assert Counter(m.ab_variant for m in msgs) == {0: 4, 1: 16}

    rep = a.get(f"{a.e}/campaigns/{c['id']}/report").json()["ab_test"]
    assert rep["phase"] == "winner_sent" and rep["winner"] == 1 and rep["metric"] == "opens"
    a_row, b_row = rep["variants"]
    assert (a_row["label"], a_row["subject"], a_row["sent"], a_row["unique_opens"]) == ("A", "Variant A subject", 4, 1)
    assert (b_row["label"], b_row["preheader"], b_row["sent"], b_row["unique_opens"]) == ("B", "B preview", 16, 3)
    assert b_row["open_rate"] == pytest.approx(18.75) and "unique_clicks" in b_row
    n = [x for x in a.get("/notifications").json()["items"] if x["type"] == "campaign_ab_winner"]
    assert n and "Variant B" in n[0]["body"]


def test_winner_by_clicks_with_three_variants(big):
    a = big
    c = ab_campaign(a, metric="clicks", test_percent=30,
                    variants=[{"subject": "Variant B subject"}, {"subject": "Variant C subject"}])
    a.post(f"{a.e}/campaigns/{c['id']}/send")
    test = [m for m in messages(c["id"]) if m.ab_variant is not None]
    assert len(test) == 6 and Counter(m.ab_variant for m in test) == {0: 2, 1: 2, 2: 2}
    mark(c["id"], 1, 2, "first_opened_at")  # B gets the most opens...
    mark(c["id"], 2, 1, "first_clicked_at")  # ...but C the clicks
    make_due(c["id"])
    ab_test.decide_due()
    rep = a.get(f"{a.e}/campaigns/{c['id']}/report").json()["ab_test"]
    assert rep["winner"] == 2 and [v["label"] for v in rep["variants"]] == ["A", "B", "C"]
    assert rep["variants"][2]["sent"] == 16 and rep["variants"][2]["unique_clicks"] == 1
    # C has no own preview text: it falls back to the campaign's.
    assert rep["variants"][2]["preheader"] == "A preview"


def test_pick_winner_ties_and_rates():
    res = {0: {"sent": 10, "unique_opens": 5, "unique_clicks": 1},
           1: {"sent": 20, "unique_opens": 10, "unique_clicks": 4}}
    assert ab_test.pick_winner(res, "opens", 2) == 1  # same open rate; B wins on clicks
    assert ab_test.pick_winner(res, "clicks", 2) == 1
    assert ab_test.pick_winner({}, "opens", 3) == 0  # nothing to go on: A


def test_small_audience_sends_all_variants_and_only_reports(owner):
    a = setup_app(owner, 7)  # below MIN_AUDIENCE (200)
    c = ab_campaign(a, variants=[{"subject": "Variant B subject"}, {"subject": "Variant C subject"}])
    a.post(f"{a.e}/campaigns/{c['id']}/send")
    done = a.get(f"{a.e}/campaigns/{c['id']}").json()
    assert done["status"] == "completed" and done["ab_test"]["state"]["phase"] == "all"
    msgs = messages(c["id"])
    assert Counter(m.ab_variant for m in msgs) == {0: 3, 1: 2, 2: 2} and not [m for m in msgs if m.status == "held"]
    assert len(subjects_by_address()) == 7
    mark(c["id"], 2, 1, "first_opened_at")
    rep = a.get(f"{a.e}/campaigns/{c['id']}/report").json()["ab_test"]
    assert rep["small_audience"] is True and rep["winner"] is None and rep["leader"] == 2
    assert [v["sent"] for v in rep["variants"]] == [3, 2, 2]
    assert ab_test.decide_due() == 0


def test_cancel_while_waiting_skips_the_held_recipients(big):
    a = big
    c = ab_campaign(a)
    a.post(f"{a.e}/campaigns/{c['id']}/send")
    assert a.post(f"{a.e}/campaigns/{c['id']}/cancel").status_code == 200
    make_due(c["id"])
    assert ab_test.decide_due() == 0
    msgs = messages(c["id"])
    assert not [m for m in msgs if m.status == "held"] and len(subjects_by_address()) == 8


def test_variants_are_checked_for_personalisation_and_duplicated(big):
    a = big
    c = ab_campaign(a, variants=[{"subject": "Hi {{nope}}"}])
    checks = {ch["key"]: ch for ch in a.get(f"{a.e}/campaigns/{c['id']}/readiness").json()["checks"]}
    assert checks["personalisation"]["ok"] is False and "nope" in checks["personalisation"]["detail"]
    assert checks["ab_test"]["ok"] is True
    copy = a.post(f"{a.e}/campaigns/{c['id']}/duplicate").json()
    assert copy["ab_test"]["variants"][0]["subject"] == "Hi {{nope}}" and "state" not in copy["ab_test"]
    bad = a.patch(f"{a.e}/campaigns/{c['id']}", json={"ab_test": {"enabled": True, "variants": [
        {"subject": "B"}, {"subject": "C"}, {"subject": "D"}]}})
    assert bad.status_code == 422  # at most three variants in all
    blank = a.patch(f"{a.e}/campaigns/{c['id']}", json={"ab_test": {"enabled": True, "variants": [{"subject": ""}]}})
    assert blank.status_code == 200  # saved while typing, but not ready to send
    checks = {ch["key"]: ch for ch in a.get(f"{a.e}/campaigns/{c['id']}/readiness").json()["checks"]}
    assert checks["ab_test"]["ok"] is False and "Give every subject variant" in checks["ab_test"]["detail"]
    assert a.patch(f"{a.e}/campaigns/{c['id']}", json={"ab_test": {"enabled": True, "wait_hours": 49,
                                                                    "variants": [{"subject": "B"}]}}).status_code == 422


def test_workflow_style_campaigns_without_a_test_are_untouched(big):
    a = big
    c = a.post(f"{a.e}/campaigns", json={"name": "Plain"}).json()
    a.patch(f"{a.e}/campaigns/{c['id']}", json={"sender_id": a.sender_id, "subject": "Plain subject",
                                                 "editor": "html", "html": HTML, "audience": {"all": True}})
    a.post(f"{a.e}/campaigns/{c['id']}/send")
    assert all(m.ab_variant is None and m.status != "held" for m in messages(c["id"]))
    assert a.get(f"{a.e}/campaigns/{c['id']}/report").json()["ab_test"] is None


@pytest.mark.real_plans
def test_starter_cannot_turn_on_ab_testing(owner):
    a = setup_app(owner, 1)
    c = a.post(f"{a.e}/campaigns", json={"name": "Festive"}).json()
    r = a.patch(f"{a.e}/campaigns/{c['id']}", json={"ab_test": {"enabled": True,
                                                                 "variants": [{"subject": "B"}]}})
    assert r.status_code == 422 and r.json()["error"]["code"] == "PLAN_FEATURE"
    assert r.json()["error"]["details"]["feature"] == "ab_testing"
    # A test saved before a downgrade blocks sending until it's turned off.
    with SessionLocal() as db:
        db.get(EmailCampaign, c["id"]).ab_test = {"enabled": True, "variants": [{"subject": "B"}]}
        db.commit()
    checks = {ch["key"]: ch for ch in a.get(f"{a.e}/campaigns/{c['id']}/readiness").json()["checks"]}
    assert checks["ab_test"]["ok"] is False and "part of Pro" in checks["ab_test"]["detail"]
    off = a.patch(f"{a.e}/campaigns/{c['id']}", json={"ab_test": {"enabled": False,
                                                                   "variants": [{"subject": "B"}]}})
    assert off.status_code == 200
