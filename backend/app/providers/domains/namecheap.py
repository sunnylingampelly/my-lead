"""Namecheap API client (https://www.namecheap.com/support/api/intro/).

Lead Orbit holds one Namecheap account (NAMECHEAP_API_USER / NAMECHEAP_API_KEY, the server's IP whitelisted in
Profile > Tools > API access). Every domain bought in Lead Orbit is registered in that account; the workspace's
wallet pays Lead Orbit (services/domains/service.py).

* One endpoint, form POST, XML answer: <ApiResponse Status="OK|ERROR"><Errors/><CommandResponse>...</>.
* About 20 calls a minute: a 405 means slow down. Reads are retried once on a temporary error; create, renew and
  reactivate never are (they charge Namecheap's balance), the caller checks with get_info instead.
* dns.setHosts replaces the whole zone, so callers always send every record (services/domains/dns.py).
"""
import time
import xml.etree.ElementTree as ET  # noqa: S405 - Namecheap's own answer over HTTPS, no DTDs or entities expanded
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation

import httpx

PROD = "https://api.namecheap.com/xml.response"
SANDBOX = "https://api.sandbox.namecheap.com/xml.response"
# Namecheap's own "try again" errors (and 405, its rate limit).
TRANSIENT = {"3050900", "5019169", "5050169", "5050900"}
NOT_OURS = {"2019166", "2016166", "3016166"}
RECORD_TYPES = ("A", "AAAA", "ALIAS", "CAA", "CNAME", "MX", "MXE", "NS", "TXT", "URL", "URL301", "FRAME")


class RegistrarError(Exception):
    """Namecheap answered with an error: the request was refused, nothing happened."""

    def __init__(self, message: str, number: str | None = None):
        super().__init__(message)
        self.number = number


class RegistrarUnavailable(Exception):
    """No clear answer (network, timeout, 5xx, rate limit): for a purchase, it may or may not have gone through."""


@dataclass
class Contact:
    first_name: str
    last_name: str
    address1: str
    city: str
    state: str
    postal_code: str
    country: str  # ISO 3166 alpha-2
    phone: str  # +CC.NUMBER
    email: str
    organization: str = ""
    address2: str = ""

    def params(self, prefix: str) -> dict:
        p = {f"{prefix}FirstName": self.first_name, f"{prefix}LastName": self.last_name,
             f"{prefix}Address1": self.address1, f"{prefix}City": self.city,
             f"{prefix}StateProvince": self.state, f"{prefix}PostalCode": self.postal_code,
             f"{prefix}Country": self.country, f"{prefix}Phone": self.phone, f"{prefix}EmailAddress": self.email}
        if self.organization:
            p[f"{prefix}OrganizationName"] = self.organization
        if self.address2:
            p[f"{prefix}Address2"] = self.address2
        return p


def _strip(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _find(el: ET.Element, name: str) -> ET.Element | None:
    """First descendant with this tag, ignoring the XML namespace Namecheap puts on everything."""
    for child in el.iter():
        if _strip(child.tag).lower() == name.lower():
            return child
    return None


def _find_all(el: ET.Element, name: str) -> list[ET.Element]:
    return [c for c in el.iter() if _strip(c.tag).lower() == name.lower()]


def _attr(el: ET.Element | None, name: str, default: str = "") -> str:
    if el is None:
        return default
    for k, v in el.attrib.items():
        if k.lower() == name.lower():
            return v
    return default


def _bool(v: str) -> bool:
    return str(v).strip().lower() in ("true", "yes", "1")


def _dec(v) -> Decimal:
    try:
        return Decimal(str(v or "0").strip() or "0")
    except InvalidOperation:
        return Decimal(0)


def _date(v: str) -> datetime | None:
    v = (v or "").strip()
    for fmt in ("%m/%d/%Y", "%Y-%m-%d", "%m/%d/%Y %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(v, fmt)
        except ValueError:
            continue
    return None


def split(domain: str) -> tuple[str, str]:
    """('example', 'co.in') for example.co.in."""
    sld, _, tld = domain.partition(".")
    return sld, tld


class Namecheap:
    def __init__(self, api_user: str, api_key: str, username: str | None, client_ip: str, sandbox: bool = False,
                 timeout: float = 30.0):
        if not (api_user and api_key and client_ip):
            raise ValueError("NAMECHEAP_API_USER, NAMECHEAP_API_KEY and NAMECHEAP_CLIENT_IP are required")
        self._base = {"ApiUser": api_user, "ApiKey": api_key, "UserName": username or api_user, "ClientIp": client_ip}
        self._url = SANDBOX if sandbox else PROD
        self._timeout = timeout

    # ------------------------------------------------------------------ transport

    def _call(self, command: str, params: dict | None = None, *, retry: bool = True) -> ET.Element:
        data = {**self._base, "Command": command, **{k: str(v) for k, v in (params or {}).items()}}
        attempts = 2 if retry else 1
        for i in range(attempts):
            try:
                r = httpx.post(self._url, data=data, timeout=self._timeout)
            except httpx.HTTPError as exc:
                if i + 1 < attempts:
                    time.sleep(1.5)
                    continue
                raise RegistrarUnavailable(f"namecheap network error: {type(exc).__name__}") from exc
            if r.status_code == 405 or r.status_code >= 500:
                if i + 1 < attempts:
                    time.sleep(3)
                    continue
                raise RegistrarUnavailable(f"namecheap status {r.status_code}")
            try:
                root = ET.fromstring(r.content)  # noqa: S314
            except ET.ParseError as exc:
                raise RegistrarUnavailable("namecheap returned something that isn't XML") from exc
            if _attr(root, "Status").upper() == "OK":
                return root
            errors = _find_all(root, "Error")
            number = _attr(errors[0], "Number") if errors else None
            message = (errors[0].text or "").strip() if errors else "Namecheap refused the request"
            if number in TRANSIENT and i + 1 < attempts:
                time.sleep(2)
                continue
            if number in TRANSIENT:
                raise RegistrarUnavailable(f"namecheap {number}: {message}"[:300])
            raise RegistrarError(message[:300], number)
        raise RegistrarUnavailable("namecheap gave no answer")  # pragma: no cover

    # ------------------------------------------------------------------ catalogue

    def check(self, domains: list[str]) -> list[dict]:
        root = self._call("namecheap.domains.check", {"DomainList": ",".join(domains[:50])})
        out = []
        for el in _find_all(root, "DomainCheckResult"):
            out.append({"domain": _attr(el, "Domain").lower(), "available": _bool(_attr(el, "Available")),
                        "premium": _bool(_attr(el, "IsPremiumName")),
                        "premium_price": _dec(_attr(el, "PremiumRegistrationPrice")),
                        "premium_renewal": _dec(_attr(el, "PremiumRenewalPrice")),
                        "icann_fee": _dec(_attr(el, "IcannFee")), "eap_fee": _dec(_attr(el, "EapFee"))})
        return out

    def pricing(self, action: str) -> dict[str, dict[int, Decimal]]:
        """{tld: {years: USD price per year}} for REGISTER / RENEW / REACTIVATE, every TLD in one call (the account's
        own price plus the ICANN fee). Large: callers cache it."""
        root = self._call("namecheap.users.getPricing", {"ProductType": "DOMAIN", "ActionName": action})
        out: dict[str, dict[int, Decimal]] = {}
        for product in _find_all(root, "Product"):
            tld = _attr(product, "Name").lower()
            if not tld:
                continue
            for p in _find_all(product, "Price"):
                if _attr(p, "DurationType").upper() not in ("YEAR", ""):
                    continue
                years = int(_dec(_attr(p, "Duration")) or 1)
                price = _dec(_attr(p, "YourPrice")) or _dec(_attr(p, "Price"))
                extra = _dec(_attr(p, "YourAdditonalCost")) or _dec(_attr(p, "AdditionalCost"))
                if price > 0:
                    out.setdefault(tld, {})[years] = price + extra
        return out

    def tlds(self) -> dict[str, dict]:
        root = self._call("namecheap.domains.getTldList")
        out = {}
        for t in _find_all(root, "Tld"):
            name = _attr(t, "Name").lower()
            if name:
                out[name] = {"min_years": int(_dec(_attr(t, "MinRegisterYears")) or 1),
                             "max_years": int(_dec(_attr(t, "MaxRegisterYears")) or 10),
                             "registerable": _bool(_attr(t, "IsApiRegisterable")),
                             "renewable": _bool(_attr(t, "IsApiRenewable"))}
        return out

    # ------------------------------------------------------------------ buying and keeping

    def create(self, domain: str, years: int, contact: Contact, *, privacy: bool, premium_price: Decimal | None = None,
               eap_fee: Decimal | None = None) -> dict:
        params = {"DomainName": domain, "Years": years}
        for prefix in ("Registrant", "Tech", "Admin", "AuxBilling"):
            params.update(contact.params(prefix))
        if privacy:
            params.update({"AddFreeWhoisguard": "yes", "WGEnabled": "yes"})
        if premium_price:
            params.update({"IsPremiumDomain": "true", "PremiumPrice": f"{premium_price:.2f}"})
        if eap_fee:
            params["EapFee"] = f"{eap_fee:.2f}"
        root = self._call("namecheap.domains.create", params, retry=False)
        el = _find(root, "DomainCreateResult")
        if el is None or not _bool(_attr(el, "Registered")):
            raise RegistrarError("Namecheap did not register the domain")
        return {"domain_id": _attr(el, "DomainID"), "order_id": _attr(el, "OrderID"),
                "transaction_id": _attr(el, "TransactionID"), "charged": _dec(_attr(el, "ChargedAmount"))}

    def renew(self, domain: str, years: int = 1, premium_price: Decimal | None = None) -> dict:
        params = {"DomainName": domain, "Years": years}
        if premium_price:
            params.update({"IsPremiumDomain": "true", "PremiumPrice": f"{premium_price:.2f}"})
        root = self._call("namecheap.domains.renew", params, retry=False)
        el = _find(root, "DomainRenewResult")
        if el is None or not _bool(_attr(el, "Renew")):
            raise RegistrarError("Namecheap did not renew the domain")
        return {"order_id": _attr(el, "OrderID"), "charged": _dec(_attr(el, "ChargedAmount"))}

    def reactivate(self, domain: str, years: int = 1) -> dict:
        root = self._call("namecheap.domains.reactivate", {"DomainName": domain, "YearsToAdd": years}, retry=False)
        el = _find(root, "DomainReactivateResult")
        if el is None or not _bool(_attr(el, "IsSuccess")):
            raise RegistrarError("Namecheap did not reactivate the domain")
        return {"order_id": _attr(el, "OrderID"), "charged": _dec(_attr(el, "ChargedAmount"))}

    def get_info(self, domain: str) -> dict:
        root = self._call("namecheap.domains.getInfo", {"DomainName": domain})
        el = _find(root, "DomainGetInfoResult")
        if el is None:
            raise RegistrarError("Namecheap returned no details for the domain")
        details, dns, wg = _find(el, "DomainDetails"), _find(el, "DnsDetails"), _find(el, "Whoisguard")
        exp = _find(details, "ExpiredDate") if details is not None else None
        created = _find(details, "CreatedDate") if details is not None else None
        return {"status": _attr(el, "Status"), "domain_id": _attr(el, "ID"),
                "expires": _date(exp.text if exp is not None else ""),
                "created": _date(created.text if created is not None else ""),
                "privacy": _bool(_attr(wg, "Enabled")),
                "our_dns": _bool(_attr(dns, "IsUsingOurDNS", "true")),
                "nameservers": [(n.text or "").strip().lower() for n in _find_all(dns, "Nameserver")]
                if dns is not None else []}

    # ------------------------------------------------------------------ DNS

    def get_hosts(self, domain: str) -> list[dict]:
        sld, tld = split(domain)
        root = self._call("namecheap.domains.dns.getHosts", {"SLD": sld, "TLD": tld})
        return [{"name": _attr(h, "Name") or "@", "type": _attr(h, "Type").upper(), "value": _attr(h, "Address"),
                 "priority": int(_dec(_attr(h, "MXPref")) or 10), "ttl": int(_dec(_attr(h, "TTL")) or 1800)}
                for h in _find_all(root, "host")]

    def set_hosts(self, domain: str, records: list[dict]) -> None:
        sld, tld = split(domain)
        params: dict = {"SLD": sld, "TLD": tld}
        for i, r in enumerate(records, start=1):
            params[f"HostName{i}"] = r["name"]
            params[f"RecordType{i}"] = r["type"]
            params[f"Address{i}"] = r["value"]
            params[f"TTL{i}"] = r.get("ttl") or 1800
            if r["type"] == "MX":
                params[f"MXPref{i}"] = r.get("priority") or 10
        if any(r["type"] == "MX" for r in records):
            params["EmailType"] = "MX"
        root = self._call("namecheap.domains.dns.setHosts", params, retry=False)
        el = _find(root, "DomainDNSSetHostsResult")
        if el is None or not _bool(_attr(el, "IsSuccess")):
            raise RegistrarError("Namecheap did not save the DNS records")

    def set_custom_nameservers(self, domain: str, nameservers: list[str]) -> None:
        sld, tld = split(domain)
        self._call("namecheap.domains.dns.setCustom", {"SLD": sld, "TLD": tld, "Nameservers": ",".join(nameservers)},
                   retry=False)

    def set_default_nameservers(self, domain: str) -> None:
        sld, tld = split(domain)
        self._call("namecheap.domains.dns.setDefault", {"SLD": sld, "TLD": tld}, retry=False)

    def set_lock(self, domain: str, locked: bool) -> None:
        self._call("namecheap.domains.setRegistrarLock",
                   {"DomainName": domain, "LockAction": "LOCK" if locked else "UNLOCK"}, retry=False)

    def balance(self) -> Decimal:
        root = self._call("namecheap.users.getBalances")
        return _dec(_attr(_find(root, "UserGetBalancesResult"), "AvailableBalance"))
