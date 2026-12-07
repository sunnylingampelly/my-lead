"""Optional local Overture Maps places (© Overture Maps Foundation, places theme: CDLA Permissive 2.0).

No new dependency: the admin downloads an extract for a region with Overture's official tooling, as GeoJSON or
newline-delimited GeoJSON, for example

    pip install overturemaps   # on any machine, not the server
    overturemaps download --bbox=73.7,18.4,74.0,18.7 -f geojsonseq --type=place -o pune.geojsonseq

and imports it: `python -m app.cli import-overture-places pune.geojsonseq --release 2026-11-19.0`. CSV with the
columns id,name,category,website,phone,email,address,city,region,country,latitude,longitude,confidence works too.
When the table has places inside a searched area, discovery reads them alongside OpenStreetMap and Wikidata."""
import csv
import json
from collections.abc import Iterator

from sqlalchemy import func, or_, select
from sqlalchemy.dialects.mysql import insert as mysql_insert
from sqlalchemy.orm import Session

from app.models.prospects import ProspectPlace
from app.services.prospects import extract as ex
from app.services.prospects.found import Found
from app.services.prospects.geo import Area
from app.utils.time import utcnow


def _first(v):
    if isinstance(v, str) and v.startswith(("[", "{")):
        try:
            v = json.loads(v)
        except ValueError:
            return v
    if isinstance(v, list):
        return v[0] if v else None
    return v


def _obj(v) -> dict:
    if isinstance(v, str):
        try:
            v = json.loads(v)
        except ValueError:
            return {}
    return v if isinstance(v, dict) else {}


def feature_to_row(feat: dict, release: str | None, default_country: str | None) -> dict | None:
    props = feat.get("properties") or feat
    geom = feat.get("geometry") or {}
    coords = geom.get("coordinates") if geom.get("type") == "Point" else None
    lat = props.get("latitude") or (coords[1] if coords else None)
    lon = props.get("longitude") or (coords[0] if coords else None)
    names = _obj(props.get("names"))
    name = names.get("primary") or props.get("name")
    pid = props.get("id") or feat.get("id")
    if not (pid and name and lat is not None and lon is not None):
        return None
    cats = _obj(props.get("categories"))
    primary = cats.get("primary") or props.get("category")
    alts = cats.get("alternate") or []
    if isinstance(alts, str):
        alts = [alts]
    addr = _obj(_first(props.get("addresses"))) if props.get("addresses") else {}
    socials = props.get("socials")
    if isinstance(socials, str):
        try:
            socials = json.loads(socials)
        except ValueError:
            socials = [socials]
    country = (addr.get("country") or props.get("country") or default_country or "")[:2].upper() or None
    return {
        "id": str(pid)[:64], "name": str(name)[:200], "category": (primary or None) and str(primary)[:120],
        "categories": " ".join(str(c) for c in [primary, *alts] if c)[:500] or None,
        "website": (_first(props.get("websites")) or props.get("website") or None),
        "phone": (str(_first(props.get("phones")) or props.get("phone") or "")[:40] or None),
        "email": (str(_first(props.get("emails")) or props.get("email") or "")[:254] or None),
        "socials": socials or None,
        "address": (addr.get("freeform") or props.get("address") or None),
        "city": (addr.get("locality") or props.get("city") or None),
        "region": (addr.get("region") or props.get("region") or None),
        "country": country, "latitude": float(lat), "longitude": float(lon),
        "confidence": float(props["confidence"]) if props.get("confidence") not in (None, "") else None,
        "release": release, "imported_at": utcnow(),
    }


def read_features(path: str) -> Iterator[dict]:
    """Features from a GeoJSON FeatureCollection, newline-delimited GeoJSON (with or without RS separators) or CSV."""
    low = path.lower()
    if low.endswith(".csv"):
        with open(path, encoding="utf-8", newline="") as fh:
            yield from csv.DictReader(fh)
        return
    with open(path, encoding="utf-8") as fh:
        head = fh.read(4096)
        fh.seek(0)
        if '"FeatureCollection"' in head and not low.endswith((".geojsonseq", ".geojsonl", ".ndjson", ".jsonl")):
            yield from (json.load(fh).get("features") or [])
            return
        for line in fh:
            line = line.strip().lstrip("\x1e")
            if line:
                yield json.loads(line)


def import_file(db: Session, path: str, *, release: str | None = None, country: str | None = None,
                batch: int = 1000) -> int:
    """Upsert the places in a file. Returns how many were imported."""
    n, rows = 0, []

    def flush():
        if not rows:
            return
        stmt = mysql_insert(ProspectPlace).values(rows)
        db.execute(stmt.on_duplicate_key_update({c: stmt.inserted[c] for c in rows[0] if c != "id"}))
        db.commit()
        rows.clear()

    for feat in read_features(path):
        row = feature_to_row(feat, release, country)
        if row is None:
            continue
        for k in ("website", "address", "city", "region"):
            if row[k] is not None:
                row[k] = str(row[k])[:500 if k in ("website", "address") else 100]
        rows.append(row)
        n += 1
        if len(rows) >= batch:
            flush()
    flush()
    return n


def has_places(db: Session, area: Area) -> bool:
    return bool(db.scalar(select(func.count()).select_from(ProspectPlace).where(*_in_area(area)).limit(1)))


def _in_area(area: Area) -> list:
    return [ProspectPlace.latitude.between(area.south, area.north),
            ProspectPlace.longitude.between(area.west, area.east),
            or_(ProspectPlace.country == area.country, ProspectPlace.country.is_(None))]


def search(db: Session, keyword: str, area: Area, limit: int = 400) -> list[Found]:
    kw = keyword.lower().strip()
    slug = kw.replace(" ", "_")
    like = f"%{kw}%"
    rows = db.scalars(select(ProspectPlace).where(
        *_in_area(area),
        or_(ProspectPlace.categories.like(f"%{slug}%"), ProspectPlace.name.like(like)),
    ).order_by(ProspectPlace.confidence.desc()).limit(limit)).all()
    out = []
    for p in rows:
        by_type = slug in (p.categories or "")
        website = p.website if p.website and "://" in p.website else (f"https://{p.website}" if p.website else None)
        dom = ex.domain_of(website) if website else None
        socials = {}
        for s in (p.socials or []):
            if isinstance(s, str) and (k := ex.social_kind(s)):
                socials.setdefault(k, s)
        if dom and ex.is_junk_domain(dom):
            if k := ex.social_kind(website or ""):
                socials.setdefault(k, website)
            website, dom = None, None
        out.append(Found(name=p.name, domain=dom, website=website,
                         phone=(ex.normalize_phone(p.phone, area.country)[0] or p.phone) if p.phone else None,
                         email=(p.email or None) and p.email.lower(), address=p.address, city=p.city or area.city,
                         region=p.region or area.region, country=p.country or area.country,
                         category=(p.category or "").replace("_", " ") or None, lat=p.latitude, lon=p.longitude,
                         socials=socials, source="overture", source_ref=p.id,
                         source_url=f"overture:{p.release or 'local'}:{p.id}", keyword=keyword, keyword_matched=by_type))
    return out
