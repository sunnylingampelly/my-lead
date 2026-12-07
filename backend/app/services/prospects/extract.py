"""Reading a company's website with plain code (no AI), parsed with Beautiful Soup (the standard-library html.parser
backend: no lxml needed): text, links, JSON-LD, published emails (mailto, text, obfuscated "name [at] domain [dot]
com", Cloudflare email protection), phone numbers (Google libphonenumber), social profiles, job postings
(schema.org JobPosting, public job boards, careers pages), the organisation's description and logo, technology and ad
tracking, booking tools, and the people named on team/about pages.

Everything here is conservative: a fact is only kept when the page clearly says it, and people are only kept
when a name sits next to a recognisable job title (or is declared in schema.org data). Names are never guessed."""
import html
import json
import re
from dataclasses import dataclass, field
from urllib.parse import urljoin, urlsplit

import phonenumbers
from bs4 import BeautifulSoup, NavigableString

# ------------------------------------------------------------------ parsing


@dataclass
class Doc:
    url: str
    title: str = ""
    description: str = ""
    chunks: list[str] = field(default_factory=list)  # visible text, one block per element
    links: list[tuple[str, str]] = field(default_factory=list)  # (absolute href, link text)
    scripts: list[str] = field(default_factory=list)  # script src URLs
    jsonld: list[dict] = field(default_factory=list)
    raw: str = ""
    image: str | None = None  # og:image
    logo: str | None = None  # an <img> that says it is the logo
    person_links: list[tuple[str, str]] = field(default_factory=list)  # (linkedin.com/in URL, text around it)
    has_password: bool = False
    mount_point: bool = False  # an empty JS app root (#root, #app, #__next, ...)


SKIP = ("script", "style", "noscript", "svg", "template", "head", "iframe")
BLOCK = ("p", "div", "li", "h1", "h2", "h3", "h4", "h5", "h6", "td", "th", "span", "a", "strong", "b", "em",
         "figcaption", "dt", "dd", "section", "article", "header", "footer", "small", "address", "label", "button",
         "nav", "ul", "ol", "table", "tr", "blockquote", "main", "aside", "form", "i")
_MOUNTS = {"root", "app", "__next", "__nuxt", "___gatsby", "svelte", "main-app"}


def _flatten_ld(val, out: list[dict], depth: int = 0) -> None:
    if depth > 5:
        return
    if isinstance(val, list):
        for v in val:
            _flatten_ld(v, out, depth + 1)
    elif isinstance(val, dict):
        if "@graph" in val:
            _flatten_ld(val["@graph"], out, depth + 1)
        if "@type" in val:
            out.append(val)
        for k in ("itemListElement", "item", "mainEntity", "hasOfferCatalog"):
            if k in val:
                _flatten_ld(val[k], out, depth + 1)


def parse(url: str, text: str) -> Doc:
    doc = Doc(url=url, raw=text)
    try:
        soup = BeautifulSoup(text, "html.parser")
    except Exception:  # noqa: BLE001 - unparseable: an empty document
        return doc
    if soup.title and soup.title.string:
        doc.title = re.sub(r"\s+", " ", soup.title.get_text()).strip()[:200]
    for m in soup.find_all("meta"):
        key = (m.get("name") or m.get("property") or "").lower()
        if key in ("description", "og:description") and not doc.description:
            doc.description = (m.get("content") or "").strip()[:500]
        if key == "og:image" and m.get("content") and not doc.image:
            doc.image = urljoin(url, m["content"].strip())
    for s in soup.find_all("script"):
        if s.get("src"):
            doc.scripts.append(urljoin(url, s["src"]))
        if (s.get("type") or "").lower() == "application/ld+json":
            try:
                _flatten_ld(json.loads(s.string or s.get_text() or ""), doc.jsonld)
            except ValueError:
                pass
    for a in soup.find_all("a", href=True):
        href = urljoin(url, a["href"].strip())
        doc.links.append((href, re.sub(r"\s+", " ", a.get_text(" ")).strip()))
        if re.search(r"linkedin\.com/in/[^/?#\s]+", href, re.I):
            box = a
            for _ in range(3):  # the card the link sits in (name, title, profile link)
                if box.parent is not None and len(box.parent.get_text(" ", strip=True)) < 300:
                    box = box.parent
            doc.person_links.append((href.split("?")[0], re.sub(r"\s+", " ", box.get_text(" ", strip=True))[:300]))
    for img in soup.find_all("img"):
        hay = " ".join(str(img.get(k) or "") for k in ("class", "id", "alt", "src")).lower()
        if "logo" in hay and img.get("src") and not doc.logo:
            doc.logo = urljoin(url, img["src"].strip())
    doc.has_password = soup.find("input", attrs={"type": "password"}) is not None
    doc.mount_point = any(soup.find(id=m) is not None for m in _MOUNTS)
    for t in soup.find_all(SKIP):
        t.decompose()
    for br in soup.find_all("br"):
        br.replace_with(NavigableString("\n"))
    for t in soup.find_all(BLOCK):
        t.insert_before(NavigableString("\n"))
        t.insert_after(NavigableString("\n"))
    for line in soup.get_text().split("\n"):
        t = re.sub(r"\s+", " ", line).strip()
        if t:
            doc.chunks.append(t)
    return doc


def visible_text(doc: Doc) -> str:
    return " ".join(doc.chunks)


def is_js_shell(doc: Doc) -> bool:
    """The static HTML is clearly an empty JavaScript app (worth rendering only when PROSPECT_RENDER_JS is on)."""
    text = visible_text(doc)
    return len(text) < 250 and bool(doc.scripts) and (doc.mount_point or "enable javascript" in doc.raw.lower())


def is_login_wall(doc: Doc) -> bool:
    """A sign-in page (we never log in): a password field and little else."""
    return doc.has_password and len(visible_text(doc)) < 1500


# ------------------------------------------------------------------ domains

JUNK_DOMAINS = re.compile(
    r"(^|\.)(facebook|instagram|twitter|x|linkedin|youtube|tiktok|pinterest|wa|whatsapp|google|goo|bit|"
    r"yelp|tripadvisor|justdial|indiamart|sulekha|tradeindia|practo|zomato|swiggy|yellowpages|yell|"
    r"wikipedia|medium|blogspot|wordpress|wixsite|godaddysites|business\.site|sites\.google|"
    r"crunchbase|glassdoor|indeed|naukri|bayt|dubizzle|clutch|g2|bark|thumbtack|angi|houzz)\.",
    re.I)


def domain_of(url: str | None) -> str | None:
    if not url:
        return None
    u = url.strip()
    if "://" not in u:
        u = "http://" + u
    try:
        host = (urlsplit(u).hostname or "").lower().strip(".")
    except ValueError:
        return None
    if host.startswith("www."):
        host = host[4:]
    if not host or "." not in host or re.fullmatch(r"[\d.]+", host) or " " in host:
        return None
    return host


def is_junk_domain(domain: str) -> bool:
    """Directories, marketplaces, social networks and site builders: not the company's own website."""
    return bool(JUNK_DOMAINS.search(domain + "."))


def same_site(url: str, domain: str) -> bool:
    d = domain_of(url)
    return bool(d) and (d == domain or d.endswith("." + domain))


# ------------------------------------------------------------------ emails

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9.-]+\.[A-Za-z]{2,24}")
GENERIC_LOCALS = ("info", "hello", "contact", "office", "admin", "sales", "enquiry", "enquiries", "inquiry", "team",
                  "support", "mail", "owner", "business", "connect", "help")
_SKIP_LOCALS = ("noreply", "no-reply", "donotreply", "example", "test", "privacy", "abuse", "postmaster", "webmaster",
                "careers", "jobs", "hr", "recruit", "billing", "accounts", "invoice", "user", "username", "email",
                "yourname", "name")
FREE_MAIL = {"gmail.com", "googlemail.com", "yahoo.com", "yahoo.co.in", "yahoo.in", "ymail.com", "hotmail.com",
             "outlook.com", "outlook.in", "live.com", "msn.com", "rediffmail.com", "rediff.com", "aol.com",
             "icloud.com", "me.com", "protonmail.com", "proton.me", "zoho.com", "zohomail.in", "gmx.com", "mail.com",
             "yandex.com", "hotmail.co.uk", "yahoo.co.uk"}

# "name [at] domain [dot] com", "name(at)domain(dot)com", "name {at} domain", "name AT domain DOT com", "name @ x . com"
_OBF_AT = re.compile(r"\s*[\[({<]\s*(?:at|@)\s*[\])}>]\s*", re.I)
_OBF_DOT = re.compile(r"\s*[\[({<]\s*(?:dot|\.)\s*[\])}>]\s*", re.I)
_OBF_WORDS = re.compile(r"\b([A-Za-z0-9._%+-]{1,64})\s+(?:at|AT)\s+([A-Za-z0-9-]+(?:\s+(?:dot|DOT)\s+[A-Za-z0-9-]+)+)\b")
_OBF_SPACED = re.compile(r"\b([A-Za-z0-9._%+-]{1,64})\s+@\s+([A-Za-z0-9-]+(?:\s*\.\s*[A-Za-z0-9-]+)+)\b")


def _cf_decode(hexstr: str) -> str | None:
    """Cloudflare email protection: first byte is the XOR key for the rest."""
    try:
        b = bytes.fromhex(hexstr)
        return "".join(chr(c ^ b[0]) for c in b[1:]) if len(b) > 1 else None
    except ValueError:
        return None


def _deobfuscate(text: str) -> list[str]:
    out = []
    t = _OBF_DOT.sub(".", _OBF_AT.sub("@", text))
    out += EMAIL_RE.findall(t)
    for m in _OBF_WORDS.finditer(text):
        host = re.sub(r"\s+(?:dot|DOT)\s+", ".", m.group(2))
        if re.search(r"\.[A-Za-z]{2,24}$", host):
            out.append(f"{m.group(1)}@{host}")
    for m in _OBF_SPACED.finditer(text):
        out.append(m.group(1) + "@" + re.sub(r"\s+", "", m.group(2)))
    return out


def email_hits(doc: Doc, domain: str | None, *, allow_free: bool = False) -> list[tuple[str, str]]:
    """(address, method) for addresses on the company's own domain published on the page; with allow_free, also
    free-mail addresses (gmail.com, ...) that small businesses publish as their contact. method: mailto|text|
    obfuscated|cloudflare|jsonld."""
    found: list[tuple[str, str]] = []
    for href, _ in doc.links:
        if href.lower().startswith("mailto:"):
            found.append((html.unescape(href[7:].split("?")[0]), "mailto"))
    for hexstr in re.findall(r'data-cfemail="([0-9a-fA-F]+)"', doc.raw) + \
            re.findall(r"/cdn-cgi/l/email-protection#([0-9a-fA-F]+)", doc.raw):
        if (e := _cf_decode(hexstr)) and "@" in e:
            found.append((e, "cloudflare"))
    for item in doc.jsonld:
        for v in (item.get("email"), (item.get("contactPoint") or {}).get("email")
                  if isinstance(item.get("contactPoint"), dict) else None):
            if isinstance(v, str):
                found.append((v.removeprefix("mailto:"), "jsonld"))
    plain = set(EMAIL_RE.findall(html.unescape(doc.raw)))
    found += [(e, "text") for e in plain]
    found += [(e, "obfuscated") for e in _deobfuscate(visible_text(doc)) if e not in plain]
    out: list[tuple[str, str]] = []
    seen: set[str] = set()
    for e, method in found:
        e = e.strip().strip(".").lower()
        local, _, host = e.partition("@")
        if not EMAIL_RE.fullmatch(e) or e in seen:
            continue
        own = bool(domain) and (host == domain or host.endswith("." + domain))
        if not own and not (allow_free and host in FREE_MAIL):
            continue
        if any(local.startswith(s) for s in _SKIP_LOCALS) or re.search(r"\.(png|jpe?g|gif|webp|svg)$", e):
            continue
        seen.add(e)
        out.append((e, method))
    return out[:20]


def emails(doc: Doc, domain: str) -> list[str]:
    """Addresses on the company's own domain published on the page (mailto, text, obfuscated, Cloudflare)."""
    return [e for e, _ in email_hits(doc, domain)]


# ------------------------------------------------------------------ phones

_PHONE_TYPES = {
    phonenumbers.PhoneNumberType.MOBILE: "mobile", phonenumbers.PhoneNumberType.FIXED_LINE: "fixed_line",
    phonenumbers.PhoneNumberType.FIXED_LINE_OR_MOBILE: "fixed_or_mobile",
    phonenumbers.PhoneNumberType.TOLL_FREE: "toll_free", phonenumbers.PhoneNumberType.PREMIUM_RATE: "premium_rate",
    phonenumbers.PhoneNumberType.SHARED_COST: "shared_cost", phonenumbers.PhoneNumberType.VOIP: "voip",
    phonenumbers.PhoneNumberType.UAN: "uan",
}


def normalize_phone(raw: str | None, region: str | None) -> tuple[str | None, bool, str | None]:
    """(E.164, valid, type) for a number written in the search country's format (or with a + prefix)."""
    if not raw:
        return None, False, None
    try:
        n = phonenumbers.parse(raw.strip().removeprefix("tel:"), (region or "IN").upper())
    except phonenumbers.NumberParseException:
        return None, False, None
    if not phonenumbers.is_valid_number(n):
        return None, False, None
    return (phonenumbers.format_number(n, phonenumbers.PhoneNumberFormat.E164), True,
            _PHONE_TYPES.get(phonenumbers.number_type(n), "other"))


def phone_hits(doc: Doc, region: str | None) -> list[tuple[str, str, str]]:
    """(E.164, type, method) for valid numbers on the page: tel: links, schema.org telephone, then the text."""
    out: dict[str, tuple[str, str, str]] = {}
    cands: list[tuple[str, str]] = [(h[4:], "tel") for h, _ in doc.links if h.lower().startswith("tel:")]
    for item in doc.jsonld:
        for v in (item.get("telephone"), (item.get("contactPoint") or {}).get("telephone")
                  if isinstance(item.get("contactPoint"), dict) else None):
            if isinstance(v, str):
                cands.append((v, "jsonld"))
    for raw, method in cands:
        e164, ok, kind = normalize_phone(raw, region)
        if ok and e164 not in out:
            out[e164] = (e164, kind or "other", method)
    text = visible_text(doc)[:60_000]
    try:
        for m in phonenumbers.PhoneNumberMatcher(text, (region or "IN").upper(), leniency=phonenumbers.Leniency.VALID,
                                                 max_tries=200):
            e164 = phonenumbers.format_number(m.number, phonenumbers.PhoneNumberFormat.E164)
            if e164 not in out:
                out[e164] = (e164, _PHONE_TYPES.get(phonenumbers.number_type(m.number), "other"), "text")
    except Exception:  # noqa: BLE001, S110 - odd text: keep the numbers found so far
        pass
    return list(out.values())[:10]


# ------------------------------------------------------------------ social profiles

SOCIAL_RX: list[tuple[str, re.Pattern]] = [
    ("linkedin", re.compile(r"^https?://([a-z]{2,3}\.)?(www\.)?linkedin\.com/(company|school|showcase)/[^/?#\s]+", re.I)),
    ("linkedin_person", re.compile(r"^https?://([a-z]{2,3}\.)?(www\.)?linkedin\.com/in/[^/?#\s]+", re.I)),
    ("twitter", re.compile(r"^https?://(www\.|mobile\.)?(twitter|x)\.com/(?!share|intent|home|search|hashtag|i/)"
                           r"[A-Za-z0-9_]{1,15}/?$", re.I)),
    ("facebook", re.compile(r"^https?://(www\.|m\.|business\.)?facebook\.com/(?!sharer|share|dialog|plugins|tr[/?]|"
                            r"login|groups/?$)[^?#\s]+", re.I)),
    ("instagram", re.compile(r"^https?://(www\.)?instagram\.com/(?!p/|explore|accounts|reel/)[A-Za-z0-9_.]+/?$", re.I)),
    ("youtube", re.compile(r"^https?://(www\.|m\.)?youtube\.com/(@[\w.-]+|channel/[\w-]+|c/[\w.-]+|user/[\w.-]+)",
                           re.I)),
]


def social_kind(url: str) -> str | None:
    for kind, rx in SOCIAL_RX:
        if rx.match(url.strip()):
            return kind
    return None


def socials(doc: Doc) -> dict[str, str]:
    """The company's own profiles: first link of each kind (LinkedIn company page, X, Facebook, Instagram,
    YouTube), from links and schema.org sameAs. Personal LinkedIn profiles are matched to people instead."""
    urls = [h for h, _ in doc.links]
    for item in doc.jsonld:
        same = item.get("sameAs") if item.get("@type") != "Person" else None
        urls += [same] if isinstance(same, str) else [s for s in same or [] if isinstance(s, str)]
    out: dict[str, str] = {}
    for u in urls:
        k = social_kind(u)
        if k and k != "linkedin_person" and k not in out:
            out[k] = u.split("?")[0]
    return out


# ------------------------------------------------------------------ the organisation

ORG_TYPES = re.compile(r"(Organization|Corporation|Business|LocalBusiness|Store|Clinic|Dentist|Physician|Attorney|"
                       r"LegalService|Restaurant|Hotel|Agency|School|Company|NGO|Office|Service)$")


def _types(item: dict) -> list[str]:
    t = item.get("@type")
    return [str(x) for x in (t if isinstance(t, list) else [t]) if x]


def organization(doc: Doc) -> dict:
    """name, description, logo, employees from schema.org Organization/LocalBusiness data, else the page."""
    out: dict = {}
    for item in doc.jsonld:
        if not any(ORG_TYPES.search(t) for t in _types(item)):
            continue
        logo = item.get("logo") or item.get("image")
        if isinstance(logo, dict):
            logo = logo.get("url") or logo.get("contentUrl")
        if isinstance(logo, list):
            logo = logo[0] if logo and isinstance(logo[0], str) else None
        if isinstance(logo, str) and not out.get("logo"):
            out["logo"] = urljoin(doc.url, logo)
        if isinstance(item.get("description"), str) and not out.get("description"):
            out["description"] = item["description"].strip()[:1000]
        emp = item.get("numberOfEmployees")
        if isinstance(emp, dict):
            emp = emp.get("value") or emp.get("maxValue") or emp.get("minValue")
        if emp is not None and str(emp).isdigit() and not out.get("employees"):
            out["employees"] = int(emp)
        if isinstance(item.get("name"), str) and not out.get("name"):
            out["name"] = item["name"].strip()[:200]
    out.setdefault("description", doc.description or None)
    if not out.get("logo") and doc.logo:
        out["logo"] = doc.logo
    return out


def mentions_company(doc: Doc, name: str, *, phone: str | None = None, address: str | None = None) -> str | None:
    """How a page proves it belongs to this business (for a website we only guessed): 'name', 'phone',
    'address' or None. The name must appear with all its distinctive words."""
    from app.services.prospects.found import name_key

    text = (doc.title + " " + visible_text(doc)).lower()
    key = name_key(name)
    words = [w for w in key.split() if len(w) > 2]
    flat = re.sub(r"[^a-z0-9]+", " ", text)
    if words and all(re.search(rf"\b{re.escape(w)}\b", flat) for w in words):
        return "name"
    if phone and phone.startswith("+"):
        digits = re.sub(r"\D", "", phone)[-8:]
        if digits and digits in re.sub(r"\D", "", text):
            return "phone"
    if address:
        street = [w for w in re.findall(r"[a-z]{4,}", address.lower()) if w not in ("road", "street", "near", "india")]
        if len(street) >= 2 and all(w in flat for w in street[:3]):
            return "address"
    return None


# ------------------------------------------------------------------ technology, ads, booking, hiring

# (code, label, kind, needle in HTML or script URLs)
FINGERPRINTS: list[tuple[str, str, str, str]] = [
    ("wordpress", "WordPress", "tech", "/wp-content/"),
    ("shopify", "Shopify", "tech", "cdn.shopify.com"),
    ("wix", "Wix", "tech", "static.wixstatic.com"),
    ("squarespace", "Squarespace", "tech", "static1.squarespace.com"),
    ("webflow", "Webflow", "tech", "assets.website-files.com"),
    ("woocommerce", "WooCommerce", "tech", "woocommerce"),
    ("hubspot", "HubSpot", "tech", "js.hs-scripts.com"),
    ("zoho", "Zoho SalesIQ", "tech", "salesiq.zoho"),
    ("intercom", "Intercom", "tech", "widget.intercom.io"),
    ("tawk", "Tawk.to chat", "tech", "embed.tawk.to"),
    ("freshworks", "Freshworks", "tech", "freshchat"),
    ("wati", "WhatsApp widget", "tech", "wati.io"),
    ("hotjar", "Hotjar", "tech", "static.hotjar.com"),
    ("razorpay", "Razorpay", "tech", "checkout.razorpay.com"),
    ("stripe", "Stripe", "tech", "js.stripe.com"),
    ("google_analytics", "Google Analytics", "tech", "googletagmanager.com/gtag/js"),
    ("google_ads", "Google Ads", "ads", "AW-"),
    ("meta_pixel", "Meta (Facebook) pixel", "ads", "connect.facebook.net"),
    ("linkedin_insight", "LinkedIn Insight tag", "ads", "snap.licdn.com"),
    ("calendly", "Calendly", "booking", "calendly.com"),
    ("acuity", "Acuity Scheduling", "booking", "acuityscheduling.com"),
    ("practo", "Practo booking", "booking", "practo.com"),
    ("zcal", "Zoho Bookings", "booking", "zohobookings"),
]


def fingerprints(doc: Doc) -> list[tuple[str, str, str]]:
    hay = doc.raw + " " + " ".join(doc.scripts)
    out = []
    for code, label, kind, needle in FINGERPRINTS:
        if code == "google_ads":
            if re.search(r"""['"]AW-\d{6,}""", doc.raw):
                out.append((code, label, kind))
        elif needle in hay:
            out.append((code, label, kind))
    return out


ATS = [  # (provider, URL pattern with the board slug)
    ("greenhouse", re.compile(r"(?:boards|job-boards)\.greenhouse\.io/(?:embed/job_board\?for=)?([A-Za-z0-9_-]+)")),
    ("lever", re.compile(r"jobs\.lever\.co/([A-Za-z0-9_-]+)")),
    ("ashby", re.compile(r"jobs\.ashbyhq\.com/([A-Za-z0-9_.-]+)")),
    ("workable", re.compile(r"apply\.workable\.com/([A-Za-z0-9_-]+)")),
]


def job_boards(doc: Doc) -> list[tuple[str, str]]:
    hay = doc.raw + " " + " ".join(h for h, _ in doc.links)
    out = []
    for provider, rx in ATS:
        for slug in rx.findall(hay):
            if slug.lower() not in ("embed", "jobs", "api", "v1") and (provider, slug) not in out:
                out.append((provider, slug))
    return out[:3]


def ats_api_url(provider: str, slug: str) -> str:
    return {"greenhouse": f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs",
            "lever": f"https://api.lever.co/v0/postings/{slug}?mode=json",
            "ashby": f"https://api.ashbyhq.com/posting-api/job-board/{slug}",
            "workable": f"https://apply.workable.com/api/v1/widget/accounts/{slug}"}[provider]


def ats_jobs(provider: str, data) -> list[str]:
    """Open role titles from a public job-board API response."""
    if provider == "greenhouse":
        items = (data or {}).get("jobs") or []
        return [j.get("title") for j in items if j.get("title")]
    if provider == "lever":
        return [j.get("text") for j in (data or []) if isinstance(j, dict) and j.get("text")]
    if provider == "ashby":
        return [j.get("title") for j in (data or {}).get("jobs") or [] if j.get("title")]
    if provider == "workable":
        return [j.get("title") for j in (data or {}).get("jobs") or [] if j.get("title")]
    return []


@dataclass
class Job:
    title: str
    location: str | None
    date_posted: str | None
    url: str | None
    employment_type: str | None = None


def _job_location(loc) -> str | None:
    loc = loc[0] if isinstance(loc, list) and loc else loc
    if not isinstance(loc, dict):
        return None
    addr = loc.get("address") or {}
    if isinstance(addr, str):
        return addr[:120]
    parts = [addr.get(k) for k in ("addressLocality", "addressRegion", "addressCountry")]
    parts = [p.get("name") if isinstance(p, dict) else p for p in parts]
    return ", ".join(str(p) for p in parts if p)[:120] or None


def job_postings(doc: Doc) -> list[Job]:
    """schema.org JobPosting data on the page: title, location, date posted."""
    out: list[Job] = []
    for item in doc.jsonld:
        if "JobPosting" not in _types(item) or not isinstance(item.get("title"), str):
            continue
        remote = str(item.get("jobLocationType") or "").upper() == "TELECOMMUTE"
        et = item.get("employmentType")
        out.append(Job(title=html.unescape(item["title"]).strip()[:160],
                       location="Remote" if remote else _job_location(item.get("jobLocation")),
                       date_posted=str(item.get("datePosted") or "")[:10] or None,
                       url=urljoin(doc.url, item["url"]) if isinstance(item.get("url"), str) else doc.url,
                       employment_type=", ".join(et) if isinstance(et, list) else (et or None)))
    return out[:25]


HIRING_RX = re.compile(r"\b(we(?:'|’)?re hiring|we are hiring|now hiring|join our (?:growing )?team|current openings|"
                       r"open positions|job openings|open roles|vacancies)\b", re.I)


def hiring_text(doc: Doc) -> str | None:
    """A "we're hiring" style sentence on the page."""
    for c in doc.chunks:
        if len(c) <= 200 and HIRING_RX.search(c):
            return c
    return None


CAREERS_RX = re.compile(r"\b(careers?|jobs|join[- ]us|we'?re[- ]hiring|work[- ]with[- ]us|vacanc(y|ies))\b", re.I)


def careers_link(doc: Doc, domain: str) -> str | None:
    for href, text in doc.links:
        if same_site(href, domain) and (CAREERS_RX.search(text) or CAREERS_RX.search(urlsplit(href).path)):
            return href.split("#")[0]
    return None


# ------------------------------------------------------------------ which pages to read

TEAM_RX = re.compile(r"\b(team|about|about[- ]us|our[- ]story|who[- ]we[- ]are|leadership|management|founders?|"
                     r"people|our[- ]doctors|our[- ]lawyers|partners|contact|contact[- ]us)\b", re.I)
PAGE_KINDS: list[tuple[str, re.Pattern]] = [
    ("contact", re.compile(r"\b(contact(?:[- ]us)?|reach[- ]us|get[- ]in[- ]touch|locations?|offices?)\b", re.I)),
    ("team", re.compile(r"\b(team|leadership|management|founders?|people|our[- ]doctors|our[- ]lawyers|partners|"
                        r"board|directors|staff)\b", re.I)),
    ("about", re.compile(r"\b(about(?:[- ]us)?|our[- ]story|who[- ]we[- ]are|company|profile)\b", re.I)),
    ("careers", CAREERS_RX),
]


def _same_page(a: str, b: str) -> bool:
    return a.split("#")[0].rstrip("/") == b.split("#")[0].rstrip("/")


def page_links(doc: Doc, domain: str, extra: list[str] | None = None) -> list[tuple[str, str]]:
    """(kind, url) of the pages worth reading on this site, best first: contact, team/leadership, about, careers.
    `extra` are URLs from the sitemap (matched on their path only)."""
    picked: dict[str, tuple[int, int, str]] = {}
    cands = [(h, t) for h, t in doc.links] + [(u, "") for u in extra or []]
    for order, (href, text) in enumerate(cands):
        href = href.split("#")[0]
        if not href.startswith("http") or not same_site(href, domain) or _same_page(href, doc.url):
            continue
        path = urlsplit(href).path.lower()
        if re.search(r"\.(pdf|jpe?g|png|gif|zip|docx?|xlsx?|mp4|svg)$", path) or path.count("/") > 4:
            continue
        words = path.replace("/", " ").replace("-", " ").replace("_", " ")
        for rank, (kind, rx) in enumerate(PAGE_KINDS):
            if rx.search(text) or rx.search(words):
                key = href.rstrip("/")
                if key not in picked or (rank, order) < picked[key][:2]:
                    picked[key] = (rank, order, kind)
                break
    best = sorted(picked.items(), key=lambda kv: kv[1][:2])
    # Interleave the kinds so a long list of team pages doesn't crowd out the careers page.
    out: list[tuple[str, str]] = []
    per_kind: dict[str, int] = {}
    for url, (_, _, kind) in best:
        if per_kind.get(kind, 0) < 3:
            out.append((kind, url))
            per_kind[kind] = per_kind.get(kind, 0) + 1
    return out


def team_links(doc: Doc, domain: str, limit: int = 4) -> list[str]:
    scored: list[tuple[int, str]] = []
    for href, text in doc.links:
        if not same_site(href, domain) or _same_page(href, doc.url):
            continue
        path = urlsplit(href).path.lower()
        if re.search(r"\.(pdf|jpg|png|zip)$", path):
            continue
        hit = TEAM_RX.search(text) or TEAM_RX.search(path.replace("/", " "))
        if hit:
            word = hit.group(0).lower()
            rank = 0 if any(w in word for w in ("team", "leadership", "founder", "management", "people")) else \
                1 if "about" in word or "story" in word or "who" in word else 2
            scored.append((rank, href.split("#")[0]))
    out: list[str] = []
    for _, h in sorted(scored):
        if h not in out:
            out.append(h)
    return out[:limit]


# ------------------------------------------------------------------ team pages and people

OWNER_TITLES = ("owner", "founder", "co-founder", "cofounder", "proprietor", "principal", "managing partner",
                "managing director", "chief executive", "ceo", "president", "director & founder", "chairman")
EXEC_TITLES = ("chief", "cto", "cfo", "coo", "cmo", "cro", "director", "vp", "vice president", "head of", "partner",
               "general manager", "gm")
MANAGER_TITLES = ("manager", "lead", "head", "consultant", "specialist", "dr.", "doctor", "advocate", "architect")
TITLE_WORDS = OWNER_TITLES + EXEC_TITLES + MANAGER_TITLES
_TITLE_RX = re.compile(r"\b(" + "|".join(re.escape(t) for t in sorted(TITLE_WORDS, key=len, reverse=True)) + r")\b",
                       re.I)
_NAME_WORD = r"(?:[A-Z][a-z'’.-]+|[A-Z]\.)"
_NAME_RX = re.compile(rf"^(?:(?:Dr|Mr|Mrs|Ms|Prof|Er|Adv|CA)\.?\s+)?({_NAME_WORD}(?:\s+{_NAME_WORD}){{1,3}})$")
_INLINE_RX = re.compile(rf"\b((?:{_NAME_WORD}\s+){{1,3}}{_NAME_WORD})\s*(?:,|–|—|-|\||:)\s*([A-Z][\w&/ .,'-]{{2,60}})")
# Common words that look like names in headings ("Our Team", "Get Started").
_NOT_NAME = {"our", "the", "team", "about", "contact", "get", "started", "home", "services", "us", "meet", "read",
             "more", "learn", "why", "choose", "call", "book", "free", "best", "top", "new", "privacy", "policy",
             "terms", "copyright", "all", "rights", "reserved", "follow", "view", "profile", "director", "manager",
             "founder", "partner", "head", "chief", "office", "company", "limited", "ltd", "pvt", "llc", "inc",
             "careers", "jobs", "join", "apply", "now", "open", "clinic", "hospital", "dental", "group"}


@dataclass
class Person:
    full_name: str
    title: str | None
    seniority: str
    source_url: str
    method: str = "name_title"  # jsonld|name_title|inline|sentence
    linkedin: str | None = None


def seniority(title: str | None) -> str:
    t = (title or "").lower()
    if any(re.search(rf"\b{re.escape(w)}\b", t) for w in OWNER_TITLES):
        return "owner"
    if any(re.search(rf"\b{re.escape(w)}\b", t) for w in EXEC_TITLES):
        return "exec"
    if any(re.search(rf"\b{re.escape(w)}\b", t) for w in MANAGER_TITLES):
        return "manager"
    return "other"


def _clean_name(text: str) -> str | None:
    t = re.sub(r"\s+", " ", text).strip(" ,.-–—|:")
    m = _NAME_RX.match(t)
    if not m:
        return None
    name = m.group(1)
    words = name.replace(".", " ").split()
    if any(w.lower() in _NOT_NAME for w in words) or len(name) > 60:
        return None
    return name


# Professional degrees shown under a name (clinics, law and CA firms): the person is a practitioner.
_QUAL_RX = re.compile(r"^(?:(?:B\.?D\.?S|M\.?D\.?S|MBBS|M\.?B\.?B\.?S|M\.?D|M\.?S|BAMS|BHMS|DNB|FRCS|MRCP|CA|CPA|ACA|FCA|"
                      r"CS|LL\.?B|LL\.?M|MBA|Ph\.?D|B\.?Tech|M\.?Tech|B\.?Arch|M\.?Arch|CFA)\.?[\s,/&()-]*)+$", re.I)
_FOUNDED_RX = re.compile(rf"(?:Dr\.?\s+)?((?:{_NAME_WORD}\s+){{0,2}}{_NAME_WORD})\s+(?:has\s+|had\s+|is\s+the\s+|is\s+)?"
                         r"(co-?founded|founded|established|started|owns|founder|co-?founder|owner|proprietor)")


def _clean_title(text: str) -> str | None:
    t = re.sub(r"\s+", " ", text).strip(" ,.-–—|:")
    if 2 <= len(t) <= 80 and _TITLE_RX.search(t) and len(t.split()) <= 8:
        return t
    if 2 <= len(t) <= 40 and _QUAL_RX.match(t):
        return t
    return None


def people(doc: Doc, company_name: str | None = None) -> list[Person]:
    """Named people with a job title or degree: schema.org Person/founder data, name + title next to each other,
    and "X co-founded / owns ..." sentences. Someone whose surname is in the business name ranks as owner. A
    personal LinkedIn profile linked next to the name is kept with the person."""
    found: dict[str, Person] = {}
    biz = {w.lower() for w in re.findall(r"[A-Za-z]{3,}", company_name or "")}

    def add(name: str | None, title: str | None, rank: str | None = None, method: str = "name_title",
            linkedin: str | None = None):
        if not name:
            return
        key = name.lower()
        # The same person written with or without a first name ("Dr Dixit") is merged by full name only.
        if key in found and (found[key].title or not title) and not rank:
            if linkedin and not found[key].linkedin:
                found[key].linkedin = linkedin
            return
        level = rank or seniority(title)
        if level not in ("owner",) and name.split()[-1].lower() in biz and len(name.split()) > 1:
            level = "owner"
        prev = found.get(key)
        found[key] = Person(name, title or (prev.title if prev else None),
                            "owner" if prev and prev.seniority == "owner" else level, doc.url,
                            prev.method if prev else method, linkedin or (prev.linkedin if prev else None))

    def _li(p: dict) -> str | None:
        same = p.get("sameAs")
        for s in ([same] if isinstance(same, str) else same or []):
            if isinstance(s, str) and social_kind(s) == "linkedin_person":
                return s.split("?")[0]
        return None

    for item in doc.jsonld:
        for k in ("founder", "founders", "employee", "employees", "member", "members"):
            v = item.get(k) if isinstance(item, dict) else None
            for p in (v if isinstance(v, list) else [v] if v else []):
                if isinstance(p, dict) and p.get("name"):
                    add(_clean_name(str(p["name"])), str(p.get("jobTitle") or ("Founder" if "founder" in k else ""))
                        or None, method="jsonld", linkedin=_li(p))
        if "Person" in _types(item) and item.get("name") and item.get("jobTitle"):
            add(_clean_name(str(item["name"])), str(item["jobTitle"])[:160], method="jsonld", linkedin=_li(item))

    chunks = doc.chunks
    for i, c in enumerate(chunks):
        if len(c) > 160:
            continue
        name = _clean_name(c)
        if name and i + 1 < len(chunks):
            title = _clean_title(chunks[i + 1])
            if title:
                add(name, title)
                continue
        m = _INLINE_RX.search(c)
        if m and len(c) <= 120:
            name, title = _clean_name(m.group(1)), _clean_title(m.group(2))
            if name and title:
                add(name, title, method="inline")
    for c in chunks:
        for m in _FOUNDED_RX.finditer(c):
            name = _clean_name(m.group(1))
            # Only people already named on the page (or with a full name here), never a stray capitalised word.
            if name and (name.lower() in found or len(name.split()) >= 2):
                verb = m.group(2).lower()
                add(name, found[name.lower()].title if name.lower() in found else
                    ("Co-founder" if "co" in verb else "Owner" if verb in ("owns", "owner", "proprietor") else "Founder"),
                    "owner", method="sentence")
    for url, context in doc.person_links:
        for p in found.values():
            if not p.linkedin and p.full_name.lower() in context.lower():
                p.linkedin = url
                break
    order = {"owner": 0, "exec": 1, "manager": 2, "other": 3}
    return sorted(found.values(), key=lambda p: order[p.seniority])[:12]


def split_name(full: str) -> tuple[str | None, str | None]:
    parts = [p for p in re.sub(r"^(Dr|Mr|Mrs|Ms|Prof|Er|Adv|CA)\.?\s+", "", full.strip()).split() if len(p) > 1 or
             p.isalpha()]
    if not parts:
        return None, None
    return parts[0], (parts[-1] if len(parts) > 1 else None)
