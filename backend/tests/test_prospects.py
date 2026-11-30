"""Prospecting: website reading, email patterns, safe fetching, the simulated pipeline end to end, live charging
from the wallet, DataForSEO parsing, do-not-contact and promotion into the CRM (no marketing consent)."""
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from app.core.config import settings
from app.core.database import SessionLocal
from app.models import Contact
from app.models.billing import WalletTransaction
from app.models.crm import Company
from app.models.prospects import ProspectCompany, ProspectPerson, ProspectRun
from app.services.billing import wallet as wl
from app.services.prospects import discovery, emails, engine
from app.services.prospects import extract as ex
from app.services.prospects.fetch import FetchError, check_url
from app.utils.time import utcnow


def balance(org_id: str) -> Decimal:
    with SessionLocal() as db:
        return wl.dec(wl.get_wallet(db, org_id).balance)


def set_balance(org_id: str, amount: str) -> None:
    with SessionLocal() as db:
        w = wl.get_wallet(db, org_id)
        wl.post(db, w, "adjustment", Decimal(amount) - wl.dec(w.balance), description="Test adjustment",
                idempotency_key=f"adj:{amount}:{w.balance}:{utcnow().timestamp()}")
        db.commit()


@pytest.fixture
def pa(owner):
    owner.app_id = owner.app["id"]
    owner.p = f"/apps/{owner.app_id}/prospects"
    return owner


SEARCH = {"name": "Pune dentists", "criteria": {"keywords": ["dentist"], "locations": [{"city": "Pune", "country": "IN"}],
                                                "titles": ["Founder"], "hiring": ["marketing"]}, "max_per_run": 5}


# ------------------------------------------------------------------ website reading

PAGE = """<html><head><title>Smile Dental | Home</title><meta name="description" content="Family dentistry in Pune.">
<script src="https://www.googletagmanager.com/gtag/js?id=G-1"></script><script>gtag('config','AW-998877665');</script>
<script type="application/ld+json">{"@type":"Organization","founder":{"@type":"Person","name":"Asha Rao"}}</script>
</head><body><a href="/our-team">Our Team</a><a href="https://boards.greenhouse.io/smiledental">Careers</a>
<a href="https://facebook.com/smile">fb</a><h3>Rahul Verma</h3><p>Managing Director</p>
<blockquote>Best clinic! Meet The Team</blockquote><p>Team Lead, Marketing</p>
<p>Write to hello [at] smiledental [dot] in or <span class="__cf_email__" data-cfemail="{cf}">x</span></p>
<p>noreply@smiledental.in, someone@gmail.com</p></body></html>"""


def _cf(email: str, key: int = 0x42) -> str:
    return f"{key:02x}" + "".join(f"{ord(ch) ^ key:02x}" for ch in email)


def test_website_reading_finds_people_emails_tech_ads_and_jobs():
    doc = ex.parse("https://smiledental.in/", PAGE.replace("{cf}", _cf("asha.rao@smiledental.in")))
    assert doc.title == "Smile Dental | Home" and doc.description == "Family dentistry in Pune."
    people = {p.full_name: p for p in ex.people(doc)}
    assert people["Asha Rao"].seniority == "owner"  # schema.org founder
    assert people["Rahul Verma"].title == "Managing Director" and people["Rahul Verma"].seniority == "owner"
    assert "Meet The Team" not in people and "Best Clinic" not in people
    found = ex.emails(doc, "smiledental.in")
    assert set(found) == {"hello@smiledental.in", "asha.rao@smiledental.in"}  # obfuscated + Cloudflare, no noreply
    codes = {c for c, _, _ in ex.fingerprints(doc)}
    assert {"google_analytics", "google_ads"} <= codes
    assert ex.job_boards(doc) == [("greenhouse", "smiledental")]
    assert ex.team_links(doc, "smiledental.in") == ["https://smiledental.in/our-team"]
    assert ex.ats_jobs("greenhouse", {"jobs": [{"title": "Marketing Manager"}]}) == ["Marketing Manager"]
    assert ex.is_junk_domain("facebook.com") and ex.is_junk_domain("justdial.com") and not ex.is_junk_domain("acme.in")
    assert ex.domain_of("https://www.Acme.co.in/about") == "acme.co.in" and ex.domain_of("not a url") is None


def test_email_patterns_one_candidate_and_no_ambiguous_guesses():
    assert emails.infer_pattern(["asha.rao@x.in"], [("Asha", "Rao")]) == "first.last"
    assert emails.infer_pattern(["arao@x.in"], [("Asha", "Rao")]) == "flast"
    assert emails.infer_pattern(["info@x.in"], [("Asha", "Rao")]) is None
    assert emails.local_for("first.last", "José", "Núñez") == "jose.nunez"
    assert emails.local_for("flast", "Asha", None) is None
    assert emails.simulated_verdict("asha.rao@x.example").status == "verified"


@pytest.mark.parametrize("url", ["http://127.0.0.1/", "http://localhost/", "http://10.0.0.5/", "http://169.254.169.254/",
                                 "file:///etc/passwd", "ftp://example.com/", "http://example.com:8080/"])
def test_fetch_refuses_private_and_odd_addresses(url):
    with pytest.raises(FetchError):
        check_url(url)


# ------------------------------------------------------------------ simulated pipeline

def test_simulated_search_finds_researches_scores_verifies_and_promotes(pa):
    meta = pa.get(f"{pa.p}/meta").json()
    assert meta["live"] is False and meta["default_source"] == "simulated" and meta["prices"]["company"] == 0
    before = balance(pa.org["id"])
    r = pa.post(f"{pa.p}/searches", json=SEARCH)
    assert r.status_code == 201, r.text
    sid = r.json()["id"]
    # The background run (synchronous under TestClient) found and researched companies.
    s = next(x for x in pa.get(f"{pa.p}/searches").json() if x["id"] == sid)
    assert s["companies_found"] == 5 and s["last_run"]["status"] == "done" and s["last_run"]["simulated"] is True
    page = pa.get(f"{pa.p}/companies", params={"search_id": sid}).json()
    assert page["total"] == 5
    top = page["items"][0]
    assert top["research_status"] == "done" and top["fit_score"] >= 50 and top["decision_maker"]["full_name"]
    assert [i["fit_score"] for i in page["items"]] == sorted((i["fit_score"] for i in page["items"]), reverse=True)
    detail = pa.get(f"{pa.p}/companies/{top['id']}").json()
    assert detail["people"] and detail["people"][0]["email"].endswith(top["domain"])
    assert any(sg["code"] in ("tech", "ads", "hiring", "careers_page", "booking") for sg in detail["signals"])
    # Auto-verify checked the best person's address (simulated: free).
    assert any(p["verifier"] == "simulated" for p in detail["people"])
    assert balance(pa.org["id"]) == before

    # Run again: no duplicates.
    assert pa.post(f"{pa.p}/searches/{sid}/run").status_code == 202
    assert pa.get(f"{pa.p}/companies", params={"search_id": sid}).json()["total"] == 8  # 8 simulated per query

    # Verify another person by hand.
    guess = next((p for c in pa.get(f"{pa.p}/companies").json()["items"]
                  for p in pa.get(f"{pa.p}/companies/{c['id']}").json()["people"]
                  if p["email"] and p["email_status"] == "guess"), None)
    if guess:
        assert pa.post(f"{pa.p}/people/{guess['id']}/verify").json()["email_status"] in ("verified", "risky", "invalid")

    # Promote: a CRM company and contacts, source Prospecting, with NO email consent.
    out = pa.post(f"{pa.p}/companies/{top['id']}/promote").json()
    assert out["crm_company_id"] and out["contacts_added"] >= 1
    with SessionLocal() as db:
        crm = db.get(Company, out["crm_company_id"])
        assert crm.domain == top["domain"]
        contacts = db.scalars(select(Contact).where(Contact.company_id == crm.id)).all()
        assert contacts and all(c.source == "Prospecting" and c.email_consent is False for c in contacts)
    assert pa.get(f"{pa.p}/companies/{top['id']}").json()["status"] == "promoted"
    assert pa.get(f"{pa.p}/meta").json()["counts"]["promoted"] == 1


def test_do_not_contact_excludes_now_and_in_future_runs(pa):
    sid = pa.post(f"{pa.p}/searches", json={**SEARCH, "run_now": False}).json()["id"]
    pa.post(f"{pa.p}/searches/{sid}/run")
    first = pa.get(f"{pa.p}/companies").json()["items"][0]
    r = pa.post(f"{pa.p}/companies/{first['id']}/exclude", json={"reason": "Existing customer"})
    assert r.json()["status"] == "excluded" and r.json()["fit_score"] == 0
    assert first["domain"] in [x["value"] for x in pa.get(f"{pa.p}/exclusions").json()]
    assert all(c["id"] != first["id"] for c in pa.get(f"{pa.p}/companies").json()["items"])
    assert pa.post(f"{pa.p}/companies/{first['id']}/promote").status_code == 422
    # A domain added up front is skipped by the next run.
    nxt = "harbor-dentist-pune.example"
    assert pa.post(f"{pa.p}/exclusions", json={"value": f"https://www.{nxt}/"}).json()["value"] == nxt
    assert pa.post(f"{pa.p}/exclusions", json={"value": "not valid"}).status_code == 422
    pa.patch(f"{pa.p}/searches/{sid}", json={"max_per_run": 50})
    pa.post(f"{pa.p}/searches/{sid}/run")
    domains = {c["domain"] for c in pa.get(f"{pa.p}/companies", params={"page_size": 100}).json()["items"]}
    assert nxt not in domains


def test_validation_and_tenant_isolation(pa):
    assert pa.post(f"{pa.p}/searches", json={**SEARCH, "criteria": {"keywords": [], "locations": []}}).status_code == 422
    sid = pa.post(f"{pa.p}/searches", json={**SEARCH, "run_now": False}).json()["id"]
    other = pa.create_app(pa.org["id"], "Second brand")
    assert pa.post(f"/apps/{other['id']}/prospects/searches/{sid}/run").status_code == 404
    assert pa.delete(f"{pa.p}/searches/{sid}").status_code == 204


# ------------------------------------------------------------------ live charging

def test_live_runs_charge_per_company_and_per_verification(pa, monkeypatch):
    monkeypatch.setattr(settings, "PROSPECTS_LIVE", True)
    monkeypatch.setattr(settings, "REOON_API_KEY", "test")
    sims = discovery._simulated("dentist", {"city": "Pune", "country": "IN"})[:3]
    monkeypatch.setattr(engine, "discover", lambda criteria, source, limit, skip: discovery.Batch(
        source="osm", simulated=False, queries=1, items=[s for s in sims if s.domain not in skip][:limit]))
    monkeypatch.setattr(emails, "verify", lambda email, host: emails.Verdict("verified", "reoon", 0.0012))
    org = pa.org["id"]
    set_balance(org, "100")
    r = pa.post(f"{pa.p}/searches", json={**SEARCH, "max_per_run": 3})
    assert r.status_code == 201, r.text
    with SessionLocal() as db:
        w = wl.get_wallet(db, org)
        company_price = engine.price(db, org, "company", w)
        verify_price = engine.price(db, org, "verification", w)
        n_companies = db.scalar(select(func.count()).select_from(ProspectCompany).where(
            ProspectCompany.application_id == pa.app_id))
        n_verified = db.scalar(select(func.count()).select_from(ProspectPerson).where(
            ProspectPerson.application_id == pa.app_id, ProspectPerson.verifier == "reoon"))
        txs = db.scalars(select(WalletTransaction).where(WalletTransaction.channel == "prospects")).all()
    assert n_companies == 3 and n_verified >= 1 and company_price > 0 and verify_price > 0
    assert balance(org) == Decimal("100") - company_price * 3 - verify_price * n_verified
    assert len(txs) == 3 + n_verified
    meta = pa.get(f"{pa.p}/meta").json()
    assert meta["live"] and meta["prices"]["verification"] > 0

    # Empty wallet: the run stops, nothing is added or charged, owners are told.
    set_balance(org, "0")
    sid = pa.post(f"{pa.p}/searches", json={**SEARCH, "name": "More", "run_now": False}).json()["id"]
    sims[:] = discovery._simulated("dentist", {"city": "Mumbai", "country": "IN"})[:2]
    pa.post(f"{pa.p}/searches/{sid}/run")
    with SessionLocal() as db:
        run = db.scalars(select(ProspectRun).where(ProspectRun.search_id == sid)).one()
        assert run.status == "no_credit" and run.new_companies == 0
    assert balance(org) == Decimal("0")


def test_dataforseo_results_are_parsed_and_junk_dropped(monkeypatch):
    monkeypatch.setattr(settings, "PROSPECTS_LIVE", True)
    monkeypatch.setattr(settings, "DATAFORSEO_LOGIN", "u")
    monkeypatch.setattr(settings, "DATAFORSEO_PASSWORD", "p")
    sent = {}

    class Resp:
        status_code = 200

        def raise_for_status(self):
            return None

        def json(self):
            return {"tasks": [{"status_code": 20000, "result": [{"items": [
                {"type": "maps_search", "title": "Acme Dental", "domain": "acmedental.in",
                 "url": "https://acmedental.in/", "phone": "+91 20 1234 5678", "address": "MG Road, Pune",
                 "address_info": {"city": "Pune", "country_code": "IN"}, "rating": {"value": 4.6, "votes_count": 88},
                 "category": "Dentist", "place_id": "abc"},
                {"type": "maps_search", "title": "Listing", "domain": "justdial.com", "url": "https://justdial.com/x"},
                {"type": "maps_search", "title": "No site"},
            ]}]}]}

    def post(url, json, timeout, auth):
        sent.update(url=url, body=json, auth=auth)
        return Resp()

    monkeypatch.setattr(discovery.httpx, "post", post)
    b = discovery.discover({"keywords": ["dentist"], "locations": [{"city": "Pune", "country": "IN"}]}, "auto", 10,
                           set())
    assert b.source == "dataforseo" and b.cost_usd > 0 and len(b.items) == 1
    f = b.items[0]
    assert (f.name, f.domain, f.city, f.country, f.rating, f.reviews) == ("Acme Dental", "acmedental.in", "Pune", "IN",
                                                                          4.6, 88)
    assert sent["body"][0]["keyword"] == "dentist in Pune, India" and sent["body"][0]["location_code"] == 2356
    assert "maps/live/advanced" in sent["url"] and sent["auth"] == ("u", "p")


def test_practitioners_with_degrees_and_founder_sentences():
    html = """<h3>Dr. Archana Dixit</h3><p>B.D.S.</p><p>With 20 years of experience, Dr. Archana Dixit has co-founded
    Dixit Dental Care.</p><h3>Dr. Meera Shah</h3><p>M.D.S.</p><p>Trained by Dr. Galip Gruel in veneers.</p>"""
    found = {p.full_name: p for p in ex.people(ex.parse("https://dixit.in/about", html), "Dixit Dental Care")}
    assert found["Archana Dixit"].seniority == "owner" and found["Archana Dixit"].title == "B.D.S"
    assert found["Meera Shah"].title == "M.D.S" and found["Meera Shah"].seniority != "owner"
    assert "Galip Gruel" not in found  # a trainer mentioned in a sentence is not on the team
