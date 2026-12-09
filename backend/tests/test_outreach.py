"""Outreach: cold email sequences sent only from the customer's own mailboxes (SMTP + IMAP, app passwords).

Every network call goes through services/outreach/transport.py, which these tests replace with FakeMail: no test
opens a connection or sends real email."""
import random
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage
from types import SimpleNamespace

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.core.crypto import decrypt_str
from app.core.database import SessionLocal
from app.models import AuditLog, Contact, CrmEvent, Notification, SuppressionEntry
from app.models.inbox import EmailThread, EmailThreadMessage
from app.models.outreach import (
    OutreachAcknowledgement,
    OutreachEnrollment,
    OutreachMailbox,
    OutreachMessage,
    OutreachReply,
    OutreachSequence,
)
from app.models.prospects import ProspectCompany, ProspectExclusion, ProspectPerson, ProspectSignal
from app.services.outreach import render, replies, schedule, sender, transport
from app.services.outreach.transport import FetchResult, TransportError
from app.utils.contact_normalize import identifier_hash
from app.utils.time import utcnow
from tests.conftest import Api

PASSWORD = "abcd efgh ijkl mnop"


class FakeMail:
    """Stands in for SMTP and IMAP. `smtp_error` / `imap_error` / `send_error`: a TransportError to raise."""

    def __init__(self):
        self.sent: list[EmailMessage] = []
        self.inbox: list[bytes] = []
        self.smtp_error: TransportError | None = None
        self.imap_error: TransportError | None = None
        self.send_error: TransportError | None = None
        self.logins: list[str] = []

    def smtp_check(self, cfg):
        self.logins.append(f"smtp:{cfg.username}:{cfg.password}")
        if self.smtp_error:
            raise self.smtp_error

    def imap_check(self, cfg):
        self.logins.append(f"imap:{cfg.username}")
        if self.imap_error:
            raise self.imap_error

    def send(self, cfg, msg):
        if self.send_error:
            raise self.send_error
        self.sent.append(msg)

    def fetch_new(self, cfg, uidvalidity, last_uid, limit=100):
        if self.imap_error:
            raise self.imap_error
        start = last_uid or 0
        msgs = [(i + 1, raw) for i, raw in enumerate(self.inbox) if i + 1 > start]
        return FetchResult(1, len(self.inbox), msgs)


@pytest.fixture
def mail(monkeypatch):
    fake = FakeMail()
    for name in ("smtp_check", "imap_check", "send", "fetch_new"):
        monkeypatch.setattr(transport, name, getattr(fake, name))

    def no_socket(*_a, **_k):
        raise AssertionError("tests must never open a network connection")

    monkeypatch.setattr(transport, "_smtp", no_socket)
    monkeypatch.setattr(transport, "_imap", no_socket)
    return fake


@pytest.fixture
def oa(owner, mail):
    owner.app_id = owner.app["id"]
    owner.o = f"/apps/{owner.app_id}/outreach"
    owner.mail = mail
    return owner


MAILBOX = {"provider": "gmail", "email": "sales@acme.example", "from_name": "Sam Sales", "password": PASSWORD,
           "smtp_host": "smtp.gmail.com", "smtp_port": 465, "smtp_security": "ssl", "imap_host": "imap.gmail.com",
           "imap_port": 993, "imap_security": "ssl", "footer": "Acme Pvt Ltd, 12 MG Road, Pune 411001",
           "signature": "Sam\nAcme"}
ALWAYS = {"send_days": [0, 1, 2, 3, 4, 5, 6], "window_start": "00:00", "window_end": "23:59"}


def add_prospect(a: Api, name: str, email: str | None, *, status: str = "valid_domain", source: str = "published",
                 first: str | None = "Asha", domain: str | None = None, city: str = "Pune") -> tuple[str, str]:
    with SessionLocal() as db:
        c = ProspectCompany(organization_id=a.org["id"], application_id=a.app_id, name=name,
                            domain=domain or (email.split("@")[1] if email else f"{name.lower()}.example"),
                            website=f"https://{name.lower()}.example", city=city, country="IN", source="simulated",
                            research_status="done", fit_score=60, tech=["WordPress"], description="A family dental "
                            "clinic. Open on Sundays.")
        db.add(c)
        db.flush()
        p = ProspectPerson(organization_id=a.org["id"], application_id=a.app_id, company_id=c.id,
                           full_name=f"{first} Rao" if first else None, first_name=first, last_name="Rao" if first else None,
                           title="Founder", seniority="owner", email=email, email_source=source, email_status=status)
        db.add(p)
        db.add(ProspectSignal(organization_id=a.org["id"], application_id=a.app_id, company_id=c.id, code="hiring",
                              label="Hiring", value="front-desk coordinator"))
        db.commit()
        return c.id, p.id


def connect(a: Api, **over) -> dict:
    r = a.post(f"{a.o}/mailboxes", json={**MAILBOX, **over})
    assert r.status_code == 201, r.text
    return r.json()


def sequence(a: Api, mailbox_ids: list[str], **over) -> dict:
    body = {"name": "Pune dentists", "mailbox_ids": mailbox_ids, "review_first": False, **ALWAYS,
            "steps": [{"subject": "Quick question, {{company}}", "body": "Hi {{first_name|there}},\n\n{{personal_line|}}"
                       "\n\nWe help clinics fill empty slots.\n\nWorth a chat?\n\n{{sender_name}}", "delay_days": 0},
                      {"subject": "", "body": "Hi {{first_name|there}}, just bumping this up.", "delay_days": 3}],
            **over}
    r = a.post(f"{a.o}/sequences", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def launch(a: Api, sid: str, ack: bool = True) -> dict:
    r = a.post(f"{a.o}/sequences/{sid}/launch", json={"acknowledge": ack})
    assert r.status_code == 200, r.text
    return r.json()


def enroll(a: Api, sid: str, **body) -> dict:
    r = a.post(f"{a.o}/sequences/{sid}/enrollments", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def window_now(sid: str) -> datetime:
    with SessionLocal() as db:
        s = db.get(OutreachSequence, sid)
        return schedule.next_window_start(s, utcnow() + timedelta(seconds=5))


def run_tick(now: datetime) -> list[str]:
    with SessionLocal() as db:
        ids = sender.plan(db, now, random.Random(1))
    for mid in ids:
        with SessionLocal() as db:
            sender.send_message(db, mid, now)
    return ids


def enrollments(sid: str) -> list[OutreachEnrollment]:
    with SessionLocal() as db:
        return list(db.scalars(select(OutreachEnrollment).where(OutreachEnrollment.sequence_id == sid)
                               .order_by(OutreachEnrollment.email)))


def raw_reply(to: str, frm: str, subject: str, body: str, in_reply_to: str | None = None, **headers) -> bytes:
    m = EmailMessage()
    m["From"] = frm
    m["To"] = to
    m["Subject"] = subject
    m["Message-ID"] = f"<r{random.randint(1, 10**9)}@mail.example>"
    if in_reply_to:
        m["In-Reply-To"] = in_reply_to
        m["References"] = in_reply_to
    for k, v in headers.items():
        m[k.replace("_", "-")] = v
    m.set_content(body)
    return bytes(m)


def poll(mailbox_id: str, now: datetime | None = None) -> int:
    with SessionLocal() as db:
        return replies.poll_mailbox(db, mailbox_id, now)


# ------------------------------------------------------------------ mailboxes


def test_meta_presets_statement_and_no_open_tracking(oa):
    m = oa.get(f"{oa.o}/meta").json()
    keys = {p["key"] for p in m["presets"]}
    assert {"gmail", "zoho_in", "zoho_com", "outlook", "hostinger", "godaddy", "custom"} <= keys
    gmail = next(p for p in m["presets"] if p["key"] == "gmail")
    assert gmail["smtp_host"] == "smtp.gmail.com" and gmail["smtp_port"] == 465 and "App passwords" in gmail["help"]
    outlook = next(p for p in m["presets"] if p["key"] == "outlook")
    assert outlook["smtp_port"] == 587 and outlook["smtp_security"] == "starttls"
    assert "DPDP" not in m["statement"] and "Digital Personal Data Protection" in m["statement"]
    assert m["acknowledgement"]["accepted"] is False and m["enabled"] is True
    assert "pixels" in m["tracking_note"] and m["limits"]["default_daily_cap"] == 30
    assert m["limits"]["max_daily_cap"] == 100


def test_connect_tests_smtp_and_imap_separately_and_never_returns_the_password(oa):
    mail = oa.mail
    mail.smtp_error = TransportError("app_password", "534 5.7.9 Application-specific password required")
    r = oa.post(f"{oa.o}/mailboxes/test", json=MAILBOX)
    assert r.status_code == 200, r.text
    t = r.json()
    assert t["ok"] is False and t["smtp"]["ok"] is False and t["imap"]["ok"] is True
    assert "app password" in t["smtp"]["error"] and "2-Step Verification" in t["smtp"]["error"]
    r = oa.post(f"{oa.o}/mailboxes", json=MAILBOX)
    assert r.status_code == 422 and r.json()["error"]["code"] == "MAILBOX_TEST_FAILED"

    mail.smtp_error = None
    mail.imap_error = TransportError("auth", "AUTHENTICATIONFAILED")
    t = oa.post(f"{oa.o}/mailboxes/test", json=MAILBOX).json()
    assert t["smtp"]["ok"] and not t["imap"]["ok"] and "IMAP sign-in failed" in t["imap"]["error"]

    mail.imap_error = None
    mb = connect(oa)
    assert "password" not in mb and "password_enc" not in mb and mb["has_password"] is True
    assert mb["username"] == "sales@acme.example" and mb["warmup"] is True and mb["cap_today"] == 10
    listed = oa.get(f"{oa.o}/mailboxes").json()
    assert PASSWORD not in str(listed) and "password_enc" not in str(listed)
    with SessionLocal() as db:
        row = db.get(OutreachMailbox, mb["id"])
        assert row.password_enc != PASSWORD and PASSWORD not in row.password_enc
        assert decrypt_str(row.password_enc) == PASSWORD
        assert db.scalar(select(AuditLog.id).where(AuditLog.action == "outreach_mailbox.connected"))
    assert f"smtp:sales@acme.example:{PASSWORD}" in mail.logins

    # The same address twice is refused; a password change is tested before it is saved.
    assert oa.post(f"{oa.o}/mailboxes", json=MAILBOX).status_code == 409
    mail.smtp_error = TransportError("auth", "535 bad credentials")
    r = oa.patch(f"{oa.o}/mailboxes/{mb['id']}", json={"password": "wrong"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "MAILBOX_TEST_FAILED"
    with SessionLocal() as db:
        assert decrypt_str(db.get(OutreachMailbox, mb["id"]).password_enc) == PASSWORD
    mail.smtp_error = None
    r = oa.patch(f"{oa.o}/mailboxes/{mb['id']}", json={"password": "new pass word", "daily_cap": 50})
    assert r.status_code == 200 and r.json()["daily_cap"] == 50 and "new pass word" not in r.text

    assert oa.delete(f"{oa.o}/mailboxes/{mb['id']}").status_code == 204
    with SessionLocal() as db:
        assert db.scalar(select(AuditLog.id).where(AuditLog.action == "outreach_mailbox.deleted"))


def test_microsoft_smtp_auth_disabled_is_explained(oa):
    oa.mail.smtp_error = TransportError("auth_disabled", "535 5.7.139 Authentication unsuccessful, "
                                                         "SmtpClientAuthentication is disabled for the Tenant")
    body = {**MAILBOX, "provider": "outlook", "smtp_host": "smtp.office365.com", "smtp_port": 587,
            "smtp_security": "starttls", "imap_host": "outlook.office365.com"}
    t = oa.post(f"{oa.o}/mailboxes/test", json=body).json()
    assert "Authenticated SMTP" in t["smtp"]["error"] and "admin" in t["smtp"]["error"]


def test_transport_auth_error_kinds():
    assert transport._auth_kind("5.7.139 Authentication unsuccessful, SmtpClientAuthentication is disabled") == \
        "auth_disabled"
    assert transport._auth_kind("534-5.7.9 Application-specific password required") == "app_password"
    assert transport._auth_kind("[AUTHENTICATIONFAILED] Invalid credentials") == "auth"
    with pytest.raises(TransportError) as exc:
        transport._check_host("127.0.0.1")
    assert exc.value.kind == "blocked"


def test_mailbox_settings_are_validated(oa):
    bad = oa.post(f"{oa.o}/mailboxes", json={**MAILBOX, "smtp_port": 8080})
    assert bad.status_code == 422
    assert oa.post(f"{oa.o}/mailboxes", json={**MAILBOX, "smtp_host": "localhost"}).status_code == 422
    assert oa.post(f"{oa.o}/mailboxes", json={**MAILBOX, "daily_cap": 500}).status_code == 422


# ------------------------------------------------------------------ scheduling math


def _seq(**kw):
    return SimpleNamespace(**{"timezone": "Asia/Kolkata", "send_days": [0, 1, 2, 3, 4], "window_start": "09:30",
                              "window_end": "18:30", **kw})


def test_window_follow_ups_caps_warmup_and_spacing():
    s = _seq()
    mon_1130_ist = datetime(2026, 12, 7, 6, 0, tzinfo=UTC)  # Monday 11:30 in India
    assert schedule.in_window(s, mon_1130_ist)
    assert schedule.next_window_start(s, mon_1130_ist) == mon_1130_ist
    mon_2000_ist = datetime(2026, 12, 7, 14, 30, tzinfo=UTC)
    assert not schedule.in_window(s, mon_2000_ist)
    assert schedule.next_window_start(s, mon_2000_ist) == datetime(2026, 12, 8, 4, 0, tzinfo=UTC)  # Tue 09:30 IST
    fri_2000_ist = datetime(2026, 12, 11, 14, 30, tzinfo=UTC)
    assert schedule.next_window_start(s, fri_2000_ist) == datetime(2026, 12, 14, 4, 0, tzinfo=UTC)  # skips weekend
    sat = _seq(send_days=[0, 1, 2, 3, 4, 5])
    assert schedule.next_window_start(sat, fri_2000_ist) == datetime(2026, 12, 12, 4, 0, tzinfo=UTC)
    # A follow-up 3 days after a Thursday send lands on Monday's window (the weekend is skipped).
    thu = datetime(2026, 12, 10, 6, 0, tzinfo=UTC)
    assert schedule.follow_up_at(s, thu, 3) == datetime(2026, 12, 14, 4, 0, tzinfo=UTC)
    assert schedule.follow_up_at(s, mon_1130_ist, 1) == datetime(2026, 12, 8, 6, 0, tzinfo=UTC)

    start = datetime(2026, 12, 1, 0, 0, tzinfo=UTC)
    mb = SimpleNamespace(daily_cap=30, warmup=True, warmup_started_at=start, min_delay_seconds=120,
                         max_delay_seconds=360)
    assert schedule.daily_cap(mb, start) == 10
    assert schedule.daily_cap(mb, start + timedelta(days=1)) == 15
    assert schedule.daily_cap(mb, start + timedelta(days=3)) == 25
    assert schedule.daily_cap(mb, start + timedelta(days=30)) == 30
    mb.warmup = False
    assert schedule.daily_cap(mb, start) == 30
    mb.daily_cap = 1000
    assert schedule.daily_cap(mb, start) == 100  # never above the platform maximum
    rng = random.Random(7)
    gaps = [schedule.spacing_seconds(mb, rng) for _ in range(200)]
    assert min(gaps) >= 120 and max(gaps) <= 360 and len(set(gaps)) > 20
    mb.min_delay_seconds, mb.max_delay_seconds = 5, 5  # below the floor: raised to it
    assert schedule.spacing_seconds(mb, rng) >= 60


def test_rotation_caps_and_spacing(oa):
    a = connect(oa, daily_cap=2, warmup=False)
    b = connect(oa, email="hello@acme.example", daily_cap=2, warmup=False)
    s = sequence(oa, [a["id"], b["id"]])
    for i in range(6):
        add_prospect(oa, f"Clinic{i}", f"asha@clinic{i}.example")
    launch(oa, s["id"])
    assert enroll(oa, s["id"], company_ids=[]) ["added"] == 0
    with SessionLocal() as db:
        cids = list(db.scalars(select(ProspectCompany.id).where(ProspectCompany.application_id == oa.app_id)))
    r = enroll(oa, s["id"], company_ids=cids)
    assert r["added"] == 6
    now = window_now(s["id"])
    first = run_tick(now)
    assert len(first) == 2  # one per mailbox: spacing holds the rest
    froms = {m["From"] for m in oa.mail.sent}
    assert len(froms) == 2  # rotated across both mailboxes
    assert run_tick(now + timedelta(seconds=30)) == []  # still inside the random gap
    second = run_tick(now + timedelta(minutes=7))
    assert len(second) == 2
    assert run_tick(now + timedelta(minutes=14)) == []  # both mailboxes hit their cap of 2 in 24 hours
    assert len(oa.mail.sent) == 4
    with SessionLocal() as db:  # 25 hours later (inside the send window, whatever the time of day the suite runs)
        later_at = schedule.next_window_start(db.get(OutreachSequence, s["id"]), now + timedelta(hours=25))
    later = run_tick(later_at)
    assert len(later) == 2
    listed = {m["email"]: m for m in oa.get(f"{oa.o}/mailboxes").json()}
    assert listed["sales@acme.example"]["cap_today"] == 2


def test_send_is_idempotent_and_follow_up_threads(oa):
    mb = connect(oa, warmup=False)
    s = sequence(oa, [mb["id"]])
    _, pid = add_prospect(oa, "Smile", "asha@smile.example")
    launch(oa, s["id"])
    enroll(oa, s["id"], person_ids=[pid])
    now = window_now(s["id"])
    with SessionLocal() as db:
        ids = sender.plan(db, now, random.Random(1))
    assert len(ids) == 1
    with SessionLocal() as db:
        assert sender.send_message(db, ids[0], now) == "sent"
    with SessionLocal() as db:
        assert sender.send_message(db, ids[0], now) == "skipped"  # retried task: nothing sent twice
    assert len(oa.mail.sent) == 1
    first = oa.mail.sent[0]
    assert first["Subject"] == "Quick question, Smile" and first["To"] == "asha@smile.example"
    with SessionLocal() as db:
        e = db.scalar(select(OutreachEnrollment).where(OutreachEnrollment.person_id == pid))
        assert e.current_step == 1 and e.status == "active" and e.next_send_at is not None
        # The ledger refuses a second row for the same enrollment and step.
        db.add(OutreachMessage(organization_id=e.organization_id, application_id=e.application_id,
                               enrollment_id=e.id, sequence_id=e.sequence_id, step=0, to_email=e.email))
        with pytest.raises(IntegrityError):
            db.flush()
        db.rollback()
    assert run_tick(now + timedelta(hours=1)) == []  # the follow-up waits 3 days
    run_tick(now + timedelta(days=3, minutes=1))
    assert len(oa.mail.sent) == 2
    follow = oa.mail.sent[1]
    assert follow["Subject"] == "Re: Quick question, Smile" and follow["In-Reply-To"] == first["Message-ID"]
    assert follow["From"] == first["From"]
    e = enrollments(s["id"])[0]
    assert e.status == "completed" and e.live_key is None
    stats = oa.get(f"{oa.o}/sequences/{s['id']}").json()["stats"]
    assert stats["sent"] == 2 and stats["contacted"] == 1 and stats["opens"] is None


def test_every_email_has_unsubscribe_footer_and_headers(oa):
    mb = connect(oa, warmup=False)
    s = sequence(oa, [mb["id"]])
    _, pid = add_prospect(oa, "Smile", "asha@smile.example")
    launch(oa, s["id"])
    enroll(oa, s["id"], person_ids=[pid])
    run_tick(window_now(s["id"]))
    msg = oa.mail.sent[0]
    assert msg["List-Unsubscribe-Post"] == "List-Unsubscribe=One-Click"
    assert "/public/outreach/unsubscribe/" in msg["List-Unsubscribe"] and "mailto:sales@acme.example" in \
        msg["List-Unsubscribe"]
    text = msg.get_body(("plain",)).get_content()
    html = msg.get_body(("html",)).get_content()
    assert "Hi Asha," in text and "Noticed" not in text  # no personal line yet: the fallback is empty
    assert "Acme Pvt Ltd, 12 MG Road" in text and "Unsubscribe: http" in text and "Sam Sales" in text
    assert "Acme Pvt Ltd" in html and ">Unsubscribe</a>" in html and "<img" not in html  # no tracking pixel


# ------------------------------------------------------------------ variables


def test_variables_fallbacks_and_missing():
    vals = {"first_name": "", "company": "Acme", "personal_line": ""}
    assert render.fill("Hi {{first_name|there}} at {{ company }}", vals) == ("Hi there at Acme", [])
    assert render.fill('Hi {{ first_name | default: "friend" }}', vals) == ("Hi friend", [])
    assert render.fill("{{personal_line|}}Hello", vals) == ("Hello", [])
    text, missing = render.fill("Hi {{first_name}}, {{title}}", vals)
    assert missing == ["first_name", "title"]
    assert render.template_issues("Hi {{nickname}}") == ["Unknown variable {{nickname}}"]
    assert render.template_issues("Hi {{first_name") == [] and render.template_issues("{{ % }}")


def test_missing_variable_needs_attention_until_fixed(oa):
    mb = connect(oa, warmup=False)
    s = sequence(oa, [mb["id"]], review_first=True,
                 steps=[{"subject": "For {{first_name}}", "body": "{{personal_line}}\n\nHello", "delay_days": 0}])
    _, pid = add_prospect(oa, "Inbox Co", "info@inboxco.example", first=None, status="role")
    launch(oa, s["id"])
    r = enroll(oa, s["id"], person_ids=[pid])
    assert r["added"] == 1 and r["needs_attention"] == 1
    e = enrollments(s["id"])[0]
    assert e.status == "needs_attention" and "{{first_name}}" in e.attention
    assert oa.post(f"{oa.o}/enrollments/{e.id}/approve").json()["error"]["code"] == "MISSING_VARIABLES"
    assert run_tick(window_now(s["id"])) == [] and not oa.mail.sent
    # Edit the email for this prospect in review, and write the personal line (simulated AI).
    r = oa.patch(f"{oa.o}/enrollments/{e.id}", json={"subject": "For the team at {{company}}"})
    assert r.status_code == 200 and r.json()["status"] == "needs_attention"
    r = oa.post(f"{oa.o}/sequences/{s['id']}/personal-lines")
    assert r.status_code == 202 and r.json()["queued"] == 1
    d = oa.get(f"{oa.o}/enrollments/{e.id}").json()
    assert d["personal_line_status"] == "ready" and "hiring" in d["personal_line"]
    assert d["status"] == "pending_approval"
    assert d["steps"][0]["subject"] == "For the team at Inbox Co" and not d["steps"][0]["missing"]
    assert oa.post(f"{oa.o}/enrollments/{e.id}/approve").json()["status"] == "active"
    run_tick(window_now(s["id"]))
    assert oa.mail.sent[0]["Subject"] == "For the team at Inbox Co"
    assert "front-desk coordinator" in oa.mail.sent[0].get_body(("plain",)).get_content()


# ------------------------------------------------------------------ eligibility


def test_eligibility_report_and_cross_sequence_dedupe(oa):
    mb = connect(oa)
    s = sequence(oa, [mb["id"]])
    _, good = add_prospect(oa, "Good", "asha@good.example")
    _, guess = add_prospect(oa, "Guess", "asha.rao@guess.example", status="pattern_guess", source="pattern")
    _, bad = add_prospect(oa, "Bad", "asha@bad.example", status="no_mx")
    _, disp = add_prospect(oa, "Disp", "x@mailinator.example", status="disposable")
    _, dncp = add_prospect(oa, "Dnc", "asha@dnc.example")
    _, supp = add_prospect(oa, "Supp", "asha@supp.example")
    _, unsub = add_prospect(oa, "Unsub", "asha@unsub.example")
    oa.post(f"/apps/{oa.app_id}/prospects/exclusions", json={"value": "dnc.example", "reason": "Asked"})
    with SessionLocal() as db:
        db.add(SuppressionEntry(organization_id=oa.org["id"], application_id=oa.app_id, channel="email",
                                value_hash=identifier_hash("asha@supp.example"), value_masked="as***", reason="bounced"))
        db.add(Contact(organization_id=oa.org["id"], application_id=oa.app_id, email="asha@unsub.example",
                       email_unsubscribed_at=utcnow(), status="unsubscribed", attributes={}))
        db.commit()
    people = [good, guess, bad, disp, dncp, supp, unsub]
    dry = enroll(oa, s["id"], person_ids=people, dry_run=True)
    assert dry["added"] == 1 and dry["dry_run"] is True
    assert dry["skipped"] == {"guessed": 1, "invalid": 2, "dnc": 1, "suppressed": 2}
    assert "Include guessed emails" in dry["reasons"]["guessed"]
    assert enrollments(s["id"]) == []  # a dry run adds nobody
    r = enroll(oa, s["id"], person_ids=people)
    assert r["added"] == 1
    assert enroll(oa, s["id"], person_ids=[good])["skipped"] == {"in_sequence": 1}
    # Guessed emails only when the sequence allows them.
    assert oa.patch(f"{oa.o}/sequences/{s['id']}", json={"include_guessed": True}).status_code == 200
    assert enroll(oa, s["id"], person_ids=[guess])["added"] == 1
    # Never the same address in two live sequences of the application.
    s2 = sequence(oa, [mb["id"]], name="Second")
    assert enroll(oa, s2["id"], person_ids=[good])["skipped"] == {"in_other_sequence": 1}
    with SessionLocal() as db:
        e = db.scalar(select(OutreachEnrollment).where(OutreachEnrollment.person_id == good))
        e2 = OutreachEnrollment(organization_id=e.organization_id, application_id=e.application_id,
                                sequence_id=s2["id"], person_id=good, company_id=e.company_id, email=e.email,
                                email_key=e.email_key, live_key=e.email_key, status="queued")
        db.add(e2)
        with pytest.raises(IntegrityError):  # the database enforces it too
            db.flush()


def test_whole_search_and_best_address_per_company(oa):
    mb = connect(oa)
    s = sequence(oa, [mb["id"]])
    r = oa.post(f"/apps/{oa.app_id}/prospects/searches", json={
        "name": "Pune dentists", "max_per_run": 5,
        "criteria": {"keywords": ["dentist"], "locations": [{"city": "Pune", "country": "IN"}], "titles": ["Founder"]}})
    assert r.status_code == 201, r.text
    out = enroll(oa, s["id"], search_id=r.json()["id"])
    assert out["added"] + out["skipped_total"] == 5 and out["added"] >= 1
    # The results table shows each company's outreach state.
    page = oa.get(f"/apps/{oa.app_id}/prospects/companies").json()
    states = [i["outreach"] for i in page["items"] if i["outreach"]]
    assert states and states[0]["status"] == "queued" and states[0]["sequence"] == "Pune dentists"


# ------------------------------------------------------------------ launch, compliance, approvals


def test_launch_needs_footer_and_compliance_acknowledgement(oa):
    mb = connect(oa, footer=None)
    s = sequence(oa, [mb["id"]])
    r = oa.post(f"{oa.o}/sequences/{s['id']}/launch", json={"acknowledge": True})
    assert r.status_code == 422 and r.json()["error"]["code"] == "NO_FOOTER"
    assert oa.patch(f"{oa.o}/sequences/{s['id']}", json={"footer": "Acme, Pune 411001"}).status_code == 200
    r = oa.post(f"{oa.o}/sequences/{s['id']}/launch", json={"acknowledge": False})
    assert r.status_code == 422 and r.json()["error"]["code"] == "ACK_REQUIRED"
    assert "DPDP" in r.text or "Digital Personal Data Protection" in r.text
    out = launch(oa, s["id"], ack=True)
    assert out["status"] == "active"
    with SessionLocal() as db:
        ack = db.scalar(select(OutreachAcknowledgement).where(OutreachAcknowledgement.application_id == oa.app_id))
        assert ack.user_id == oa.user["id"] and ack.accepted_at is not None and ack.version
        actions = set(db.scalars(select(AuditLog.action).where(AuditLog.application_id == oa.app_id)))
        assert {"outreach.compliance_acknowledged", "outreach_sequence.launched"} <= actions
    meta = oa.get(f"{oa.o}/meta").json()["acknowledgement"]
    assert meta["accepted"] is True and meta["by"] == "Olivia Owner"
    s2 = sequence(oa, [mb["id"]], name="Second", footer="Acme, Pune")
    assert launch(oa, s2["id"], ack=False)["status"] == "active"  # once per application
    assert oa.post(f"{oa.o}/sequences/{s2['id']}/pause").json()["status"] == "paused"
    assert oa.delete(f"{oa.o}/sequences/{s['id']}").json()["error"]["code"] == "SEQUENCE_ACTIVE"


def test_review_before_sending(oa):
    mb = connect(oa, warmup=False)
    s = sequence(oa, [mb["id"]], review_first=True)
    pids = [add_prospect(oa, f"C{i}", f"asha@c{i}.example")[1] for i in range(4)]
    enroll(oa, s["id"], person_ids=pids)
    assert {e.status for e in enrollments(s["id"])} == {"queued"}  # draft: nothing scheduled
    launch(oa, s["id"])
    q = oa.get(f"{oa.o}/sequences/{s['id']}/approvals").json()
    assert q["total"] == 4
    item = q["items"][0]
    assert item["status"] == "pending_approval" and item["preview"]["subject"].startswith("Quick question, C")
    assert "Acme Pvt Ltd" in item["preview"]["text"] and item["preview"]["from"]["email"] == "sales@acme.example"
    assert run_tick(window_now(s["id"])) == []  # nothing goes out unreviewed
    ids = [i["id"] for i in q["items"]]
    r = oa.patch(f"{oa.o}/enrollments/{ids[0]}", json={"body": "Hi {{first_name}}, a custom note."})
    assert r.json()["steps"][0]["body"] == "Hi Asha, a custom note."
    assert oa.post(f"{oa.o}/enrollments/{ids[0]}/approve").json()["status"] == "active"
    assert oa.post(f"{oa.o}/enrollments/{ids[1]}/skip").json()["status"] == "stopped"
    out = oa.post(f"{oa.o}/sequences/{s['id']}/approve-all", json={}).json()
    assert out == {"approved": 2, "needs_attention": 0}
    statuses = sorted(e.status for e in enrollments(s["id"]))
    assert statuses == ["active", "active", "active", "stopped"]
    run_tick(window_now(s["id"]))
    assert any("a custom note" in m.get_body(("plain",)).get_content() for m in oa.mail.sent)
    # A sent prospect can't be removed (only stopped); an unsent one can.
    sent_id = next(e.id for e in enrollments(s["id"]) if e.last_sent_at)
    assert oa.delete(f"{oa.o}/enrollments/{sent_id}").json()["error"]["code"] == "ALREADY_SENT"
    assert oa.post(f"{oa.o}/enrollments/{sent_id}/stop").json()["status"] == "stopped"


# ------------------------------------------------------------------ do-not-contact, unsubscribe, bounces


def test_dnc_is_checked_right_before_sending(oa):
    mb = connect(oa, warmup=False)
    s = sequence(oa, [mb["id"]])
    _, pid = add_prospect(oa, "Late", "asha@late.example")
    launch(oa, s["id"])
    enroll(oa, s["id"], person_ids=[pid])
    now = window_now(s["id"])
    with SessionLocal() as db:
        ids = sender.plan(db, now, random.Random(1))
    oa.post(f"/apps/{oa.app_id}/prospects/exclusions", json={"value": "asha@late.example"})
    with SessionLocal() as db:
        assert sender.send_message(db, ids[0], now) == "blocked"
    assert oa.mail.sent == []
    e = enrollments(s["id"])[0]
    assert e.status == "stopped" and "do-not-contact" in e.stop_reason


def test_public_unsubscribe_page_and_one_click(oa):
    mb = connect(oa, warmup=False)
    s = sequence(oa, [mb["id"]])
    _, pid = add_prospect(oa, "Smile", "asha@smile.example")
    launch(oa, s["id"])
    enroll(oa, s["id"], person_ids=[pid])
    run_tick(window_now(s["id"]))
    url = oa.mail.sent[0]["List-Unsubscribe"].split(",")[0].strip("<> ")
    path = url.split("/api/v1", 1)[1]
    anon = Api()
    page = anon.get(path)
    assert page.status_code == 200 and "<form" in page.text and "as**@smile.example" in page.text
    assert enrollments(s["id"])[0].status == "active"  # opening the page changes nothing
    r = anon.post(path, headers={"Content-Type": "application/x-www-form-urlencoded"},
                  content="List-Unsubscribe=One-Click")
    assert r.status_code == 200 and "unsubscribed" in r.text
    e = enrollments(s["id"])[0]
    assert e.status == "unsubscribed" and e.live_key is None
    with SessionLocal() as db:
        assert db.scalar(select(ProspectExclusion.id).where(ProspectExclusion.value == "asha@smile.example"))
        assert db.scalar(select(SuppressionEntry.id).where(
            SuppressionEntry.value_hash == identifier_hash("asha@smile.example"), SuppressionEntry.reason == "unsubscribed"))
    assert "You’re unsubscribed" in anon.get(path).text
    assert run_tick(window_now(s["id"]) + timedelta(days=4)) == []
    # Never again, in any sequence.
    s2 = sequence(oa, [mb["id"]], name="Again")
    assert enroll(oa, s2["id"], person_ids=[pid])["skipped_total"] == 1
    assert "isn't valid" in anon.get("/public/outreach/unsubscribe/not-a-token").text


def test_bounces_go_on_dnc_and_pause_the_mailbox(oa):
    mb = connect(oa, warmup=False, min_delay_seconds=60, max_delay_seconds=60)
    s = sequence(oa, [mb["id"]])
    pids = [add_prospect(oa, f"B{i}", f"asha@b{i}.example")[1] for i in range(4)]
    launch(oa, s["id"])
    enroll(oa, s["id"], person_ids=pids)
    now = window_now(s["id"])
    for i in range(4):
        run_tick(now + timedelta(minutes=2 * i))
    assert len(oa.mail.sent) == 4
    for i, m in enumerate(oa.mail.sent[:3]):
        oa.mail.inbox.append(raw_reply("sales@acme.example", "MAILER-DAEMON@mail.example",
                                       "Delivery Status Notification (Failure)",
                                       f"Final-Recipient: rfc822; {m['To']}\nStatus: 5.1.1\nAddress not found",
                                       in_reply_to=m["Message-ID"] if i == 0 else None))
    assert poll(mb["id"]) == 3
    by = {e.email: e.status for e in enrollments(s["id"])}
    assert [by[m["To"]] for m in oa.mail.sent] == ["bounced", "bounced", "bounced", "active"]
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(ProspectExclusion).where(
            ProspectExclusion.application_id == oa.app_id, ProspectExclusion.kind == "email")) == 3
        row = db.get(OutreachMailbox, mb["id"])
        assert row.status == "paused" and row.paused_reason == "bounces"
        assert db.scalar(select(Notification.id).where(Notification.type == "outreach_mailbox_paused"))
        assert db.scalar(select(func.count()).select_from(OutreachMessage).where(
            OutreachMessage.status == "bounced")) == 3
    assert run_tick(now + timedelta(days=4)) == []  # paused: nothing is sent
    assert poll(mb["id"]) == 0  # already processed
    r = oa.patch(f"{oa.o}/mailboxes/{mb['id']}", json={"status": "active"})
    assert r.json()["status"] == "active"


def test_rejected_recipient_and_auth_failure(oa):
    mb = connect(oa, warmup=False)
    s = sequence(oa, [mb["id"]])
    _, p1 = add_prospect(oa, "Gone", "nobody@gone.example")
    _, p2 = add_prospect(oa, "Fine", "asha@fine.example")
    launch(oa, s["id"])
    enroll(oa, s["id"], person_ids=[p1, p2])
    now = window_now(s["id"])
    oa.mail.send_error = TransportError("rejected", "550 5.1.1 nobody@gone.example: Recipient address rejected",
                                        "send")
    run_tick(now)
    statuses = {e.email: e.status for e in enrollments(s["id"])}
    assert "bounced" in statuses.values()
    # A wrong password: nothing was handed over, the step is tried again later, the mailbox is flagged.
    oa.mail.send_error = TransportError("auth", "535 5.7.8 bad credentials", "login")
    run_tick(now + timedelta(minutes=10))
    with SessionLocal() as db:
        row = db.get(OutreachMailbox, mb["id"])
        assert row.status == "error" and row.paused_reason == "auth" and "wrong" in row.last_error
        e = db.scalar(select(OutreachEnrollment).where(OutreachEnrollment.status == "active"))
        assert e is not None and e.next_send_at is not None and e.current_step == 0
        assert db.scalar(select(func.count()).select_from(OutreachMessage).where(
            OutreachMessage.enrollment_id == e.id)) == 0
        assert db.scalar(select(Notification.id).where(Notification.type == "outreach_mailbox_paused"))


# ------------------------------------------------------------------ replies


def test_reply_stops_the_sequence_and_lands_in_the_inbox(oa):
    mb = connect(oa, warmup=False)
    s = sequence(oa, [mb["id"]])
    _, pid = add_prospect(oa, "Smile", "asha@smile.example")
    launch(oa, s["id"])
    enroll(oa, s["id"], person_ids=[pid])
    now = window_now(s["id"])
    run_tick(now)
    sent = oa.mail.sent[0]
    oa.mail.inbox.append(raw_reply("sales@acme.example", "Asha Rao <asha@smile.example>", "Re: Quick question, Smile",
                                   "Sounds interesting, send me more details.\n\nOn Mon, Sam wrote:\n> Hi Asha",
                                   in_reply_to=sent["Message-ID"]))
    oa.mail.inbox.append(raw_reply("sales@acme.example", "friend@other.example", "Lunch?", "Lunch tomorrow?"))
    assert poll(mb["id"], now + timedelta(hours=2)) == 1
    e = enrollments(s["id"])[0]
    assert e.status == "replied" and e.reply_class == "interested" and e.contact_id
    assert run_tick(now + timedelta(days=4)) == []  # the follow-up never goes out
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(OutreachReply)) == 1  # unrelated mail isn't stored
        c = db.get(Contact, e.contact_id)
        assert c.source == "Prospecting" and c.email_consent is False and c.email == "asha@smile.example"
        assert db.get(ProspectPerson, pid).status == "promoted"
        ev = db.scalar(select(CrmEvent).where(CrmEvent.kind == "prospect_replied"))
        assert ev.contact_id == c.id and ev.data["classification"] == "interested"
        assert db.scalar(select(Notification.id).where(Notification.type == "email_reply"))
        t = db.scalar(select(EmailThread).where(EmailThread.application_id == oa.app_id))
        assert t.outreach_mailbox_id == mb["id"] and t.contact_id == c.id
        msgs = list(db.scalars(select(EmailThreadMessage).where(EmailThreadMessage.thread_id == t.id)
                               .order_by(EmailThreadMessage.created_at)))
        assert [m.direction for m in msgs] == ["out", "in"] and msgs[1].body == "Sounds interesting, send me more details."
    items = oa.get(f"/apps/{oa.app_id}/chat/inbox/items", params={"channel": "email"}).json()["items"]
    assert len(items) == 1 and items[0]["id"] == t.id
    detail = oa.get(f"/apps/{oa.app_id}/chat/inbox/email/{t.id}").json()
    assert detail["via"] == "outreach_mailbox" and detail["blocked"] is None
    assert detail["senders"][0]["from_email"] == "sales@acme.example"
    # Answering from the inbox goes out through the same mailbox, threaded (never the shared sending).
    r = oa.post(f"/apps/{oa.app_id}/chat/inbox/email/{t.id}/messages", json={"body": "Here you go!"})
    assert r.status_code == 201, r.text
    answer = oa.mail.sent[-1]
    assert answer["From"] == "Sam Sales <sales@acme.example>" and answer["To"] == "asha@smile.example"
    assert answer["Subject"] == "Re: Quick question, Smile" and answer["In-Reply-To"].startswith("<r")
    stats = oa.get(f"{oa.o}/sequences/{s['id']}").json()["stats"]
    assert stats["replied"] == 1 and stats["interested"] == 1 and stats["reply_rate"] == 1.0


def test_reply_matched_by_sender_without_headers_and_unsubscribe_request(oa):
    mb = connect(oa, warmup=False)
    s = sequence(oa, [mb["id"]])
    _, pid = add_prospect(oa, "Stop", "asha@stop.example")
    launch(oa, s["id"])
    enroll(oa, s["id"], person_ids=[pid])
    run_tick(window_now(s["id"]))
    oa.mail.inbox.append(raw_reply("sales@acme.example", "asha@stop.example", "hello",
                                   "Please remove me from your list."))
    assert poll(mb["id"]) == 1
    e = enrollments(s["id"])[0]
    assert e.status == "unsubscribed" and e.reply_class == "unsubscribe" and e.contact_id is None
    with SessionLocal() as db:
        assert db.scalar(select(ProspectExclusion.id).where(ProspectExclusion.value == "asha@stop.example"))
        assert db.scalar(select(CrmEvent.id).where(CrmEvent.kind == "prospect_replied")) is None


def test_auto_reply_is_not_a_reply_and_delays_the_next_step(oa):
    mb = connect(oa, warmup=False)
    s = sequence(oa, [mb["id"]])
    _, pid = add_prospect(oa, "Away", "asha@away.example")
    launch(oa, s["id"])
    enroll(oa, s["id"], person_ids=[pid])
    now = window_now(s["id"])
    run_tick(now)
    before = enrollments(s["id"])[0].next_send_at
    oa.mail.inbox.append(raw_reply("sales@acme.example", "asha@away.example", "Automatic reply: Quick question",
                                   "I'm out of the office until Monday.", in_reply_to=oa.mail.sent[0]["Message-ID"],
                                   Auto_Submitted="auto-replied"))
    with SessionLocal() as db:
        replies.poll_mailbox(db, mb["id"], now)
    e = enrollments(s["id"])[0]
    assert e.status == "active" and e.replied_at is None
    assert e.next_send_at >= max(before, now + timedelta(days=3)) - timedelta(seconds=1)
    with SessionLocal() as db:
        r = db.scalar(select(OutreachReply))
        assert r.kind == "auto_reply" and r.thread_id is None
        assert db.scalar(select(EmailThread.id)) is None


def test_reply_classification_rules():
    from app.services.outreach.ai import classify_rules

    assert classify_rules("Re: hi", "Yes, let's talk on Thursday") == "interested"
    assert classify_rules("Re: hi", "No thanks, not interested.") == "not_interested"
    assert classify_rules("unsubscribe", "") == "unsubscribe"
    assert classify_rules("Re: hi", "Please stop emailing me") == "unsubscribe"
    assert classify_rules("Re: hi", "I am on leave until the 20th") == "out_of_office"
    assert classify_rules("Re: hi", "Who is this?") == "other"


# ------------------------------------------------------------------ access


@pytest.mark.real_plans
def test_starter_tries_outreach_within_its_limits(oa, monkeypatch):
    from app.services.billing import plans
    from tests.conftest import make_pro

    monkeypatch.setitem(plans.PLANS[plans.STARTER], "limits",
                        {**plans.PLANS[plans.STARTER]["limits"], "outreach_emails_per_day": 3})
    meta = oa.get(f"{oa.o}/meta").json()
    assert meta["enabled"] is True and meta["plan_limits"]["mailboxes"] == 1
    assert meta["plan_limits"]["emails_left_today"] == 3 and meta["plan_limits"]["prospects_per_month"] == 100
    mb = connect(oa, warmup=False, daily_cap=50)
    r = oa.post(f"{oa.o}/mailboxes", json={**MAILBOX, "email": "two@acme.example"})
    assert r.status_code == 422 and r.json()["error"]["details"]["limit"] == "outreach_mailboxes"
    s1 = sequence(oa, [mb["id"]])
    s2 = sequence(oa, [mb["id"]], name="Second")
    launch(oa, s1["id"])
    r = oa.post(f"{oa.o}/sequences/{s2['id']}/launch", json={"acknowledge": True})
    assert r.status_code == 422 and r.json()["error"]["details"]["limit"] == "outreach_sequences"

    # 50 a day on Starter (3 here): the rest wait, whatever the mailbox allows.
    for i in range(5):
        add_prospect(oa, f"Clinic{i}", f"asha@clinic{i}.example")
    with SessionLocal() as db:
        cids = list(db.scalars(select(ProspectCompany.id).where(ProspectCompany.application_id == oa.app_id)))
    enroll(oa, s1["id"], company_ids=cids)
    now = window_now(s1["id"])
    sent = 0
    for k in range(8):
        sent += len(run_tick(now + timedelta(minutes=7 * k)))
    assert sent == 3 and oa.get(f"{oa.o}/meta").json()["plan_limits"]["emails_left_today"] == 0

    make_pro(oa.org["id"])
    assert oa.get(f"{oa.o}/meta").json()["plan_limits"] is None
    assert oa.post(f"{oa.o}/sequences/{s2['id']}/launch", json={"acknowledge": True}).status_code == 200
    assert oa.post(f"{oa.o}/mailboxes", json={**MAILBOX, "email": "two@acme.example"}).status_code == 201


def test_tenant_isolation(oa, api_factory):
    mb = connect(oa)
    s = sequence(oa, [mb["id"]])
    _, pid = add_prospect(oa, "Smile", "asha@smile.example")
    enroll(oa, s["id"], person_ids=[pid])
    eid = enrollments(s["id"])[0].id
    other = api_factory().register("mallory@example.com", "Mallory")
    other.org = other.create_org("Evil")
    other.app = other.create_app(other.org["id"])
    o = f"/apps/{other.app['id']}/outreach"
    assert other.get(f"{o}/mailboxes").json() == [] and other.get(f"{o}/sequences").json() == []
    assert other.get(f"{o}/sequences/{s['id']}").status_code == 404
    assert other.get(f"{o}/enrollments/{eid}").status_code == 404
    assert other.patch(f"{o}/mailboxes/{mb['id']}", json={"daily_cap": 5}).status_code == 404
    assert other.post(f"{o}/mailboxes/{mb['id']}/test").status_code == 404
    other_s = other.post(f"{o}/sequences", json={"name": "Mine"}).json()
    r = other.patch(f"{o}/sequences/{other_s['id']}", json={"mailbox_ids": [mb["id"]]})
    assert r.status_code == 422 and r.json()["error"]["code"] == "INVALID_MAILBOX"
    assert other.post(f"{o}/sequences/{other_s['id']}/enrollments", json={"person_ids": [pid]}).json()["added"] == 0
    # ...and their own app's URL can't reach ours.
    assert other.get(f"/apps/{oa.app_id}/outreach/mailboxes").status_code == 404


def test_erasing_a_prospect_removes_its_outreach(oa):
    mb = connect(oa)
    s = sequence(oa, [mb["id"]])
    _, pid = add_prospect(oa, "Erase", "asha@erase.example")
    enroll(oa, s["id"], person_ids=[pid])
    assert oa.post(f"/apps/{oa.app_id}/prospects/people/{pid}/erase", json={"suppress": True}).status_code == 204
    assert enrollments(s["id"]) == []


def test_write_with_ai_for_outreach_is_simulated_without_a_key(oa):
    r = oa.post(f"/apps/{oa.app_id}/ai-writing", json={"purpose": "outreach", "action": "draft",
                                                         "brief": "We fix leaking roofs before the monsoon"})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["simulated"] is True and d["charge"] is None and "{{first_name|there}}" in d["text"]
    assert not render.template_issues(d["subject"], d["text"])
