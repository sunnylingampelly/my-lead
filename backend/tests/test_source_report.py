"""Lead source / UTM attribution report: new leads, won deals and won value by source or campaign, for a date
range; CSV export is Pro-only."""
import csv
import io
from datetime import timedelta

import pytest

from app.core.database import SessionLocal
from app.models import ChatBot, ChatVisitor, Contact, LeadForm, LeadFormSubmission
from app.utils.time import utcnow
from tests.conftest import invite_and_join, make_pro


@pytest.fixture
def a(owner):
    owner.app_id = owner.app["id"]
    owner.base = f"/apps/{owner.app_id}"
    owner.c = f"{owner.base}/crm"
    return owner


def _contact(a, first: str, **kw) -> str:
    r = a.post(f"{a.base}/contacts", json={"first_name": first, "email": f"{first.lower()}@example.com", **kw})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _won(a, contact_id: str | None, amount: int, **kw) -> str:
    r = a.post(f"{a.c}/deals", json={"title": "Deal", "amount": amount, "contact_id": contact_id, **kw})
    assert r.status_code == 201, r.text
    deal_id = r.json()["id"]
    assert a.post(f"{a.c}/deals/{deal_id}/close", json={"outcome": "won"}).status_code == 200
    return deal_id


def _setup(a):
    t = dict(organization_id=a.org["id"], application_id=a.app_id)
    google = [_contact(a, f"G{i}") for i in range(3)]
    fb = _contact(a, "Fb")
    formonly = _contact(a, "Formy")
    chatty = _contact(a, "Chatty")
    manual = _contact(a, "Manual")
    old = _contact(a, "Old")
    with SessionLocal() as db:
        form = LeadForm(public_id="pf-src", name="Contact us", draft={}, **t)
        bot = ChatBot(public_key="pk-src", name="Helper", **t)
        db.add_all([form, bot])
        db.flush()
        for i, cid in enumerate(google):
            db.add(LeadFormSubmission(form_id=form.id, client_id=f"g{i}", contact_id=cid, values={},
                                      utm={"utm_source": "Google", "utm_campaign": "diwali"}, **t))
        db.add(LeadFormSubmission(form_id=form.id, client_id="f", contact_id=fb, values={},
                                  utm={"utm_source": "facebook", "utm_campaign": "diwali"}, **t))
        db.add(LeadFormSubmission(form_id=form.id, client_id="x", contact_id=formonly, values={}, utm={}, **t))
        db.add(ChatVisitor(bot_id=bot.id, contact_id=chatty, attributes={}, pages=[],
                           utm={"utm_campaign": "launch"}, **t))
        db.get(Contact, old).created_at = utcnow() - timedelta(days=200)
        db.commit()
    return google, fb, formonly, chatty, manual, old


def test_lead_sources_by_source_and_campaign(a):
    google, fb, formonly, chatty, manual, old = _setup(a)
    _won(a, google[0], 1000)
    _won(a, google[1], 500)
    _won(a, old, 300)  # a lead from long ago, won now: counted as a win for its source, not as a new lead
    _won(a, None, 50, source="Referral")

    r = a.get(f"{a.c}/reports/lead-sources")
    assert r.status_code == 200, r.text
    data = r.json()
    rows = {row["key"]: row for row in data["rows"]}
    assert rows["google"]["kind"] == "utm" and rows["google"]["leads"] == 3
    assert rows["google"]["won_deals"] == 2 and float(rows["google"]["won_value"]) == 1500
    assert rows["facebook"]["leads"] == 1
    assert rows["Form: Contact us"]["leads"] == 1 and rows["Form: Contact us"]["kind"] == "channel"
    assert rows["Chatbot: Helper"]["leads"] == 1
    assert rows["Manual"]["leads"] == 1 and rows["Manual"]["won_deals"] == 1  # "old" is only won in the range
    assert float(rows["Manual"]["won_value"]) == 300
    assert rows["Referral"]["kind"] == "deal" and rows["Referral"]["leads"] == 0
    assert data["totals"]["leads"] == 7 and data["totals"]["won_deals"] == 4
    assert float(data["totals"]["won_value"]) == 1850
    assert rows["google"]["share"] == round(100 * 3 / 7, 1)
    assert data["currency"] == "INR"

    camp = {row["key"]: row for row in a.get(f"{a.c}/reports/lead-sources",
                                              params={"group_by": "campaign"}).json()["rows"]}
    assert camp["diwali"]["leads"] == 4 and camp["diwali"]["won_deals"] == 2
    assert camp["launch"]["leads"] == 1
    assert camp["(no campaign)"]["leads"] == 2 and camp["(no campaign)"]["won_deals"] == 2

    # A range that excludes today: nothing new.
    today = utcnow().date()
    past = a.get(f"{a.c}/reports/lead-sources", params={"start": str(today - timedelta(days=10)),
                                                         "end": str(today - timedelta(days=5))}).json()
    assert past["totals"]["leads"] == 0 and past["totals"]["won_deals"] == 0
    assert a.get(f"{a.c}/reports/lead-sources", params={"group_by": "medium"}).status_code == 422
    bad = a.get(f"{a.c}/reports/lead-sources", params={"start": str(today), "end": str(today - timedelta(days=1))})
    assert bad.status_code == 422


def test_lead_sources_isolated_and_permissioned(a, api_factory):
    _setup(a)
    other = api_factory().register("other@example.com", "Other")
    other.org = other.create_org("Other Co")
    other.app = other.create_app(other.org["id"])
    r = other.get(f"/apps/{other.app['id']}/crm/reports/lead-sources")
    assert r.status_code == 200 and r.json()["totals"]["leads"] == 0
    assert other.get(f"{a.c}/reports/lead-sources").status_code in (403, 404)
    viewer = invite_and_join(a, "viewer@example.com", "viewer", [a.app_id])
    assert viewer.get(f"{a.c}/reports/lead-sources").status_code == 200


def test_csv_export(a):
    google, *_ = _setup(a)
    _won(a, google[0], 1000)
    r = a.get(f"{a.c}/reports/lead-sources/export.csv")
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("text/csv")
    rows = list(csv.reader(io.StringIO(r.text)))
    assert rows[0] == ["source", "kind", "new_leads", "share_of_leads_pct", "won_deals", "won_value_INR"]
    google_row = next(x for x in rows if x[0] == "google")
    assert google_row[2] == "3" and google_row[4] == "1"
    assert rows[-1][0] == "total"


@pytest.mark.real_plans
def test_csv_export_is_pro_only_but_report_is_not(a):
    _setup(a)
    assert a.get(f"{a.c}/reports/lead-sources").status_code == 200
    r = a.get(f"{a.c}/reports/lead-sources/export.csv")
    assert r.status_code == 422 and r.json()["error"]["code"] == "PLAN_FEATURE"
    assert r.json()["error"]["details"]["feature"] == "analytics_export"
    make_pro(a.org["id"])
    assert a.get(f"{a.c}/reports/lead-sources/export.csv").status_code == 200
