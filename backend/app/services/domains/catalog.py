"""Finding a domain and what it costs.

* Lead Orbit sells a short list of extensions that need no extra registry paperwork (SELLABLE). A search checks the
  name typed in all of them in one Namecheap call and puts the extension typed (or .com / .in) first.
* Prices: Namecheap's price (USD, the account's own price with the ICANN fee) x DOMAIN_MARKUP, converted to the
  wallet's currency and rounded up to a friendly number (INR to the next ...9). Price lists are fetched in one call
  per action and kept for PRICE_TTL; in simulation a fixed list is used.
* Simulation (no Namecheap keys, or DOMAINS_MODE=simulation): a name is "taken" when it is a well-known one or
  already bought here; nothing is registered. Production never sells simulated domains (_open).
"""
import math
import re
import threading
import time
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import ValidationFailed
from app.core.logging import get_logger

log = get_logger(__name__)

# In the order suggestions are shown. All are API-registerable at Namecheap without extended attributes.
SELLABLE = ("com", "in", "co.in", "net", "org", "co", "io", "ai", "online", "store", "tech", "site", "xyz", "shop",
            "app", "dev", "biz", "info", "me")
POPULAR = {"com", "in", "co.in"}
# Extensions whose registry doesn't allow WHOIS privacy (the owner's details are still redacted under GDPR rules
# where the registry does that itself).
NO_PRIVACY = {"in", "co.in", "ai", "us", "ca", "eu", "uk", "co.uk"}
# Sold with a longer first term.
MIN_YEARS = {"ai": 2}
MAX_YEARS = 5
PRICE_TTL = 6 * 3600
# Simulation: (register, renew) USD a year, close to Namecheap's list.
SIM_PRICES = {"com": ("11.28", "16.98"), "in": ("9.98", "11.98"), "co.in": ("6.98", "8.98"), "net": ("12.98", "17.98"),
              "org": ("9.98", "15.98"), "co": ("12.98", "28.98"), "io": ("39.98", "59.98"), "ai": ("79.98", "89.98"),
              "online": ("1.98", "34.98"), "store": ("1.98", "54.98"), "tech": ("6.98", "54.98"),
              "site": ("1.98", "39.98"), "xyz": ("1.98", "14.98"), "shop": ("1.98", "37.98"), "app": ("14.98", "18.98"),
              "dev": ("12.98", "16.98"), "biz": ("4.98", "21.98"), "info": ("3.98", "23.98"), "me": ("4.98", "20.98")}
SIM_TAKEN = {"google", "amazon", "facebook", "flipkart", "example", "test", "leadorbit", "namecheap", "hostinger"}

_LABEL = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
_cache: dict[str, tuple[float, dict]] = {}
_lock = threading.Lock()


def simulated() -> bool:
    return not settings.domains_live


def is_open() -> bool:
    """Buying is offered: for real with Namecheap keys, simulated only outside production."""
    return settings.domains_live or settings.ENVIRONMENT != "production"


def require_open() -> None:
    if not is_open():
        raise ValidationFailed("Buying domains isn't switched on yet.", code="DOMAINS_UNAVAILABLE")


def client():
    from app.providers.domains.namecheap import Namecheap

    return Namecheap(settings.NAMECHEAP_API_USER or "", settings.NAMECHEAP_API_KEY or "", settings.NAMECHEAP_USERNAME,
                     settings.NAMECHEAP_CLIENT_IP or "", sandbox=settings.NAMECHEAP_SANDBOX)


def registrar_errors() -> tuple:
    from app.providers.domains.namecheap import RegistrarError, RegistrarUnavailable

    return (RegistrarError, RegistrarUnavailable, ValueError)


# Namecheap refusing Lead Orbit's own account (key, user, whitelisted IP, API access): a set-up problem for the
# platform admin, not an outage. Numbers from Namecheap's global error list, plus their wording as a fallback.
SETUP_NUMBERS = {"1010101", "1010102", "1010104", "1011101", "1011102", "1011104", "1011105", "1011150", "1017150"}
_SETUP_WORDS = re.compile(r"\b(api ?key|api access|request ?ip|client ?ip|whitelist\w*|user ?name|api ?user)\b", re.I)
# The last set-up problem Namecheap reported (shown to platform admins on the Domains page), cleared on success.
last_problem: str | None = None


def is_setup_problem(exc: Exception) -> bool:
    from app.providers.domains.namecheap import RegistrarError

    return isinstance(exc, RegistrarError) and (exc.number in SETUP_NUMBERS or bool(_SETUP_WORDS.search(str(exc))))


def _ok() -> None:
    global last_problem
    last_problem = None


def unavailable(exc: Exception) -> ValidationFailed:
    global last_problem
    if is_setup_problem(exc):
        last_problem = f"{str(exc)[:200]} (Namecheap error {getattr(exc, 'number', None) or 'unknown'})"
        log.error("namecheap_setup_problem", number=getattr(exc, "number", None), detail=str(exc)[:200])
        return ValidationFailed("Buying domains isn't available just now. Our team has been told; please try again "
                                "later.", code="DOMAINS_SETUP")
    log.warning("namecheap_unavailable", error=type(exc).__name__, detail=str(exc)[:200])
    return ValidationFailed("Our domain partner couldn't be reached just now. Try again in a minute.",
                            code="PROVIDER_UNAVAILABLE")


# ------------------------------------------------------------------ names


def tld_of(domain: str) -> str:
    """The sellable extension of a full name ('co.in' for x.co.in), or ''."""
    for t in sorted(SELLABLE, key=len, reverse=True):
        if domain.endswith("." + t) and _LABEL.match(domain[: -len(t) - 1] or "-"):
            return t
    return ""


def normalize(q: str) -> tuple[str, str]:
    """('mybrand', 'in') from what someone typed: 'https://www.MyBrand.in/', 'my brand', 'my_brand'."""
    q = (q or "").strip().lower()
    q = re.sub(r"^[a-z]+://", "", q).split("/", 1)[0].split("?", 1)[0]
    if q.startswith("www."):
        q = q[4:]
    q = re.sub(r"[\s_]+", "", q.strip(".").strip())  # "chai and co" -> chaiandco, as people write domains
    tld = tld_of(q)
    sld = q[: -len(tld) - 1] if tld else q.split(".", 1)[0]
    sld = re.sub(r"[^a-z0-9-]", "", sld).strip("-")
    sld = re.sub(r"-{2,}", "-", sld)[:63]
    return sld, tld


def check_name(domain: str) -> tuple[str, str]:
    """(sld, tld) of a full domain Lead Orbit sells, or ValidationFailed."""
    domain = (domain or "").strip().lower().rstrip(".")
    tld = tld_of(domain)
    sld = domain[: -len(tld) - 1] if tld else ""
    if not tld or not _LABEL.match(sld) or "." in sld:
        raise ValidationFailed("That isn't a domain we can register. Try a name like yourbrand.com.",
                               code="INVALID_DOMAIN")
    if len(sld) < 2 and tld not in ("com", "net", "org"):
        raise ValidationFailed("That name is too short for this extension.", code="INVALID_DOMAIN")
    return sld, tld


# ------------------------------------------------------------------ prices


def _price_list(action: str) -> dict[str, dict[int, Decimal]]:
    if simulated():
        col = 0 if action == "REGISTER" else 1
        return {t: {1: Decimal(p[col])} for t, p in SIM_PRICES.items()}
    with _lock:
        hit = _cache.get(action)
        if hit and hit[0] > time.monotonic():
            return hit[1]
    try:
        prices = client().pricing(action)
    except registrar_errors() as exc:
        if hit:  # an old list beats no list
            return hit[1]
        raise unavailable(exc) from exc
    _ok()
    with _lock:
        _cache[action] = (time.monotonic() + PRICE_TTL, prices)
    return prices


def _per_year(tld: str, action: str) -> dict[int, Decimal]:
    per = _price_list(action).get(tld) or {}
    if not per and action != "REGISTER":
        per = _price_list("REGISTER").get(tld) or {}
    if not per:
        raise ValidationFailed(f".{tld} domains can't be priced just now. Try again later.", code="NO_PRICE")
    return per


def usd_cost(tld: str, action: str, years: int = 1) -> Decimal:
    """Namecheap's USD price for `years`: its own per-year price for that term when it lists one; otherwise the
    first year at the 1-year price and the others at the renewal price (how a multi-year registration is billed)."""
    per = _per_year(tld, action)
    if years in per:
        return per[years] * years
    first = per.get(1) or min(per.values())
    if years == 1:
        return first
    rest = _per_year(tld, "RENEW")
    return first + (rest.get(1) or min(rest.values())) * (years - 1)


def friendly(raw: Decimal, currency: str) -> Decimal:
    """Rounded up: INR to the next ...9 (899, 1,199), other currencies to ....99."""
    if currency == "INR":
        v = Decimal(math.ceil(raw / 10) * 10 - 1)
        return v if v >= raw else v + 10
    v = Decimal(math.ceil(raw)) - Decimal("0.01")
    return v if v >= raw else v + 1


def sell_price(usd: Decimal, currency: str) -> Decimal:
    from app.services.billing import wallet as wl

    raw = wl.convert(usd * Decimal(str(settings.DOMAIN_MARKUP)), "USD", currency)
    return friendly(raw, currency)


def quote(tld: str, currency: str, years: int, *, action: str = "REGISTER") -> dict:
    """What a purchase or renewal costs in `currency`: total for the term and the yearly renewal after it.
    Premium names (priced per name by the registry) aren't sold."""
    usd_total = usd_cost(tld, action, years)
    renew = usd_cost(tld, "RENEW", 1)
    return {"total": sell_price(usd_total, currency), "renew_price": sell_price(renew, currency),
            "currency": currency, "years": years}


def min_years(tld: str) -> int:
    return MIN_YEARS.get(tld, 1)


# ------------------------------------------------------------------ availability


def _availability(db: Session, domains: list[str]) -> dict[str, dict]:
    if simulated():
        from app.models.domains import Domain

        owned = set(db.scalars(select(Domain.name).where(Domain.name.in_(domains), Domain.status != "failed")))
        return {d: {"domain": d, "available": d not in owned and d.split(".", 1)[0] not in SIM_TAKEN,
                    "premium": False} for d in domains}
    try:
        rows = client().check(domains)
    except registrar_errors() as exc:
        raise unavailable(exc) from exc
    _ok()
    return {r["domain"]: r for r in rows}


def availability(db: Session, domain: str) -> dict:
    return _availability(db, [domain]).get(domain) or {"domain": domain, "available": False}


def search(db: Session, q: str, currency: str) -> dict:
    """The name typed first, then the same name in the other extensions, each with its price."""
    sld, tld = normalize(q)
    if not sld or not _LABEL.match(sld):
        raise ValidationFailed("Type the name you want, like yourbrand or yourbrand.com.", code="INVALID_DOMAIN")
    first = tld or ("in" if currency == "INR" else "com")
    order = [first] + [t for t in SELLABLE if t != first]
    names = [f"{sld}.{t}" for t in order]
    avail = _availability(db, names)
    items = []
    for name, t in zip(names, order, strict=True):
        a = avail.get(name) or {"available": False}
        years = min_years(t)
        row = {"domain": name, "tld": t, "available": bool(a.get("available")), "premium": bool(a.get("premium")),
               "popular": t in POPULAR, "privacy": t not in NO_PRIVACY, "min_years": years}
        if row["premium"]:
            row["available"] = False  # premium names aren't sold here
        if row["available"]:
            try:
                row.update(quote(t, currency, years))
                row["prices"] = {y: quote(t, currency, y)["total"] for y in range(years, MAX_YEARS + 1)}
            except ValidationFailed as exc:
                if exc.code in ("DOMAINS_SETUP", "PROVIDER_UNAVAILABLE"):
                    raise  # Namecheap is refusing or down: say so, don't show free names as taken
                row["available"] = False  # no price for this extension: not offered
        items.append(row)
    exact = items[0]
    others = [i for i in items[1:] if i["available"]]
    taken = [i for i in items[1:] if not i["available"]]
    return {"query": sld, "exact": exact, "suggestions": others[:12], "taken": [i["domain"] for i in taken][:8]}
