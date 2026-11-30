"""Finding companies for a search: one query per keyword x location.

* dataforseo: Google Maps results through DataForSEO's SERP API (licensed, paid per query). Best coverage for
  India, the UAE and the US. Needs DATAFORSEO_LOGIN/PASSWORD.
* osm: OpenStreetMap (Nominatim to find the city, Overpass for businesses with a website). Free; coverage depends
  on how well the area is mapped. Polite: one request at a time, an identifying User-Agent, mirrors in turn.
* simulated: deterministic companies on .example domains (no network), used unless PROSPECTS_LIVE is on.
"""
import re
import time
from dataclasses import dataclass, field

import httpx

from app.core.config import settings
from app.core.logging import get_logger
from app.services.prospects.extract import domain_of, is_junk_domain

log = get_logger(__name__)

COUNTRY_NAMES = {"IN": "India", "AE": "United Arab Emirates", "US": "United States"}
DATAFORSEO_LOCATION = {"IN": 2356, "AE": 2784, "US": 2840}
OVERPASS = ("https://overpass-api.de/api/interpreter", "https://overpass.kumi.systems/api/interpreter")
UA = {"User-Agent": "Signalcraft-Prospecting/1.0 (business directory lookup)"}


@dataclass
class Found:
    name: str
    domain: str
    website: str | None = None
    phone: str | None = None
    address: str | None = None
    city: str | None = None
    country: str | None = None
    category: str | None = None
    rating: float | None = None
    reviews: int | None = None
    source_ref: str | None = None
    keyword: str | None = None


@dataclass
class Batch:
    source: str
    simulated: bool
    queries: int = 0
    cost_usd: float = 0.0
    items: list[Found] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


class DiscoveryError(Exception):
    pass


def source_for(requested: str) -> str:
    if not settings.PROSPECTS_LIVE:
        return "simulated"
    has_dfs = bool(settings.DATAFORSEO_LOGIN and settings.DATAFORSEO_PASSWORD)
    if requested == "dataforseo" and not has_dfs:
        raise DiscoveryError("DataForSEO isn't connected on this platform yet")
    if requested in ("osm", "dataforseo"):
        return requested
    return "dataforseo" if has_dfs else "osm"


def _keep(f: Found, seen: set[str], out: list[Found]) -> None:
    if not f.domain or is_junk_domain(f.domain) or f.domain in seen or not f.name.strip():
        return
    seen.add(f.domain)
    out.append(f)


def discover(criteria: dict, source: str, limit: int, skip_domains: set[str]) -> Batch:
    """Up to `limit` companies not in `skip_domains` (already found or excluded), deduplicated by domain."""
    source = source_for(source)
    batch = Batch(source=source, simulated=source == "simulated")
    keywords = [k.strip() for k in criteria.get("keywords") or [] if k and k.strip()][:10]
    locations = [loc for loc in criteria.get("locations") or [] if loc.get("city") or loc.get("country")][:10]
    seen = set(skip_domains)
    for loc in locations:
        for kw in keywords:
            if len(batch.items) >= limit:
                return batch
            batch.queries += 1
            try:
                if source == "simulated":
                    found = _simulated(kw, loc)
                elif source == "dataforseo":
                    found = _dataforseo(kw, loc)
                    batch.cost_usd += settings.PROSPECT_COST_USD["dataforseo_query"]
                else:
                    found = _osm(kw, loc)
            except (httpx.HTTPError, DiscoveryError, ValueError, KeyError) as exc:
                log.warning("prospect_discovery_failed", source=source, error=str(exc)[:200])
                batch.errors.append(f"{kw} in {loc.get('city') or loc.get('country')}: "
                                    f"{exc if isinstance(exc, DiscoveryError) else 'the data source failed'}")
                continue
            for f in found:
                f.keyword = f.keyword or kw
                if len(batch.items) < limit:
                    _keep(f, seen, batch.items)
    return batch


# ------------------------------------------------------------------ DataForSEO (Google Maps)

def _dataforseo(keyword: str, loc: dict) -> list[Found]:
    country = (loc.get("country") or "US").upper()
    where = ", ".join(x for x in (loc.get("city"), COUNTRY_NAMES.get(country, country)) if x)
    body = [{"keyword": f"{keyword} in {where}", "location_code": DATAFORSEO_LOCATION.get(country, 2840),
             "language_code": "en", "depth": 100}]
    r = httpx.post("https://api.dataforseo.com/v3/serp/google/maps/live/advanced", json=body, timeout=60,
                   auth=(settings.DATAFORSEO_LOGIN or "", settings.DATAFORSEO_PASSWORD or ""))
    r.raise_for_status()
    data = r.json()
    task = (data.get("tasks") or [{}])[0]
    if task.get("status_code") not in (20000, None):
        raise DiscoveryError(f"DataForSEO: {task.get('status_message') or 'request failed'}")
    out = []
    for res in task.get("result") or []:
        for it in res.get("items") or []:
            url = it.get("url") or (f"https://{it['domain']}" if it.get("domain") else None)
            dom = domain_of(it.get("domain") or url)
            if not dom:
                continue
            info = it.get("address_info") or {}
            rating = it.get("rating") or {}
            out.append(Found(name=(it.get("title") or "").strip()[:200], domain=dom, website=url,
                             phone=it.get("phone"), address=it.get("address"), city=info.get("city") or loc.get("city"),
                             country=(info.get("country_code") or country)[:2].upper(), category=it.get("category"),
                             rating=rating.get("value"), reviews=rating.get("votes_count"),
                             source_ref=str(it.get("place_id") or it.get("cid") or "") or None))
    return out


# ------------------------------------------------------------------ OpenStreetMap

# Our own mapping from common business words to OpenStreetMap tags (anything else searches by name).
OSM_TAGS = {
    "dentist": '["amenity"="dentist"]', "dental": '["amenity"="dentist"]', "clinic": '["amenity"="clinic"]',
    "doctor": '["amenity"="doctors"]', "hospital": '["amenity"="hospital"]', "pharmacy": '["amenity"="pharmacy"]',
    "lawyer": '["office"="lawyer"]', "law firm": '["office"="lawyer"]', "accountant": '["office"="accountant"]',
    "chartered accountant": '["office"="accountant"]', "architect": '["office"="architect"]',
    "real estate": '["office"="estate_agent"]', "estate agent": '["office"="estate_agent"]',
    "insurance": '["office"="insurance"]', "software": '["office"="it"]', "it company": '["office"="it"]',
    "marketing agency": '["office"="advertising_agency"]', "agency": '["office"="advertising_agency"]',
    "consultant": '["office"="consulting"]', "travel agency": '["shop"="travel_agency"]',
    "restaurant": '["amenity"="restaurant"]', "cafe": '["amenity"="cafe"]', "hotel": '["tourism"="hotel"]',
    "gym": '["leisure"="fitness_centre"]', "fitness": '["leisure"="fitness_centre"]', "salon": '["shop"="hairdresser"]',
    "spa": '["leisure"="spa"]', "school": '["amenity"="school"]', "coaching": '["amenity"="training"]',
    "car dealer": '["shop"="car"]', "furniture": '["shop"="furniture"]', "jeweller": '["shop"="jewelry"]',
    "jewellery": '["shop"="jewelry"]', "electronics": '["shop"="electronics"]', "plumber": '["craft"="plumber"]',
    "electrician": '["craft"="electrician"]', "roofer": '["craft"="roofer"]', "interior": '["shop"="interior_decoration"]',
    "veterinary": '["amenity"="veterinary"]', "bakery": '["shop"="bakery"]', "logistics": '["office"="logistics"]',
}
_geo_cache: dict[str, tuple[float, float, float, float] | None] = {}
_last_nominatim = [0.0]


def _bbox(city: str | None, country: str) -> tuple[float, float, float, float] | None:
    key = f"{city}|{country}".lower()
    if key in _geo_cache:
        return _geo_cache[key]
    wait = 1.1 - (time.monotonic() - _last_nominatim[0])  # Nominatim: at most one request a second
    if wait > 0:
        time.sleep(wait)
    _last_nominatim[0] = time.monotonic()
    params = {"format": "json", "limit": 1, "countrycodes": country.lower()}
    params["q" if city else "country"] = city or COUNTRY_NAMES.get(country, country)
    r = httpx.get("https://nominatim.openstreetmap.org/search", params=params, headers=UA, timeout=20)
    r.raise_for_status()
    rows = r.json()
    box = None
    if rows:
        s, n, w, e = (float(x) for x in rows[0]["boundingbox"])
        box = (s, w, n, e)
    _geo_cache[key] = box
    return box


def _osm(keyword: str, loc: dict) -> list[Found]:
    country = (loc.get("country") or "US").upper()
    box = _bbox(loc.get("city"), country)
    if not box:
        raise DiscoveryError(f"Couldn't find {loc.get('city') or country} on the map")
    s, w, n, e = box
    tag = OSM_TAGS.get(keyword.lower().strip()) or OSM_TAGS.get(keyword.lower().rstrip("s"))
    safe = re.sub(r'["\\]', "", keyword)[:60]
    sel = tag or f'["name"~"{safe}",i]'
    q = (f'[out:json][timeout:40];(nwr{sel}["website"]({s},{w},{n},{e});'
         f'nwr{sel}["contact:website"]({s},{w},{n},{e}););out tags center 200;')
    data = None
    for i, url in enumerate(OVERPASS):
        try:
            r = httpx.post(url, data={"data": q}, headers=UA, timeout=60)
            if r.status_code in (429, 502, 503, 504):
                time.sleep(5)
                continue
            r.raise_for_status()
            data = r.json()
            break
        except httpx.HTTPError:
            if i == len(OVERPASS) - 1:
                raise
            time.sleep(2)
    if data is None:
        raise DiscoveryError("OpenStreetMap is busy right now; try again in a few minutes")
    out = []
    for el in data.get("elements") or []:
        t = el.get("tags") or {}
        site = t.get("website") or t.get("contact:website")
        dom = domain_of(site)
        if not dom or not t.get("name"):
            continue
        addr = ", ".join(x for x in (t.get("addr:housenumber"), t.get("addr:street"), t.get("addr:city")) if x)
        out.append(Found(name=t["name"][:200], domain=dom, website=site if "://" in site else f"https://{site}",
                         phone=t.get("phone") or t.get("contact:phone"), address=addr or None,
                         city=t.get("addr:city") or loc.get("city"), country=country,
                         category=(tag and keyword) or t.get("office") or t.get("shop") or t.get("amenity"),
                         source_ref=f"{el.get('type')}/{el.get('id')}"))
    return out


# ------------------------------------------------------------------ simulation

_SIM_NAMES = ["Apex", "Bright", "Crescent", "Delta", "Evergreen", "Falcon", "Granite", "Harbor", "Indigo", "Juniper",
              "Kestrel", "Lotus", "Meridian", "Nimbus", "Orchid", "Pioneer"]


def _simulated(keyword: str, loc: dict) -> list[Found]:
    city = (loc.get("city") or COUNTRY_NAMES.get((loc.get("country") or "IN").upper(), "")).strip()
    country = (loc.get("country") or "IN").upper()
    kslug = re.sub(r"[^a-z0-9]+", "-", keyword.lower()).strip("-")[:20] or "biz"
    cslug = re.sub(r"[^a-z0-9]+", "-", city.lower()).strip("-")[:20] or "city"
    out = []
    for i, n in enumerate(_SIM_NAMES[:8]):
        dom = f"{n.lower()}-{kslug}-{cslug}.example"
        out.append(Found(name=f"{n} {keyword.title()}", domain=dom, website=f"https://{dom}/",
                         phone=None, address=f"{10 + i} Main Road, {city}", city=city, country=country,
                         category=keyword, rating=round(3.6 + (i % 5) * 0.3, 1), reviews=12 + i * 9,
                         source_ref=f"sim-{dom}"))
    return out
