"""OpenStreetMap businesses through the Overpass API (data © OpenStreetMap contributors, ODbL 1.0).

The "What do they do?" keywords map to OSM tags (a dentist is amenity=dentist, a law firm office=lawyer, ...); a
keyword without a mapping searches business names (offices, shops, crafts, amenities, healthcare, ...). The "Where?"
city is the Nominatim boundary (or its bounding box). Businesses without a website are kept: their website may be
identified later. Overpass etiquette: a query timeout, an identifying User-Agent, one query at a time, exponential
backoff on 429/504 and the configured mirrors in turn (point PROSPECT_OVERPASS_URLS at a self-hosted Overpass for
larger workloads)."""
import re

from app.core.config import settings
from app.services.prospects import extract as ex
from app.services.prospects import net
from app.services.prospects.found import Found
from app.services.prospects.geo import Area

# keyword -> OSM tag filters (each one is a separate Overpass statement)
OSM_TAGS: dict[str, list[str]] = {
    "dentist": ['["amenity"="dentist"]', '["healthcare"="dentist"]'],
    "dental": ['["amenity"="dentist"]', '["healthcare"="dentist"]'],
    "dental clinic": ['["amenity"="dentist"]', '["healthcare"="dentist"]'],
    "clinic": ['["amenity"="clinic"]', '["healthcare"="clinic"]'],
    "doctor": ['["amenity"="doctors"]', '["healthcare"="doctor"]'],
    "hospital": ['["amenity"="hospital"]'],
    "pharmacy": ['["amenity"="pharmacy"]'], "chemist": ['["amenity"="pharmacy"]', '["shop"="chemist"]'],
    "physiotherapist": ['["healthcare"="physiotherapist"]'], "optician": ['["shop"="optician"]'],
    "diagnostic": ['["healthcare"="laboratory"]'], "laboratory": ['["healthcare"="laboratory"]'],
    "lawyer": ['["office"="lawyer"]'], "law firm": ['["office"="lawyer"]'], "advocate": ['["office"="lawyer"]'],
    "notary": ['["office"="notary"]'],
    "accountant": ['["office"="accountant"]'], "chartered accountant": ['["office"="accountant"]'],
    "tax consultant": ['["office"="tax_advisor"]'], "tax advisor": ['["office"="tax_advisor"]'],
    "architect": ['["office"="architect"]'], "engineer": ['["office"="engineer"]'],
    "real estate": ['["office"="estate_agent"]'], "estate agent": ['["office"="estate_agent"]'],
    "property dealer": ['["office"="estate_agent"]'], "builder": ['["office"="construction_company"]'],
    "construction": ['["office"="construction_company"]', '["craft"="builder"]'],
    "insurance": ['["office"="insurance"]'], "financial advisor": ['["office"="financial_advisor"]'],
    "finance": ['["office"="financial"]', '["office"="financial_advisor"]'], "bank": ['["amenity"="bank"]'],
    "software": ['["office"="it"]', '["office"="software"]'], "it company": ['["office"="it"]'],
    "it services": ['["office"="it"]'], "web design": ['["office"="it"]'], "telecom": ['["office"="telecommunication"]'],
    "marketing agency": ['["office"="advertising_agency"]', '["office"="marketing"]'],
    "advertising": ['["office"="advertising_agency"]'], "agency": ['["office"="advertising_agency"]'],
    "consultant": ['["office"="consulting"]'], "consulting": ['["office"="consulting"]'],
    "recruitment": ['["office"="employment_agency"]'], "staffing": ['["office"="employment_agency"]'],
    "travel agency": ['["shop"="travel_agency"]', '["office"="travel_agent"]'],
    "travel agent": ['["shop"="travel_agency"]', '["office"="travel_agent"]'],
    "logistics": ['["office"="logistics"]'], "courier": ['["office"="courier"]', '["amenity"="courier"]'],
    "coworking": ['["amenity"="coworking_space"]', '["office"="coworking"]'],
    "ngo": ['["office"="ngo"]'], "association": ['["office"="association"]'],
    "restaurant": ['["amenity"="restaurant"]'], "cafe": ['["amenity"="cafe"]'], "bar": ['["amenity"="bar"]'],
    "bakery": ['["shop"="bakery"]'], "caterer": ['["craft"="caterer"]'],
    "hotel": ['["tourism"="hotel"]'], "guest house": ['["tourism"="guest_house"]'], "resort": ['["leisure"="resort"]'],
    "gym": ['["leisure"="fitness_centre"]'], "fitness": ['["leisure"="fitness_centre"]'],
    "yoga": ['["leisure"="fitness_centre"]["sport"="yoga"]'],
    "salon": ['["shop"="hairdresser"]', '["shop"="beauty"]'], "beauty": ['["shop"="beauty"]'],
    "hairdresser": ['["shop"="hairdresser"]'], "spa": ['["leisure"="spa"]', '["shop"="massage"]'],
    "school": ['["amenity"="school"]'], "college": ['["amenity"="college"]'], "university": ['["amenity"="university"]'],
    "coaching": ['["amenity"="training"]', '["amenity"="prep_school"]'], "tuition": ['["amenity"="prep_school"]'],
    "kindergarten": ['["amenity"="kindergarten"]'], "preschool": ['["amenity"="kindergarten"]'],
    "driving school": ['["amenity"="driving_school"]'], "music school": ['["amenity"="music_school"]'],
    "car dealer": ['["shop"="car"]'], "car repair": ['["shop"="car_repair"]'], "garage": ['["shop"="car_repair"]'],
    "motorcycle dealer": ['["shop"="motorcycle"]'], "tyres": ['["shop"="tyres"]'],
    "furniture": ['["shop"="furniture"]'], "jeweller": ['["shop"="jewelry"]'], "jewellery": ['["shop"="jewelry"]'],
    "jewelry": ['["shop"="jewelry"]'], "electronics": ['["shop"="electronics"]'],
    "mobile phone": ['["shop"="mobile_phone"]'], "computer": ['["shop"="computer"]'],
    "clothing": ['["shop"="clothes"]'], "boutique": ['["shop"="boutique"]', '["shop"="clothes"]'],
    "shoes": ['["shop"="shoes"]'], "hardware": ['["shop"="hardware"]', '["shop"="doityourself"]'],
    "supermarket": ['["shop"="supermarket"]'], "grocery": ['["shop"="convenience"]', '["shop"="greengrocer"]'],
    "florist": ['["shop"="florist"]'], "pet shop": ['["shop"="pet"]'], "bookshop": ['["shop"="books"]'],
    "stationery": ['["shop"="stationery"]'], "printing": ['["shop"="copyshop"]', '["craft"="printer"]'],
    "photographer": ['["craft"="photographer"]', '["shop"="photo"]'], "event": ['["amenity"="events_venue"]'],
    "wedding": ['["amenity"="events_venue"]', '["shop"="wedding"]'],
    "interior": ['["shop"="interior_decoration"]', '["office"="interior_design"]'],
    "interior designer": ['["office"="interior_design"]', '["shop"="interior_decoration"]'],
    "plumber": ['["craft"="plumber"]'], "electrician": ['["craft"="electrician"]'], "roofer": ['["craft"="roofer"]'],
    "carpenter": ['["craft"="carpenter"]'], "painter": ['["craft"="painter"]'], "hvac": ['["craft"="hvac"]'],
    "air conditioning": ['["craft"="hvac"]'], "tailor": ['["craft"="tailor"]'],
    "veterinary": ['["amenity"="veterinary"]'], "vet": ['["amenity"="veterinary"]'],
    "manufacturer": ['["man_made"="works"]', '["industrial"="factory"]'],
    "factory": ['["man_made"="works"]', '["industrial"="factory"]'],
    "warehouse": ['["industrial"="warehouse"]', '["building"="warehouse"]["name"]'],
    "solar": ['["craft"="photovoltaic"]', '["shop"="solar"]'], "security": ['["office"="security"]'],
    "cleaning": ['["shop"="dry_cleaning"]', '["office"="cleaning"]'], "laundry": ['["shop"="laundry"]'],
}
# Keys that mark something as a business, for name searches.
BUSINESS_KEYS = "office|shop|craft|amenity|healthcare|industrial|company|tourism|leisure|man_made"


def tags_for(keyword: str) -> list[str] | None:
    k = re.sub(r"\s+", " ", keyword.lower().strip())
    for cand in (k, k.rstrip("s"), k.removesuffix("es"), re.sub(r"ies$", "y", k)):
        if cand in OSM_TAGS:
            return OSM_TAGS[cand]
    return None


def _scope(area: Area) -> tuple[str, str]:
    """(set-up statement, filter suffix) for the search area."""
    if area.overpass_area_id:
        return f"area({area.overpass_area_id})->.a;", "(area.a)"
    return "", f"({area.south},{area.west},{area.north},{area.east})"


def build_query(keyword: str, area: Area) -> tuple[str, bool]:
    """The Overpass QL query and whether it matches the business type (True) or only names (False)."""
    setup, where = _scope(area)
    tags = tags_for(keyword)
    if tags:
        stmts = "".join(f'nwr{t}["name"]{where};' for t in tags)
    else:
        safe = re.sub(r'[^\w &.-]', "", keyword, flags=re.UNICODE)[:60].strip()
        stmts = f'nwr[~"^({BUSINESS_KEYS})$"~"."]["name"~"{safe}",i]{where};'
    q = (f"[out:json][timeout:{settings.PROSPECT_OVERPASS_TIMEOUT_SECONDS}];{setup}({stmts});"
         f"out tags center {settings.PROSPECT_OVERPASS_MAX_RESULTS};")
    return q, bool(tags)


def search(keyword: str, area: Area) -> list[Found]:
    q, by_type = build_query(keyword, area)
    # "runtime error: Query timed out ..." comes back as a 200 with a remark and no elements: try the next mirror.
    data = net.request_json("POST", settings.PROSPECT_OVERPASS_URLS, data={"data": q},
                            timeout=settings.PROSPECT_OVERPASS_TIMEOUT_SECONDS + 15, attempts=3,
                            accept=lambda d: isinstance(d, dict) and not (d.get("remark") and not d.get("elements")))
    return [f for el in (data or {}).get("elements") or [] if (f := parse_element(el, keyword, area, by_type))]


def parse_element(el: dict, keyword: str, area: Area, by_type: bool = True) -> Found | None:
    t = el.get("tags") or {}
    name = (t.get("name") or t.get("name:en") or "").strip()
    if not name:
        return None
    site = t.get("website") or t.get("contact:website") or t.get("url")
    socials: dict[str, str] = {}
    for key in ("facebook", "instagram", "linkedin", "twitter", "youtube"):
        v = t.get(f"contact:{key}") or t.get(key)
        if v and v.startswith("http"):
            socials[key] = v
    website = None
    if site:
        site = site.split(";")[0].strip()
        site = site if "://" in site else f"https://{site}"
        dom = ex.domain_of(site)
        if dom and not ex.is_junk_domain(dom):
            website = site
        elif dom and (kind := ex.social_kind(site)):
            socials.setdefault(kind, site)
    phone = (t.get("phone") or t.get("contact:phone") or t.get("contact:mobile") or t.get("mobile") or "")
    phone = phone.split(";")[0].strip() or None
    e164 = ex.normalize_phone(phone, area.country)[0] if phone else None
    email = (t.get("email") or t.get("contact:email") or "").split(";")[0].strip().lower() or None
    addr = ", ".join(x for x in (t.get("addr:housenumber"), t.get("addr:street"), t.get("addr:suburb"),
                                 t.get("addr:city"), t.get("addr:postcode")) if x)
    centre = el.get("center") or {}
    lat, lon = el.get("lat", centre.get("lat")), el.get("lon", centre.get("lon"))
    kind = el.get("type")
    category = keyword if by_type else (t.get("office") or t.get("shop") or t.get("craft") or t.get("amenity")
                                        or t.get("healthcare"))
    return Found(name=name[:200], domain=ex.domain_of(website) if website else None, website=website,
                 phone=e164 or phone, email=email if email and "@" in email else None, address=addr[:500] or None,
                 city=t.get("addr:city") or area.city, region=t.get("addr:state") or area.region, country=area.country,
                 category=(category or None) and str(category).replace("_", " ")[:120], lat=lat, lon=lon,
                 wikidata=t.get("wikidata") if re.fullmatch(r"Q\d+", t.get("wikidata") or "") else None,
                 socials=socials, source="osm", source_ref=f"{kind}/{el.get('id')}",
                 source_url=f"https://www.openstreetmap.org/{kind}/{el.get('id')}", keyword=keyword,
                 keyword_matched=by_type)
