"""Client reports (docs/AGENCY_MODEL.md 6.3): settings per client workspace, the figures (only that workspace's), the
share link (works without a login, renew and revoke end older links), sending now and on schedule."""
import re
from datetime import timedelta

import pytest
from sqlalchemy import update

from app.core.config import settings
from app.core.database import SessionLocal
from app.models import Application, Contact
from app.models.agency import ClientReport
from app.services.agency import reports
from app.utils.time import utcnow
from tests.conftest import Api, mailbox, make_pro, token_from_last_email
from tests.test_agency import add_client, make_agency

pytestmark = pytest.mark.real_plans


@pytest.fixture(autouse=True)
def _agency_on(monkeypatch):
    monkeypatch.setattr(settings, "AGENCY_ENABLED", True)


def report_url(a, app_id: str) -> str:
    return f"/organizations/{a.org['id']}/agency/clients/{app_id}/report"


def _lead_last_period(a, app_id: str, email: str, frequency: str = "monthly") -> None:
    """A lead created inside the last full period (the period a report covers)."""
    r = a.post(f"/apps/{app_id}/contacts", json={"email": email, "first_name": "Lead", "source": "website"})
    assert r.status_code == 201, r.text
    start, _ = reports.last_period(frequency, utcnow().date())
    with SessionLocal() as db:
        db.execute(update(Contact).where(Contact.id == r.json()["id"])
                   .values(created_at=utcnow().replace(year=start.year, month=start.month, day=start.day, hour=12)))
        db.commit()


def _token(url: str) -> str:
    return url.rsplit("/r/", 1)[1]


def test_settings_figures_share_link_and_isolation(owner):
    make_agency(owner.org["id"])
    alpha = add_client(owner, "Alpha")
    beta = add_client(owner, "Beta")
    _lead_last_period(owner, alpha["id"], "a1@x.example")
    _lead_last_period(owner, alpha["id"], "a2@x.example")
    _lead_last_period(owner, beta["id"], "secret-beta-lead@x.example")

    d = owner.get(report_url(owner, alpha["id"])).json()
    assert d["exists"] is False and d["enabled"] is False and d["frequency"] == "monthly"
    assert d["preview"]["leads"]["total"] == 2 and d["share_url"] is None

    r = owner.put(report_url(owner, alpha["id"]), json={"enabled": True, "frequency": "monthly",
                                                       "sections": ["leads", "deals", "ad_spend", "nonsense"],
                                                       "ad_spend": "5000", "extra_emails": ["Boss@Alpha.example"]})
    assert r.status_code == 200, r.text
    s = r.json()
    assert s["sections"] == ["leads", "deals", "ad_spend"] and s["extra_emails"] == ["boss@alpha.example"]
    assert s["next_run_at"] and s["ad_spend"] == 5000

    # Recipients must be people with access to this workspace.
    bad = owner.put(report_url(owner, alpha["id"]), json={"recipient_user_ids": ["0" * 36]})
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "INVALID_RECIPIENT"
    assert owner.put(report_url(owner, alpha["id"]), json={"sections": []}).status_code == 422

    # Share link: readable without a login, with only Alpha's figures.
    s = owner.post(f"{report_url(owner, alpha['id'])}/share").json()
    url = s["share_url"]
    assert url and "/r/" in url
    anon = Api()
    page = anon.get(f"/public/reports/{_token(url)}")
    assert page.status_code == 200, page.text
    p = page.json()
    assert p["workspace"] == "Alpha" and p["leads"]["total"] == 2 and p["ad_spend"]["cost_per_lead"] == 2500
    assert "secret-beta-lead" not in page.text and "Beta" not in page.text
    assert "response" not in p  # a section left out of the report

    # A new link ends the old one; turning the link off ends every link.
    s2 = owner.post(f"{report_url(owner, alpha['id'])}/share").json()
    assert s2["share_url"] != url
    assert anon.get(f"/public/reports/{_token(url)}").status_code == 404
    assert anon.get(f"/public/reports/{_token(s2['share_url'])}").status_code == 200
    assert owner.delete(f"{report_url(owner, alpha['id'])}/share").json()["share_url"] is None
    assert anon.get(f"/public/reports/{_token(s2['share_url'])}").status_code == 404
    assert anon.get("/public/reports/not-a-token").status_code == 404

    # An expired link stops working.
    s3 = owner.post(f"{report_url(owner, alpha['id'])}/share").json()
    assert s3["share_url"] not in (url, s2["share_url"])  # a turned-off link never comes back
    assert anon.get(f"/public/reports/{_token(s2['share_url'])}").status_code == 404
    with SessionLocal() as db:
        db.execute(update(ClientReport).where(ClientReport.application_id == alpha["id"])
                   .values(share_expires_at=utcnow() - timedelta(minutes=1)))
        db.commit()
    assert anon.get(f"/public/reports/{_token(s3['share_url'])}").status_code == 404


def test_send_now_reaches_the_client_login_and_extra_emails(owner):
    make_agency(owner.org["id"])
    alpha = add_client(owner, "Alpha", client_contact_email="boss@alpha.example", invite=True)
    token = token_from_last_email("boss@alpha.example", "/invite")
    boss = Api().register("boss@alpha.example", "Alpha Boss", invitation_token=token)
    _lead_last_period(owner, alpha["id"], "a1@x.example")

    # Nothing to send before the report is set up.
    r = owner.post(f"{report_url(owner, alpha['id'])}/send")
    assert r.status_code == 422 and r.json()["error"]["code"] == "REPORT_NOT_SET_UP"

    d = owner.get(report_url(owner, alpha["id"])).json()
    client_ids = [p["id"] for p in d["people"] if p["client"]]
    assert len(client_ids) == 1 and d["recipient_user_ids"] == client_ids  # client logins by default
    owner.put(report_url(owner, alpha["id"]), json={"recipient_user_ids": client_ids,
                                                     "extra_emails": ["cfo@alpha.example"]})
    r = owner.post(f"{report_url(owner, alpha['id'])}/send")
    assert r.status_code == 200, r.text
    assert r.json()["sent_to"] == 2 and r.json()["share_url"] and r.json()["last_sent_at"]
    for to in ("boss@alpha.example", "cfo@alpha.example"):
        mail = mailbox(to)[-1]
        assert "Alpha" in mail["subject"] and "monthly report" in mail["subject"]
        assert re.search(r"/r/[0-9a-f]{40}", mail["text"]), mail["text"]
        assert "New leads: 1" in mail["text"]
    # The link in the email opens the report.
    link = re.search(r"/r/([0-9a-f]{40})", mailbox("cfo@alpha.example")[-1]["text"]).group(1)
    assert Api().get(f"/public/reports/{link}").json()["leads"]["total"] == 1

    # A client login can read the workspace's figures elsewhere but not the agency's report settings.
    assert boss.get(report_url(owner, alpha["id"])).status_code == 403
    assert boss.put(report_url(owner, alpha["id"]), json={"enabled": True}).status_code == 403
    assert boss.post(f"{report_url(owner, alpha['id'])}/share").status_code == 403


def test_reports_need_the_agency_plan(owner):
    make_pro(owner.org["id"])
    r = owner.get(report_url(owner, owner.app["id"]))
    assert r.status_code == 422 and r.json()["error"]["code"] == "PLAN_FEATURE"


def test_another_organizations_workspace_is_not_found(owner):
    make_agency(owner.org["id"])
    other = Api().register("other-agency@example.com", "Other Owner")
    other.org = other.create_org("Other Agency")
    make_agency(other.org["id"])
    theirs = add_client(other, "Theirs")
    assert owner.get(report_url(owner, theirs["id"])).status_code == 404
    assert owner.put(report_url(owner, theirs["id"]), json={"enabled": True}).status_code == 404


def test_send_due_sends_on_schedule_and_stops_for_deleted_workspaces(owner):
    make_agency(owner.org["id"])
    alpha = add_client(owner, "Alpha")
    beta = add_client(owner, "Beta")
    for c in (alpha, beta):
        owner.put(report_url(owner, c["id"]), json={"enabled": True, "frequency": "weekly",
                                                    "extra_emails": [f"{c['name'].lower()}@client.example"]})
    with SessionLocal() as db:
        db.execute(update(ClientReport).values(next_run_at=utcnow() - timedelta(minutes=5)))
        db.execute(update(Application).where(Application.id == beta["id"]).values(deleted_at=utcnow()))
        db.commit()
        assert reports.send_due(db) == 1
        a = db.query(ClientReport).filter_by(application_id=alpha["id"]).one()
        b = db.query(ClientReport).filter_by(application_id=beta["id"]).one()
        assert a.last_sent_at and a.next_run_at > utcnow() and a.share_token_hash
        assert b.enabled is False and b.next_run_at is None
        # Not due again until next week.
        assert reports.send_due(db) == 0
    assert "weekly report" in mailbox("alpha@client.example")[-1]["subject"]
    assert not mailbox("beta@client.example")


def test_periods():
    from datetime import date

    assert reports.last_period("weekly", date(2026, 12, 19)) == (date(2026, 12, 7), date(2026, 12, 13))
    assert reports.last_period("weekly", date(2026, 12, 14)) == (date(2026, 12, 7), date(2026, 12, 13))
    assert reports.last_period("monthly", date(2026, 12, 1)) == (date(2026, 11, 1), date(2026, 11, 30))
    assert reports.last_period("monthly", date(2027, 1, 15)) == (date(2026, 12, 1), date(2026, 12, 31))


def test_ai_calls_are_left_out_while_coming_soon(owner, monkeypatch):
    """AI calls are "coming soon" (VOICE_ENABLED off): no calls section in reports, no Calls column on the
    dashboard, and the Agency plan doesn't promise calls."""
    from app.services.billing import plans

    make_agency(owner.org["id"])
    alpha = add_client(owner, "Alpha")
    monkeypatch.setattr(settings, "VOICE_ENABLED", False)
    d = owner.get(report_url(owner, alpha["id"])).json()
    assert "calls" not in [s["key"] for s in d["all_sections"]] and "calls" not in d["sections"]
    assert "calls" not in d["preview"] and "calls" not in d["preview"]["sections"]
    assert owner.get(f"/organizations/{owner.org['id']}/agency/clients").json()["voice_enabled"] is False
    assert not any("calls" in f for f in plans.agency_plan({"clients": 10})["features"] if "dashboard" in f)

    monkeypatch.setattr(settings, "VOICE_ENABLED", True)
    d = owner.get(report_url(owner, alpha["id"])).json()
    assert "calls" in d["sections"] and "calls" in d["preview"]
    assert owner.get(f"/organizations/{owner.org['id']}/agency/clients").json()["voice_enabled"] is True
