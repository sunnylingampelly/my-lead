"""A company candidate from one or more open sources, with provenance for every value, and the merge that turns
records from OpenStreetMap, Wikidata and Overture about the same business into one company.

Two records are the same business when they share a website domain, a phone number (E.164), a Wikidata id, or a
normalised name close by (same name within 300 m, or a very similar name within 100 m; same name and same city when a
record has no coordinates). Each value keeps the source it came from, the record URL and when it was read."""
import math
import re
import unicodedata
from dataclasses import dataclass, field

from app.services.prospects.extract import domain_of
from app.utils.time import utcnow

# Which source wins for a value when several have it (first = preferred).
PRIORITY = {
    "website": ("wikidata", "osm", "overture"),  # Wikidata P856 is the official website
    "phone": ("osm", "overture", "wikidata"),
    "email": ("osm", "overture"),
    "address": ("osm", "overture", "wikidata"),
    "category": ("osm", "overture", "wikidata"),
    "industry": ("wikidata",),
    "employees": ("wikidata",),
    "city": ("osm", "overture", "wikidata"),
    "region": ("overture", "osm", "wikidata"),
    "name": ("osm", "wikidata", "overture"),
}
LICENCES = {
    "osm": "© OpenStreetMap contributors, ODbL 1.0 (openstreetmap.org/copyright)",
    "wikidata": "Wikidata, CC0 1.0",
    "overture": "© Overture Maps Foundation, places theme, CDLA Permissive 2.0",
    "geonames": "GeoNames (geonames.org), CC BY 4.0",
    "website": "the company's own public website",
    "simulated": "Sample data (not real companies)",
}


@dataclass
class Found:
    name: str
    domain: str | None = None
    website: str | None = None
    phone: str | None = None
    email: str | None = None
    address: str | None = None
    city: str | None = None
    region: str | None = None
    country: str | None = None
    category: str | None = None
    industry: str | None = None
    employees: int | None = None
    lat: float | None = None
    lon: float | None = None
    wikidata: str | None = None
    socials: dict[str, str] = field(default_factory=dict)
    rating: float | None = None
    reviews: int | None = None
    source: str = "osm"
    source_ref: str | None = None
    source_url: str | None = None
    keyword: str | None = None
    keyword_matched: bool = True  # the source matched the business type, not only a name
    sources: list[dict] = field(default_factory=list)
    field_sources: dict[str, dict] = field(default_factory=dict)

    def __post_init__(self):
        if not self.sources:
            self.stamp()

    def stamp(self) -> None:
        """Record provenance for this single-source record (each non-empty value comes from it)."""
        at = utcnow().isoformat()
        self.sources = [{"source": self.source, "ref": self.source_ref, "url": self.source_url, "at": at}]
        for f in ("name", "website", "phone", "email", "address", "city", "region", "category", "industry",
                  "employees"):
            if getattr(self, f) not in (None, ""):
                self.field_sources[f] = {"source": self.source, "url": self.source_url, "method": f"{self.source}_record",
                                         "at": at}

    @property
    def dedupe_key(self) -> str:
        return f"{name_key(self.name)}|{(self.city or '').strip().lower()}"[:255]


_LEGAL = {"pvt", "private", "ltd", "limited", "llp", "llc", "inc", "incorporated", "co", "corp", "corporation",
          "company", "the", "and", "fze", "fzco", "fz", "plc", "gmbh", "opc"}


def name_key(name: str | None) -> str:
    s = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode().lower().replace("&", " ")
    words = [w for w in re.findall(r"[a-z0-9]+", s) if w not in _LEGAL]
    return " ".join(words)


def _similar(a: str, b: str) -> bool:
    ta, tb = set(a.split()), set(b.split())
    if not ta or not tb:
        return False
    return len(ta & tb) / len(ta | tb) >= 0.75 or (a in b or b in a) and min(len(a), len(b)) >= 6


def distance_m(a: Found, b: Found) -> float | None:
    if None in (a.lat, a.lon, b.lat, b.lon):
        return None
    r = 6_371_000
    p1, p2 = math.radians(a.lat), math.radians(b.lat)
    dp, dl = p2 - p1, math.radians(b.lon - a.lon)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(h))


def same_business(a: Found, b: Found) -> bool:
    if a.domain and a.domain == b.domain:
        return True
    if a.phone and a.phone == b.phone and a.phone.startswith("+"):
        return True
    if a.wikidata and a.wikidata == b.wikidata:
        return True
    ka, kb = name_key(a.name), name_key(b.name)
    if not ka or not kb:
        return False
    d = distance_m(a, b)
    if ka == kb:
        if d is not None:
            return d <= 300
        return bool(a.city and b.city and a.city.strip().lower() == b.city.strip().lower())
    return d is not None and d <= 100 and _similar(ka, kb)


def _absorb(into: Found, other: Found) -> None:
    """Merge `other` into `into`: keep every source record, take each value from the preferred source."""
    known = {(s["source"], s["ref"]) for s in into.sources}
    into.sources += [s for s in other.sources if (s["source"], s["ref"]) not in known]
    for f, order in PRIORITY.items():
        mine, theirs = getattr(into, f), getattr(other, f)
        if theirs in (None, ""):
            continue
        rank = {s: i for i, s in enumerate(order)}
        mine_src = (into.field_sources.get(f) or {}).get("source")
        their_src = (other.field_sources.get(f) or {}).get("source")
        if mine in (None, "") or rank.get(their_src, 99) < rank.get(mine_src, 99):
            setattr(into, f, theirs)
            if f in other.field_sources:
                into.field_sources[f] = other.field_sources[f]
    into.domain = domain_of(into.website) if into.website else (into.domain or other.domain)
    for k, v in other.socials.items():
        into.socials.setdefault(k, v)
    for f in ("lat", "lon", "wikidata", "country"):
        if getattr(into, f) is None and getattr(other, f) is not None:
            setattr(into, f, getattr(other, f))
    into.keyword_matched = into.keyword_matched or other.keyword_matched


def merge(items: list[Found]) -> list[Found]:
    """One company per business (first-seen order kept)."""
    out: list[Found] = []
    for f in items:
        for g in out:
            if same_business(g, f):
                _absorb(g, f)
                break
        else:
            out.append(f)
    # A merge can make two kept companies the same (e.g. a domain learnt from a third record): one more pass.
    final: list[Found] = []
    for f in out:
        for g in final:
            if same_business(g, f):
                _absorb(g, f)
                break
        else:
            final.append(f)
    return final


SIZES = {"1-10": (1, 10), "11-50": (11, 50), "51-200": (51, 200), "201-1000": (201, 1000), "1000+": (1001, None)}


def size_matches(size: str | None, employees: int | None) -> bool | None:
    """True/False when both are known, None when the size isn't asked for or the head count isn't published."""
    if not size or employees is None or size not in SIZES:
        return None
    lo, hi = SIZES[size]
    return employees >= lo and (hi is None or employees <= hi)
