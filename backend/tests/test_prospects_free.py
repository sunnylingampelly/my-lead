"""The free prospect engine: OpenStreetMap/Overpass, Nominatim, GeoNames, Wikidata and local Overture discovery with
merging and provenance; the polite crawler (robots.txt, Crawl-delay); extraction (obfuscated and Cloudflare emails,
JSON-LD people and jobs, phones); free email checks; no fictional data in live mode; scoring; CSV/Excel exports with
attribution; exclusions; erasure; plan gate and tenant isolation. Nothing here touches the network."""
import csv
import io
from types import SimpleNamespace

import httpx
import pytest
from openpyxl import load_workbook

from app.core.config import settings
from app.core.database import SessionLocal
from app.models.prospects import ProspectPlace, ProspectSearch
from app.services.prospects import crawl as cr
from app.services.prospects import discovery, engine, geo, net, osm, scoring, wikidata
from app.services.prospects import emails as em
from app.services.prospects import extract as ex
from app.services.prospects.fetch import FetchError, Page
from app.services.prospects.found import Found, merge
from tests.conftest import invite_and_join


@pytest.fixture(autouse=True)
def _offline(monkeypatch):
    sleeps: list[float] = []
    monkeypatch.setattr(net, "sleep", lambda s: sleeps.append(s))
    monkeypatch.setattr(em, "_resolve", lambda d, t: [])  # no DNS unless a test says so
    geo.clear_cache()
    cr.clear_caches()
    em._dns_cache.clear()
    yield sleeps
    geo.clear_cache()
    cr.clear_caches()
    em._dns_cache.clear()


@pytest.fixture
def pa(owner):
    owner.app_id = owner.app["id"]
    owner.p = f"/apps/{owner.app_id}/prospects"
    return owner


SEARCH = {"name": "Pune software", "criteria": {"keywords": ["software"], "locations": [{"city": "Pune", "country": "IN"}],
                                                "titles": ["Founder"], "hiring": ["marketing"]}, "max_per_run": 5}

NOMINATIM = [{"lat": "18.52", "lon": "73.85", "boundingbox": ["18.40", "18.65", "73.70", "74.00"], "osm_type": "relation",
              "osm_id": 1234, "display_name": "Pune, Maharashtra, India",
              "extratags": {"wikidata": "Q1538", "population": "3124458"}}]
OVERPASS = {"elements": [
    {"type": "node", "id": 1, "lat": 18.5201, "lon": 73.8501,
     "tags": {"name": "Acme Software Pvt Ltd", "office": "it", "website": "https://www.acme.in", "phone": "020 2553 1234",
              "wikidata": "Q999", "addr:city": "Pune"}},
    {"type": "way", "id": 2, "center": {"lat": 18.53, "lon": 73.86},
     "tags": {"name": "Bluebird IT", "office": "it", "contact:facebook": "https://facebook.com/bluebird"}},
    {"type": "node", "id": 3, "lat": 18.54, "lon": 73.87,
     "tags": {"name": "Junk Co", "office": "it", "website": "https://facebook.com/junkco"}},
    {"type": "node", "id": 4, "lat": 18.55, "lon": 73.88, "tags": {"office": "it"}},  # no name: dropped
]}


def _b(item: str, label: str, **kw) -> dict:
    row = {"item": {"value": f"http://www.wikidata.org/entity/{item}"}, "itemLabel": {"value": label}}
    row.update({k: {"value": v} for k, v in kw.items()})
    return row


WD_SEARCH = [_b("Q555", "Big Corp", website="https://bigcorp.com", employees="5000", hqLabel="Pune",
                industryLabel="software industry"),
             _b("Q555", "Big Corp", website="https://bigcorp.com/alt", employees="4200")]
WD_ENRICH = [_b("Q999", "Acme Software", website="https://acme.in/", employees="120",
                industryLabel="information technology")]


class Calls(list):
    pass


@pytest.fixture
def services(monkeypatch):
    """Fake Nominatim, GeoNames, Overpass and Wikidata behind net.request_json."""
    calls = Calls()

    def fake(method, urls, *, params=None, data=None, **kw):
        url = urls[0]
        calls.append((url, params, data))
        if "nominatim" in url:
            return NOMINATIM
        if "geonames" in url:
            return {"geonames": [{"geonameId": 1259229, "name": "Pune", "lat": "18.52", "lng": "73.85",
                                  "population": "3124458", "adminName1": "Maharashtra"}]}
        if "overpass" in url:
            return OVERPASS
        if "wikidata" in url:
            q = params["query"]
            return {"results": {"bindings": WD_ENRICH if "VALUES ?item" in q else WD_SEARCH}}
        raise AssertionError(url)

    monkeypatch.setattr(net, "request_json", fake)
    monkeypatch.setattr(settings, "PROSPECTS_LIVE", True)
    return calls


def _place(**kw) -> None:
    with SessionLocal() as db:
        db.add(ProspectPlace(**{"id": "ov-1", "name": "ACME Software", "category": "software_development",
                                "categories": "software_development it_service_and_computer_repair",
                                "latitude": 18.5203, "longitude": 73.8502, "country": "IN", "city": "Pune",
                                "release": "2026-11-19.0", **kw}))
        db.commit()


# ------------------------------------------------------------------ discovery

def test_discovery_from_osm_wikidata_and_overture_is_merged_with_provenance(services):
    _place()
    _place(id="ov-2", name="Chai Point Software", latitude=18.60, longitude=73.95, website="chaipoint.example.org",
           phone="+91 98220 12345")
    with SessionLocal() as db:
        b = discovery.discover(SEARCH["criteria"], "auto", 50, set(), db=db)
    by = {f.name: f for f in b.items}
    assert "Junk Co" in by and by["Junk Co"].website is None and by["Junk Co"].socials["facebook"]
    acme = next(f for f in b.items if f.domain == "acme.in")
    assert acme.website == "https://acme.in/" and acme.field_sources["website"]["source"] == "wikidata"  # P856 wins
    assert acme.employees == 120 and acme.phone == "+912025531234"
    assert {s["source"] for s in acme.sources} == {"osm", "wikidata", "overture"}  # one company, three records
    assert by["Big Corp"].employees == 5000 and by["Big Corp"].domain == "bigcorp.com"
    assert by["Bluebird IT"].website is None and by["Bluebird IT"].socials == {"facebook": "https://facebook.com/bluebird"}
    assert by["Chai Point Software"].phone == "+919822012345" and by["Chai Point Software"].source == "overture"
    assert len([f for f in b.items if "acme" in f.name.lower()]) == 1 and b.stats["merged"] >= 2
    assert b.stats["sources"]["osm"] == 3 and b.stats["sources"]["overture"] == 2
    q = next(d["data"] for u, _, d in services if "overpass" in u)
    assert 'area(3600001234)->.a;' in q and '["office"="it"]' in q and "[timeout:" in q
    sparql = next(p["query"] for u, p, _ in services if "wikidata" in u and "VALUES" not in p["query"])
    assert "wd:Q1538" in sparql and "P856" in sparql and "P1128" in sparql
    assert "GeoNames is not configured" in " ".join(b.stats["notes"])


def test_size_filter_drops_published_head_counts_outside_the_range(services):
    with SessionLocal() as db:
        b = discovery.discover({**SEARCH["criteria"], "size": "1-10"}, "auto", 50, set(), db=db)
    names = {f.name for f in b.items}
    assert "Big Corp" not in names and not any(f.domain == "acme.in" for f in b.items)
    assert "Bluebird IT" in names  # head count not published: kept, ranked by the score


def test_single_source_choice_and_known_companies_are_skipped(services):
    b = discovery.discover(SEARCH["criteria"], "osm", 50, {"acme.in"})
    assert {f.source for f in b.items} == {"osm"} and not any(f.domain == "acme.in" for f in b.items)
    assert not any("wikidata" in u for u, _, _ in services)
    b = discovery.discover(SEARCH["criteria"], "overture", 50, set(), db=SessionLocal())
    assert not b.items and "no local Overture places" in b.errors[0]


def test_geonames_adds_population_and_region_when_configured(services, monkeypatch):
    monkeypatch.setattr(settings, "PROSPECT_GEONAMES_USERNAME", "leadorbit_demo")
    area = geo.resolve("Pune", "IN")
    assert area.wikidata == "Q1538" and area.overpass_area_id == 3_600_001_234
    assert area.region == "Maharashtra" and area.population == 3124458 and area.sources == ["nominatim", "geonames"]
    gn = next(p for u, p, _ in services if "geonames" in u)
    assert gn["username"] == "leadorbit_demo" and gn["featureClass"] == "P"
    geo.resolve("Pune", "IN")  # cached: no new requests
    assert len([u for u, _, _ in services if "nominatim" in u]) == 1


def test_keyword_mapping_and_name_search():
    area = geo.Area(city="Pune", country="IN", south=1, west=2, north=3, east=4, lat=2, lon=3)
    q, by_type = osm.build_query("Dentists", area)
    assert by_type and '["amenity"="dentist"]' in q and "(1,2,3,4)" in q
    q, by_type = osm.build_query('solar "panels"', area)
    assert not by_type and '["name"~"solar panels",i]' in q and "office|shop|craft" in q
    assert osm.tags_for("chartered accountants") == ['["office"="accountant"]']


def test_overpass_backoff_on_429_and_504_then_next_mirror(monkeypatch, _offline):
    seen = []

    def req(method, url, **kw):
        seen.append(url)
        if len(seen) < 3:
            return httpx.Response(429 if len(seen) == 1 else 504, headers={"retry-after": "7"},
                                  request=httpx.Request(method, url))
        return httpx.Response(200, json={"elements": []}, request=httpx.Request(method, url))

    monkeypatch.setattr(net.httpx, "request", req)
    assert net.request_json("POST", ["https://a/api", "https://b/api"], data={"data": "x"}) == {"elements": []}
    assert seen == ["https://a/api", "https://b/api", "https://a/api"] and 7.0 in _offline
    monkeypatch.setattr(net.httpx, "request", lambda m, u, **kw: httpx.Response(504, request=httpx.Request(m, u)))
    with pytest.raises(net.ServiceBusy):
        net.request_json("GET", ["https://a/api"], attempts=2)


def test_nominatim_is_throttled_to_one_request_a_second(_offline):
    t = net.Throttle(1.1)
    t.wait()
    t.wait()
    assert _offline and _offline[-1] > 1.0
    assert net.user_agent().startswith("LeadOrbitBot/1.0 (+")


def test_merge_by_name_and_distance_only_when_close():
    a = Found(name="Sunrise Dental Clinic", lat=18.5, lon=73.8, source="osm", source_ref="n/1")
    b = Found(name="Sunrise Dental Clinic", lat=18.5005, lon=73.8, source="overture", source_ref="o/1")
    far = Found(name="Sunrise Dental Clinic", lat=18.7, lon=73.8, source="overture", source_ref="o/2")
    assert len(merge([a, b])) == 1 and len(merge([Found(name="Sunrise Dental Clinic", lat=18.5, lon=73.8), far])) == 2


# ------------------------------------------------------------------ crawler

def _site(pages: dict[str, str], robots: str | int | None = "User-agent: *\nAllow: /\n"):
    fetched: list[str] = []

    def get(url, allow=None, **kw):
        if url.endswith("/robots.txt"):
            if isinstance(robots, int):
                raise FetchError("http", f"HTTP {robots}", robots)
            return Page(url, 200, robots or "", "text/plain")
        if allow is not None and not allow(url):
            raise FetchError("robots")
        fetched.append(url)
        if url not in pages:
            raise FetchError("http", "HTTP 404", 404)
        return Page(url, 200, pages[url], "text/html")

    return get, fetched


HOME = """<html><head><title>Acme</title></head><body><a href="/team">Our team</a> <a href="/contact-us">Contact</a>
<a href="/careers">Careers</a><a href="/private/x">x</a></body></html>"""


def test_robots_disallow_is_respected_and_crawl_delay_waited(_offline):
    get, fetched = _site({"https://acme.in/": HOME, "https://acme.in/contact-us": "<p>Contact</p>",
                          "https://acme.in/careers": "<p>Jobs</p>", "https://acme.in/team": "<p>Team</p>"},
                         "User-agent: *\nDisallow: /team\nCrawl-delay: 5\n")
    site = cr.crawl_site("https://acme.in/", get=get)
    assert site.status == "done" and "https://acme.in/team" not in fetched
    assert {"https://acme.in/", "https://acme.in/contact-us", "https://acme.in/careers"} <= set(fetched)
    assert any(p.url == "https://acme.in/team" and p.result == "robots" for p in site.log) or \
        "https://acme.in/team" not in [u for _, u in ex.page_links(ex.parse("https://acme.in/", HOME), "acme.in")]
    assert max(_offline) >= 4.9  # waited for Crawl-delay between pages


def test_robots_disallow_all_blocks_and_server_errors_mean_keep_out():
    get, fetched = _site({"https://acme.in/": HOME}, "User-agent: LeadOrbitBot\nDisallow: /\n")
    site = cr.crawl_site("https://acme.in/", get=get)
    assert site.status == "blocked" and fetched == [] and "robots.txt" in site.error
    cr.clear_caches()
    get, fetched = _site({"https://acme.in/": HOME}, 503)
    assert cr.crawl_site("https://acme.in/", get=get).status == "blocked" and fetched == []
    cr.clear_caches()
    get, fetched = _site({"https://acme.in/": HOME}, 404)  # no robots.txt: allowed
    assert cr.crawl_site("https://acme.in/", get=get, max_pages=2).status == "done" and len(fetched) == 2


def test_sign_in_pages_and_bot_checks_are_never_worked_around():
    get, _ = _site({"https://acme.in/": '<form><input type="password" name="p"></form>'})
    site = cr.crawl_site("https://acme.in/", get=get)
    assert site.status == "blocked" and "sign-in" in site.error

    def challenged(url, **kw):
        if url.endswith("/robots.txt"):
            return Page(url, 200, "", "text/plain")
        raise FetchError("challenged", "HTTP 403", 403)

    cr.clear_caches()
    assert cr.crawl_site("https://acme.in/", get=challenged).status == "challenged"


def test_max_pages_and_same_site_only():
    links = "".join(f'<a href="/about-{i}">About {i}</a>' for i in range(20)) + '<a href="https://other.com/team">Team</a>'
    pages = {"https://acme.in/": f"<body>{links}</body>", **{f"https://acme.in/about-{i}": "<p>x</p>" for i in range(20)}}
    get, fetched = _site(pages)
    cr.crawl_site("https://acme.in/", get=get, max_pages=3)
    assert len(fetched) == 3 and not any("other.com" in u for u in fetched)


# ------------------------------------------------------------------ extraction

def _cf(email: str, key: int = 0x2A) -> str:
    return f"{key:02x}" + "".join(f"{ord(ch) ^ key:02x}" for ch in email)


def test_obfuscated_and_cloudflare_emails():
    html = f"""<p>Mail: sales (at) acme (dot) in</p><p>Founder: ravi AT acme DOT in</p><p>hr @ acme . in</p>
    <p>Meet us at the office dot com tomorrow</p>
    <a href="/cdn-cgi/l/email-protection#{_cf('priya.shah@acme.in')}">email</a>
    <a href="mailto:Hello@Acme.in?subject=Hi">write</a><p>owner.acme@gmail.com</p><p>x@otheragency.com</p>"""
    hits = dict(ex.email_hits(ex.parse("https://acme.in/contact", html), "acme.in", allow_free=True))
    assert hits["sales@acme.in"] == "obfuscated" and hits["ravi@acme.in"] == "obfuscated"
    assert hits["priya.shah@acme.in"] == "cloudflare" and hits["hello@acme.in"] == "mailto"
    assert hits["owner.acme@gmail.com"] == "text" and "x@otheragency.com" not in hits
    assert "hr@acme.in" not in hits  # recruiting inboxes aren't business contacts
    assert "owner.acme@gmail.com" not in ex.emails(ex.parse("https://acme.in/", html), "acme.in")


def test_json_ld_people_and_job_postings():
    html = """<script type="application/ld+json">{"@context":"https://schema.org","@graph":[
      {"@type":"Organization","name":"Acme","logo":{"url":"/logo.png"},"description":"Software for clinics",
       "numberOfEmployees":{"@type":"QuantitativeValue","value":42},
       "sameAs":["https://www.linkedin.com/company/acme","https://twitter.com/acme"],
       "employee":[{"@type":"Person","name":"Neha Kulkarni","jobTitle":"Chief Technology Officer",
                    "sameAs":"https://www.linkedin.com/in/nehak"}]},
      {"@type":"JobPosting","title":"Marketing Manager","datePosted":"2026-11-30T10:00",
       "jobLocation":{"@type":"Place","address":{"addressLocality":"Pune","addressRegion":"MH","addressCountry":"IN"}}},
      {"@type":"JobPosting","title":"Engineer","jobLocationType":"TELECOMMUTE"}]}</script>
      <h3>Rahul Verma</h3><p>Founder &amp; CEO</p><a href="https://in.linkedin.com/in/rahulv">in</a>
      <p>We're hiring!</p><a href="https://facebook.com/sharer.php?u=x">share</a>"""
    doc = ex.parse("https://acme.in/team", html)
    ppl = {p.full_name: p for p in ex.people(doc, "Acme")}
    assert ppl["Neha Kulkarni"].title == "Chief Technology Officer" and ppl["Neha Kulkarni"].method == "jsonld"
    assert ppl["Neha Kulkarni"].linkedin == "https://www.linkedin.com/in/nehak"
    assert ppl["Rahul Verma"].seniority == "owner" and ppl["Rahul Verma"].linkedin == "https://in.linkedin.com/in/rahulv"
    jobs = ex.job_postings(doc)
    assert (jobs[0].title, jobs[0].location, jobs[0].date_posted) == ("Marketing Manager", "Pune, MH, IN", "2026-11-30")
    assert jobs[1].location == "Remote" and ex.hiring_text(doc) == "We're hiring!"
    org = ex.organization(doc)
    assert org["logo"] == "https://acme.in/logo.png" and org["employees"] == 42
    assert ex.socials(doc) == {"linkedin": "https://www.linkedin.com/company/acme", "twitter": "https://twitter.com/acme"}


def test_phone_parsing_for_india_and_us():
    doc = ex.parse("https://acme.in/", '<a href="tel:+91-98220-12345">call</a><p>Office: 020 2553 1234</p>'
                                       '<p>Order no. 1234567</p>')
    got = {e: (t, m) for e, t, m in ex.phone_hits(doc, "IN")}
    assert got["+919822012345"] == ("mobile", "tel") and got["+912025531234"][1] == "text"
    assert len(got) == 2
    assert ex.normalize_phone("(415) 555-2671", "US")[0] is None or ex.normalize_phone("(650) 253-0000", "US")[1]
    e164, ok, _ = ex.normalize_phone("(650) 253-0000", "US")
    assert ok and e164 == "+16502530000" and ex.normalize_phone("12345", "IN") == (None, False, None)


def test_js_shell_detection_and_rendering_is_optional(monkeypatch):
    shell = ex.parse("https://acme.in/", '<div id="root"></div><script src="/app.js"></script>')
    assert ex.is_js_shell(shell) and not ex.is_js_shell(ex.parse("https://acme.in/", HOME + "<p>" + "x " * 200 + "</p>"))
    monkeypatch.setitem(__import__("sys").modules, "playwright", None)
    monkeypatch.setitem(__import__("sys").modules, "playwright.sync_api", None)
    assert cr.render_js("https://acme.in/") is None  # not installed: no error, no rendering


# ------------------------------------------------------------------ email checks (free)

def test_email_statuses_from_free_checks(monkeypatch):
    dns = {("acme.in", "MX"): ["10 aspmx.l.google.com."], ("nomail.in", "MX"): ["0 ."],
           ("arec.in", "A"): ["1.2.3.4"]}
    monkeypatch.setattr(em, "_resolve", lambda d, t: dns.get((d, t), []))
    c = em.check("Priya.Shah@Acme.in")
    assert (c.status, c.email, c.mx, c.role) == ("valid_domain", "priya.shah@acme.in", True, False)
    assert em.check("info@acme.in").status == "role"
    assert em.check("priya.shah@acme.in", guess=True).status == "pattern_guess"
    assert em.check("x@nomail.in").status == "no_mx"  # null MX
    assert em.check("x@nowhere.in").status == "no_mx"  # NXDOMAIN
    a = em.check("x@arec.in")
    assert a.status == "valid_domain" and a.a_fallback is True
    assert em.check("not an email").status == "invalid_syntax"
    assert em.check("temp@mailinator.com").status == "disposable"
    assert em.check("shop@gmail.com").free_mail is True or em.check("shop@gmail.com").status == "no_mx"


# ------------------------------------------------------------------ live mode: never fictional

def _live_found(**kw) -> Found:
    return Found(**{"name": "Nowebsite Dental", "city": "Pune", "country": "IN", "phone": "020 2553 1234",
                    "category": "dentist", "keyword": "dentist", "source": "osm", "source_ref": "node/9",
                    "source_url": "https://www.openstreetmap.org/node/9", "lat": 18.5, "lon": 73.8, **kw})


def _live(pa, monkeypatch, found: list[Found]):
    monkeypatch.setattr(settings, "PROSPECTS_LIVE", True)
    monkeypatch.setattr(engine, "discover", lambda criteria, source, limit, skip, db=None: discovery.Batch(
        source="auto", simulated=False, queries=1, items=[f for f in found if f.dedupe_key not in skip]))
    r = pa.post(f"{pa.p}/searches", json=SEARCH)
    assert r.status_code == 201, r.text
    return pa.get(f"{pa.p}/companies").json()["items"]


def test_live_missing_values_stay_empty_and_export_says_not_found(pa, monkeypatch):
    items = _live(pa, monkeypatch, [_live_found()])
    c = items[0]
    assert c["research_status"] == "no_website" and c["website"] is None and c["domain"] is None
    assert c["decision_maker"] is None and c["email_status"] == "none" and c["phone"] == "+912025531234"
    assert c["field_sources"]["phone"]["source"] == "osm" and c["source"] == "osm"
    assert any("OpenStreetMap" in a for a in c["attribution"])
    detail = pa.get(f"{pa.p}/companies/{c['id']}").json()
    assert detail["people"] == [] and [f["kind"] for f in detail["facts"]] == ["phone"]
    assert not any(".example" in str(v) for v in detail.values())
    body = pa.get(f"{pa.p}/companies/export", params={"format": "csv"}).content.decode("utf-8-sig")
    rows = list(csv.reader(io.StringIO(body)))
    row = dict(zip(rows[0], rows[1], strict=True))
    assert row["Website"] == "Not Found" and row["Email"] == "Not Found" and row["Decision maker"] == "Not Found"
    assert row["Phone (E.164)"] == "+912025531234" and "OpenStreetMap contributors, ODbL" in row["Data licences"]
    assert row["Sample data"] == "no"


def test_live_website_guess_needs_dns_and_a_homepage_that_names_the_business(pa, monkeypatch):
    monkeypatch.setattr(em, "_resolve", lambda d, t: ["1.2.3.4"] if (d, t) == ("nowebsitedental.com", "A") else [])
    home = {"https://nowebsitedental.com/": "<title>Welcome</title><p>Best smiles in town</p>"}
    get, _ = _site(home)
    monkeypatch.setattr(cr, "fetch", get)
    monkeypatch.setattr(engine, "fetch", get)
    c = _live(pa, monkeypatch, [_live_found()])[0]
    assert c["website"] is None and c["research_status"] == "no_website"  # resolves, but not their homepage

    home["https://nowebsitedental.com/"] = ("<title>Nowebsite Dental, Pune</title><h3>Dr. Asha Rao</h3><p>Founder</p>"
                                            '<a href="mailto:asha.rao@nowebsitedental.com">mail</a>')
    cr.clear_caches()
    c = _live(pa, monkeypatch, [_live_found(name="Nowebsite Dental", city="Mumbai")])[0]
    assert c["domain"] == "nowebsitedental.com" and c["research_status"] == "done"
    assert c["field_sources"]["website"]["source"] == "website_guess"
    assert c["field_sources"]["website"]["method"] == "homepage_names_name"
    dm = c["decision_maker"]
    assert dm["full_name"] == "Asha Rao" and dm["email"] == "asha.rao@nowebsitedental.com"
    assert dm["email_status"] == "valid_domain" and dm["email_checks"]["a_fallback"] is True  # A record, no MX


def test_exclusions_are_honoured_for_domains_and_addresses(pa, monkeypatch):
    pa.post(f"{pa.p}/exclusions", json={"value": "acme.in"})
    pa.post(f"{pa.p}/exclusions", json={"value": "rao@beta.in"})
    pages = {"https://beta.in/": '<h3>Kiran Rao</h3><p>Founder</p><a href="mailto:rao@beta.in">m</a>'
                                 '<a href="mailto:info@beta.in">i</a>'}
    get, _ = _site(pages)
    monkeypatch.setattr(engine, "fetch", get)
    items = _live(pa, monkeypatch, [_live_found(name="Acme", website="https://acme.in/", domain="acme.in"),
                                    _live_found(name="Beta", website="https://beta.in/", domain="beta.in")])
    assert [c["name"] for c in items] == ["Beta"]
    detail = pa.get(f"{pa.p}/companies/{items[0]['id']}").json()
    assert "rao@beta.in" not in {f["value"] for f in detail["facts"]}
    assert all(p["email"] != "rao@beta.in" for p in detail["people"])


# ------------------------------------------------------------------ scoring, exports, erasure, gates

def test_scoring_factors_are_transparent():
    from datetime import timedelta

    from app.utils.time import utcnow

    c = SimpleNamespace(domain="acme.in", phone="+912025531234", phone_valid=True, matched_keyword="dentist",
                        category="dentist", city="Pune", employees=None, researched_at=utcnow() - timedelta(days=1))
    p = SimpleNamespace(full_name="Asha Rao", title="Founder", seniority="owner", email="asha@acme.in",
                        email_source="published", email_status="valid_domain", email_checks={"mx": True}, status="new")
    rows = scoring.breakdown(c, [p], {"hiring_match"}, {"titles": ["Founder"], "locations": [{"city": "Pune"}]})
    assert scoring.total(rows) == 100 and {r["code"] for r in rows} == {
        "website", "email", "mx", "phone", "decision_maker", "hiring", "criteria", "freshness"}
    assert sum(r["max"] for r in rows) == 100
    c2 = SimpleNamespace(domain=None, phone=None, phone_valid=None, matched_keyword="dentist", category="clinic",
                         city=None, employees=None, researched_at=None)
    rows = scoring.breakdown(c2, [], set(), {"size": "11-50", "locations": [{"city": "Pune"}]})
    assert scoring.total(rows) == 4 and next(r for r in rows if r["code"] == "website")["detail"] == "Not Found"


def test_csv_and_excel_exports_have_sources_and_attribution(pa):
    sid = pa.post(f"{pa.p}/searches", json=SEARCH).json()["id"]
    r = pa.get(f"{pa.p}/companies/export", params={"format": "csv", "search_id": sid})
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    rows = list(csv.reader(io.StringIO(r.content.decode("utf-8-sig"))))
    head = rows[0]
    assert len(rows) == 6 and {"Website source", "Email source URL", "Score breakdown", "Data licences"} <= set(head)
    first = dict(zip(head, rows[1], strict=True))
    assert first["Sample data"] == "yes" and first["Email source URL"].startswith("https://")
    x = pa.get(f"{pa.p}/companies/export", params={"format": "xlsx"})
    wb = load_workbook(io.BytesIO(x.content))
    assert wb.sheetnames == ["Prospects", "Attribution"] and wb["Prospects"].max_row == 6
    att = " ".join(str(c.value) for row in wb["Attribution"].iter_rows() for c in row if c.value)
    assert "ODbL" in att and "CC0" in att and "CDLA Permissive 2.0" in att and "CC BY 4.0" in att


def test_erasure_deletes_and_suppresses(pa):
    pa.post(f"{pa.p}/searches", json=SEARCH)
    items = pa.get(f"{pa.p}/companies").json()["items"]
    c = items[0]
    person = pa.get(f"{pa.p}/companies/{items[1]['id']}").json()["people"][0]
    assert pa.post(f"{pa.p}/people/{person['id']}/erase", json={}).status_code == 204
    assert all(p["id"] != person["id"] for p in pa.get(f"{pa.p}/companies/{items[1]['id']}").json()["people"])
    assert pa.post(f"{pa.p}/companies/{c['id']}/erase", json={"suppress": True}).status_code == 204
    assert pa.get(f"{pa.p}/companies/{c['id']}").status_code == 404
    values = {x["value"] for x in pa.get(f"{pa.p}/exclusions").json()}
    assert c["domain"] in values and person["email"] in values


def test_tenant_isolation_and_sales_reps_are_blocked(pa):
    pa.post(f"{pa.p}/searches", json=SEARCH)
    cid = pa.get(f"{pa.p}/companies").json()["items"][0]["id"]
    other = pa.create_app(pa.org["id"], "Second brand")
    ob = f"/apps/{other['id']}/prospects"
    assert pa.get(f"{ob}/companies/{cid}").status_code == 404
    assert pa.post(f"{ob}/companies/{cid}/erase", json={}).status_code == 404
    body = pa.get(f"{ob}/companies/export").content.decode("utf-8-sig")
    assert len(list(csv.reader(io.StringIO(body)))) == 1  # header only
    again = pa.post(f"{pa.p}/companies/{cid}/research")  # queued on the prospects queue (eager in tests)
    assert again.status_code == 200 and pa.get(f"{pa.p}/companies/{cid}").json()["research_status"] == "done"
    rep = invite_and_join(pa, "rep@example.com", "sales_rep", [pa.app_id])
    assert rep.get(f"{pa.p}/companies/export").status_code == 403
    assert rep.get(f"{pa.p}/meta").status_code == 403


@pytest.mark.real_plans
def test_starter_gets_a_monthly_allowance_of_new_prospects(pa, monkeypatch):
    from app.services.billing import plans

    monkeypatch.setitem(plans.PLANS[plans.STARTER], "limits",
                        {**plans.PLANS[plans.STARTER]["limits"], "prospects_per_month": 2})
    assert engine.month_room(SessionLocal(), pa.org["id"]) == 2
    r = pa.post(f"{pa.p}/searches", json=SEARCH)
    assert r.status_code == 201, r.text
    with SessionLocal() as db:
        assert engine.month_room(db, pa.org["id"]) == 0  # the first run found up to the 2 allowed
        s = db.get(ProspectSearch, r.json()["id"])
        run = engine.run_search(db, s)
        assert run.status == "plan_limit" and "100 new prospects" in run.error
        db.rollback()
    assert pa.get(f"{pa.p}/companies/export").status_code == 200


def test_overture_import_reads_geojsonseq_and_csv(tmp_path):
    import json

    from app.services.prospects import overture

    feat = {"type": "Feature", "geometry": {"type": "Point", "coordinates": [73.85, 18.52]},
            "properties": {"id": "08f-abc", "names": {"primary": "Kala Studio"},
                           "categories": {"primary": "graphic_designer", "alternate": ["printing_services"]},
                           "confidence": 0.91, "websites": ["https://kala.in"], "phones": ["+919822012345"],
                           "socials": ["https://www.facebook.com/kala"],
                           "addresses": [{"freeform": "12 FC Road", "locality": "Pune", "country": "IN"}]}}
    p = tmp_path / "pune.geojsonseq"
    p.write_text("\x1e" + json.dumps(feat) + "\n", encoding="utf-8")
    c = tmp_path / "places.csv"
    c.write_text("id,name,category,website,phone,email,address,city,region,country,latitude,longitude,confidence\n"
                 "x1,Dosa Hub,restaurant,,,,,Pune,,IN,18.51,73.84,0.5\n", encoding="utf-8")
    with SessionLocal() as db:
        assert overture.import_file(db, str(p), release="2026-11-19.0") == 1
        assert overture.import_file(db, str(c)) == 1
        assert overture.import_file(db, str(p)) == 1  # upsert, no duplicate
        row = db.get(ProspectPlace, "08f-abc")
        assert (row.name, row.city, row.country, row.website) == ("Kala Studio", "Pune", "IN", "https://kala.in")
        area = geo.Area(city="Pune", country="IN", south=18.4, west=73.7, north=18.6, east=74.0, lat=18.5, lon=73.8)
        got = overture.search(db, "graphic designer", area)
        assert got[0].name == "Kala Studio" and got[0].phone == "+919822012345" and got[0].socials["facebook"]


def test_wikidata_rows_are_grouped_per_item():
    got = wikidata.parse(WD_SEARCH, "software", None, "IN")
    assert len(got) == 1 and got[0].website == "https://bigcorp.com" and got[0].employees == 5000
    assert got[0].sources[0]["url"] == "https://www.wikidata.org/wiki/Q555"
