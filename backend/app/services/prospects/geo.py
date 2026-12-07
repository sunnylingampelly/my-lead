"""Where a search looks: the "Where?" city + country of the search, resolved to an area.

* Nominatim (OpenStreetMap, ODbL): the city's boundary (an Overpass area when it is a mapped boundary, otherwise its
  bounding box), its centre, and its Wikidata id (used to find companies headquartered there). One request a second
  at most, an identifying User-Agent, results cached: only search locations are geocoded, never in bulk. The base URL
  is configurable for a self-hosted Nominatim.
* GeoNames (CC BY 4.0, needs a free username): the place's population and state/region (shown with the search
  results and used to size a search radius), and a fallback geocoder when Nominatim has no answer. Free limits are
  respected with an hourly budget; results cached.
"""
import threading
import time
from collections import deque
from dataclasses import dataclass, field

import httpx

from app.core.config import settings
from app.core.logging import get_logger
from app.services.prospects import net

log = get_logger(__name__)

COUNTRY_NAMES = {"IN": "India", "AE": "United Arab Emirates", "US": "United States"}
COUNTRY_QID = {"IN": "Q668", "AE": "Q878", "US": "Q30"}  # Wikidata items of the supported countries

_nominatim = net.Throttle(settings.PROSPECT_NOMINATIM_MIN_INTERVAL_SECONDS)
_cache: dict[str, tuple[float, "Area | None"]] = {}
_cache_lock = threading.Lock()
CACHE_SECONDS = 24 * 3600


@dataclass
class Area:
    city: str | None
    country: str
    south: float
    west: float
    north: float
    east: float
    lat: float
    lon: float
    osm_type: str | None = None
    osm_id: int | None = None
    wikidata: str | None = None
    geonames_id: int | None = None
    population: int | None = None
    region: str | None = None
    display_name: str | None = None
    sources: list[str] = field(default_factory=list)  # nominatim|geonames

    @property
    def overpass_area_id(self) -> int | None:
        """Overpass area for a mapped boundary (relations and closed ways), else None (use the bounding box)."""
        if self.osm_id is None:
            return None
        if self.osm_type == "relation":
            return 3_600_000_000 + self.osm_id
        if self.osm_type == "way":
            return 2_400_000_000 + self.osm_id
        return None

    def contains(self, lat: float | None, lon: float | None) -> bool:
        return lat is not None and lon is not None and self.south <= lat <= self.north and self.west <= lon <= self.east


class GeoError(Exception):
    pass


def resolve(city: str | None, country: str) -> Area:
    """The area to search for a city in a country. Raises GeoError when no service knows the place."""
    country = (country or "IN").upper()
    key = f"{(city or '').strip().lower()}|{country}"
    with _cache_lock:
        hit = _cache.get(key)
        if hit and hit[0] > time.monotonic():
            if hit[1] is None:
                raise GeoError(f"Couldn't find {city or country} on the map")
            return hit[1]
    area = None
    try:
        area = nominatim(city, country)
    except (httpx.HTTPError, net.ServiceBusy, ValueError, KeyError) as exc:
        log.warning("prospect_nominatim_failed", error=str(exc)[:200])
    gn = None
    if settings.PROSPECT_GEONAMES_USERNAME and city:
        try:
            gn = geonames(city, country)
        except (httpx.HTTPError, net.ServiceBusy, ValueError, KeyError) as exc:
            log.warning("prospect_geonames_failed", error=str(exc)[:200])
    if area is None and gn is not None:
        area = gn
    elif area is not None and gn is not None:
        area.geonames_id, area.population, area.region = gn.geonames_id, gn.population, gn.region
        area.sources.append("geonames")
    with _cache_lock:
        _cache[key] = (time.monotonic() + CACHE_SECONDS, area)
    if area is None:
        raise GeoError(f"Couldn't find {city or country} on the map")
    return area


def nominatim(city: str | None, country: str) -> Area | None:
    params = {"format": "jsonv2", "limit": 1, "countrycodes": country.lower(), "extratags": 1}
    if city:
        params["q"] = city
    else:
        params["country"] = COUNTRY_NAMES.get(country, country)
    rows = net.request_json("GET", [settings.PROSPECT_NOMINATIM_URL.rstrip("/") + "/search"], params=params,
                            timeout=20, attempts=2, throttle=_nominatim)
    if not rows:
        return None
    r = rows[0]
    s, n, w, e = (float(x) for x in r["boundingbox"])
    extra = r.get("extratags") or {}
    pop = extra.get("population")
    return Area(city=city, country=country, south=s, west=w, north=n, east=e, lat=float(r["lat"]), lon=float(r["lon"]),
                osm_type=r.get("osm_type"), osm_id=int(r["osm_id"]) if r.get("osm_id") else None,
                wikidata=extra.get("wikidata"), population=int(pop) if str(pop or "").isdigit() else None,
                display_name=r.get("display_name"), sources=["nominatim"])


# ------------------------------------------------------------------ GeoNames

_gn_calls: deque[float] = deque()
_gn_lock = threading.Lock()


def _geonames_budget() -> bool:
    """True when a call fits in the hourly budget (the free tier allows 1,000 credits an hour)."""
    now = time.monotonic()
    with _gn_lock:
        while _gn_calls and _gn_calls[0] < now - 3600:
            _gn_calls.popleft()
        if len(_gn_calls) >= settings.PROSPECT_GEONAMES_HOURLY_LIMIT:
            return False
        _gn_calls.append(now)
        return True


def _radius_deg(population: int | None) -> float:
    """Half the side of a search box around a place without a bounding box (about 5/12/25 km)."""
    p = population or 0
    return 0.05 if p < 100_000 else 0.11 if p < 1_000_000 else 0.22


def geonames(city: str, country: str) -> Area | None:
    if not settings.PROSPECT_GEONAMES_USERNAME or not _geonames_budget():
        return None
    data = net.request_json("GET", [settings.PROSPECT_GEONAMES_URL.rstrip("/") + "/searchJSON"], params={
        "q": city, "country": country, "featureClass": "P", "maxRows": 1, "style": "FULL", "orderby": "relevance",
        "username": settings.PROSPECT_GEONAMES_USERNAME}, timeout=20, attempts=2)
    if isinstance(data, dict) and data.get("status"):  # {"status": {"message": ..., "value": 18/19/20 = limits}}
        raise ValueError(str(data["status"].get("message") or "GeoNames error")[:200])
    rows = (data or {}).get("geonames") or []
    if not rows:
        return None
    g = rows[0]
    lat, lon = float(g["lat"]), float(g["lng"])
    pop = int(g.get("population") or 0) or None
    box = g.get("bbox") or {}
    if box:
        s, w, n, e = float(box["south"]), float(box["west"]), float(box["north"]), float(box["east"])
    else:
        d = _radius_deg(pop)
        s, w, n, e = lat - d, lon - d, lat + d, lon + d
    return Area(city=city, country=country, south=s, west=w, north=n, east=e, lat=lat, lon=lon,
                geonames_id=int(g["geonameId"]) if g.get("geonameId") else None, population=pop,
                region=g.get("adminName1") or None, display_name=g.get("name"), sources=["geonames"])


def clear_cache() -> None:
    with _cache_lock:
        _cache.clear()
