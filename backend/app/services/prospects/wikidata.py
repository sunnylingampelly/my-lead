"""Wikidata (CC0) through its SPARQL endpoint: larger companies headquartered in the searched city whose industry or
type matches a keyword, with official website (P856), industry (P452), headquarters (P159) and employee count
(P1128) where published. Also enriches OpenStreetMap businesses that carry a `wikidata=Q...` tag.

Usage policy: an identifying User-Agent, a query timeout, one query at a time, backoff on 429 (Retry-After)."""
import re

from app.core.config import settings
from app.services.prospects import extract as ex
from app.services.prospects import net
from app.services.prospects.found import Found
from app.services.prospects.geo import Area

_throttle = net.Throttle(1.0)

_FIELDS = """
  OPTIONAL { ?item wdt:P856 ?website }
  OPTIONAL { ?item wdt:P1128 ?employees }
  OPTIONAL { ?item wdt:P452 ?industry . ?industry rdfs:label ?industryLabel . FILTER(LANG(?industryLabel) = "en") }
  OPTIONAL { ?item wdt:P159 ?hq . ?hq rdfs:label ?hqLabel . FILTER(LANG(?hqLabel) = "en") }
  OPTIONAL { ?item wdt:P625 ?coord }
  OPTIONAL { ?item wdt:P4264 ?linkedin }
  ?item rdfs:label ?itemLabel . FILTER(LANG(?itemLabel) = "en")
  FILTER NOT EXISTS { ?item wdt:P576 ?dissolved }
"""


def _literal(keyword: str) -> str:
    return re.sub(r"[^\w &.-]", "", keyword.lower(), flags=re.UNICODE)[:60].strip()


def build_query(keyword: str, city_qid: str, limit: int = 150) -> str:
    kw = _literal(keyword)
    return f"""SELECT ?item ?itemLabel ?website ?employees ?industryLabel ?hqLabel ?coord ?linkedin WHERE {{
  ?item wdt:P159 ?hqp . ?hqp wdt:P131* wd:{city_qid} .
  {{ ?item wdt:P452 ?t }} UNION {{ ?item wdt:P31 ?t }}
  ?t rdfs:label ?tl . FILTER(LANG(?tl) = "en" && CONTAINS(LCASE(?tl), "{kw}"))
{_FIELDS}}} LIMIT {limit}"""


def _query(sparql: str) -> list[dict]:
    data = net.request_json("GET", [settings.PROSPECT_WIKIDATA_SPARQL_URL], params={"query": sparql, "format": "json"},
                            timeout=settings.PROSPECT_WIKIDATA_TIMEOUT_SECONDS, attempts=2, throttle=_throttle,
                            headers={"Accept": "application/sparql-results+json"})
    return ((data or {}).get("results") or {}).get("bindings") or []


def _v(row: dict, k: str) -> str | None:
    return (row.get(k) or {}).get("value")


def parse(rows: list[dict], keyword: str | None, area: Area | None, country: str) -> list[Found]:
    """One Found per item (several rows per item when it has several websites, industries or head counts)."""
    by_item: dict[str, Found] = {}
    for row in rows:
        uri = _v(row, "item") or ""
        qid = uri.rsplit("/", 1)[-1]
        if not re.fullmatch(r"Q\d+", qid):
            continue
        f = by_item.get(qid)
        if f is None:
            coord = re.match(r"Point\(([-\d.]+) ([-\d.]+)\)", _v(row, "coord") or "")
            f = Found(name=(_v(row, "itemLabel") or qid)[:200], country=country, city=_v(row, "hqLabel") or
                      (area.city if area else None), region=area.region if area else None,
                      lat=float(coord.group(2)) if coord else None, lon=float(coord.group(1)) if coord else None,
                      wikidata=qid, source="wikidata", source_ref=qid, source_url=f"https://www.wikidata.org/wiki/{qid}",
                      keyword=keyword, category=keyword, sources=[{"source": "wikidata", "ref": qid, "at": None}])
            by_item[qid] = f
        site = _v(row, "website")
        if site and not f.website and (dom := ex.domain_of(site)) and not ex.is_junk_domain(dom):
            f.website, f.domain = site, dom
        emp = _v(row, "employees")
        if emp:
            try:
                n = int(float(emp))
                f.employees = max(f.employees or 0, n) or None
            except ValueError:
                pass
        if (ind := _v(row, "industryLabel")) and not f.industry:
            f.industry = ind[:120]
        if (li := _v(row, "linkedin")) and "linkedin" not in f.socials:
            f.socials["linkedin"] = f"https://www.linkedin.com/company/{li}"
    for f in by_item.values():
        f.sources, f.field_sources = [], {}
        f.stamp()
    return list(by_item.values())


def search(keyword: str, area: Area) -> list[Found]:
    """Companies of this kind headquartered in the area's city (needs the city's Wikidata id from Nominatim)."""
    if not area.wikidata:
        return []
    return parse(_query(build_query(keyword, area.wikidata)), keyword, area, area.country)


def enrich(qids: list[str], country: str) -> dict[str, Found]:
    """Website, industry and head count for OpenStreetMap businesses tagged with a Wikidata id."""
    qids = [q for q in dict.fromkeys(qids) if re.fullmatch(r"Q\d+", q)][:100]
    if not qids:
        return {}
    sparql = f"""SELECT ?item ?itemLabel ?website ?employees ?industryLabel ?hqLabel ?coord ?linkedin WHERE {{
  VALUES ?item {{ {' '.join('wd:' + q for q in qids)} }}
{_FIELDS}}}"""
    return {f.wikidata: f for f in parse(_query(sparql), None, None, country) if f.wikidata}
