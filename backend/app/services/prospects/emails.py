"""Business email addresses: free checks only (no paid verifiers, no SMTP probing).

1. Syntax and normalisation with `email-validator` (no network).
2. The domain's mail servers with `dnspython`: MX records (a "null MX" means the domain takes no mail), falling back
   to an A/AAAA record (RFC 5321 implicit MX). Cached per domain for every tenant (public DNS facts).
3. Disposable-address providers (a bundled list, optionally a bigger file), role accounts (info@, sales@, ...) and
   free-mail providers (gmail.com, ...) are flagged.

Whether a particular mailbox exists (and whether the domain is catch-all) cannot be known without SMTP RCPT probing,
which we deliberately never do: it harms the server IP's reputation and port 25 is blocked on most clouds. So the
best an address gets is "valid_domain" (the domain receives mail).

Statuses: invalid_syntax, disposable, no_mx, role (a shared inbox on a domain that receives mail), valid_domain,
pattern_guess (built from a named person and the company's address pattern: a guess, never "found").

Pattern guesses: the company's address pattern is learnt once from addresses published on its own site that match a
named person (cached per domain); one candidate per person, and none when two people would share it.
"""
import re
import threading
import time
import unicodedata
from dataclasses import asdict, dataclass
from datetime import timedelta
from pathlib import Path

from email_validator import EmailNotValidError, validate_email
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.logging import get_logger
from app.services.prospects.extract import FREE_MAIL, GENERIC_LOCALS
from app.utils.time import utcnow

log = get_logger(__name__)

PATTERNS = {
    "first.last": lambda f, ln: f"{f}.{ln}" if ln else None,
    "first": lambda f, ln: f,
    "firstlast": lambda f, ln: f"{f}{ln}" if ln else None,
    "flast": lambda f, ln: f"{f[0]}{ln}" if ln else None,
    "f.last": lambda f, ln: f"{f[0]}.{ln}" if ln else None,
    "firstl": lambda f, ln: f"{f}{ln[0]}" if ln else None,
    "first_last": lambda f, ln: f"{f}_{ln}" if ln else None,
    "last.first": lambda f, ln: f"{ln}.{f}" if ln else None,
    "last": lambda f, ln: ln,
    "lastf": lambda f, ln: f"{ln}{f[0]}" if ln else None,
}
ROLE_LOCALS = set(GENERIC_LOCALS) | {"enquiries", "marketing", "service", "customercare", "care", "reception",
                                     "frontdesk", "accounts", "booking", "bookings", "appointments", "orders",
                                     "feedback", "media", "press", "partners", "careers", "jobs", "hr", "info.in"}
STATUS_LABELS = {
    "valid_domain": "Domain receives email", "role": "Shared inbox", "pattern_guess": "Pattern guess",
    "no_mx": "Domain takes no email", "invalid_syntax": "Invalid address", "disposable": "Disposable address",
    "none": "Not Found",
}


def ascii_name(s: str | None) -> str:
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z]", "", s.lower())


def local_for(pattern: str, first: str | None, last: str | None) -> str | None:
    f, ln = ascii_name(first), ascii_name(last)
    if not f:
        return None
    return PATTERNS[pattern](f, ln or None)


def infer_pattern(published: list[str], names: list[tuple[str | None, str | None]]) -> str | None:
    """The pattern that turns a named person into one of the published addresses."""
    locals_ = {e.split("@")[0].lower() for e in published}
    for first, last in names:
        for pat in PATTERNS:
            loc = local_for(pat, first, last)
            if loc and loc in locals_ and (pat != "first" or not last or len(ascii_name(first)) > 2):
                return pat
    return None


# ------------------------------------------------------------------ disposable domains

_DATA = Path(__file__).with_name("data")
_disposable: set[str] | None = None


def disposable_domains() -> set[str]:
    global _disposable
    if _disposable is None:
        names: set[str] = set()
        files = [_DATA / "disposable_domains.txt"]
        if settings.PROSPECT_DISPOSABLE_DOMAINS_FILE:
            files.append(Path(settings.PROSPECT_DISPOSABLE_DOMAINS_FILE))
        for f in files:
            try:
                for line in f.read_text(encoding="utf-8").splitlines():
                    line = line.strip().lower()
                    if line and not line.startswith("#"):
                        names.add(line)
            except OSError:
                log.warning("prospect_disposable_list_missing", path=str(f))
        _disposable = names
    return _disposable


def is_disposable(domain: str) -> bool:
    d = domain.lower()
    lst = disposable_domains()
    return d in lst or any(d.endswith("." + x) for x in lst)


# ------------------------------------------------------------------ DNS

@dataclass
class MailDomain:
    has_mx: bool
    has_a: bool
    host: str  # google|microsoft|gateway|other|none

    @property
    def receives_mail(self) -> bool:
        return self.has_mx or self.has_a


_dns_cache: dict[str, tuple[float, MailDomain]] = {}
_dns_lock = threading.Lock()


def _resolve(domain: str, rtype: str) -> list[str]:
    """DNS answers as text; [] for NXDOMAIN / no answer / timeout. Tests replace this."""
    import dns.resolver

    try:
        return [r.to_text() for r in dns.resolver.resolve(domain, rtype, lifetime=5)]
    except Exception:  # noqa: BLE001 - NXDOMAIN, NoAnswer, NoNameservers, timeout
        return []


def _classify(hosts: str) -> str:
    if "google" in hosts or "googlemail" in hosts:
        return "google"
    if "outlook.com" in hosts or "microsoft" in hosts:
        return "microsoft"
    if any(g in hosts for g in ("pphosted", "mimecast", "barracuda", "proofpoint", "messagelabs", "sophos",
                                "trendmicro", "forcepoint", "zscaler")):
        return "gateway"
    return "other"


def lookup(domain: str) -> MailDomain:
    """MX (null MX = no mail), else A/AAAA. Cached in-process for an hour."""
    d = domain.lower().strip(".")
    with _dns_lock:
        hit = _dns_cache.get(d)
        if hit and hit[0] > time.monotonic():
            return hit[1]
    if d.endswith(".example"):  # sample data (RFC 2606): never looked up
        res = MailDomain(True, True, "other")
    else:
        mx = _resolve(d, "MX")
        exchanges = [m.split()[-1].rstrip(".").lower() for m in mx]
        null_mx = bool(mx) and all(x in ("", ".") for x in exchanges)
        if mx and not null_mx:
            res = MailDomain(True, True, _classify(" ".join(exchanges)))
        elif null_mx:
            res = MailDomain(False, False, "none")
        else:
            has_a = bool(_resolve(d, "A") or _resolve(d, "AAAA"))
            res = MailDomain(False, has_a, "other" if has_a else "none")
    with _dns_lock:
        _dns_cache[d] = (time.monotonic() + 3600, res)
    return res


def domain_facts(db: Session, domain: str) -> MailDomain:
    """Shared per-domain cache (prospect_email_domains), refreshed after PROSPECT_DNS_CACHE_DAYS."""
    from app.models.prospects import ProspectEmailDomain

    row = db.get(ProspectEmailDomain, domain)
    if row is not None and row.checked_at >= utcnow() - timedelta(days=settings.PROSPECT_DNS_CACHE_DAYS):
        has_mx = row.mail_host not in ("none", "a_only")
        has_a = has_mx or bool(row.has_a) or row.mail_host == "a_only"
        return MailDomain(has_mx, has_a, row.mail_host if has_mx else "other" if has_a else "none")
    m = lookup(domain)
    row = row or domain_row(db, domain)
    row.mail_host = m.host if m.has_mx else ("a_only" if m.has_a else "none")
    row.has_a, row.checked_at = m.has_a, utcnow()
    return m


def domain_row(db: Session, domain: str):
    """The shared per-domain row, created (flushed, race-safe) when missing."""
    from sqlalchemy.exc import IntegrityError

    from app.models.prospects import ProspectEmailDomain

    row = db.get(ProspectEmailDomain, domain)
    if row is not None:
        return row
    try:
        with db.begin_nested():
            row = ProspectEmailDomain(domain=domain, mail_host="other", checked_at=utcnow() - timedelta(days=3650))
            db.add(row)
    except IntegrityError:  # another worker added it meanwhile
        row = db.get(ProspectEmailDomain, domain)
    return row


def mail_host(domain: str) -> str:
    """google|microsoft|gateway|other|none."""
    m = lookup(domain)
    return m.host if m.receives_mail else "none"


# ------------------------------------------------------------------ checks

@dataclass
class Check:
    status: str  # invalid_syntax|disposable|no_mx|role|valid_domain|pattern_guess
    email: str  # normalised
    mx: bool | None = None
    a_fallback: bool | None = None
    role: bool = False
    free_mail: bool = False
    disposable: bool = False
    checked_at: str | None = None
    detail: str | None = None

    def as_dict(self) -> dict:
        return asdict(self)


def check(email: str, *, guess: bool = False, db: Session | None = None) -> Check:
    """Free checks for one address. `guess`: built from a pattern, labelled pattern_guess when the domain is fine."""
    now = utcnow().isoformat()
    try:
        v = validate_email(email, check_deliverability=False)
        norm = v.normalized.lower()
    except EmailNotValidError as exc:
        return Check("invalid_syntax", email.strip().lower(), checked_at=now, detail=str(exc)[:200])
    local, _, domain = norm.partition("@")
    c = Check("valid_domain", norm, role=local in ROLE_LOCALS or local.split(".")[0] in ROLE_LOCALS,
              free_mail=domain in FREE_MAIL, disposable=is_disposable(domain), checked_at=now)
    if c.disposable:
        c.status = "disposable"
        return c
    m = domain_facts(db, domain) if db is not None else lookup(domain)
    c.mx, c.a_fallback = m.has_mx, (not m.has_mx and m.has_a)
    if not m.receives_mail:
        c.status = "no_mx"
    elif guess:
        c.status = "pattern_guess"
    elif c.role:
        c.status = "role"
    return c
