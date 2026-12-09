"""Mailbox domain health: is the domain a mailbox sends from set up so cold emails land in the inbox?

Unlike app.services.email.domains (which checks that a domain authorises *our* sending servers), a mailbox sends
through its own provider (Google Workspace, Microsoft 365, Hostinger, ...), so here:

* SPF: exactly one "v=spf1" record; when the provider is known, it must include the provider's servers.
* DKIM: a key at the provider's selector (or at common selectors when the provider is unknown).
* DMARC: one "v=DMARC1" record with a valid policy (Gmail and Yahoo require one for bulk senders).
* MX: the domain receives email, so replies reach the mailbox.

Free-mail addresses (gmail.com etc.) are handled by their provider and reported as such. Results are cached in
process for 10 minutes; "Check again" forces a fresh lookup. Lookups never block sending.
"""
import threading
import time

from app.core.config import settings
from app.services.email import domains as dns_checks

CACHE_SECONDS = 600
_cache: dict[tuple[str, str], tuple[float, dict]] = {}
_lock = threading.Lock()

# Provider -> (SPF include, DKIM selectors). Keyed by the mailbox preset and by the SMTP host it uses.
PROVIDERS: dict[str, tuple[str, tuple[str, ...]]] = {
    "google": ("_spf.google.com", ("google",)),
    "microsoft": ("spf.protection.outlook.com", ("selector1", "selector2")),
    "zoho": ("zoho", ("zmail", "zoho")),  # Zoho's include varies by region (zoho.com / zoho.in / zoho.eu)
    "hostinger": ("_spf.mail.hostinger.com", ("hostingermail1", "hostingermail2", "hostingermail-a")),
    "godaddy": ("secureserver.net", ("default",)),
}
COMMON_SELECTORS = ("google", "selector1", "selector2", "default", "dkim", "mail", "k1", "s1", "s2", "zmail")
LABELS = {"google": "Google Workspace", "microsoft": "Microsoft 365", "zoho": "Zoho Mail",
          "hostinger": "Hostinger", "godaddy": "GoDaddy"}


def provider_of(preset: str | None, auth_type: str | None, smtp_host: str | None) -> str | None:
    if auth_type == "google" or preset == "gmail":
        return "google"
    if auth_type == "microsoft" or preset == "outlook":
        return "microsoft"
    host = (smtp_host or "").lower()
    for key, needle in (("google", "gmail.com"), ("google", "google"), ("microsoft", "office365"),
                        ("microsoft", "outlook"), ("zoho", "zoho"), ("hostinger", "hostinger"),
                        ("godaddy", "secureserver")):
        if needle in host:
            return key
    if preset in PROVIDERS:
        return preset
    return None


def _spf(domain: str, provider: str | None) -> dict:
    inc = PROVIDERS[provider][0] if provider else None
    want = f"v=spf1 include:{inc} ~all" if inc and "." in inc else None
    txt, err = dns_checks._lookup(domain, "TXT")
    found = [t for t in txt if t.lower().startswith("v=spf1")]
    rec = dns_checks._record
    if err:
        return rec("spf", "SPF", "TXT", domain, "error", want, [], err)
    if not found:
        return rec("spf", "SPF", "TXT", domain, "missing", want, [],
                   "No SPF record. Receivers cannot tell your mail server may send for this domain."
                   + (f" Add the record from {LABELS[provider]}." if provider else ""))
    if len(found) > 1:
        return rec("spf", "SPF", "TXT", domain, "wrong", want, found,
                   "A domain may have only one SPF record. Merge them into one.")
    if inc and inc.lower() not in found[0].lower():
        terms = found[0].split()
        keep = [t for t in terms if not t.lower().lstrip("+-~?").startswith("all")]
        tail = [t for t in terms if t.lower().lstrip("+-~?").startswith("all")] or ["~all"]
        fixed = " ".join(keep + [f"include:{inc}"] + tail) if "." in inc else None
        return rec("spf", "SPF", "TXT", domain, "wrong", fixed, found,
                   f"Your SPF record does not include {LABELS[provider]}'s servers"
                   + (". Replace it with the value shown." if fixed else "."))
    if found[0].replace(" ", "").lower().endswith("+all"):
        return rec("spf", "SPF", "TXT", domain, "wrong", want, found,
                   "'+all' lets anyone send as your domain. Use '~all' or '-all'.")
    return rec("spf", "SPF", "TXT", domain, "pass", found[0], found, "SPF is set up.")


def _dkim(domain: str, provider: str | None, selector: str | None) -> dict:
    selectors = (selector,) if selector else (PROVIDERS[provider][1] if provider else COMMON_SELECTORS)
    errors = []
    for sel in selectors:
        found, err = dns_checks._lookup(f"{sel}._domainkey.{domain}", "TXT")
        if err:
            errors.append(err)
            continue
        if any("p=" in t.replace(" ", "") and not t.replace(" ", "").rstrip(";").endswith("p=") for t in found):
            return dns_checks._record("dkim", "DKIM", "TXT", f"{sel}._domainkey.{domain}", "pass", None, found,
                                      f"DKIM key found (selector '{sel}').", selector=sel)
    host = f"{selectors[0]}._domainkey.{domain}"
    if errors and len(errors) == len(selectors):
        return dns_checks._record("dkim", "DKIM", "TXT", host, "error", None, [], errors[0])
    where = f"{LABELS[provider]}'s selector" if provider and not selector else \
        "that selector" if selector else "the common selectors"
    return dns_checks._record(
        "dkim", "DKIM", "TXT", host, "missing", "v=DKIM1; k=rsa; p=<public key from your email provider>", [],
        f"No DKIM key found at {where}. Turn on DKIM signing in your email provider's admin and add the TXT "
        "record it gives you. If you use a custom selector, enter it and check again.")


def _mx(domain: str) -> dict:
    out = dns_checks._mx(domain)
    out["required"] = True  # replies to a cold email must reach the mailbox
    if out["status"] == "warn":
        out["status"] = "missing"
        out["detail"] = "No MX record: replies to this address cannot be delivered."
    return out


def check(email: str, preset: str | None = None, auth_type: str | None = None, smtp_host: str | None = None,
          selector: str | None = None, force: bool = False) -> dict:
    domain = email.rsplit("@", 1)[-1].strip().lower().rstrip(".")
    provider = provider_of(preset, auth_type, smtp_host)
    base = {"domain": domain, "provider": provider, "provider_label": LABELS.get(provider or ""), "records": [],
            "dmarc_policy": None, "checked_at": None}
    if dns_checks._free_mail(domain):
        return {**base, "status": "free_mail"}
    if not settings.EMAIL_DNS_CHECKS_ENABLED:
        return {**base, "status": "disabled"}
    key = (domain, f"{provider}:{selector or ''}")
    now = time.time()
    with _lock:
        hit = _cache.get(key)
    if hit and not force and now - hit[0] < CACHE_SECONDS:
        return hit[1]
    records = [_spf(domain, provider), _dkim(domain, provider, selector), dns_checks._dmarc(domain), _mx(domain)]
    if any(r["status"] == "error" for r in records):
        status = "error"
    elif all(r["status"] == "pass" for r in records):
        status = "healthy"
    elif sum(r["status"] == "pass" for r in records) >= 2:
        status = "partial"
    else:
        status = "at_risk"
    policy = next((r.get("policy") for r in records if r["key"] == "dmarc"), None)
    out = {**base, "status": status, "records": records, "dmarc_policy": policy,
           "checked_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now))}
    with _lock:
        _cache[key] = (now, out)
        if len(_cache) > 2000:
            _cache.clear()
    return out
