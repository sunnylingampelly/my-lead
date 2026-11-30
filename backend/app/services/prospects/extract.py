"""Reading a company's website with plain code (no AI): text, links, JSON-LD, published emails, technology and
ad tracking, booking tools, job boards, and the people named on team/about pages.

Everything here is conservative: a fact is only kept when the page clearly says it, and people are only kept
when a name sits next to a recognisable job title (or is declared in schema.org data)."""
import html
import json
import re
from dataclasses import dataclass, field
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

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


class _Parser(HTMLParser):
    SKIP = {"script", "style", "noscript", "svg", "template", "head"}
    BLOCK = {"p", "div", "li", "h1", "h2", "h3", "h4", "h5", "h6", "td", "th", "span", "a", "strong", "b", "em",
             "figcaption", "dt", "dd", "section", "article", "header", "footer", "small", "br", "address"}

    def __init__(self, doc: Doc):
        super().__init__(convert_charrefs=True)
        self.doc, self.skip, self.buf, self.link, self.in_title, self.ld = doc, 0, [], None, False, None

    def _flush(self):
        t = re.sub(r"\s+", " ", "".join(self.buf)).strip()
        if t:
            self.doc.chunks.append(t)
        self.buf = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "title":
            self.in_title = True
        if tag == "meta" and (a.get("name") or a.get("property") or "").lower() in ("description", "og:description"):
            self.doc.description = self.doc.description or (a.get("content") or "").strip()[:500]
        if tag == "script":
            if a.get("src"):
                self.doc.scripts.append(urljoin(self.doc.url, a["src"]))
            if (a.get("type") or "").lower() == "application/ld+json":
                self.ld = []
        if tag in self.SKIP:
            self.skip += 1
            return
        if tag in self.BLOCK:
            self._flush()
        if tag == "a" and a.get("href"):
            self.link = [urljoin(self.doc.url, a["href"].strip()), []]
        if tag == "img" and a.get("alt") and not self.skip:
            pass

    def handle_endtag(self, tag):
        if tag == "title":
            self.in_title = False
        if tag == "script" and self.ld is not None:
            try:
                val = json.loads("".join(self.ld))
                for item in (val if isinstance(val, list) else [val]):
                    if isinstance(item, dict):
                        self.doc.jsonld.extend(item.get("@graph") or [item])
            except ValueError:
                pass
            self.ld = None
        if tag in self.SKIP:
            self.skip = max(0, self.skip - 1)
            return
        if tag == "a" and self.link:
            self.doc.links.append((self.link[0], re.sub(r"\s+", " ", "".join(self.link[1])).strip()))
            self.link = None
        if tag in self.BLOCK:
            self._flush()

    def handle_data(self, data):
        if self.ld is not None:
            self.ld.append(data)
            return
        if self.in_title:
            self.doc.title += data
            return
        if self.skip:
            return
        self.buf.append(data)
        if self.link:
            self.link[1].append(data)


def parse(url: str, text: str) -> Doc:
    doc = Doc(url=url, raw=text)
    p = _Parser(doc)
    try:
        p.feed(text)
        p.close()
    except Exception:  # noqa: BLE001, S110 - broken HTML: keep what was parsed
        pass
    p._flush()
    doc.title = re.sub(r"\s+", " ", doc.title).strip()[:200]
    return doc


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
    host = (urlsplit(u).hostname or "").lower().strip(".")
    if host.startswith("www."):
        host = host[4:]
    if not host or "." not in host or re.fullmatch(r"[\d.]+", host):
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
_OBFUSCATED = re.compile(r"([A-Za-z0-9._%+-]{1,64})\s*[\[(]\s*at\s*[\])]\s*([A-Za-z0-9-]+(?:\s*[\[(]\s*dot\s*[\])]\s*"
                         r"[A-Za-z0-9-]+)+)", re.I)
GENERIC_LOCALS = ("info", "hello", "contact", "office", "admin", "sales", "enquiry", "enquiries", "inquiry", "team",
                  "support", "mail", "owner", "business", "connect", "help")
_SKIP_LOCALS = ("noreply", "no-reply", "donotreply", "example", "test", "privacy", "abuse", "postmaster", "webmaster",
                "careers", "jobs", "hr", "recruit", "billing", "accounts", "invoice")


def _cf_decode(hexstr: str) -> str | None:
    """Cloudflare email protection: first byte is the XOR key for the rest."""
    try:
        b = bytes.fromhex(hexstr)
        return "".join(chr(c ^ b[0]) for c in b[1:])
    except ValueError:
        return None


def emails(doc: Doc, domain: str) -> list[str]:
    """Addresses on the company's own domain published on the page (mailto, text, obfuscated, Cloudflare)."""
    found: list[str] = []
    for href, _ in doc.links:
        if href.lower().startswith("mailto:"):
            found.append(href[7:].split("?")[0])
    found += EMAIL_RE.findall(html.unescape(doc.raw))
    for m in _OBFUSCATED.finditer(" ".join(doc.chunks)):
        found.append(m.group(1) + "@" + re.sub(r"\s*[\[(]\s*dot\s*[\])]\s*", ".", m.group(2), flags=re.I))
    for hexstr in re.findall(r'data-cfemail="([0-9a-fA-F]+)"', doc.raw):
        if (e := _cf_decode(hexstr)) and "@" in e:
            found.append(e)
    out = []
    for e in found:
        e = e.strip().strip(".").lower()
        local, _, host = e.partition("@")
        if not EMAIL_RE.fullmatch(e) or not (host == domain or host.endswith("." + domain)):
            continue
        if any(local.startswith(s) for s in _SKIP_LOCALS) or re.search(r"\.(png|jpg|gif|webp|svg)$", e):
            continue
        if e not in out:
            out.append(e)
    return out[:20]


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


CAREERS_RX = re.compile(r"\b(careers?|jobs|join[- ]us|we'?re[- ]hiring|work[- ]with[- ]us|vacanc(y|ies))\b", re.I)


def careers_link(doc: Doc, domain: str) -> str | None:
    for href, text in doc.links:
        if same_site(href, domain) and (CAREERS_RX.search(text) or CAREERS_RX.search(urlsplit(href).path)):
            return href
    return None


# ------------------------------------------------------------------ team pages and people

TEAM_RX = re.compile(r"\b(team|about|about[- ]us|our[- ]story|who[- ]we[- ]are|leadership|management|founders?|"
                     r"people|our[- ]doctors|our[- ]lawyers|partners|contact|contact[- ]us)\b", re.I)


def team_links(doc: Doc, domain: str, limit: int = 4) -> list[str]:
    scored: list[tuple[int, str]] = []
    for href, text in doc.links:
        if not same_site(href, domain) or href.split("#")[0].rstrip("/") == doc.url.split("#")[0].rstrip("/"):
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
             "founder", "partner", "head", "chief", "office", "company", "limited", "ltd", "pvt", "llc", "inc"}


@dataclass
class Person:
    full_name: str
    title: str | None
    seniority: str
    source_url: str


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
                         r"(co-?founded|founded|established|started|owns|founder|co-?founder|owner|proprietor)")


def _clean_title(text: str) -> str | None:
    t = re.sub(r"\s+", " ", text).strip(" ,.-–—|:")
    if 2 <= len(t) <= 80 and _TITLE_RX.search(t) and len(t.split()) <= 8:
        return t
    if 2 <= len(t) <= 40 and _QUAL_RX.match(t):
        return t
    return None


def people(doc: Doc, company_name: str | None = None) -> list[Person]:
    """Named people with a job title or degree: schema.org Person/founder data, name + title next to each other,
    and "X co-founded / owns ..." sentences. Someone whose surname is in the business name ranks as owner."""
    found: dict[str, Person] = {}
    biz = {w.lower() for w in re.findall(r"[A-Za-z]{3,}", company_name or "")}

    def add(name: str | None, title: str | None, rank: str | None = None):
        if not name:
            return
        key = name.lower()
        # The same person written with or without a first name ("Dr Dixit") is merged by full name only.
        if key in found and (found[key].title or not title) and not rank:
            return
        level = rank or seniority(title)
        if level not in ("owner",) and name.split()[-1].lower() in biz and len(name.split()) > 1:
            level = "owner"
        prev = found.get(key)
        found[key] = Person(name, title or (prev.title if prev else None),
                            "owner" if prev and prev.seniority == "owner" else level, doc.url)

    for item in doc.jsonld:
        for k in ("founder", "founders", "employee", "employees", "member", "members"):
            v = item.get(k) if isinstance(item, dict) else None
            for p in (v if isinstance(v, list) else [v] if v else []):
                if isinstance(p, dict) and p.get("name"):
                    add(_clean_name(str(p["name"])), str(p.get("jobTitle") or ("Founder" if "founder" in k else "")) or None)
        if isinstance(item, dict) and item.get("@type") == "Person" and item.get("name") and item.get("jobTitle"):
            add(_clean_name(str(item["name"])), str(item["jobTitle"]))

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
                add(name, title)
    for c in chunks:
        for m in _FOUNDED_RX.finditer(c):
            name = _clean_name(m.group(1))
            # Only people already named on the page (or with a full name here), never a stray capitalised word.
            if name and (name.lower() in found or len(name.split()) >= 2):
                verb = m.group(2).lower()
                add(name, found[name.lower()].title if name.lower() in found else
                    ("Co-founder" if "co" in verb else "Owner" if verb in ("owns", "owner", "proprietor") else "Founder"),
                    "owner")
    order = {"owner": 0, "exec": 1, "manager": 2, "other": 3}
    return sorted(found.values(), key=lambda p: order[p.seniority])[:12]


def split_name(full: str) -> tuple[str | None, str | None]:
    parts = [p for p in re.sub(r"^(Dr|Mr|Mrs|Ms|Prof|Er|Adv|CA)\.?\s+", "", full.strip()).split() if len(p) > 1 or
             p.isalpha()]
    if not parts:
        return None, None
    return parts[0], (parts[-1] if len(parts) > 1 else None)
