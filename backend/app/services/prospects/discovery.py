"""Finding companies for a search, from free and open sources only.

For each "Where?" location the city is resolved to an area (Nominatim, with GeoNames for population/region and as a
fallback), then for each "What do they do?" keyword:

* osm: OpenStreetMap businesses via Overpass (keyword -> OSM tags, or a name search)
* wikidata: larger companies headquartered in the city whose industry/type matches (website, head count)
* overture: the optional local Overture Maps places extract, when one covers the area

"auto" uses all of them. Records about the same business are merged (domain, phone, Wikidata id, name + distance)
with per-source provenance; OpenStreetMap businesses tagged with a Wikidata id are enriched from Wikidata. The
optional company size filter drops companies whose published head count is outside the range (unknown sizes stay).

Without PROSPECTS_LIVE the search returns clearly labelled sample companies on .example domains (no network).
"""
import re
from dataclasses import dataclass, field

import httpx
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.logging import get_logger
from app.services.prospects import geo, net, osm, overture, wikidata
from app.services.prospects.extract import is_junk_domain
from app.services.prospects.found import Found, merge, size_matches
from app.services.prospects.geo import COUNTRY_NAMES  # noqa: F401 - re-exported for callers

log = get_logger(__name__)

SOURCES = ("auto", "osm", "wikidata", "overture")


@dataclass
class Batch:
    source: str
    simulated: bool
    queries: int = 0
    cost_usd: float = 0.0  # every source is free; kept for the run record
    items: list[Found] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    stats: dict = field(default_factory=lambda: {"sources": {}, "merged": 0, "notes": []})

    def count(self, source: str, n: int) -> None:
        self.stats["sources"][source] = self.stats["sources"].get(source, 0) + n

    def note(self, text: str) -> None:
        if text not in self.stats["notes"]:
            self.stats["notes"].append(text)


class DiscoveryError(Exception):
    pass


def source_for(requested: str | None) -> str:
    if not settings.PROSPECTS_LIVE:
        return "simulated"
    return requested if requested in SOURCES else "auto"  # older searches may ask for the removed "dataforseo"


def _known(f: Found, skip: set[str]) -> bool:
    return bool((f.domain and f.domain in skip) or f.dedupe_key in skip)


def discover(criteria: dict, source: str, limit: int, skip: set[str], db: Session | None = None) -> Batch:
    """Up to `limit` companies not in `skip` (domains and name|city keys already found or excluded)."""
    source = source_for(source)
    batch = Batch(source=source, simulated=source == "simulated")
    keywords = [k.strip() for k in criteria.get("keywords") or [] if k and k.strip()][:10]
    locations = [loc for loc in criteria.get("locations") or [] if loc.get("city") or loc.get("country")][:10]
    size = criteria.get("size")
    if source == "simulated":
        for loc in locations:
            for kw in keywords:
                batch.queries += 1
                _take(batch, _simulated(kw, loc), skip, limit, size)
        return batch
    use = {"osm", "wikidata", "overture"} if source == "auto" else {source}
    if not settings.PROSPECT_WIKIDATA_ENABLED:
        use.discard("wikidata")
    if not settings.PROSPECT_GEONAMES_USERNAME:
        batch.note("GeoNames is not configured (population and region of places are not shown)")
    for loc in locations:
        if len(batch.items) >= limit:
            break
        where = loc.get("city") or COUNTRY_NAMES.get((loc.get("country") or "").upper(), loc.get("country"))
        try:
            area = geo.resolve(loc.get("city"), (loc.get("country") or "IN").upper())
        except geo.GeoError as exc:
            batch.errors.append(str(exc))
            continue
        local = "overture" in use and db is not None and overture.has_places(db, area)
        if source == "overture" and not local:
            batch.errors.append(f"{where}: no local Overture places imported for this area")
            continue
        for kw in keywords:
            if len(batch.items) >= limit:
                break
            found: list[Found] = []
            for name, fn in (("osm", lambda k=kw, a=area: osm.search(k, a)),
                             ("wikidata", lambda k=kw, a=area: wikidata.search(k, a)),
                             ("overture", lambda k=kw, a=area: overture.search(db, k, a))):
                if name not in use or (name == "overture" and not local):
                    continue
                if name == "wikidata" and not area.wikidata:
                    batch.note(f"Wikidata: {where} has no Wikidata id on the map, so larger companies there were "
                               "not looked up")
                    continue
                batch.queries += 1
                try:
                    got = fn()
                except (httpx.HTTPError, net.ServiceBusy, ValueError, KeyError) as exc:
                    log.warning("prospect_discovery_failed", source=name, error=str(exc)[:200])
                    busy = isinstance(exc, net.ServiceBusy) or (isinstance(exc, httpx.HTTPStatusError) and
                                                                exc.response.status_code in net.RETRY_STATUS)
                    batch.errors.append(f"{kw} in {where} ({name}): " +
                                        ("the service is busy, try again in a few minutes" if busy
                                         else "the data source failed"))
                    continue
                batch.count(name, len(got))
                found += got
            _enrich_from_wikidata(batch, found, area.country, use)
            merged = merge(found)
            batch.stats["merged"] += len(found) - len(merged)
            _take(batch, _rank(merged), skip, limit, size)
    return batch


def _enrich_from_wikidata(batch: Batch, found: list[Found], country: str, use: set[str]) -> None:
    """OSM businesses tagged wikidata=Q...: official website and head count from Wikidata."""
    if "wikidata" not in use:
        return
    need = [f.wikidata for f in found if f.wikidata and f.source == "osm" and (not f.website or f.employees is None)]
    if not need:
        return
    try:
        extra = wikidata.enrich(need, country)
    except (httpx.HTTPError, net.ServiceBusy, ValueError, KeyError) as exc:
        log.info("prospect_wikidata_enrich_failed", error=str(exc)[:200])
        return
    for w in extra.values():
        w.keyword_matched = False
        w.lat = w.lon = None
        w.city = None
        found.append(w)
    batch.count("wikidata", len(extra))


def _rank(items: list[Found]) -> list[Found]:
    """Businesses with a website and confirmed by more sources first."""
    return sorted(items, key=lambda f: (0 if f.website else 1, -len(f.sources), 0 if f.keyword_matched else 1))


def _take(batch: Batch, items: list[Found], skip: set[str], limit: int, size: str | None) -> None:
    for f in items:
        if len(batch.items) >= limit:
            return
        if not f.name.strip() or (f.domain and is_junk_domain(f.domain)) or _known(f, skip):
            continue
        if size_matches(size, f.employees) is False:
            continue
        if f.domain:
            skip.add(f.domain)
        skip.add(f.dedupe_key)
        batch.items.append(f)


# ------------------------------------------------------------------ sample data (PROSPECTS_LIVE off)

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
        out.append(Found(name=f"{n} {keyword.title()}", domain=dom, website=f"https://{dom}/", phone=None,
                         address=f"{10 + i} Main Road, {city}", city=city, country=country, category=keyword,
                         employees=[4, 18, 60, 250][i % 4], source="simulated", source_ref=f"sim-{dom}",
                         source_url=None, keyword=keyword))
    return out
