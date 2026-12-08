"""Outreach results: counted from what was sent and received, per period, sequence, step and mailbox."""
from datetime import timedelta

import pytest

from app.core.database import SessionLocal
from app.models.outreach import OutreachEnrollment, OutreachMessage, OutreachReply
from app.utils.time import utcnow
from tests.test_outreach import add_prospect, connect, mail, sequence  # noqa: F401  (mail is a fixture)


@pytest.fixture
def oa(owner, mail):  # noqa: F811
    owner.app_id = owner.app["id"]
    owner.o = f"/apps/{owner.app_id}/outreach"
    owner.mail = mail
    return owner


def _people(a, n: int, tag: str) -> list[tuple[str, str, str]]:
    out = []
    for i in range(n):
        email = f"p{i}@{tag}{i}.example"
        cid, pid = add_prospect(a, f"{tag.title()}{i}", email)
        out.append((cid, pid, email))
    return out


def _enroll(a, sid: str, people, status: str = "active") -> list[str]:
    ids = []
    with SessionLocal() as db:
        for cid, pid, email in people:
            e = OutreachEnrollment(organization_id=a.org["id"], application_id=a.app_id, sequence_id=sid, person_id=pid,
                                   company_id=cid, email=email, email_key=email, status=status)
            db.add(e)
            db.flush()
            ids.append(e.id)
        db.commit()
    return ids


def _send(a, sid: str, eid: str, email: str, step: int, mailbox_id: str, at, bounced=False) -> str:
    with SessionLocal() as db:
        m = OutreachMessage(organization_id=a.org["id"], application_id=a.app_id, enrollment_id=eid, sequence_id=sid,
                            step=step, mailbox_id=mailbox_id, to_email=email, status="bounced" if bounced else "sent",
                            sent_at=at, bounced_at=at + timedelta(minutes=5) if bounced else None)
        db.add(m)
        db.commit()
        return m.id


def _reply(a, mailbox_id: str, eid: str, mid: str | None, at, kind="reply", label=None) -> None:
    with SessionLocal() as db:
        db.add(OutreachReply(organization_id=a.org["id"], application_id=a.app_id, mailbox_id=mailbox_id,
                             uid_key=f"u-{eid}-{at.timestamp()}"[:60], enrollment_id=eid, message_id=mid, kind=kind,
                             classification=label, from_email="someone@example.com", subject="Re: hello",
                             received_at=at))
        db.commit()


def test_results_count_what_happened_by_period_step_and_mailbox(oa):
    mb1, mb2 = connect(oa)["id"], connect(oa, email="team@acme.example")["id"]
    seq = sequence(oa, [mb1, mb2])
    sid = seq["id"]
    now = utcnow()
    day = now - timedelta(days=2)
    people = _people(oa, 12, "clinic")
    eids = _enroll(oa, sid, people)
    first_msgs = {}
    for i, (eid, (_, _, email)) in enumerate(zip(eids, people, strict=True)):
        mb = mb1 if i < 6 else mb2
        first_msgs[eid] = _send(oa, sid, eid, email, 0, mb, day, bounced=(i == 11))
    second = {}
    for eid, (_, _, email) in list(zip(eids, people, strict=True))[:10]:
        second[eid] = _send(oa, sid, eid, email, 1, mb1, day + timedelta(hours=1))
    # Step 1 answered once (interested); step 2 three times, one matched only by sender (no message id).
    _reply(oa, mb1, eids[0], first_msgs[eids[0]], day + timedelta(minutes=30), label="interested")
    _reply(oa, mb1, eids[1], second[eids[1]], day + timedelta(hours=2), label="not_interested")
    _reply(oa, mb1, eids[2], None, day + timedelta(hours=3), label="interested")
    _reply(oa, mb1, eids[3], second[eids[3]], day + timedelta(hours=4), label="unsubscribe")
    # An out-of-office is not a reply; an older reply belongs to the previous period.
    _reply(oa, mb1, eids[4], second[eids[4]], day + timedelta(hours=5), kind="auto_reply", label="out_of_office")
    _reply(oa, mb1, eids[5], first_msgs[eids[5]], now - timedelta(days=10), label="interested")
    with SessionLocal() as db:
        db.get(OutreachEnrollment, eids[3]).status = "unsubscribed"
        db.commit()

    r = oa.get(f"{oa.o}/results", params={"days": 7})
    assert r.status_code == 200, r.text
    b = r.json()
    t = b["totals"]
    assert t["sent"] == 22 and t["contacted"] == 12
    assert t["replied"] == 4 and t["reply_rate"] == round(4 / 12, 4)
    assert (t["interested"], t["not_interested"], t["unsubscribe_requests"], t["out_of_office"]) == (2, 1, 1, 1)
    assert t["bounced"] == 1 and t["bounce_rate"] == round(1 / 22, 4)
    assert t["unsubscribed"] == 1
    assert b["opens_tracked"] is False
    # The earlier reply counts in the previous period only.
    assert b["previous"]["replied"] == 1 and b["previous"]["sent"] == 0
    # Every day of the period is present; the activity is on its own day.
    assert len(b["daily"]) == 7 and sum(d["sent"] for d in b["daily"]) == 22
    assert sum(d["replies"] for d in b["daily"]) == 4
    # Steps: step 2 (3 of 10) beats step 1 (1 of 12); the sender-matched reply went to its last step.
    s1, s2 = b["steps"]
    assert (s1["sent"], s1["replied"], s1["bounced"]) == (12, 1, 1)
    assert (s2["sent"], s2["replied"]) == (10, 3)
    assert b["best_step"] == 2
    assert [s["name"] for s in b["sequences"]] == ["Pune dentists"] and b["sequences"][0]["replied"] == 4
    m = {x["email"]: x for x in b["mailboxes"]}
    assert m["sales@acme.example"]["sent"] == 16 and m["sales@acme.example"]["health"] == "new"
    assert m["team@acme.example"]["sent"] == 6 and m["team@acme.example"]["bounced"] == 1
    assert len(b["recent_replies"]) == 4 and b["recent_replies"][0]["company"].startswith("Clinic")
    assert b["recent_replies"][0]["sequence"] == "Pune dentists"


def test_results_filter_by_sequence_all_time_and_tenancy(oa):
    mb = connect(oa)["id"]
    a_seq, b_seq = sequence(oa, [mb])["id"], sequence(oa, [mb], name="Mumbai CAs")["id"]
    now = utcnow()
    pa, pb = _people(oa, 3, "gamma"), _people(oa, 2, "delta")
    for eid, (_, _, email) in zip(_enroll(oa, a_seq, pa), pa, strict=True):
        _send(oa, a_seq, eid, email, 0, mb, now - timedelta(days=200))
    for eid, (_, _, email) in zip(_enroll(oa, b_seq, pb), pb, strict=True):
        _send(oa, b_seq, eid, email, 0, mb, now - timedelta(hours=1))

    one = oa.get(f"{oa.o}/results", params={"days": 30, "sequence_id": b_seq}).json()
    assert one["sequence"]["name"] == "Mumbai CAs" and one["totals"]["sent"] == 2
    assert [s["id"] for s in one["sequences"]] == [b_seq]
    assert oa.get(f"{oa.o}/results", params={"days": 30}).json()["totals"]["sent"] == 2
    every = oa.get(f"{oa.o}/results", params={"days": 0}).json()
    assert every["totals"]["sent"] == 5 and every["previous"] is None and len(every["daily"]) >= 200
    # Unknown periods fall back to 30 days; another application's sequence is not found.
    assert oa.get(f"{oa.o}/results", params={"days": 12}).json()["days"] == 30
    other = oa.create_app(oa.org["id"], "Second brand")
    assert oa.get(f"/apps/{other['id']}/outreach/results", params={"sequence_id": a_seq}).status_code == 404


def test_results_empty(oa):
    b = oa.get(f"{oa.o}/results").json()
    assert b["totals"]["sent"] == 0 and b["totals"]["reply_rate"] == 0 and b["best_step"] is None
    assert len(b["daily"]) == 30 and b["steps"] == [] and b["recent_replies"] == []
