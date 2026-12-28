"""Websites built in Lead Orbit: templates, pages, publishing within the plan, safe rendering of what people type,
serving by host name, and connecting a domain (bought in Lead Orbit or elsewhere)."""
import pytest

from app.core.config import settings
from app.core.database import SessionLocal
from app.models.sites import Site
from app.services.email import domains as email_domains
from app.services.sites import service
from tests.conftest import make_pro
from tests.test_domains import OWNER
from tests.test_voice_ai import set_balance


@pytest.fixture
def ws(owner, monkeypatch):
    monkeypatch.setattr(settings, "SITES_IPS", ["203.0.113.7"])
    r = owner.post("/applications", json={"organization_id": owner.org["id"], "name": "Sites WS",
                                           "default_country": "IN", "timezone": "Asia/Kolkata"})
    owner.app_id = r.json()["id"]
    owner.s = f"/apps/{owner.app_id}/sites"
    return owner


def _site(a, name="Acme Solar", template="business", **kw):
    r = a.post(a.s, json={"name": name, "template": template, **kw})
    assert r.status_code == 201, r.text
    return r.json()


def _visit(a, host: str, path: str = ""):
    return a.client.get(f"/api/v1/public/sites/serve/{path}", headers={"host": host})


def _block(type_, **props):
    return {"type": type_, "props": {"id": f"{type_}-1", **props}}


def test_templates_make_a_ready_site_with_a_free_address(ws):
    a = ws
    t = a.get(f"{a.s}/templates").json()
    assert {x["key"] for x in t["items"]} >= {"business", "restaurant", "coach", "blank"}
    assert a.get(f"{a.s}/subdomain", params={"name": "Acme Solar!"}).json()["subdomain"] == "acme-solar"
    s = _site(a)
    assert s["subdomain"] == "acme-solar" and s["address"] == "acme-solar.leadorbit.si" and s["status"] == "draft"
    assert [p["slug"] for p in s["pages"]][0] == "" and len(s["pages"]) == 4
    # The next one with the same name gets its own address; reserved and taken ones are refused.
    assert _site(a)["subdomain"] == "acme-solar-2"
    assert a.post(a.s, json={"name": "X", "subdomain": "admin"}).json()["error"]["code"] == "INVALID_SUBDOMAIN"
    assert a.post(a.s, json={"name": "X", "subdomain": "acme-solar"}).json()["error"]["code"] == "SUBDOMAIN_TAKEN"
    chk = a.get(f"{a.s}/subdomain", params={"check": "acme-solar"}).json()
    assert chk["valid"] and chk["available"] is False
    # Another workspace can't see or change it.
    other = f"/apps/{a.app['id']}/sites/{s['id']}"
    assert a.get(other).status_code == 404 and a.patch(other, json={"name": "Hijack"}).status_code == 404


def test_pages_can_be_added_renamed_reordered_and_the_home_page_kept(ws):
    a = ws
    s = _site(a, template="blank")
    p = a.post(f"{a.s}/{s['id']}/pages", json={"title": "Our Work"}).json()
    assert p["slug"] == "our-work" and p["data"]["content"]
    assert a.post(f"{a.s}/{s['id']}/pages", json={"title": "Again", "slug": "our-work"}).json()["error"]["code"] \
        == "SLUG_TAKEN"
    assert a.post(f"{a.s}/{s['id']}/pages", json={"title": "x", "slug": "api"}).json()["error"]["code"] \
        == "INVALID_SLUG"
    r = a.patch(f"{a.s}/{s['id']}/pages/{p['id']}", json={"title": "Projects", "slug": "projects",
                                                          "seo_description": "What we built", "show_in_nav": False})
    assert r.json()["slug"] == "projects" and r.json()["show_in_nav"] is False
    home = a.get(f"{a.s}/{s['id']}").json()["pages"][0]
    assert a.delete(f"{a.s}/{s['id']}/pages/{home['id']}").json()["error"]["code"] == "HOME_PAGE"
    order = a.put(f"{a.s}/{s['id']}/pages/order", json={"page_ids": [p["id"], home["id"]]}).json()["items"]
    assert [x["id"] for x in order][:2] == [p["id"], home["id"]]
    big = {"content": [_block("Text", text="x" * 500_000)], "root": {"props": {}}}
    assert a.patch(f"{a.s}/{s['id']}/pages/{p['id']}", json={"data": big}).json()["error"]["code"] == "PAGE_TOO_BIG"
    assert a.delete(f"{a.s}/{s['id']}/pages/{p['id']}").status_code == 204


def test_what_people_type_is_shown_as_text_never_run(ws):
    a = ws
    s = _site(a, template="blank")
    home = a.get(f"{a.s}/{s['id']}").json()["pages"][0]
    evil = {"content": [
        _block("Hero", title="<script>alert(1)</script>", subtitle='"><img src=x onerror=alert(2)>',
               primaryLabel="Go", primaryLink="javascript:alert(3)", image="javascript:alert(4)", layout="split"),
        _block("RawHtml", html="<script>alert(5)</script>"),
        _block("LeadForm", formId="not-ours"),
        _block("Video", url="https://evil.example/embed/x"),
        _block("Cta", title="Call", buttonLabel="Call us", buttonLink="tel:+919876543210", background="#fff;x"),
    ], "root": {"props": {}}}
    assert a.patch(f"{a.s}/{s['id']}/pages/{home['id']}", json={"data": evil}).status_code == 200
    a.patch(f"{a.s}/{s['id']}", json={"theme": {"primary": "red;}</style><script>", "font": "poppins"},
                                      "settings": {"logo_text": "<b>Acme</b>", "nav_cta_link": "javascript:x"}})
    a.post(f"{a.s}/{s['id']}/publish")
    r = _visit(a, f"{s['subdomain']}.leadorbit.si")
    assert r.status_code == 200, r.text
    html = r.text
    assert "<script>alert" not in html and "<img src=x" not in html and "javascript:" not in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html and "&lt;b&gt;Acme&lt;/b&gt;" in html
    assert "alert(5)" not in html and "evil.example" not in html and "not-ours" not in html
    assert 'href="tel:+919876543210"' in html
    csp = r.headers["content-security-policy"]
    assert "default-src 'none'" in csp and "nonce-" in csp and "frame-ancestors" in csp
    # Every <script> carries the nonce.
    nonce = csp.split("nonce-")[1].split("'")[0]
    assert html.count("<script") == html.count(f'nonce="{nonce}"')


def test_publishing_puts_the_site_live_within_the_plan(ws):
    a = ws
    s = _site(a)
    host = f"{s['subdomain']}.leadorbit.si"
    assert _visit(a, host).status_code == 404  # drafts aren't public
    r = a.post(f"{a.s}/{s['id']}/publish").json()
    assert r["status"] == "published" and r["has_changes"] is False
    page = _visit(a, host)
    assert page.status_code == 200 and "Acme Solar" in page.text and "lo-header" in page.text
    about = next(p for p in r["pages"] if p["slug"] == "about")
    assert _visit(a, host, "about").status_code == 200 and _visit(a, host, "nope").status_code == 404
    sitemap = _visit(a, host, "sitemap.xml")
    assert f"https://{host}/about" in sitemap.text and "Sitemap:" in _visit(a, host, "robots.txt").text
    # Edits stay in the draft until published again.
    a.patch(f"{a.s}/{s['id']}/pages/{about['id']}", json={"title": "Who we are"})
    assert a.get(f"{a.s}/{s['id']}").json()["has_changes"] is True
    assert "Who we are" not in _visit(a, host).text
    a.post(f"{a.s}/{s['id']}/publish")
    assert "Who we are" in _visit(a, host).text
    # Starter: one published site.
    s2 = _site(a, "Second")
    r = a.post(f"{a.s}/{s2['id']}/publish")
    assert r.status_code == 422 and r.json()["error"]["code"] == "PLAN_LIMIT"
    make_pro(a.org["id"])
    assert a.post(f"{a.s}/{s2['id']}/publish").json()["status"] == "published"
    # Offline again.
    a.post(f"{a.s}/{s['id']}/unpublish")
    assert _visit(a, host).status_code == 404
    # Outside production a site opens through the API too, with its links kept inside the preview.
    prev = a.client.get(f"/api/v1/public/sites/serve/?site={s2['subdomain']}")
    assert prev.status_code == 200 and f"?site={s2['subdomain']}" in prev.text
    assert a.client.get("/api/v1/public/sites/assets/site.css").headers["content-type"].startswith("text/css")


def test_a_domain_bought_in_lead_orbit_connects_in_one_click(ws):
    a = ws
    set_balance(a.org["id"], "100000")
    d = a.post(f"/apps/{a.app_id}/domains", json={"domain": "acmesolar.in", "contact": OWNER}).json()
    s = _site(a)
    a.post(f"{a.s}/{s['id']}/publish")
    r = a.put(f"{a.s}/{s['id']}/domain", json={"domain_id": d["id"]}).json()
    assert r["custom_domain"] == "acmesolar.in" and r["domain_status"] == "active" and r["domain_records"] == []
    assert r["url"] == "https://acmesolar.in"
    records = a.get(f"/apps/{a.app_id}/domains/{d['id']}/dns").json()["records"]
    assert {(x["name"], x["type"], x["value"]) for x in records} >= {("@", "A", "203.0.113.7"),
                                                                    ("www", "CNAME", "acmesolar.in.")}
    assert not any(x["type"] == "URL" for x in records if x["name"] == "@")  # the parking redirect is gone
    for host in ("acmesolar.in", "www.acmesolar.in"):
        assert _visit(a, host).status_code == 200
    with SessionLocal() as db:
        assert service.to_serve(db) == ["acmesolar.in", "www.acmesolar.in"]
    # Another site can't take the same domain.
    s2 = _site(a, "Other")
    assert a.put(f"{a.s}/{s2['id']}/domain", json={"domain": "acmesolar.in"}).json()["error"]["code"] \
        == "DOMAIN_IN_USE"
    a.delete(f"{a.s}/{s['id']}/domain")
    assert _visit(a, "acmesolar.in").status_code == 404


def test_a_domain_from_elsewhere_goes_live_once_its_records_are_found(ws, monkeypatch):
    a = ws
    s = _site(a)
    a.post(f"{a.s}/{s['id']}/publish")
    dns_answers: dict = {}
    monkeypatch.setattr(email_domains, "_resolve", lambda name, rtype: dns_answers.get((name, rtype), []))
    assert a.put(f"{a.s}/{s['id']}/domain", json={"domain": "acme.leadorbit.si"}).json()["error"]["code"] \
        == "INVALID_DOMAIN"
    r = a.put(f"{a.s}/{s['id']}/domain", json={"domain": "https://www.AcmeSolar.com/"}).json()
    assert r["custom_domain"] == "acmesolar.com" and r["domain_status"] == "pending"
    txt = next(x for x in r["domain_records"] if x["type"] == "TXT")
    assert txt["host"] == "_leadorbit-verify.acmesolar.com"
    assert _visit(a, "acmesolar.com").status_code == 404  # not live until verified
    dns_answers[("_leadorbit-verify.acmesolar.com", "TXT")] = [txt["value"]]
    assert a.post(f"{a.s}/{s['id']}/domain/check").json()["domain_status"] == "pending"  # not pointing here yet
    dns_answers[("acmesolar.com", "A")] = ["203.0.113.7"]
    assert a.post(f"{a.s}/{s['id']}/domain/check").json()["domain_status"] == "active"
    assert _visit(a, "www.acmesolar.com").status_code == 200
    with SessionLocal() as db:
        assert service.mark_served(db, "www.acmesolar.com", True)
        db.commit()
        assert db.get(Site, s["id"]).domain_served_at is not None
    # It stops pointing here: the hourly check notices, and the site stops answering on it.
    dns_answers.pop(("acmesolar.com", "A"))
    with SessionLocal() as db:
        site = db.get(Site, s["id"])
        site.domain_checked_at = site.domain_checked_at.replace(year=2020)
        db.commit()
        assert service.check_domains(db) == 1
        assert db.get(Site, s["id"]).domain_status == "failed"
