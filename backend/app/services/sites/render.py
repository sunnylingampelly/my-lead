"""Published pages are rendered here, from Puck's JSON, by Lead Orbit's own blocks.

Nothing a customer types is ever output as HTML: every text is escaped, every link and image address is checked
(LINK/IMG), colours are checked hex values, unknown blocks are dropped, and embeds (lead forms, booking pages, the
chat widget, YouTube) are built here from ids that belong to the site's workspace. Pages are served with a strict
Content-Security-Policy whose nonce covers the one small script (the phone menu).

The editor in the app draws the same blocks with React (frontend/src/modules/sites/blocks.tsx) and the same
stylesheet (static/sites/site.css), so what is edited is what is published. Keep the two in step.
"""
import hashlib
import re
import secrets
from functools import lru_cache
from html import escape
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from app.core.config import settings

CSS_PATH = Path(__file__).resolve().parents[2] / "static" / "sites" / "site.css"
FONTS = {
    "inter": ("Inter", "Inter:wght@400;500;600;700;800"),
    "poppins": ("Poppins", "Poppins:wght@400;500;600;700;800"),
    "dm-sans": ("DM Sans", "DM+Sans:wght@400;500;600;700;800"),
    "playfair": ("Playfair Display", "Playfair+Display:wght@500;600;700;800"),
    "lora": ("Lora", "Lora:wght@400;500;600;700"),
    "space": ("Space Grotesk", "Space+Grotesk:wght@400;500;600;700"),
}
RADIUS = {"sharp": "4px", "soft": "14px", "round": "24px"}
BACKGROUNDS = {"light", "soft", "dark", "brand", "image"}
SOCIALS = (("instagram", "Instagram"), ("facebook", "Facebook"), ("linkedin", "LinkedIn"), ("x", "X"),
           ("youtube", "YouTube"))
_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")
_LINK = re.compile(r"^(https?://[^\s\"'<>]+|/[^\s\"'<>]*|#[\w-]*|mailto:[^\s\"'<>]+|tel:\+?[\d\s()-]+)$", re.I)
_IMG = re.compile(r"^https?://[^\s\"'<>]+$", re.I)
_PUBLIC_ID = re.compile(r"^[A-Za-z0-9_-]{4,40}$")
MAX_DEPTH = 4


@lru_cache(maxsize=1)
def css() -> tuple[str, str]:
    text = CSS_PATH.read_text(encoding="utf-8")
    return text, hashlib.sha256(text.encode()).hexdigest()[:12]


def backend() -> str:
    return settings.BACKEND_PUBLIC_URL.rstrip("/")


def e(v) -> str:
    return escape(str(v if v is not None else ""), quote=True)


def link(v) -> str:
    v = str(v or "").strip()
    return e(v) if v and _LINK.match(v) else "#"


def img(v) -> str | None:
    v = str(v or "").strip()
    return e(v) if v and _IMG.match(v) else None


def color(v, default: str) -> str:
    v = str(v or "").strip()
    return v if _HEX.match(v) else default


def ink_for(hex_color: str) -> str:
    """White or near-black text, whichever reads better on the colour."""
    r, g, b = (int(hex_color[i:i + 2], 16) for i in (1, 3, 5))
    return "#0f172a" if (0.299 * r + 0.587 * g + 0.114 * b) > 170 else "#ffffff"


def paragraphs(text) -> str:
    """Plain text to paragraphs: a blank line starts a new one, a line break stays a line break."""
    parts = [p.strip() for p in re.split(r"\n\s*\n", str(text or "")) if p.strip()]
    return "".join(f"<p>{'<br>'.join(e(line) for line in p.splitlines())}</p>" for p in parts)


def lines(text) -> list[str]:
    return [t.strip() for t in str(text or "").splitlines() if t.strip()]


def _items(v, limit: int = 24) -> list[dict]:
    return [i for i in (v or []) if isinstance(i, dict)][:limit] if isinstance(v, list) else []


def _bg(p: dict, default: str = "light") -> tuple[str, str]:
    """(class, style) for a section's background."""
    bg = p.get("background") if p.get("background") in BACKGROUNDS else default
    if bg == "image":
        src = img(p.get("backgroundImage") or p.get("image"))
        if not src:
            return "lo-dark", ""
        return "lo-image", f' style="background-image:url(&quot;{src}&quot;)"'
    return f"lo-{bg}", ""


def _section(p: dict, inner: str, *, default_bg: str = "light", center: bool = False, extra: str = "") -> str:
    cls, style = _bg(p, default_bg)
    c = " lo-center" if center or p.get("align") == "center" else ""
    return f'<section class="lo-section {cls}{c}{extra}"{style}><div class="lo-wrap">{inner}</div></section>'


def _heading(p: dict, title_key: str = "title", sub_key: str = "subtitle", tag: str = "h2") -> str:
    out = ""
    if p.get("eyebrow"):
        out += f'<span class="lo-eyebrow">{e(p["eyebrow"])}</span>'
    if p.get(title_key):
        out += f'<{tag} class="lo-h2">{e(p[title_key])}</{tag}>'
    if p.get(sub_key):
        out += f'<p class="lo-lead">{e(p[sub_key])}</p>'
    return out


def _buttons(p: dict, primary=("primaryLabel", "primaryLink"), secondary=("secondaryLabel", "secondaryLink")) -> str:
    out = ""
    if p.get(primary[0]):
        out += f'<a class="lo-btn lo-btn-primary" href="{link(p.get(primary[1]))}">{e(p[primary[0]])}</a>'
    if secondary and p.get(secondary[0]):
        out += f'<a class="lo-btn lo-btn-outline" href="{link(p.get(secondary[1]))}">{e(p[secondary[0]])}</a>'
    return f'<div class="lo-actions">{out}</div>' if out else ""


# ------------------------------------------------------------------ blocks


def b_hero(p: dict, ctx: dict) -> str:
    text = ""
    if p.get("eyebrow"):
        text += f'<span class="lo-eyebrow">{e(p["eyebrow"])}</span>'
    text += f'<h1>{e(p.get("title") or "")}</h1>'
    if p.get("subtitle"):
        text += f'<p class="lo-lead">{e(p["subtitle"])}</p>'
    text += _buttons(p)
    picture = img(p.get("image"))
    if p.get("layout") == "split" and picture:
        inner = (f'<div class="lo-hero-split"><div>{text}</div>'
                 f'<img src="{picture}" alt="{e(p.get("imageAlt") or p.get("title") or "")}" loading="eager"></div>')
        return _section({**p, "align": "left"}, inner, extra=" lo-hero")
    data = dict(p)
    if p.get("background") == "image":
        data["backgroundImage"] = p.get("image")
    return _section(data, f'<div class="lo-text" style="max-width:820px">{text}</div>', center=p.get("layout") != "left",
                    extra=" lo-hero")


def b_heading(p: dict, ctx: dict) -> str:
    return _section(p, _heading(p, "text"), extra=" lo-tight")


def b_text(p: dict, ctx: dict) -> str:
    c = " lo-center" if p.get("align") == "center" else ""
    title = f'<h2 class="lo-h3">{e(p["title"])}</h2>' if p.get("title") else ""
    return _section({**p, "align": None}, f'<div class="lo-text{c}">{title}{paragraphs(p.get("text"))}</div>',
                    extra=" lo-tight")


def b_image(p: dict, ctx: dict) -> str:
    src = img(p.get("src"))
    if not src:
        return ""
    width = p.get("width") if p.get("width") in ("narrow", "wide", "full") else "wide"
    cap = f'<figcaption>{e(p["caption"])}</figcaption>' if p.get("caption") else ""
    fig = (f'<figure class="lo-figure lo-{width}"><img src="{src}" alt="{e(p.get("alt") or "")}" loading="lazy">'
           f'{cap}</figure>')
    return _section(p, fig, extra=" lo-tight")


def b_buttons(p: dict, ctx: dict) -> str:
    return _section(p, _buttons(p), extra=" lo-tight")


def b_features(p: dict, ctx: dict) -> str:
    cols = p.get("columns") if str(p.get("columns")) in ("2", "3", "4") else "3"
    def card(i: dict) -> str:
        icon = f'<div class="lo-icon">{e(i.get("icon"))}</div>' if i.get("icon") else ""
        return f'<div class="lo-card">{icon}<h3>{e(i.get("title"))}</h3><p>{e(i.get("text"))}</p></div>'

    cards = "".join(card(i) for i in _items(p.get("items")))
    return _section(p, f'{_heading(p)}<div class="lo-grid lo-cols-{cols}">{cards}</div>', center=True)


def b_stats(p: dict, ctx: dict) -> str:
    items = _items(p.get("items"), 4)
    cells = "".join(f'<div class="lo-stat"><strong>{e(i.get("value"))}</strong><span>{e(i.get("label"))}</span></div>'
                    for i in items)
    return _section(p, f'{_heading(p)}<div class="lo-grid lo-cols-{max(2, len(items))} lo-stats">{cells}</div>',
                    center=True, extra=" lo-tight")


def b_testimonials(p: dict, ctx: dict) -> str:
    items = _items(p.get("items"), 9)
    cards = "".join(
        f'<div class="lo-card"><div class="lo-stars">★★★★★</div><p class="lo-quote">{e(i.get("quote"))}</p>'
        f'<div class="lo-person">{e(i.get("name"))}<span>{e(i.get("role"))}</span></div></div>' for i in items)
    cols = 3 if len(items) >= 3 else max(1, len(items))
    return _section(p, f'{_heading(p)}<div class="lo-grid lo-cols-{cols}" style="text-align:left">{cards}</div>',
                    default_bg="soft", center=True)


def b_pricing(p: dict, ctx: dict) -> str:
    plans = _items(p.get("plans"), 4)
    cards = ""
    for pl in plans:
        featured = str(pl.get("featured")) in ("yes", "true", "True")
        badge = f'<span class="lo-badge">{e(pl.get("badge") or "Most popular")}</span>' if featured else ""
        feats = "".join(f"<li>{e(f)}</li>" for f in lines(pl.get("features"))[:12])
        btn = (f'<a class="lo-btn {"lo-btn-primary" if featured else "lo-btn-outline"}" '
               f'href="{link(pl.get("buttonLink"))}">{e(pl.get("buttonLabel"))}</a>') if pl.get("buttonLabel") else ""
        period = f' <small>{e(pl.get("period"))}</small>' if pl.get("period") else ""
        cards += (f'<div class="lo-card lo-plan{" lo-featured" if featured else ""}">{badge}<h3>{e(pl.get("name"))}</h3>'
                  f'<p>{e(pl.get("description"))}</p><div class="lo-price">{e(pl.get("price"))}{period}</div>'
                  f'<ul>{feats}</ul>{btn}</div>')
    cols = max(1, min(len(plans), 4))
    return _section(p, f'{_heading(p)}<div class="lo-grid lo-cols-{cols}" style="text-align:left">{cards}</div>',
                    center=True)


def b_faq(p: dict, ctx: dict) -> str:
    qa = "".join(f'<details><summary>{e(i.get("question"))}</summary>{paragraphs(i.get("answer"))}</details>'
                 for i in _items(p.get("items"), 30))
    return _section(p, f'{_heading(p)}<div class="lo-faq" style="text-align:left">{qa}</div>', center=True)


def b_cta(p: dict, ctx: dict) -> str:
    bg = p.get("background") if p.get("background") in ("brand", "dark", "soft") else "brand"
    text = f'<p class="lo-lead" style="margin:0 auto">{e(p.get("text"))}</p>' if p.get("text") else ""
    inner = (f'<div class="lo-cta lo-{bg}"><h2 class="lo-h2">{e(p.get("title"))}</h2>{text}'
             f'{_buttons(p, ("buttonLabel", "buttonLink"), None)}</div>')
    return f'<section class="lo-section lo-tight"><div class="lo-wrap">{inner}</div></section>'


def b_leadform(p: dict, ctx: dict) -> str:
    fid = str(p.get("formId") or "")
    if not _PUBLIC_ID.match(fid) or fid not in ctx["forms"]:
        return ""
    ctx["scripts"].add(f"{backend()}/embed/forms.js")
    embed = f'<div class="lo-embed"><div data-leadorbit-inline="{e(fid)}"></div></div>'
    return _section(p, _heading(p) + embed, default_bg="soft", center=True)


def b_booking(p: dict, ctx: dict) -> str:
    pid = str(p.get("pageId") or "")
    if not _PUBLIC_ID.match(pid) or pid not in ctx["bookings"]:
        return ""
    frame = (f'<div class="lo-embed" style="max-width:960px"><iframe src="{backend()}/embed/booking/{e(pid)}" '
             f'title="Book a time" loading="lazy" style="min-height:720px"></iframe></div>')
    return _section(p, _heading(p) + frame, center=True)


def youtube_id(url) -> str | None:
    try:
        u = urlsplit(str(url or "").strip())
    except ValueError:
        return None
    host = (u.hostname or "").lower().removeprefix("www.").removeprefix("m.")
    vid = None
    if host == "youtu.be":
        vid = u.path.lstrip("/").split("/")[0]
    elif host in ("youtube.com", "youtube-nocookie.com"):
        if u.path == "/watch":
            vid = (parse_qs(u.query).get("v") or [""])[0]
        elif u.path.startswith(("/embed/", "/shorts/", "/live/")):
            vid = u.path.split("/")[2]
    return vid if vid and re.fullmatch(r"[A-Za-z0-9_-]{6,20}", vid) else None


def b_video(p: dict, ctx: dict) -> str:
    vid = youtube_id(p.get("url"))
    if not vid:
        return ""
    frame = (f'<div class="lo-video"><iframe src="https://www.youtube-nocookie.com/embed/{vid}" '
             f'title="{e(p.get("title") or "Video")}" loading="lazy" allowfullscreen '
             f'allow="accelerometer; encrypted-media; gyroscope; picture-in-picture"></iframe></div>')
    return _section(p, _heading(p) + frame, center=True, extra=" lo-tight")


def b_spacer(p: dict, ctx: dict) -> str:
    h = {"sm": 24, "md": 56, "lg": 96}.get(str(p.get("size")), 56)
    return f'<div class="lo-spacer" style="height:{h}px"></div>'


def b_columns(p: dict, ctx: dict) -> str:
    n = 3 if str(p.get("count")) == "3" else 2
    slots = ["left", "middle", "right"] if n == 3 else ["left", "right"]
    cells = "".join(f"<div>{render_blocks(p.get(s), ctx, nested=True)}</div>" for s in slots)
    return _section(p, f'<div class="lo-columns lo-cols-{n}">{cells}</div>', extra=" lo-tight")


BLOCKS = {"Hero": b_hero, "Heading": b_heading, "Text": b_text, "Image": b_image, "Buttons": b_buttons,
          "Features": b_features, "Stats": b_stats, "Testimonials": b_testimonials, "Pricing": b_pricing,
          "Faq": b_faq, "Cta": b_cta, "LeadForm": b_leadform, "Booking": b_booking, "Video": b_video,
          "Spacer": b_spacer, "Columns": b_columns}


def _unwrap(html: str) -> str:
    """Inside a column a block drops its own section and container."""
    m = re.match(r'^<section class="[^"]*"[^>]*><div class="lo-wrap">(.*)</div></section>$', html, re.S)
    return m.group(1) if m else html


def render_blocks(content, ctx: dict, nested: bool = False) -> str:
    if not isinstance(content, list):
        return ""
    ctx["depth"] = ctx.get("depth", 0) + 1
    try:
        if ctx["depth"] > MAX_DEPTH:
            return ""
        out = []
        for block in content[:200]:
            if not isinstance(block, dict):
                continue
            fn = BLOCKS.get(str(block.get("type")))
            props = block.get("props") if isinstance(block.get("props"), dict) else {}
            if fn is None or (nested and fn is b_columns):
                continue
            html = fn(props, ctx)
            out.append(_unwrap(html) if nested else html)
        return "".join(out)
    finally:
        ctx["depth"] -= 1


# ------------------------------------------------------------------ the page


def theme_style(theme: dict) -> tuple[str, str | None]:
    """(body style with the theme's variables, Google Fonts family to load)."""
    primary = color(theme.get("primary"), "#4f46e5")
    font = FONTS.get(str(theme.get("font")), FONTS["inter"])
    heading = FONTS.get(str(theme.get("heading_font") or theme.get("font")), font)
    radius = RADIUS.get(str(theme.get("radius")), RADIUS["soft"])
    style = (f"--lo-primary:{primary};--lo-primary-ink:{ink_for(primary)};--lo-radius:{radius};"
             f"--lo-font:'{font[0]}',system-ui,sans-serif;--lo-heading:'{heading[0]}',system-ui,sans-serif")
    families = "&family=".join(dict.fromkeys([font[1], heading[1]]))
    return style, families


def header(site, pages: list, current_slug: str, nonce: str) -> str:
    s = site.settings or {}
    logo_img = img(s.get("logo_url"))
    logo = f'<img src="{logo_img}" alt="{e(site.name)}">' if logo_img else ""
    if not logo_img or s.get("logo_text_with_image"):
        logo += e(s.get("logo_text") or site.name)
    nav = "".join(f'<a href="/{e(p.slug)}"{" class=lo-active" if p.slug == current_slug else ""}>'
                  f'{e(p.published_title or p.title)}</a>' for p in pages if p.show_in_nav)
    if s.get("nav_cta_label"):
        nav += f'<a class="lo-btn lo-btn-primary" href="{link(s.get("nav_cta_link"))}">{e(s["nav_cta_label"])}</a>'
    toggle = '<button class="lo-menu-toggle" type="button" aria-label="Menu" id="lo-menu">Menu</button>' if nav else ""
    script = (f'<script nonce="{nonce}">document.getElementById("lo-menu")?.addEventListener("click",function()'
              '{this.closest(".lo-header").classList.toggle("lo-open")})</script>') if nav else ""
    return (f'<header class="lo-header"><div class="lo-wrap"><a class="lo-logo" href="/">{logo}</a>{toggle}'
            f'<nav class="lo-nav" aria-label="Main">{nav}</nav></div></header>{script}')


def footer(site, pages: list) -> str:
    s = site.settings or {}
    links = "".join(f'<a href="/{e(p.slug)}">{e(p.published_title or p.title)}</a>' for p in pages if p.show_in_nav)
    social = "".join(f'<a href="{link(s.get("socials", {}).get(k))}" rel="noopener">{label}</a>'
                     for k, label in SOCIALS if (s.get("socials") or {}).get(k))
    contact = " · ".join(e(v) for v in (s.get("phone"), s.get("email"), s.get("address")) if v)
    about = f'<p class="lo-muted" style="max-width:420px;margin-top:10px">{e(s["footer_text"])}</p>' \
        if s.get("footer_text") else ""
    from datetime import date

    social_html = f'<div class="lo-social">{social}</div>' if social else ""
    return (f'<footer class="lo-footer"><div class="lo-wrap"><div class="lo-footer-top"><div>'
            f'<a class="lo-logo" href="/">{e(s.get("logo_text") or site.name)}</a>{about}'
            f'{social_html}</div>'
            f'<div class="lo-footer-links">{links}</div></div>'
            f'<div class="lo-footer-bottom"><span>© {date.today().year} {e(site.name)}</span>'
            f'<span>{contact}</span></div></div></footer>')


def page_html(site, page, pages: list, *, host: str, forms: set[str], bookings: set[str], chat_key: str | None
              ) -> tuple[str, str]:
    """(HTML, CSP header) of a published page."""
    nonce = secrets.token_urlsafe(16)
    ctx = {"forms": forms, "bookings": bookings, "scripts": set(), "depth": 0}
    data = page.published_data or {}
    body = render_blocks(data.get("content"), ctx)
    style, families = theme_style(site.theme or {})
    title = page.seo_title or (site.name if page.slug == "" else f"{page.published_title or page.title} | {site.name}")
    desc = page.seo_description or (site.settings or {}).get("description") or ""
    url = f"https://{host}/{page.slug}"
    _, v = css()
    scripts = "".join(f'<script src="{e(src)}" async></script>' for src in sorted(ctx["scripts"]))
    if chat_key and _PUBLIC_ID.match(chat_key):
        scripts += f'<script src="{backend()}/embed/chat.js" data-bot="{e(chat_key)}" async></script>'
    og_image = img((site.settings or {}).get("share_image"))
    favicon = img((site.settings or {}).get("favicon_url"))
    head = (f'<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{e(title)}</title><meta name="description" content="{e(desc)}">'
            f'<link rel="canonical" href="{e(url)}"><meta property="og:title" content="{e(title)}">'
            f'<meta property="og:description" content="{e(desc)}"><meta property="og:url" content="{e(url)}">'
            f'<meta property="og:type" content="website">'
            + (f'<meta property="og:image" content="{og_image}">' if og_image else "")
            + (f'<link rel="icon" href="{favicon}">' if favicon else "")
            + '<link rel="preconnect" href="https://fonts.googleapis.com">'
            f'<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>'
            f'<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family={families}&display=swap">'
            f'<link rel="stylesheet" href="{backend()}/api/v1/public/sites/assets/site.css?v={v}">')
    html = (f'<!doctype html><html lang="{e((site.settings or {}).get("language") or "en")}"><head>{head}</head>'
            f'<body class="lo-site" style="{style}">{header(site, pages, page.slug, nonce)}<main>{body}</main>'
            f'{footer(site, pages)}{scripts}</body></html>')
    b = backend()
    csp = (f"default-src 'none'; script-src 'nonce-{nonce}' {b}; style-src 'unsafe-inline' {b} "
           "https://fonts.googleapis.com; font-src https://fonts.gstatic.com " + b + "; img-src https: http: data:; "
           f"frame-src {b} https://www.youtube-nocookie.com; connect-src {b}; base-uri 'none'; form-action {b}; "
           "frame-ancestors 'self'")
    return html, csp


def not_found_html(site=None) -> str:
    name = e(site.name) if site else "This site"
    _, v = css()
    return (f'<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,'
            f'initial-scale=1"><title>Page not found</title><link rel="stylesheet" '
            f'href="{backend()}/api/v1/public/sites/assets/site.css?v={v}"></head><body class="lo-site">'
            f'<section class="lo-section lo-center"><div class="lo-wrap"><h1 class="lo-h2">Page not found</h1>'
            f'<p class="lo-lead">{name} has no page at this address.</p><div class="lo-actions">'
            f'<a class="lo-btn lo-btn-primary" href="/">Go to the home page</a></div></div></section></body></html>')
