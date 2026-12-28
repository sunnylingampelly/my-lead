"""Domains bought inside Lead Orbit (Namecheap), all offline: search and prices, buying from the wallet with saved
owner details, the DNS editor and one-click set-ups, reminders and auto-renew, unclear answers settled without
losing money, and the requests sent to Namecheap."""
from datetime import timedelta
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import select

from app.core.config import settings
from app.core.database import SessionLocal
from app.core.errors import ValidationFailed
from app.models.domains import Domain
from app.models.notification import Notification
from app.providers.domains import namecheap
from app.services.billing import wallet as wl
from app.services.domains import catalog, dns, service
from app.utils.time import utcnow
from tests.test_voice_ai import balance, set_balance

OWNER = {"first_name": "Asha", "last_name": "Rao", "organization": "Acme Solar", "email": "asha@example.com",
         "phone": "+91 98765 43210", "address1": "12 MG Road", "city": "Bengaluru", "state": "Karnataka",
         "postal_code": "560001", "country": "in"}


@pytest.fixture
def ws(owner):
    r = owner.post("/applications", json={"organization_id": owner.org["id"], "name": "Domains WS",
                                           "default_country": "IN", "timezone": "Asia/Kolkata"})
    owner.app_id = r.json()["id"]
    owner.d = f"/apps/{owner.app_id}/domains"
    return owner


def _buy(a, name: str, **kw):
    return a.post(a.d, json={"domain": name, "contact": OWNER, **kw})


def _funded(a, amount: str = "100000") -> None:
    set_balance(a.org["id"], amount)


def _notes(type_: str) -> list[Notification]:
    with SessionLocal() as db:
        return list(db.scalars(select(Notification).where(Notification.type == type_)
                               .order_by(Notification.created_at, Notification.id)))


# ------------------------------------------------------------------ search and buying


def test_search_puts_the_name_typed_first_with_prices(ws):
    a = ws
    s = a.get(f"{a.d}/status").json()
    assert s["available"] and s["simulated"] and s["contact"] is None
    r = a.get(f"{a.d}/search", params={"q": "https://www.Acme Rooftops.co.in/"}).json()
    assert r["query"] == "acmerooftops" and r["exact"]["domain"] == "acmerooftops.co.in"
    assert r["exact"]["available"] and r["exact"]["total"] > 0 and r["exact"]["renew_price"] > 0
    assert r["exact"]["privacy"] is False  # .co.in has no WHOIS privacy
    assert [x["tld"] for x in r["suggestions"]][:2] == ["com", "in"]
    ai = next(x for x in r["suggestions"] if x["tld"] == "ai")
    assert ai["min_years"] == 2
    taken = a.get(f"{a.d}/search", params={"q": "google"}).json()
    assert taken["exact"]["available"] is False and "google.in" in taken["taken"] + [taken["exact"]["domain"]]
    assert a.get(f"{a.d}/search", params={"q": "!!!"}).json()["error"]["code"] == "INVALID_DOMAIN"


def test_buying_charges_the_wallet_and_saves_the_owner(ws):
    a = ws
    # Owner details are needed the first time.
    r = a.post(a.d, json={"domain": "acmesolar.in"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "CONTACT_REQUIRED"
    bad = {**OWNER, "phone": "98765"}
    assert _buy(a, "acmesolar.in", contact=bad).json()["error"]["code"] in ("CONTACT_INCOMPLETE", "VALIDATION_ERROR")
    price = Decimal(str(a.get(f"{a.d}/search", params={"q": "acmesolar.in"}).json()["exact"]["total"]))
    _funded(a, str(price / 2))
    r = _buy(a, "acmesolar.in")
    assert r.status_code == 422 and r.json()["error"]["code"] == "INSUFFICIENT_BALANCE"
    with SessionLocal() as db:
        assert db.scalar(select(Domain).where(Domain.name == "acmesolar.in")) is None
    _funded(a, str(price * 3))
    r = _buy(a, "acmesolar.in")
    assert r.status_code == 201, r.text
    d = r.json()
    assert d["name"] == "acmesolar.in" and d["status"] == "active" and d["auto_renew"] and d["days_left"] >= 364
    assert balance(a.org["id"]) == price * 2
    # Saved for next time (phone in E.164, country upper case).
    c = a.get(f"{a.d}/status").json()["contact"]
    assert c["phone"] == "+919876543210" and c["country"] == "IN"
    _funded(a)
    r = a.post(a.d, json={"domain": "acmesolar.com", "years": 2})
    assert r.status_code == 201 and r.json()["status"] == "active" and r.json()["days_left"] >= 729
    # Taken now, and listed.
    assert _buy(a, "acmesolar.in").json()["error"]["code"] == "DOMAIN_TAKEN"
    assert a.get(f"{a.d}/search", params={"q": "acmesolar.in"}).json()["exact"]["available"] is False
    assert {x["name"] for x in a.get(a.d).json()["items"]} == {"acmesolar.in", "acmesolar.com"}
    # .ai is sold for 2 years at least.
    r = a.post(a.d, json={"domain": "acmesolar.ai", "years": 1})
    assert r.status_code == 201 and r.json()["days_left"] >= 729


def test_another_workspace_cant_see_or_change_a_domain(ws):
    a = ws
    _funded(a)
    did = _buy(a, "privatebrand.com").json()["id"]
    other = a.app["id"]  # the organization's first workspace
    assert a.get(f"/apps/{other}/domains/{did}").status_code == 404
    assert a.get(f"/apps/{other}/domains/{did}/dns").status_code == 404
    assert a.get(f"/apps/{other}/domains").json()["items"] == []


# ------------------------------------------------------------------ DNS


def test_dns_editor_and_one_click_setups(ws, monkeypatch):
    a = ws
    _funded(a)
    did = _buy(a, "acmedns.com").json()["id"]
    url = f"{a.d}/{did}/dns"
    recs = a.get(url).json()["records"]
    assert {(r["name"], r["type"]) for r in recs} == {("www", "CNAME"), ("@", "URL")}  # parking page
    r = a.post(url, json={"name": "app.acmedns.com", "type": "A", "value": "203.0.113.10"})
    assert r.status_code == 201
    rec = next(x for x in r.json()["records"] if x["name"] == "app")
    assert rec["value"] == "203.0.113.10" and rec["ttl"] == 1800
    for body, field in (({"name": "app", "type": "A", "value": "not-an-ip"}, "value"),
                        ({"name": "@", "type": "CNAME", "value": "x.example.com"}, "value"),
                        ({"name": "bad name!", "type": "TXT", "value": "x"}, "name")):
        r = a.post(url, json=body)
        assert r.status_code == 422 and r.json()["error"]["code"] == "INVALID_RECORD", body
        assert r.json()["error"]["details"]["field"] == field
    r = a.post(url, json={"name": "app", "type": "CNAME", "value": "x.example.com"})
    assert r.json()["error"]["code"] == "RECORD_CONFLICT"
    r = a.put(f"{url}/{rec['id']}", json={"name": "app", "type": "A", "value": "203.0.113.20"})
    assert any(x["value"] == "203.0.113.20" for x in r.json()["records"])
    assert a.put(f"{url}/{rec['id']}", json={"name": "app", "type": "A", "value": "203.0.113.30"}).json()[
        "error"]["code"] == "RECORD_GONE"  # changed meanwhile
    mx = a.post(url, json={"name": "@", "type": "MX", "value": "mx.zoho.in", "priority": 10}).json()["records"]
    assert any(x["type"] == "MX" and x["value"] == "mx.zoho.in." for x in mx)
    # Email sending: merges into an existing SPF record, adds DKIM and DMARC.
    a.post(url, json={"name": "@", "type": "TXT", "value": "v=spf1 include:zoho.in ~all"})
    monkeypatch.setattr(settings, "EMAIL_DKIM_CNAME_TARGET", "{selector}.dkim.leadorbit.si")
    r = a.post(f"{url}/preset", json={"preset": "email"}).json()
    by = {(x["name"], x["type"]): x["value"] for x in r["records"]}
    assert by[("@", "TXT")] == f"v=spf1 include:zoho.in include:{settings.EMAIL_SPF_INCLUDE} ~all"
    assert by[("leadorbit._domainkey", "CNAME")] == "leadorbit.dkim.leadorbit.si."
    assert by[("_dmarc", "TXT")] == "v=DMARC1; p=none"
    assert a.post(f"{url}/preset", json={"preset": "email"}).json()["done"] == ["Email sending was already set up"]
    # Redirect replaces where the domain points, keeps email.
    r = a.post(f"{url}/preset", json={"preset": "redirect", "value": "https://acme.example.com"}).json()
    kinds = {(x["name"], x["type"]) for x in r["records"]}
    assert ("@", "URL301") in kinds and ("www", "URL301") in kinds and ("www", "CNAME") not in kinds
    assert ("@", "MX") in kinds and ("_dmarc", "TXT") in kinds
    r = a.post(f"{url}/preset", json={"preset": "website", "value": "198.51.100.7"}).json()
    by = {(x["name"], x["type"]): x["value"] for x in r["records"]}
    assert by[("@", "A")] == "198.51.100.7" and by[("www", "CNAME")] == "acmedns.com."
    # Delete.
    rec = next(x for x in r["records"] if x["type"] == "MX")
    assert all(x["type"] != "MX" for x in a.delete(f"{url}/{rec['id']}").json()["records"])
    # Custom nameservers: records are managed elsewhere.
    r = a.put(f"{a.d}/{did}/nameservers", json={"nameservers": ["ns1.cloudflare.com"]})
    assert r.json()["error"]["code"] == "INVALID_NAMESERVERS"
    r = a.put(f"{a.d}/{did}/nameservers", json={"nameservers": ["ns1.cloudflare.com", "ns2.cloudflare.com."]})
    assert r.json()["custom_nameservers"] == ["ns1.cloudflare.com", "ns2.cloudflare.com"]
    assert a.get(url).json() == {"custom_nameservers": ["ns1.cloudflare.com", "ns2.cloudflare.com"], "records": []}
    assert a.post(url, json={"name": "x", "type": "A", "value": "1.2.3.4"}).json()["error"]["code"] == \
        "CUSTOM_NAMESERVERS"
    assert a.put(f"{a.d}/{did}/nameservers", json={"nameservers": []}).json()["custom_nameservers"] == []
    assert a.get(url).json()["records"]


# ------------------------------------------------------------------ renewal


def _age(did: str, days_left: float) -> None:
    with SessionLocal() as db:
        d = db.get(Domain, did)
        d.expires_at = utcnow() + timedelta(days=days_left)
        db.commit()


def _tick() -> None:
    with SessionLocal() as db:
        service.renew_due(db)


def test_reminders_then_auto_renew_from_the_wallet(ws):
    a = ws
    _funded(a)
    did = _buy(a, "renewme.com").json()["id"]
    _age(did, 29.5)
    _tick()
    _tick()  # once per reminder
    notes = [n for n in _notes("domain_expiring") if "renewme.com" in n.title]
    assert len(notes) == 1 and "renews automatically" in notes[0].body
    # Short wallet at the 7-day reminder: warned, and the auto-renew can't pay.
    set_balance(a.org["id"], "0")
    _age(did, 6.5)
    _tick()
    notes = [n for n in _notes("domain_expiring") if "renewme.com" in n.title]
    assert len(notes) == 2 and "doesn't have enough" in notes[-1].body
    assert any("renewme.com" in n.title for n in _notes("domain_renewal_failed"))
    d = a.get(f"{a.d}/{did}").json()
    assert d["renewal_problem"] and d["phase"] == "expiring"
    # Topped up: the next try (a day later) renews it for a year.
    with SessionLocal() as db:
        db.get(Domain, did).renewal_failed_at = utcnow() - timedelta(days=1)
        db.commit()
    _funded(a, "100000")
    _tick()
    d = a.get(f"{a.d}/{did}").json()
    assert d["status"] == "active" and d["days_left"] >= 370 and d["renewal_problem"] is None
    assert balance(a.org["id"]) < Decimal("100000")


def test_auto_renew_off_expires_then_renew_by_hand(ws):
    a = ws
    _funded(a)
    did = _buy(a, "letitgo.com", auto_renew=False).json()["id"]
    _age(did, 5)
    before = balance(a.org["id"])
    _tick()
    assert balance(a.org["id"]) == before  # not renewed
    assert any("Auto-renew is off" in n.body for n in _notes("domain_expiring") if "letitgo.com" in n.title)
    _age(did, -1)
    _tick()
    assert a.get(f"{a.d}/{did}").json()["status"] == "expired"
    r = a.post(f"{a.d}/{did}/dns", json={"name": "x", "type": "A", "value": "1.2.3.4"})
    assert r.json()["error"]["code"] == "DOMAIN_EXPIRED"
    r = a.post(f"{a.d}/{did}/renew", json={"years": 1})
    assert r.status_code == 200 and r.json()["status"] == "active" and r.json()["days_left"] >= 363
    assert balance(a.org["id"]) < before
    # Toggle auto-renew back on.
    assert a.patch(f"{a.d}/{did}", json={"auto_renew": True}).json()["auto_renew"] is True
    # Too long expired: can't be renewed here.
    _age(did, -40)
    with SessionLocal() as db:
        db.get(Domain, did).status = "expired"
        db.commit()
    assert a.get(f"{a.d}/{did}").json()["phase"] == "lost"
    assert a.post(f"{a.d}/{did}/renew", json={}).json()["error"]["code"] == "DOMAIN_LOST"


# ------------------------------------------------------------------ live, through a fake Namecheap


class _FakeNC:
    def __init__(self):
        self.calls = []
        self.create_error = None
        self.info_error = None
        self.expires = utcnow() + timedelta(days=365)
        self.hosts = [{"name": "www", "type": "CNAME", "value": "parkingpage.namecheap.com.", "priority": 10,
                       "ttl": 1800}]

    def check(self, domains):
        self.calls.append(("check", tuple(domains)))
        return [{"domain": d, "available": True, "premium": d.startswith("vip")} for d in domains]

    def pricing(self, action):
        self.calls.append(("pricing", action))
        return {t: {1: Decimal(p[0 if action == "REGISTER" else 1])} for t, p in catalog.SIM_PRICES.items()}

    def create(self, domain, years, contact, *, privacy, eap_fee=None):
        self.calls.append(("create", domain, years, contact.phone, privacy))
        if self.create_error:
            raise self.create_error
        return {"domain_id": "777", "order_id": "1", "transaction_id": "2", "charged": Decimal("9.98")}

    def renew(self, domain, years=1):
        self.calls.append(("renew", domain, years))
        self.expires = self.expires + timedelta(days=365 * years)
        return {"order_id": "3", "charged": Decimal("16.98")}

    def get_info(self, domain):
        self.calls.append(("info", domain))
        if self.info_error:
            raise self.info_error
        return {"status": "Ok", "domain_id": "777", "expires": self.expires, "privacy": True, "our_dns": True,
                "nameservers": []}

    def get_hosts(self, domain):
        return [dict(h) for h in self.hosts]

    def set_hosts(self, domain, records):
        self.calls.append(("set_hosts", domain, len(records)))
        self.hosts = [dict(r) for r in records]


@pytest.fixture
def live(monkeypatch):
    fake = _FakeNC()
    monkeypatch.setattr(settings, "DOMAINS_MODE", "live")
    monkeypatch.setattr(settings, "NAMECHEAP_API_USER", "leadorbit")
    monkeypatch.setattr(settings, "NAMECHEAP_API_KEY", "k" * 32)
    monkeypatch.setattr(settings, "NAMECHEAP_CLIENT_IP", "203.0.113.5")
    monkeypatch.setattr(catalog, "client", lambda: fake)
    catalog._cache.clear()
    yield fake
    catalog._cache.clear()


def test_live_purchase_renewal_and_dns_go_through_namecheap(ws, live):
    a = ws
    _funded(a)
    assert a.get(f"{a.d}/search", params={"q": "vipname.com"}).json()["exact"]["available"] is False  # premium
    assert _buy(a, "vipname.com").json()["error"]["code"] == "DOMAIN_PREMIUM"
    r = _buy(a, "livebrand.com")
    assert r.status_code == 201 and r.json()["status"] == "active" and r.json()["provider"] == "namecheap"
    assert ("create", "livebrand.com", 1, "+91.9876543210", True) in live.calls
    did = r.json()["id"]
    # One price list per action, cached.
    assert [c for c in live.calls if c[0] == "pricing"] == [("pricing", "REGISTER"), ("pricing", "RENEW")]
    # The whole zone is sent back on every change.
    a.post(f"{a.d}/{did}/dns", json={"name": "@", "type": "A", "value": "203.0.113.10"})
    assert live.calls[-1] == ("set_hosts", "livebrand.com", 2) and len(live.hosts) == 2
    # Auto-renew 7 days before expiry.
    live.expires = utcnow() + timedelta(days=6)
    _age(did, 6)
    _tick()
    assert ("renew", "livebrand.com", 1) in live.calls
    assert a.get(f"{a.d}/{did}").json()["days_left"] >= 370


def test_a_refused_registration_is_refunded(ws, live):
    a = ws
    _funded(a, "50000")
    live.create_error = namecheap.RegistrarError("Domain is not available", "2033409")
    r = _buy(a, "refused.com")
    assert r.status_code == 422 and r.json()["error"]["code"] == "REGISTER_FAILED"
    assert balance(a.org["id"]) == Decimal("50000")
    assert a.get(a.d).json()["items"] == []
    # It can be tried again later.
    live.create_error = None
    assert _buy(a, "refused.com").status_code == 201


def test_an_unclear_registration_is_settled_by_the_hourly_job(ws, live):
    a = ws
    _funded(a, "50000")
    live.create_error = namecheap.RegistrarUnavailable("timeout")
    r = _buy(a, "unclear.com")
    assert r.status_code == 201 and r.json()["status"] == "pending"
    paid = balance(a.org["id"])
    assert paid < Decimal("50000")  # charged while it is being confirmed
    assert a.post(f"{a.d}/{r.json()['id']}/dns", json={"name": "x", "type": "A", "value": "1.2.3.4"}).json()[
        "error"]["code"] == "DOMAIN_PENDING"
    _tick()  # Namecheap has it: active
    assert a.get(f"{a.d}/{r.json()['id']}").json()["status"] == "active"
    assert any("unclear.com" in n.title for n in _notes("domain_ready"))
    # Another one Namecheap never registered: refunded after a while.
    r = _buy(a, "lost-order.com")
    live.info_error = namecheap.RegistrarError("Domain not found", "2019166")
    _tick()
    assert a.get(f"{a.d}/{r.json()['id']}").json()["status"] == "pending"  # too soon to give up
    with SessionLocal() as db:
        db.get(Domain, r.json()["id"]).created_at = utcnow() - timedelta(hours=3)
        db.commit()
    _tick()
    assert a.get(f"{a.d}/{r.json()['id']}").status_code == 404
    assert balance(a.org["id"]) == paid


def test_buying_is_off_in_production_without_namecheap(ws, monkeypatch):
    a = ws
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    assert a.get(f"{a.d}/status").json()["available"] is False
    assert a.get(f"{a.d}/search", params={"q": "x"}).json()["error"]["code"] == "DOMAINS_UNAVAILABLE"
    assert _buy(a, "prodtest.com").json()["error"]["code"] == "DOMAINS_UNAVAILABLE"


# ------------------------------------------------------------------ pieces


def test_names_and_prices():
    assert catalog.normalize("HTTPS://www.My_Brand.CO.IN/path") == ("mybrand", "co.in")
    assert catalog.normalize("my brand") == ("mybrand", "")
    assert catalog.normalize("chai-and-co.in") == ("chai-and-co", "in")
    assert catalog.tld_of("x.co.in") == "co.in" and catalog.tld_of("x.com") == "com" and catalog.tld_of("x.zz") == ""
    with pytest.raises(ValidationFailed):
        catalog.check_name("-bad-.com")
    assert catalog.friendly(Decimal("1170.40"), "INR") == Decimal("1179")
    assert catalog.friendly(Decimal("1179"), "INR") == Decimal("1179")
    assert catalog.friendly(Decimal("14.10"), "USD") == Decimal("14.99")
    # Cost + 25%, never below it.
    with SessionLocal():
        cost = wl.convert(Decimal("10") * Decimal("1.25"), "USD", "INR")
    assert catalog.sell_price(Decimal("10"), "INR") >= cost
    recs, done = dns.email_records("x.com", [{"name": "@", "type": "TXT", "value": "v=spf1 -all", "priority": 10,
                                              "ttl": 1800}])
    assert recs[0]["value"] == f"v=spf1 include:{settings.EMAIL_SPF_INCLUDE} -all" and "Added DMARC" in done


def test_namecheap_requests_and_answers(monkeypatch):
    sent = []
    answers = []

    def fake_post(url, data=None, timeout=None):
        sent.append((url, dict(data)))
        return answers.pop(0)

    monkeypatch.setattr(httpx, "post", fake_post)
    monkeypatch.setattr(namecheap.time, "sleep", lambda s: None)
    ns = 'xmlns="http://api.namecheap.com/xml.response"'
    ok = lambda body: httpx.Response(200, content=f'<ApiResponse Status="OK" {ns}><Errors/>'  # noqa: E731
                                     f'<CommandResponse>{body}</CommandResponse></ApiResponse>'.encode())
    err = lambda num, msg: httpx.Response(200, content=f'<ApiResponse Status="ERROR" {ns}><Errors>'  # noqa: E731
                                          f'<Error Number="{num}">{msg}</Error></Errors></ApiResponse>'.encode())
    c = namecheap.Namecheap("lo", "key", None, "203.0.113.5", sandbox=True)
    answers.append(ok('<DomainCheckResult Domain="a.com" Available="true" IsPremiumName="false"/>'
                      '<DomainCheckResult Domain="b.com" Available="false" IsPremiumName="false"/>'))
    assert [(r["domain"], r["available"]) for r in c.check(["a.com", "b.com"])] == [("a.com", True), ("b.com", False)]
    url, data = sent[-1]
    assert url == namecheap.SANDBOX and data["Command"] == "namecheap.domains.check"
    assert data["DomainList"] == "a.com,b.com" and data["UserName"] == "lo" and data["ClientIp"] == "203.0.113.5"
    # Pricing: every TLD in one call, ICANN fee added.
    answers.append(ok('<UserGetPricingResult><ProductType Name="domains"><ProductCategory Name="register">'
                      '<Product Name="com"><Price Duration="1" DurationType="YEAR" Price="11" YourPrice="10.28" '
                      'YourAdditonalCost="0.20" Currency="USD"/></Product></ProductCategory></ProductType>'
                      '</UserGetPricingResult>'))
    assert c.pricing("REGISTER") == {"com": {1: Decimal("10.48")}}
    # A temporary error is retried once for reads...
    answers.extend([err("5050900", "Unhandled"), ok('<DomainDNSGetHostsResult Domain="a.com">'
                                                   '<host HostId="1" Name="@" Type="A" Address="1.2.3.4" MXPref="10" '
                                                   'TTL="1800"/></DomainDNSGetHostsResult>')])
    assert c.get_hosts("a.com") == [{"name": "@", "type": "A", "value": "1.2.3.4", "priority": 10, "ttl": 1800}]
    # ...never for a purchase.
    answers.append(httpx.Response(503))
    with pytest.raises(namecheap.RegistrarUnavailable):
        c.create("a.com", 1, namecheap.Contact("A", "B", "x", "y", "z", "1", "IN", "+91.1", "a@b.co"), privacy=True)
    assert sum(1 for _, d in sent if d["Command"] == "namecheap.domains.create") == 1
    answers.append(err("2019166", "Domain not found"))
    with pytest.raises(namecheap.RegistrarError) as e:
        c.get_info("zzz.com")
    assert e.value.number == "2019166"
    # setHosts numbers every record and says MX when there is one.
    answers.append(ok('<DomainDNSSetHostsResult Domain="a.co.in" IsSuccess="true"/>'))
    c.set_hosts("a.co.in", [{"name": "@", "type": "MX", "value": "mx.zoho.in.", "priority": 20, "ttl": 1800},
                            {"name": "www", "type": "CNAME", "value": "a.co.in.", "ttl": 300}])
    data = sent[-1][1]
    assert data["SLD"] == "a" and data["TLD"] == "co.in" and data["EmailType"] == "MX"
    assert data["HostName1"] == "@" and data["MXPref1"] == "20" and data["RecordType2"] == "CNAME"
    assert data["TTL2"] == "300" and "MXPref2" not in data
    answers.append(ok('<DomainDNSSetHostsResult Domain="a.com" IsSuccess="false"/>'))
    with pytest.raises(namecheap.RegistrarError):
        c.set_hosts("a.com", [])


def test_production_goes_live_with_the_keys_and_tells_admins_what_is_missing(monkeypatch):
    from types import SimpleNamespace

    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "COMMUNICATION_MODE", "simulation")  # production keeps other channels separate
    monkeypatch.setattr(settings, "DOMAINS_MODE", "")
    monkeypatch.setattr(settings, "NAMECHEAP_API_USER", "leadorbit")
    monkeypatch.setattr(settings, "NAMECHEAP_API_KEY", "a" * 32)
    monkeypatch.setattr(settings, "NAMECHEAP_CLIENT_IP", None)
    admin, member = SimpleNamespace(user=SimpleNamespace(is_platform_admin=True)), SimpleNamespace(
        user=SimpleNamespace(is_platform_admin=False))
    assert not catalog.is_open()
    assert "Namecheap whitelisted IP" in service._setup_hint(admin) and service._setup_hint(member) is None
    monkeypatch.setattr(settings, "NAMECHEAP_CLIENT_IP", "203.0.113.7")
    assert settings.domains_live and catalog.is_open() and not catalog.simulated()
    assert service._setup_hint(admin) is None
    monkeypatch.setattr(settings, "DOMAINS_MODE", "simulation")
    assert not catalog.is_open() and "DOMAINS_MODE=simulation" in service._setup_hint(admin)


def test_namecheap_refusing_our_account_is_shown_to_admins_not_called_an_outage(ws, live, monkeypatch):
    a = ws

    def refuse(action):
        raise namecheap.RegistrarError("Invalid request IP: 198.51.100.9", "1011150")

    monkeypatch.setattr(live, "pricing", refuse, raising=False)
    r = a.get(f"{a.d}/search", params={"q": "acmesolar"}).json()
    assert r["error"]["code"] == "DOMAINS_SETUP" and "IP" not in r["error"]["message"]  # customers get no detail
    assert a.get(f"{a.d}/status").json()["setup_hint"] is None  # the owner isn't platform staff
    with SessionLocal() as db:
        from app.models import User

        db.get(User, a.user["id"]).is_platform_admin = True
        db.commit()
    hint = a.get(f"{a.d}/status").json()["setup_hint"]
    assert "Invalid request IP" in hint and "1011150" in hint

    def down(action):
        raise namecheap.RegistrarUnavailable("namecheap network error: ConnectTimeout")

    monkeypatch.setattr(live, "pricing", down, raising=False)
    assert a.get(f"{a.d}/search", params={"q": "acmesolar2"}).json()["error"]["code"] == "PROVIDER_UNAVAILABLE"
    catalog._ok()
