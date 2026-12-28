"""Websites built in Lead Orbit.

* A site has a free address <subdomain>.SITES_BASE_DOMAIN and pages (Puck JSON). Editing changes the draft;
  "Publish" copies every page's draft to its published copy, which is what visitors see (render.py).
* Plans: published sites count against the "websites" limit (Starter 1, Pro 10). Drafts are free.
* A domain bought in Lead Orbit connects in one click: its DNS (A records to SITES_IPS, www as a CNAME) is set here.
  Another domain is verified by a TXT record (_leadorbit-verify.<domain>) plus a CNAME to SITES_TARGET or an A
  record to SITES_IPS; `check_domains` rechecks pending ones. The web server learns which connected domains to
  serve from `python -m app.cli site-domains` (infrastructure/scripts/site-domain.sh).
* Serving: `serve(host, path)` finds the site by its subdomain or connected domain (www. too) and renders the page.
"""
import re
import secrets
from datetime import timedelta

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import NotFound, ValidationFailed
from app.core.logging import get_logger
from app.core.permissions import Perm
from app.models.sites import Site, SitePage
from app.services import audit_service
from app.services.billing import plans
from app.services.sites import render, templates
from app.utils.time import utcnow

log = get_logger(__name__)
RESERVED = {"www", "app", "api", "admin", "mail", "email", "smtp", "imap", "ftp", "ns1", "ns2", "sites", "domains",
            "docs", "blog", "status", "help", "support", "static", "cdn", "assets", "dev", "staging", "test", "demo",
            "leadorbit", "meet", "connect", "auth", "login", "signup", "dashboard", "billing", "embed", "mcp"}
RESERVED_SLUGS = {"api", "embed", "sitemap.xml", "robots.txt", "assets"}
_SUB = re.compile(r"^[a-z0-9](?:[a-z0-9-]{1,38}[a-z0-9])$")
_SLUG = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,58}[a-z0-9])?$")
_HOST = re.compile(r"^(?=.{4,253}$)([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{1,62}$")
_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")
MAX_PAGES = 30
MAX_PAGE_BYTES = 400_000
TXT_PREFIX = "_leadorbit-verify"
SETTING_KEYS = {"logo_text": 60, "logo_url": 500, "nav_cta_label": 40, "nav_cta_link": 500, "footer_text": 300,
                "phone": 40, "email": 120, "address": 200, "description": 300, "share_image": 500, "favicon_url": 500,
                "language": 8, "chat_bot_id": 36}
SOCIAL_KEYS = {k for k, _ in render.SOCIALS}


def _count_published(db: Session, organization_id: str) -> int:
    return db.scalar(select(func.count(Site.id)).where(Site.organization_id == organization_id,
                                                       Site.status == "published")) or 0


plans.register_usage_counter("websites", _count_published)


def base_host(site: Site) -> str:
    return f"{site.subdomain}.{settings.SITES_BASE_DOMAIN}"


def site_url(site: Site) -> str:
    if site.custom_domain and site.domain_status == "active":
        return f"https://{site.custom_domain}"
    return f"https://{base_host(site)}"


def preview_url(site: Site) -> str | None:
    """Outside production the site can be opened through the API (no wildcard DNS on a laptop)."""
    if settings.ENVIRONMENT == "production":
        return None
    return f"{render.backend()}/api/v1/public/sites/serve/?site={site.subdomain}"


# ------------------------------------------------------------------ sites


def _clean_sub(v: str) -> str:
    sub = re.sub(r"[^a-z0-9-]", "", (v or "").strip().lower().replace(" ", "-")).strip("-")[:40]
    if not _SUB.match(sub) or sub in RESERVED:
        raise ValidationFailed("Choose an address of 3 to 40 letters, numbers or hyphens", code="INVALID_SUBDOMAIN",
                               details={"field": "subdomain"})
    return sub


def suggest_subdomain(db: Session, name: str) -> str:
    base = re.sub(r"[^a-z0-9-]", "", re.sub(r"\s+", "-", (name or "").lower())).strip("-")[:30] or "site"
    if len(base) < 3:
        base = f"{base}-site"
    cand, n = base, 1
    while cand in RESERVED or db.scalar(select(Site.id).where(Site.subdomain == cand)):
        n += 1
        cand = f"{base}-{n}"
    return cand


def subdomain_free(db: Session, sub: str, site_id: str | None = None) -> bool:
    q = select(Site.id).where(Site.subdomain == sub)
    if site_id:
        q = q.where(Site.id != site_id)
    return db.scalar(q) is None


def list_sites(db: Session, ctx) -> list[Site]:
    ctx.require(Perm.SETTINGS_READ)
    return list(db.scalars(select(Site).where(Site.application_id == ctx.application_id).order_by(Site.created_at)))


def get(db: Session, ctx, site_id: str) -> Site:
    s = db.get(Site, site_id) if site_id else None
    if s is None or s.application_id != ctx.application_id:
        raise NotFound("Website not found")
    return s


def _first_embeds(db: Session, ctx) -> tuple[str | None, str | None]:
    from app.models.booking import BookingPage
    from app.models.forms import LeadForm

    form = db.scalar(select(LeadForm.public_id).where(LeadForm.application_id == ctx.application_id,
                                                      LeadForm.status == "published").order_by(LeadForm.created_at))
    page = db.scalar(select(BookingPage.public_id).where(BookingPage.application_id == ctx.application_id)
                     .order_by(BookingPage.created_at))
    return form, page


def create(db: Session, ctx, *, name: str, template: str = "business", subdomain: str | None = None) -> Site:
    ctx.require(Perm.SETTINGS_WRITE)
    name = (name or "").strip()[:120]
    if not name:
        raise ValidationFailed("Give the website a name", code="INVALID_NAME", details={"field": "name"})
    if template not in templates.TEMPLATES:
        raise ValidationFailed("Choose a template", code="INVALID_TEMPLATE")
    sub = _clean_sub(subdomain) if subdomain else suggest_subdomain(db, name)
    if not subdomain_free(db, sub):
        raise ValidationFailed(f"{sub}.{settings.SITES_BASE_DOMAIN} is taken. Try another address.",
                               code="SUBDOMAIN_TAKEN", details={"field": "subdomain"})
    t = templates.TEMPLATES[template]
    site = Site(organization_id=ctx.organization_id, application_id=ctx.application_id, name=name, subdomain=sub,
                status="draft", template=template, theme=dict(t["theme"]), settings={"logo_text": name},
                created_by_id=ctx.user.id)
    db.add(site)
    db.flush()
    form_id, booking_id = _first_embeds(db, ctx)
    for i, (title, slug, data) in enumerate(templates.pages_for(template, name, form_id=form_id,
                                                                booking_id=booking_id)):
        db.add(SitePage(organization_id=ctx.organization_id, application_id=ctx.application_id, site_id=site.id,
                        title=title, slug=slug, position=i, data=data))
    audit_service.record(db, "site.created", actor_user_id=ctx.user.id, organization_id=ctx.organization_id,
                         application_id=ctx.application_id, target_type="site", target_id=site.id,
                         summary=f"Created website {name} ({sub}.{settings.SITES_BASE_DOMAIN})")
    db.flush()
    return site


def _clean_theme(theme: dict) -> dict:
    out = {}
    if _HEX.match(str(theme.get("primary") or "")):
        out["primary"] = theme["primary"]
    for k in ("font", "heading_font"):
        if theme.get(k) in render.FONTS:
            out[k] = theme[k]
    if theme.get("radius") in render.RADIUS:
        out["radius"] = theme["radius"]
    return out


def _clean_settings(db: Session, ctx, data: dict, current: dict) -> dict:
    out = dict(current or {})
    for k, n in SETTING_KEYS.items():
        if k in data:
            v = data[k]
            out[k] = str(v).strip()[:n] if v not in (None, "") else None
    if "logo_text_with_image" in data:
        out["logo_text_with_image"] = bool(data["logo_text_with_image"])
    if isinstance(data.get("socials"), dict):
        out["socials"] = {k: str(v).strip()[:300] for k, v in data["socials"].items() if k in SOCIAL_KEYS and v}
    if out.get("chat_bot_id"):
        from app.models.chat import ChatBot

        bot = db.get(ChatBot, out["chat_bot_id"])
        if bot is None or bot.application_id != ctx.application_id:
            raise ValidationFailed("Choose one of your chatbots", code="INVALID_CHATBOT")
    return {k: v for k, v in out.items() if v not in (None, "", {})}


def update(db: Session, ctx, site_id: str, data: dict) -> Site:
    ctx.require(Perm.SETTINGS_WRITE)
    s = get(db, ctx, site_id)
    if data.get("name"):
        s.name = str(data["name"]).strip()[:120] or s.name
    if data.get("subdomain") and data["subdomain"] != s.subdomain:
        sub = _clean_sub(data["subdomain"])
        if not subdomain_free(db, sub, s.id):
            raise ValidationFailed(f"{sub}.{settings.SITES_BASE_DOMAIN} is taken. Try another address.",
                                   code="SUBDOMAIN_TAKEN", details={"field": "subdomain"})
        s.subdomain = sub
    if isinstance(data.get("theme"), dict):
        s.theme = {**(s.theme or {}), **_clean_theme(data["theme"])}
    if isinstance(data.get("settings"), dict):
        s.settings = _clean_settings(db, ctx, data["settings"], s.settings or {})
    return s


def delete(db: Session, ctx, site_id: str) -> None:
    ctx.require(Perm.SETTINGS_WRITE)
    s = get(db, ctx, site_id)
    audit_service.record(db, "site.deleted", actor_user_id=ctx.user.id, organization_id=s.organization_id,
                         application_id=s.application_id, target_type="site", target_id=s.id,
                         summary=f"Deleted website {s.name}")
    db.delete(s)
    db.flush()


# ------------------------------------------------------------------ pages


def pages(db: Session, site: Site) -> list[SitePage]:
    return list(db.scalars(select(SitePage).where(SitePage.site_id == site.id)
                           .order_by(SitePage.position, SitePage.created_at)))


def _page(db: Session, site: Site, page_id: str) -> SitePage:
    p = db.get(SitePage, page_id) if page_id else None
    if p is None or p.site_id != site.id:
        raise NotFound("Page not found")
    return p


def _clean_slug(v: str, title: str) -> str:
    slug = re.sub(r"-{2,}", "-", re.sub(r"[^a-z0-9-]", "", re.sub(r"\s+", "-", (v or title or "").lower()))).strip("-")
    slug = slug[:60].strip("-")
    if not _SLUG.match(slug) or slug in RESERVED_SLUGS:
        raise ValidationFailed("Use letters, numbers and hyphens for the page address", code="INVALID_SLUG",
                               details={"field": "slug"})
    return slug


def _check_data(data) -> dict:
    import json

    if not isinstance(data, dict) or not isinstance(data.get("content", []), list):
        raise ValidationFailed("The page content isn't valid", code="INVALID_PAGE")
    if len(json.dumps(data)) > MAX_PAGE_BYTES:
        raise ValidationFailed("This page is too big. Split it into two pages.", code="PAGE_TOO_BIG")
    return data


def add_page(db: Session, ctx, site_id: str, *, title: str, slug: str | None = None) -> SitePage:
    ctx.require(Perm.SETTINGS_WRITE)
    s = get(db, ctx, site_id)
    existing = pages(db, s)
    if len(existing) >= MAX_PAGES:
        raise ValidationFailed(f"A website can have up to {MAX_PAGES} pages", code="TOO_MANY_PAGES")
    title = (title or "").strip()[:120] or "New page"
    slug = _clean_slug(slug or "", title)
    if any(p.slug == slug for p in existing):
        raise ValidationFailed("Another page already uses that address", code="SLUG_TAKEN", details={"field": "slug"})
    p = SitePage(organization_id=s.organization_id, application_id=s.application_id, site_id=s.id, title=title,
                 slug=slug, position=len(existing),
                 data={"content": [templates._b("Heading", text=title, subtitle="", align="center",
                                                background="soft")], "root": {"props": {}}})
    db.add(p)
    db.flush()
    return p


def update_page(db: Session, ctx, site_id: str, page_id: str, data: dict) -> SitePage:
    ctx.require(Perm.SETTINGS_WRITE)
    s = get(db, ctx, site_id)
    p = _page(db, s, page_id)
    if "title" in data and data["title"]:
        p.title = str(data["title"]).strip()[:120] or p.title
    if "slug" in data and data["slug"] is not None and p.slug != "":
        slug = _clean_slug(str(data["slug"]), p.title)
        if slug != p.slug and db.scalar(select(SitePage.id).where(SitePage.site_id == s.id, SitePage.slug == slug)):
            raise ValidationFailed("Another page already uses that address", code="SLUG_TAKEN",
                                   details={"field": "slug"})
        p.slug = slug
    for k, n in (("seo_title", 120), ("seo_description", 300)):
        if k in data:
            setattr(p, k, (str(data[k]).strip()[:n] or None) if data[k] else None)
    if "show_in_nav" in data and data["show_in_nav"] is not None:
        p.show_in_nav = bool(data["show_in_nav"])
    if "data" in data and data["data"] is not None:
        p.data = _check_data(data["data"])
    return p


def reorder(db: Session, ctx, site_id: str, page_ids: list[str]) -> list[SitePage]:
    ctx.require(Perm.SETTINGS_WRITE)
    s = get(db, ctx, site_id)
    current = {p.id: p for p in pages(db, s)}
    order = [i for i in page_ids if i in current] + [i for i in current if i not in page_ids]
    for pos, pid in enumerate(order):
        current[pid].position = pos
    db.flush()
    return pages(db, s)


def delete_page(db: Session, ctx, site_id: str, page_id: str) -> None:
    ctx.require(Perm.SETTINGS_WRITE)
    s = get(db, ctx, site_id)
    p = _page(db, s, page_id)
    if p.slug == "":
        raise ValidationFailed("The home page can't be deleted", code="HOME_PAGE")
    db.delete(p)
    db.flush()


# ------------------------------------------------------------------ publishing


def publish(db: Session, ctx, site_id: str) -> Site:
    ctx.require(Perm.SETTINGS_WRITE)
    s = db.scalar(select(Site).where(Site.id == get(db, ctx, site_id).id).with_for_update())
    if s.status != "published":
        plans.check_limit(db, ctx.organization_id, "websites", _count_published(db, ctx.organization_id))
    for p in pages(db, s):
        p.published_data, p.published_title = p.data, p.title
    s.status, s.published_at = "published", utcnow()
    audit_service.record(db, "site.published", actor_user_id=ctx.user.id, organization_id=s.organization_id,
                         application_id=s.application_id, target_type="site", target_id=s.id,
                         summary=f"Published website {s.name}")
    return s


def unpublish(db: Session, ctx, site_id: str) -> Site:
    ctx.require(Perm.SETTINGS_WRITE)
    s = get(db, ctx, site_id)
    s.status = "draft"
    audit_service.record(db, "site.unpublished", actor_user_id=ctx.user.id, organization_id=s.organization_id,
                         application_id=s.application_id, target_type="site", target_id=s.id,
                         summary=f"Took website {s.name} offline")
    return s


def has_changes(db: Session, site: Site) -> bool:
    return any(p.published_data != p.data or p.published_title != p.title for p in pages(db, site))


# ------------------------------------------------------------------ embeds offered in the editor


def embeds(db: Session, ctx) -> dict:
    from app.models.booking import BookingPage
    from app.models.chat import ChatBot
    from app.models.forms import LeadForm

    ctx.require(Perm.SETTINGS_READ)
    forms = db.execute(select(LeadForm.public_id, LeadForm.name, LeadForm.status)
                       .where(LeadForm.application_id == ctx.application_id).order_by(LeadForm.name)).all()
    books = db.execute(select(BookingPage.public_id, BookingPage.name)
                       .where(BookingPage.application_id == ctx.application_id).order_by(BookingPage.name)).all()
    bots = db.execute(select(ChatBot.id, ChatBot.name, ChatBot.status)
                      .where(ChatBot.application_id == ctx.application_id).order_by(ChatBot.name)).all()
    return {"forms": [{"id": f.public_id, "name": f.name, "published": f.status == "published"} for f in forms],
            "booking_pages": [{"id": b.public_id, "name": b.name} for b in books],
            "chatbots": [{"id": b.id, "name": b.name, "live": b.status == "live"} for b in bots],
            "embed_base": render.backend()}


# ------------------------------------------------------------------ connected domains


def server_ips() -> list[str]:
    ips = list(settings.SITES_IPS or settings.AGENCY_DOMAIN_IPS or [])
    if not ips:
        try:
            from app.services.email import domains as email_domains

            ips = email_domains._resolve(settings.SITES_TARGET, "A")
        except Exception:  # noqa: BLE001 - DNS down: no automatic set-up this time
            ips = []
    if not ips and settings.ENVIRONMENT != "production":
        ips = ["127.0.0.1"]
    return ips


def _clean_host(v: str) -> str:
    h = (v or "").strip().lower()
    h = re.sub(r"^[a-z]+://", "", h).split("/", 1)[0].rstrip(".")
    if h.startswith("www."):
        h = h[4:]
    if not _HOST.match(h) or h == settings.SITES_BASE_DOMAIN or h.endswith("." + settings.SITES_BASE_DOMAIN):
        raise ValidationFailed("Enter a domain like yourbusiness.com", code="INVALID_DOMAIN", details={"field": "domain"})
    return h


def connect_domain(db: Session, ctx, site_id: str, *, domain: str | None = None, domain_id: str | None = None
                   ) -> Site:
    """A domain bought in Lead Orbit (domain_id): DNS set now, live at once. Another domain: pending until its
    records are found."""
    from app.services.domains import dns
    from app.services.domains import service as domain_service

    ctx.require(Perm.SETTINGS_WRITE)
    s = get(db, ctx, site_id)
    if domain_id:
        d = domain_service.get(db, ctx, domain_id)
        domain_service._active(d)
        if d.nameservers:
            raise ValidationFailed(f"{d.name} uses other nameservers. Switch it back to Lead Orbit's DNS first, or "
                                   "connect it as another domain.", code="CUSTOM_NAMESERVERS")
        name = d.name
    else:
        name = _clean_host(domain or "")
        d = None
    other = db.scalar(select(Site).where(Site.custom_domain == name, Site.id != s.id))
    if other is not None:
        raise ValidationFailed(f"{name} is already connected to another website.", code="DOMAIN_IN_USE")
    if d is not None:
        ips = server_ips()
        if not ips:
            raise ValidationFailed("Websites can't be connected just now. Try again in a few minutes.",
                                   code="NO_SITE_IPS")
        locked = db.scalar(select(type(d)).where(type(d).id == d.id).with_for_update())
        records = [r for r in dns._web(dns._read(locked)) if not (r["name"] == "@" and r["type"] in ("A", "AAAA"))]
        records += [{"name": "@", "type": "A", "value": ip, "priority": 10, "ttl": 1800} for ip in ips]
        records.append({"name": "www", "type": "CNAME", "value": f"{name}.", "priority": 10, "ttl": 1800})
        dns._write(db, locked, records, actor_id=ctx.user.id, summary=f"connected to website {s.name}")
        s.domain_id, s.domain_status, s.domain_token = d.id, "active", None
    else:
        s.domain_id, s.domain_status = None, "pending"
        s.domain_token = s.domain_token if s.custom_domain == name and s.domain_token else secrets.token_hex(12)
    s.custom_domain, s.domain_checked_at, s.domain_served_at = name, utcnow(), None
    audit_service.record(db, "site.domain_connected", actor_user_id=ctx.user.id, organization_id=s.organization_id,
                         application_id=s.application_id, target_type="site", target_id=s.id,
                         summary=f"Connected {name} to website {s.name}")
    db.flush()
    if s.domain_status == "pending":
        check_domain(db, s)
    return s


def disconnect_domain(db: Session, ctx, site_id: str) -> Site:
    ctx.require(Perm.SETTINGS_WRITE)
    s = get(db, ctx, site_id)
    if s.custom_domain:
        audit_service.record(db, "site.domain_disconnected", actor_user_id=ctx.user.id,
                             organization_id=s.organization_id, application_id=s.application_id, target_type="site",
                             target_id=s.id, summary=f"Disconnected {s.custom_domain} from website {s.name}")
    s.custom_domain = s.domain_id = s.domain_status = s.domain_token = None
    s.domain_checked_at = s.domain_served_at = None
    return s


def domain_instructions(s: Site) -> list[dict]:
    if not s.custom_domain or s.domain_id:
        return []
    ips = server_ips()
    return [{"type": "TXT", "host": f"{TXT_PREFIX}.{s.custom_domain}", "value": f"lo-verify={s.domain_token}"},
            *({"type": "A", "host": s.custom_domain, "value": ip} for ip in ips),
            {"type": "CNAME", "host": f"www.{s.custom_domain}", "value": settings.SITES_TARGET}]


def check_domain(db: Session, s: Site) -> str:
    """Pending -> active when the TXT token and a pointing record are found. Never fails an active domain on a DNS
    outage."""
    from app.services.email import domains as email_domains

    if not s.custom_domain or s.domain_id:
        return s.domain_status or ""
    try:
        txt = email_domains._resolve(f"{TXT_PREFIX}.{s.custom_domain}", "TXT")
        a = email_domains._resolve(s.custom_domain, "A")
        www = email_domains._resolve(f"www.{s.custom_domain}", "CNAME")
    except email_domains.DnsLookupError:
        return s.domain_status or ""
    owned = f"lo-verify={s.domain_token}" in [t.strip() for t in txt]
    target = settings.SITES_TARGET.rstrip(".").lower()
    points = bool(set(a) & set(server_ips())) or target in [w.rstrip(".").lower() for w in www]
    s.domain_checked_at = utcnow()
    if owned and points:
        s.domain_status = "active"
    elif s.domain_status == "active":
        s.domain_status = "failed"
    return s.domain_status


def check_domains(db: Session) -> int:
    """Hourly: recheck connected domains that aren't live yet (for 7 days), and live ones daily."""
    now = utcnow()
    rows = list(db.scalars(select(Site).where(Site.custom_domain.is_not(None), Site.domain_id.is_(None), or_(
        (Site.domain_status == "pending") & (Site.domain_checked_at >= now - timedelta(days=7)),
        Site.domain_status == "failed",
        (Site.domain_status == "active") & (Site.domain_checked_at <= now - timedelta(hours=20))))))
    for s in rows:
        try:
            check_domain(db, s)
            db.commit()
        except Exception:  # noqa: BLE001
            db.rollback()
            log.exception("site_domain_check_failed", site_id=s.id)
    return len(rows)


def to_serve(db: Session) -> list[str]:
    """Connected domains of published sites the web server should serve (with www.)."""
    names = db.scalars(select(Site.custom_domain).where(Site.status == "published", Site.domain_status == "active",
                                                        Site.custom_domain.is_not(None)))
    return sorted({h for n in names for h in (n, f"www.{n}")})


def mark_served(db: Session, host: str, served: bool) -> bool:
    name = host.lower().removeprefix("www.")
    s = db.scalar(select(Site).where(Site.custom_domain == name))
    if s is None:
        return False
    s.domain_served_at = utcnow() if served else None
    return True


# ------------------------------------------------------------------ serving


def find_by_host(db: Session, host: str) -> Site | None:
    host = (host or "").split(":", 1)[0].strip().lower().rstrip(".")
    base = settings.SITES_BASE_DOMAIN
    if host.endswith("." + base):
        sub = host[: -len(base) - 1]
        return db.scalar(select(Site).where(Site.subdomain == sub)) if "." not in sub else None
    name = host.removeprefix("www.")
    return db.scalar(select(Site).where(Site.custom_domain == name, Site.domain_status == "active"))


def serve(db: Session, site: Site | None, path: str, host: str) -> tuple[int, str, str, dict]:
    """(status, body, media type, headers) for a request to a site."""
    if site is None or site.status != "published":
        return 404, render.not_found_html(None), "text/html; charset=utf-8", {}
    slug = path.strip("/").lower()
    all_pages = [p for p in pages(db, site) if p.published_data is not None]
    canonical = site.custom_domain if site.custom_domain and site.domain_status == "active" else base_host(site)
    if slug == "robots.txt":
        return 200, f"User-agent: *\nAllow: /\nSitemap: https://{canonical}/sitemap.xml\n", "text/plain", {}
    if slug == "sitemap.xml":
        urls = "".join(f"<url><loc>https://{canonical}/{p.slug}</loc></url>" for p in all_pages)
        body = f'<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urls}</urlset>'
        return 200, body, "application/xml", {}
    page = next((p for p in all_pages if p.slug == slug), None)
    if page is None:
        return 404, render.not_found_html(site), "text/html; charset=utf-8", {}
    from app.models.booking import BookingPage
    from app.models.chat import ChatBot
    from app.models.forms import LeadForm

    forms = set(db.scalars(select(LeadForm.public_id).where(LeadForm.application_id == site.application_id,
                                                            LeadForm.status == "published")))
    books = set(db.scalars(select(BookingPage.public_id).where(BookingPage.application_id == site.application_id)))
    chat_key = None
    bot_id = (site.settings or {}).get("chat_bot_id")
    if bot_id:
        bot = db.get(ChatBot, bot_id)
        if bot is not None and bot.application_id == site.application_id and bot.status == "live":
            chat_key = bot.public_key
    html, csp = render.page_html(site, page, all_pages, host=canonical, forms=forms, bookings=books, chat_key=chat_key)
    return 200, html, "text/html; charset=utf-8", {"Content-Security-Policy": csp, "Cache-Control": "public, max-age=60",
                                                   "X-Content-Type-Options": "nosniff",
                                                   "Referrer-Policy": "strict-origin-when-cross-origin"}


# ------------------------------------------------------------------ output


def site_out(db: Session, s: Site, *, detail: bool = False) -> dict:
    row = {"id": s.id, "name": s.name, "subdomain": s.subdomain, "status": s.status, "template": s.template,
           "address": base_host(s), "url": site_url(s), "preview_url": preview_url(s), "theme": s.theme or {},
           "settings": s.settings or {}, "custom_domain": s.custom_domain, "domain_id": s.domain_id,
           "domain_status": s.domain_status, "domain_live": bool(s.domain_served_at) or bool(s.domain_id),
           "published_at": s.published_at.isoformat() if s.published_at else None,
           "updated_at": s.updated_at.isoformat() if s.updated_at else None}
    if detail:
        row["pages"] = [page_out(p) for p in pages(db, s)]
        row["has_changes"] = s.status == "published" and has_changes(db, s)
        row["domain_records"] = domain_instructions(s)
        row["base_domain"] = settings.SITES_BASE_DOMAIN
    return row


def page_out(p: SitePage, *, data: bool = False) -> dict:
    row = {"id": p.id, "title": p.title, "slug": p.slug, "position": p.position, "show_in_nav": p.show_in_nav,
           "seo_title": p.seo_title, "seo_description": p.seo_description, "is_home": p.slug == "",
           "published": p.published_data is not None, "changed": p.published_data != p.data}
    if data:
        row["data"] = p.data
    return row
