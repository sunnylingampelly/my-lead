"""White label (docs/AGENCY_MODEL.md 6.4): the agency's brand profile and images, custom domains verified over DNS,
Caddy's certificate check, the brand served by host, and sign-up closed on an agency's domain."""
import pytest

from app.core import host_org
from app.core.config import settings
from app.core.database import SessionLocal
from app.services.agency import brand, domains
from tests.conftest import PASSWORD, Api, make_pro
from tests.test_agency import add_client, make_agency
from tests.test_outreach import mail  # noqa: F401 - the fake SMTP/IMAP fixture

pytestmark = pytest.mark.real_plans

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
SERVER_IP = "203.0.113.10"


@pytest.fixture(autouse=True)
def _agency_on(monkeypatch):
    monkeypatch.setattr(settings, "AGENCY_ENABLED", True)
    monkeypatch.setattr(settings, "AGENCY_DOMAIN_IPS", [SERVER_IP])
    host_org.clear()
    yield
    host_org.clear()


class FakeDns:
    """DNS records the tests control: {(name, type): [values]}; a value of DnsLookupError simulates an outage."""

    def __init__(self):
        self.records: dict[tuple[str, str], list[str]] = {}
        self.down = False

    def __call__(self, name: str, rtype: str) -> list[str]:
        if self.down:
            raise domains.DnsLookupError("timeout")
        return self.records.get((name, rtype), [])

    def point(self, d: dict, ip: str = SERVER_IP, txt: bool = True):
        self.records[(d["domain"], "A")] = [ip]
        if txt:
            self.records[(f"_leadorbit-verify.{d['domain']}", "TXT")] = [d["records"][1]["value"]]


@pytest.fixture
def dns(monkeypatch):
    fake = FakeDns()
    monkeypatch.setattr(domains, "_resolve", fake)
    return fake


def url(a, path: str) -> str:
    return f"/organizations/{a.org['id']}/agency/{path}"


def test_domain_names():
    assert domains.normalize("CRM.Agency.com") == "crm.agency.com"
    assert domains.normalize("https://crm.agency.com/login?x=1") == "crm.agency.com"
    assert domains.normalize("crm.agency.com.") == "crm.agency.com"
    assert domains.normalize("crm.bücher.de") == "crm.xn--bcher-kva.de"
    for bad in ("agency", "localhost", "10.0.0.1", "crm.leadorbit.si", "leadorbit.si", "x.domains.leadorbit.si",
                "-bad.agency.com", "crm..agency.com", "a" * 64 + ".com"):
        with pytest.raises(Exception) as e:
            domains.normalize(bad)
        assert getattr(e.value, "code", None) == "INVALID_DOMAIN", bad


def test_brand_settings_and_images(owner):
    make_pro(owner.org["id"])
    assert owner.get(url(owner, "brand")).json()["error"]["code"] == "PLAN_FEATURE"
    make_agency(owner.org["id"])

    b = owner.get(url(owner, "brand")).json()
    assert b["exists"] is False and b["name"] == "Acme Corp" and b["primary_color"] == "#4f46e5"
    r = owner.put(url(owner, "brand"), json={"name": "Growth Co", "primary_color": "#0EA5E9",
                                            "support_email": "Help@Growth.example",
                                            "support_url": "https://growth.example/help"})
    assert r.status_code == 200, r.text
    assert r.json()["primary_color"] == "#0ea5e9" and r.json()["support_email"] == "help@growth.example"
    assert owner.put(url(owner, "brand"), json={"primary_color": "blue"}).status_code == 422
    assert owner.put(url(owner, "brand"), json={"support_url": "javascript:alert(1)"}).status_code == 422
    assert owner.put(url(owner, "brand"), json={"name": " "}).status_code == 422

    r = owner.post(url(owner, "brand/images/logo"), files={"file": ("logo.svg", PNG, "image/svg+xml")})
    assert r.status_code == 200, r.text
    logo = r.json()["logo_url"]
    assert logo.startswith("/api/v1/public/brand/images/") and logo.endswith(".png")  # by content, not by name
    img = Api().client.get(logo)
    assert img.status_code == 200 and img.headers["content-type"] == "image/png" and img.content == PNG

    svg = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'
    r = owner.post(url(owner, "brand/images/logo"), files={"file": ("x.png", svg, "image/png")})
    assert r.status_code == 422 and r.json()["error"]["code"] == "UNSUPPORTED_FILE"
    ico = b"\x00\x00\x01\x00" + b"\x00" * 32
    assert owner.post(url(owner, "brand/images/logo"), files={"file": ("a.ico", ico)}).status_code == 422
    assert owner.post(url(owner, "brand/images/favicon"), files={"file": ("a.ico", ico)}).status_code == 200
    big = PNG + b"\x00" * (2 * 1024 * 1024)
    assert owner.post(url(owner, "brand/images/logo_dark"), files={"file": ("b.png", big)}).status_code == 422
    assert owner.delete(url(owner, "brand/images/favicon")).json()["favicon_url"] is None
    assert Api().client.get("/api/v1/public/brand/images/../../etc/passwd").status_code == 404

    # Client logins can't change the brand.
    alpha = add_client(owner, "Alpha", client_contact_email="boss@alpha.example", invite=True)
    from tests.conftest import token_from_last_email

    boss = Api().register("boss@alpha.example", "Boss", invitation_token=token_from_last_email("boss@alpha.example",
                                                                                               "/invite"))
    assert alpha and boss.put(url(owner, "brand"), json={"name": "Hacked"}).status_code == 403
    assert boss.post(url(owner, "domains"), json={"domain": "crm.evil.example"}).status_code == 403


def test_custom_domain_lifecycle(owner, dns):
    make_agency(owner.org["id"])
    owner.put(url(owner, "brand"), json={"name": "Growth Co", "primary_color": "#0ea5e9"})
    r = owner.post(url(owner, "domains"), json={"domain": "https://CRM.Growth.example/"})
    assert r.status_code == 201, r.text
    d = r.json()
    assert d["domain"] == "crm.growth.example" and d["status"] == "pending"
    assert d["records"][0] == {"type": "CNAME", "name": "crm.growth.example", "value": "domains.leadorbit.si"}
    assert d["records"][1]["name"] == "_leadorbit-verify.crm.growth.example"
    assert owner.post(url(owner, "domains"), json={"domain": "crm.growth.example"}).json()["id"] == d["id"]

    anon = Api()
    assert anon.get("/public/domains/allowed", params={"domain": "crm.growth.example"}).status_code == 404
    assert anon.get("/public/brand", headers={"host": "crm.growth.example"}).json() == {"white_label": False}

    # Pointed here but not proven: still pending, and no certificate.
    dns.point(d, txt=False)
    c = owner.post(url(owner, f"domains/{d['id']}/check")).json()
    assert c["status"] == "pending" and "TXT record" in c["error"]
    # Proven but pointing elsewhere.
    with SessionLocal() as db:  # skip the 10-second "check again" guard
        from app.models.agency import AgencyDomain

        db.get(AgencyDomain, d["id"]).last_checked_at = None
        db.commit()
    dns.point(d, ip="198.51.100.7")
    c = owner.post(url(owner, f"domains/{d['id']}/check")).json()
    assert c["status"] == "pending" and "points somewhere else" in c["error"]

    dns.point(d)
    with SessionLocal() as db:
        dom = db.get(AgencyDomain, d["id"])
        domains.check(db, dom)
        db.commit()
        assert dom.status == "active" and dom.error is None and dom.verified_at
    assert anon.get("/public/domains/allowed", params={"domain": "crm.growth.example"}).status_code == 200
    assert anon.get("/public/domains/allowed", params={"domain": "other.example"}).status_code == 404
    pb = anon.get("/public/brand", headers={"host": "crm.growth.example"}).json()
    assert pb["white_label"] is True and pb["name"] == "Growth Co" and pb["primary_color"] == "#0ea5e9"
    assert pb["sign_up"] is False
    assert owner.get(url(owner, "brand")).json()["app_url"] == "https://crm.growth.example"

    # Sign-up is closed on the agency's address, open on Lead Orbit's.
    r = anon.post("/auth/register", headers={"host": "crm.growth.example"},
                  json={"email": "walkin@x.example", "password": PASSWORD, "full_name": "Walk In"})
    assert r.status_code == 403 and r.json()["error"]["code"] == "SIGNUP_CLOSED"
    Api().register("walkin@x.example", "Walk In")

    # Another organization can't take the name.
    other = Api().register("other@example.com", "Other")
    other.org = other.create_org("Other Agency")
    make_agency(other.org["id"])
    r = other.post(f"/organizations/{other.org['id']}/agency/domains", json={"domain": "crm.growth.example"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "DOMAIN_TAKEN"
    assert other.post(f"/organizations/{other.org['id']}/agency/domains/{d['id']}/check").status_code == 404

    # A DNS outage changes nothing; records removed: failed, and no more certificates or brand.
    with SessionLocal() as db:
        dom = db.get(AgencyDomain, d["id"])
        dns.down = True
        domains.check(db, dom)
        assert dom.status == "active" and "couldn't reach" in dom.error
        dns.down = False
        dns.records.clear()
        domains.check(db, dom)
        db.commit()
        assert dom.status == "failed"
    assert anon.get("/public/domains/allowed", params={"domain": "crm.growth.example"}).status_code == 404
    assert anon.get("/public/brand", headers={"host": "crm.growth.example"}).json() == {"white_label": False}

    # Back again, then the agency leaves the Agency plan: the domain stops serving at once.
    dns.point(d)
    with SessionLocal() as db:
        domains.check(db, db.get(AgencyDomain, d["id"]))
        db.commit()
    assert anon.get("/public/domains/allowed", params={"domain": "crm.growth.example"}).status_code == 200
    make_pro(owner.org["id"])
    assert anon.get("/public/domains/allowed", params={"domain": "crm.growth.example"}).status_code == 404
    with SessionLocal() as db:
        assert brand.app_url(db, owner.org["id"]) == settings.FRONTEND_URL.rstrip("/")
        assert brand.brand_for(db, owner.org["id"]) is None


def test_domain_limit_and_removal(owner, dns):
    make_agency(owner.org["id"])
    ids = [owner.post(url(owner, "domains"), json={"domain": f"crm{i}.growth.example"}).json()["id"]
           for i in range(settings.AGENCY_MAX_DOMAINS)]
    r = owner.post(url(owner, "domains"), json={"domain": "extra.growth.example"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "TOO_MANY_DOMAINS"
    assert owner.delete(url(owner, f"domains/{ids[0]}")).status_code == 204
    assert owner.post(url(owner, "domains"), json={"domain": "extra.growth.example"}).status_code == 201
    listed = owner.get(url(owner, "domains")).json()
    assert len(listed["domains"]) == settings.AGENCY_MAX_DOMAINS and listed["target"] == "domains.leadorbit.si"


def test_recheck_due(owner, dns):
    make_agency(owner.org["id"])
    d = owner.post(url(owner, "domains"), json={"domain": "crm.growth.example"}).json()
    dns.point(d)
    with SessionLocal() as db:
        assert domains.recheck_due(db) == 1
        assert domains.recheck_due(db) == 0  # checked just now
    assert owner.get(url(owner, "domains")).json()["domains"][0]["status"] == "active"


def _live_domain(owner, dns, name: str = "crm.growth.example") -> dict:
    d = owner.post(url(owner, "domains"), json={"domain": name}).json()
    dns.point(d)
    with SessionLocal() as db:
        from app.models.agency import AgencyDomain

        domains.check(db, db.get(AgencyDomain, d["id"]))
        db.commit()
    return d


def test_agency_address_is_only_for_its_own_people(owner, dns):
    from tests.conftest import token_from_last_email

    make_agency(owner.org["id"])
    _live_domain(owner, dns)
    host = {"host": "crm.growth.example"}
    side = owner.create_org("Side Business")
    side_app = owner.create_app(side["id"], "Side App")

    # The owner signs in there and sees only the agency.
    me = Api()
    r = me.post("/auth/login", headers=host, json={"email": "owner@example.com", "password": PASSWORD})
    assert r.status_code == 200, r.text
    me.token = r.json()["access_token"]
    orgs = me.get("/organizations", headers=host).json()
    assert [o["id"] for o in orgs] == [owner.org["id"]]
    assert me.get(f"/organizations/{side['id']}", headers=host).status_code == 404
    assert me.get("/applications", headers=host, params={"organization_id": side["id"]}).status_code == 404
    assert me.get(f"/apps/{side_app['id']}/contacts", headers=host).status_code == 404
    assert me.get(f"/apps/{owner.app['id']}/contacts", headers=host).status_code == 200
    # On Lead Orbit's own address everything is there as usual.
    assert len(me.get("/organizations").json()) == 2
    assert me.get(f"/apps/{side_app['id']}/contacts").status_code == 200

    # Someone with a Lead Orbit account but nothing to do with the agency can't sign in there.
    stranger = Api().register("stranger@example.com", "Stranger")
    r = Api().post("/auth/login", headers=host, json={"email": "stranger@example.com", "password": PASSWORD})
    assert r.status_code == 403 and r.json()["error"]["code"] == "WRONG_ADDRESS"
    assert stranger.get("/users/me", headers=host).status_code == 403  # nor use a session from elsewhere there

    # An invited client makes an account there, and signs in there afterwards.
    add_client(owner, "Alpha", client_contact_email="boss@alpha.example", invite=True)
    token = token_from_last_email("boss@alpha.example", "/invite")
    r = Api().post("/auth/register", headers=host, json={"email": "boss@alpha.example", "password": PASSWORD,
                                                         "full_name": "Boss", "invitation_token": token})
    assert r.status_code == 201, r.text
    r = Api().post("/auth/login", headers=host, json={"email": "boss@alpha.example", "password": PASSWORD})
    assert r.status_code == 200, r.text
    # An existing account invited to the agency can sign in there to accept.
    r = owner.post(f"/organizations/{owner.org['id']}/invitations",
                   json={"email": "stranger@example.com", "role": "viewer", "application_ids": [owner.app["id"]]})
    assert r.status_code == 201, r.text
    assert Api().post("/auth/login", headers=host,
                      json={"email": "stranger@example.com", "password": PASSWORD}).status_code == 200


def test_emails_carry_the_agency_brand(owner, dns):
    from tests.conftest import mailbox

    make_agency(owner.org["id"])
    owner.put(url(owner, "brand"), json={"name": "Growth Co", "primary_color": "#0ea5e9",
                                        "support_email": "help@growth.example"})
    # Without a live domain the links still point at Lead Orbit's address, but the email is the agency's.
    add_client(owner, "Alpha", client_contact_email="boss@alpha.example", invite=True)
    m = mailbox("boss@alpha.example")[-1]
    assert m["from"].startswith("Growth Co <") and m["reply_to"] == "help@growth.example"
    assert "Lead Orbit" not in m["html"] and "Lead Orbit" not in m["text"]
    assert "#0ea5e9" in m["html"] and "#4f46e5" not in m["html"].lower()
    assert "help@growth.example" in m["html"]

    _live_domain(owner, dns)
    add_client(owner, "Beta", client_contact_email="boss@beta.example", invite=True)
    m = mailbox("boss@beta.example")[-1]
    assert "https://crm.growth.example/invite?token=" in m["text"]

    # A password reset asked for on the agency's address is the agency's too.
    r = Api().post("/auth/forgot-password", headers={"host": "crm.growth.example"},
                   json={"email": "owner@example.com"})
    assert r.status_code in (200, 202, 204), r.text
    m = mailbox("owner@example.com")[-1]
    assert m["from"].startswith("Growth Co <") and "Lead Orbit" not in m["html"]
    assert "https://crm.growth.example/reset-password?token=" in m["text"]


def test_emails_stay_lead_orbit_without_white_label(owner):
    from tests.conftest import mailbox

    make_pro(owner.org["id"])  # no Agency plan: a brand profile does nothing
    r = owner.post(f"/organizations/{owner.org['id']}/invitations",
                   json={"email": "new@example.com", "role": "viewer", "application_ids": [owner.app["id"]]})
    assert r.status_code == 201, r.text
    m = mailbox("new@example.com")[-1]
    assert "Lead Orbit" in m["html"] and not m["from"].startswith("Growth Co")


def test_google_sign_in_on_the_agency_address(owner, dns, monkeypatch):
    """The agency's address and Lead Orbit's are different sites, so each has its own browser cookie jar here."""
    from urllib.parse import parse_qs, urlparse

    from app.models import User
    from tests.test_google_login import CB, FakeGoogle, google_login, httpx

    monkeypatch.setattr(settings, "GOOGLE_OAUTH_CLIENT_ID", "g-client.apps.googleusercontent.com")
    monkeypatch.setattr(settings, "GOOGLE_OAUTH_CLIENT_SECRET", "g-secret")
    monkeypatch.setattr(settings, "GOOGLE_SIGN_IN_ENABLED", True)
    fake = FakeGoogle()
    monkeypatch.setattr(google_login, "transport", httpx.MockTransport(fake.handler))
    make_agency(owner.org["id"])
    _live_domain(owner, dns)
    host = {"host": "crm.growth.example"}

    def run(email: str, sub: str):
        fake.account = {"sub": sub, "email": email, "email_verified": True, "name": "Someone"}
        at_agency, at_lead_orbit = Api(), Api()
        r = at_agency.post("/auth/google/start", headers=host, json={"next": "/apps"})
        assert r.status_code == 200, r.text
        go = urlparse(r.json()["url"])
        assert go.path == "/api/v1/auth/google/go"
        r = at_lead_orbit.client.get(go.path + "?" + go.query, follow_redirects=False)
        assert r.status_code == 302 and r.headers["location"].startswith(google_login.AUTHORIZE)
        code, state = fake.authorize(r.headers["location"])
        cb = at_lead_orbit.client.get(CB, params={"code": code, "state": state}, follow_redirects=False)
        assert cb.status_code == 302
        return at_agency, cb.headers["location"]

    # A member signs in with Google and lands back on the agency's address, signed in there.
    agency_browser, loc = run("owner@example.com", "g-owner")
    assert loc.startswith("https://crm.growth.example/login?")
    ticket = parse_qs(urlparse(loc).fragment)["google"][0]
    # The ticket works only in the browser that started (no login CSRF with someone else's ticket).
    assert Api().post("/auth/google/finish", headers=host, json={"ticket": ticket}).status_code == 401
    r = agency_browser.post("/auth/google/finish", headers=host, json={"ticket": ticket})
    assert r.status_code == 200, r.text
    assert r.json()["user"]["email"] == "owner@example.com"

    # Someone with nothing to do with the agency gets no account and goes back with an error.
    _, loc = run("nobody@example.com", "g-nobody")
    assert loc.startswith("https://crm.growth.example/login?") and "google_error=wrong_address" in loc
    with SessionLocal() as db:
        from sqlalchemy import select

        assert db.scalar(select(User).where(User.email == "nobody@example.com")) is None

    # A forged hop to a host that isn't a live agency address goes nowhere.
    bad = google_login.jwt.encode({"typ": "google_go", "ah": "x", "rh": "evil.example", "exp": 9999999999},
                                  settings.SECRET_KEY, algorithm="HS256")
    r = Api().client.get("/api/v1/auth/google/go", params={"s": bad}, follow_redirects=False)
    assert r.status_code == 302 and "google_error=invalid_state" in r.headers["location"]
    assert r.headers["location"].startswith(settings.FRONTEND_URL.rstrip("/"))



def _hop(r, host: str = "crm.growth.example") -> str:
    """Lead Orbit's callback forwarded the browser to /finish on the agency's address: that path and query."""
    from urllib.parse import urlparse

    assert r.status_code == 302, r.text
    loc = r.headers["location"]
    assert loc.startswith(f"https://{host}/api/v1/integrations/") and "/finish?t=" in loc, loc
    assert r.headers["referrer-policy"] == "no-referrer"
    u = urlparse(loc)
    return f"{u.path}?{u.query}"


def test_calendar_connects_from_the_agency_address(owner, dns, monkeypatch):
    """Google sends the browser back to Lead Orbit's address, which doesn't hold the cookie set on the agency's:
    the callback forwards it to /finish there, which checks the cookie and lands the person back on the agency's
    address."""
    from urllib.parse import parse_qs, urlparse

    from tests.test_calendar_sync import CALLBACK, FakeGoogle, _conn, google, httpx

    fake = FakeGoogle()
    monkeypatch.setattr(google, "transport", httpx.MockTransport(fake))
    monkeypatch.setattr(settings, "GOOGLE_OAUTH_CLIENT_ID", "client-id.apps.googleusercontent.com")
    monkeypatch.setattr(settings, "GOOGLE_OAUTH_CLIENT_SECRET", "client-secret")
    make_agency(owner.org["id"])
    _live_domain(owner, dns)
    host = {"host": "crm.growth.example"}

    def begin() -> tuple[str, str]:
        r = owner.post("/users/me/calendar/google/connect", headers=host)
        assert r.status_code == 200, r.text
        url = r.json()["url"]
        code = fake.issue_code(url)
        state = parse_qs(urlparse(url).query)["state"][0]
        cb = Api().client.get(CALLBACK, params={"state": state, "code": code}, follow_redirects=False)
        hop = _hop(cb)
        assert code not in hop  # the one-time code travels encrypted
        return hop, code

    # The consent link forwarded to someone else: their browser has no cookie on the agency's address. Refused,
    # and the attempt is used up.
    hop, _ = begin()
    r = Api().client.get(hop, headers=host, follow_redirects=False)
    assert r.headers["location"] == "https://crm.growth.example/account?calendar=invalid_state#calendar"
    assert _conn(owner.user["id"]) is None

    # A ticket used anywhere but the agency's address goes nowhere.
    hop, _ = begin()
    r = owner.client.get(hop, follow_redirects=False)
    assert r.status_code == 302 and r.headers["location"] == settings.FRONTEND_URL.rstrip("/") + "/"
    assert _conn(owner.user["id"]) is None

    # The browser that started: connected, and back on the agency's address.
    hop, _ = begin()
    r = owner.client.get(hop, headers=host, follow_redirects=False)
    assert r.headers["location"] == "https://crm.growth.example/account?calendar=connected#calendar"
    assert _conn(owner.user["id"]).status == "connected"
    # A forged ticket is refused.
    r = owner.client.get(hop.split("?t=")[0] + "?t=forged", headers=host, follow_redirects=False)
    assert r.headers["location"] == "https://crm.growth.example/"


def test_a_flow_started_on_lead_orbit_finishes_there(owner, dns, monkeypatch):
    """No agency address in the state: Lead Orbit's callback finishes it as before, even for an agency."""
    from tests.test_calendar_sync import FakeGoogle, _callback, _start, google, httpx

    fake = FakeGoogle()
    monkeypatch.setattr(google, "transport", httpx.MockTransport(fake))
    monkeypatch.setattr(settings, "GOOGLE_OAUTH_CLIENT_ID", "client-id.apps.googleusercontent.com")
    monkeypatch.setattr(settings, "GOOGLE_OAUTH_CLIENT_SECRET", "client-secret")
    make_agency(owner.org["id"])
    _live_domain(owner, dns)
    url = _start(owner)
    assert _callback(owner.client, url, fake.issue_code(url)) == "connected"


def test_gmail_mailbox_connects_from_the_agency_address(owner, dns, mail, monkeypatch):  # noqa: F811
    from urllib.parse import parse_qs, urlparse

    from tests.test_outreach_oauth import G_CB, FakeProviders, httpx, oauth_api

    f = FakeProviders()
    monkeypatch.setattr(oauth_api, "transport", httpx.MockTransport(f))
    monkeypatch.setattr(settings, "GOOGLE_OAUTH_CLIENT_ID", "g-client.apps.googleusercontent.com")
    monkeypatch.setattr(settings, "GOOGLE_OAUTH_CLIENT_SECRET", "g-secret")
    make_agency(owner.org["id"])  # includes everything in Pro, cold outreach too
    _live_domain(owner, dns)
    host = {"host": "crm.growth.example"}
    o = f"/apps/{owner.app['id']}/outreach"
    r = owner.post(f"{o}/mailboxes/oauth/google/start", headers=host, json={})
    assert r.status_code == 200, r.text
    url = r.json()["url"]
    code = f.code("google", url, "sales@acme.example")
    state = parse_qs(urlparse(url).query)["state"][0]
    hop = _hop(Api().client.get(G_CB, params={"state": state, "code": code}, follow_redirects=False))
    r = owner.client.get(hop, headers=host, follow_redirects=False)
    loc = r.headers["location"]
    assert loc.startswith(f"https://crm.growth.example/apps/{owner.app['id']}/prospects?"), loc
    assert parse_qs(urlparse(loc).query)["mailbox_oauth"] == ["connected"]
    assert any(m["email"] == "sales@acme.example" for m in owner.get(f"{o}/mailboxes").json())


def test_meta_connections_return_to_the_agency_address(owner, dns, monkeypatch):
    """WhatsApp, Messenger & Instagram and Facebook lead ads started on the agency's address: Meta sends the browser
    to Lead Orbit's callback, which forwards it to /finish on the agency's address; another browser is refused, and
    the person who started lands back on the agency's address (here having cancelled at Meta)."""
    from urllib.parse import parse_qs, urlparse

    for k, v in {"META_APP_ID": "123", "META_APP_SECRET": "s", "META_CONFIG_ID": "cfg", "WHATSAPP_ENABLED": True,
                 "SOCIAL_DMS_ENABLED": True, "SOCIAL_DMS_MODE": "live", "LEAD_ADS_ENABLED": True,
                 "LEAD_ADS_MODE": "live"}.items():
        monkeypatch.setattr(settings, k, v)
    make_agency(owner.org["id"])
    _live_domain(owner, dns)
    host = {"host": "crm.growth.example"}
    base = f"/apps/{owner.app['id']}"
    src = owner.post(f"{base}/lead-sources", json={"name": "Facebook ads", "kind": "facebook"}).json()
    flows = [
        (f"{base}/whatsapp/connect", "/api/v1/integrations/whatsapp/callback",
         f"https://crm.growth.example{base}/whatsapp/setup?connect=cancelled"),
        (f"{base}/social/connect", "/api/v1/integrations/meta-social/callback",
         f"https://crm.growth.example{base}/chat/social?social=cancelled"),
        (f"{base}/lead-sources/{src['id']}/facebook/connect", "/api/v1/integrations/facebook-leads/callback",
         f"https://crm.growth.example{base}/lead-sources/{src['id']}?facebook=cancelled"),
    ]
    for start, callback, landed in flows:
        def begin(start=start, callback=callback) -> str:
            r = owner.post(start, headers=host)
            assert r.status_code == 200, r.text
            state = parse_qs(urlparse(r.json()["url"]).query)["state"][0]
            return _hop(Api().client.get(callback, params={"state": state, "error": "access_denied"},
                                         follow_redirects=False))

        # Another browser (no cookie on the agency's address) gets nowhere.
        r = Api().client.get(begin(), headers=host, follow_redirects=False)
        assert r.headers["location"].startswith("https://crm.growth.example/"), r.headers["location"]
        assert "=cancelled" not in r.headers["location"]
        # The browser that started lands back on the agency's address.
        r = owner.client.get(begin(), headers=host, follow_redirects=False)
        assert r.headers["location"] == landed, (start, r.headers["location"])

    # Started on Lead Orbit's own address: finished there, as before.
    r = owner.post(f"{base}/whatsapp/connect")
    state = parse_qs(urlparse(r.json()["url"]).query)["state"][0]
    r = owner.client.get("/api/v1/integrations/whatsapp/callback", params={"state": state, "error": "x"},
                         follow_redirects=False)
    assert r.headers["location"].startswith(settings.FRONTEND_URL.rstrip("/") + base), r.headers["location"]


def test_a_verified_domain_shows_live_once_the_server_serves_it(owner, dns, monkeypatch):
    """With Apache (AGENCY_DOMAIN_SERVING=sync) the server script sets a verified address up a few minutes later:
    the agency sees "Live" only once it has, and a domain that comes back after failing waits for it again."""
    import contextlib
    import io

    from app.cli import main as cli
    from app.models.agency import AgencyDomain

    def served_list() -> list[str]:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            assert cli(["agency-domains"]) == 0
        return buf.getvalue().split()

    def shown() -> dict:
        return owner.get(url(owner, "domains")).json()["domains"][0]

    make_agency(owner.org["id"])
    assert served_list() == []
    d = _live_domain(owner, dns)
    assert shown()["status"] == "active" and shown()["live"] is False
    assert served_list() == ["crm.growth.example"]
    assert cli(["agency-domains", "served", "crm.growth.example"]) == 0
    assert shown()["live"] is True
    assert cli(["agency-domains", "served", "nobody.example"]) == 1

    # DNS gone: failed, no longer to be served. Back again: verified, but not live until the server serves it.
    dns.records.clear()
    with SessionLocal() as db:
        domains.check(db, db.get(AgencyDomain, d["id"]))
        db.commit()
    assert shown()["status"] == "failed" and shown()["live"] is False and served_list() == []
    dns.point(d)
    with SessionLocal() as db:
        domains.check(db, db.get(AgencyDomain, d["id"]))
        db.commit()
    assert shown()["status"] == "active" and shown()["live"] is False
    assert cli(["agency-domains", "unserved", "crm.growth.example"]) == 0

    # With Caddy (certificates on the first visit) a verified domain is live at once.
    monkeypatch.setattr(settings, "AGENCY_DOMAIN_SERVING", "on_demand")
    assert shown()["live"] is True


def test_super_admin_sees_agencies_and_suspends_a_domain(owner, dns):
    from app.cli import main as cli

    make_agency(owner.org["id"])
    add_client(owner, "Alpha")
    d = _live_domain(owner, dns)
    admin = Api().register("root@example.com", "Root")
    assert owner.get("/admin/agencies").status_code == 403
    assert cli(["grant-admin", "root@example.com"]) == 0

    out = admin.get("/admin/agencies").json()
    row = next(a for a in out["agencies"] if a["id"] == owner.org["id"])
    assert row["clients"] == 1 and row["domains"][0]["status"] == "active" and out["totals"]["domains_active"] == 1
    host = {"host": "crm.growth.example"}
    assert Api().get("/public/brand", headers=host).json()["white_label"] is True

    r = admin.post(f"/admin/agency-domains/{d['id']}/suspend", json={"reason": "Phishing reports"})
    assert r.status_code == 200 and r.json()["status"] == "suspended"
    # Off at once: no brand, no certificate, and the agency can't remove and re-add it.
    assert Api().get("/public/brand", headers=host).json()["white_label"] is False
    assert Api().get("/public/domains/allowed", params={"domain": "crm.growth.example"}).status_code == 404
    assert owner.delete(url(owner, f"domains/{d['id']}")).json()["error"]["code"] == "DOMAIN_SUSPENDED"
    with SessionLocal() as db:
        from app.models.agency import AgencyDomain

        domains.check(db, db.get(AgencyDomain, d["id"]))  # the hourly recheck leaves it suspended
        db.commit()
    assert admin.get("/admin/agencies").json()["totals"]["domains_active"] == 0

    r = admin.post(f"/admin/agency-domains/{d['id']}/restore", json={"reason": "Resolved"})
    assert r.status_code == 200 and r.json()["status"] == "active"  # its records still point at us
    assert Api().get("/public/brand", headers=host).json()["white_label"] is True
