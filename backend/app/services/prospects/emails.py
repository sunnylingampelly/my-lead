"""Finding and verifying a decision maker's email address.

1. Classify the domain's mail host from its MX records (google, microsoft, a security gateway, other, none).
2. Learn the company's address pattern once, from addresses published on its own site that match a named person
   (cached per domain for every tenant); otherwise assume first.last.
3. Build ONE candidate per person (never spray guesses). If two people at the company would share it, skip.
4. Verify that candidate with a paid verifier routed by mail host: ZeroBounce first for Google/Microsoft/gateway
   domains (they accept everything at the SMTP level), Reoon first for the rest.

Statuses: verified (send), risky (catch-all or unknown; never sent by default), guess (not checked), invalid.
"""
import re
import unicodedata
from dataclasses import dataclass

import httpx

from app.core.config import settings
from app.core.logging import get_logger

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


# ------------------------------------------------------------------ MX

def mail_host(domain: str) -> str:
    """google|microsoft|gateway|other|none (no MX: can't receive mail)."""
    try:
        import dns.resolver

        answers = dns.resolver.resolve(domain, "MX", lifetime=5)
        hosts = " ".join(str(r.exchange).lower() for r in answers)
    except Exception:  # noqa: BLE001 - NXDOMAIN, no answer, timeout
        return "none"
    if not hosts.strip(". "):
        return "none"
    if "google" in hosts or "googlemail" in hosts:
        return "google"
    if "outlook.com" in hosts or "microsoft" in hosts:
        return "microsoft"
    if any(g in hosts for g in ("pphosted", "mimecast", "barracuda", "proofpoint", "messagelabs", "sophos",
                                "trendmicro", "forcepoint", "zscaler")):
        return "gateway"
    return "other"


# ------------------------------------------------------------------ verification

@dataclass
class Verdict:
    status: str  # verified|risky|invalid|unknown
    provider: str
    cost_usd: float
    detail: str | None = None


class VerifierUnavailable(Exception):
    pass


def _reoon(email: str) -> Verdict:
    r = httpx.get("https://emailverifier.reoon.com/api/v1/verify",
                  params={"email": email, "key": settings.REOON_API_KEY, "mode": "power"}, timeout=40)
    r.raise_for_status()
    s = (r.json().get("status") or "").lower()
    status = {"safe": "verified", "valid": "verified", "catch_all": "risky", "role_account": "risky",
              "unknown": "unknown", "inbox_full": "risky"}.get(s, "invalid" if s else "unknown")
    return Verdict(status, "reoon", settings.PROSPECT_COST_USD["reoon"], s)


def _zerobounce(email: str) -> Verdict:
    r = httpx.get("https://api.zerobounce.net/v2/validate",
                  params={"api_key": settings.ZEROBOUNCE_API_KEY, "email": email, "ip_address": ""}, timeout=40)
    r.raise_for_status()
    data = r.json()
    if data.get("error"):
        raise VerifierUnavailable(str(data["error"])[:120])
    s = (data.get("status") or "").lower()
    status = {"valid": "verified", "catch-all": "risky", "unknown": "unknown"}.get(s, "invalid" if s else "unknown")
    return Verdict(status, "zerobounce", settings.PROSPECT_COST_USD["zerobounce"], s)


def verifiers_configured() -> list[str]:
    return [n for n, k in (("reoon", settings.REOON_API_KEY), ("zerobounce", settings.ZEROBOUNCE_API_KEY)) if k]


def verify(email: str, host: str) -> Verdict:
    """One check, routed by mail host, falling back to the other provider on errors or an "unknown" answer."""
    order = ["zerobounce", "reoon"] if host in ("google", "microsoft", "gateway") else ["reoon", "zerobounce"]
    order = [p for p in order if p in verifiers_configured()]
    if not order:
        raise VerifierUnavailable("No email verifier is configured")
    last: Verdict | None = None
    cost = 0.0
    for p in order:
        try:
            v = (_zerobounce if p == "zerobounce" else _reoon)(email)
        except (httpx.HTTPError, ValueError, VerifierUnavailable) as exc:
            log.warning("prospect_verifier_failed", provider=p, error=type(exc).__name__)
            continue
        cost += v.cost_usd
        v.cost_usd = cost
        if v.status != "unknown":
            return v
        last = v
    if last:
        return last
    raise VerifierUnavailable("The email verifiers could not be reached")


def simulated_verdict(email: str) -> Verdict:
    """Offline stand-in: deterministic, free, and clearly marked."""
    local = email.split("@")[0]
    status = "invalid" if local.startswith(("x", "z")) else "risky" if "_" in local else "verified"
    return Verdict(status, "simulated", 0.0, "simulated")
