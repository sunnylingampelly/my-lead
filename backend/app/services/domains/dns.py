"""DNS records of a domain bought in Lead Orbit, and one-click set-ups.

Namecheap's setHosts replaces the whole zone, so every change reads the current records, changes one thing and
sends them all back, under a lock on the domain row (two people saving at once can't drop each other's record).
The zone as saved is kept on the domain (Domain.records) as an undo copy; in simulation it is the zone itself.

A record's id is a short hash of its name, type and value: an edit or delete of a record someone else just changed
is refused ("refresh") rather than hitting the wrong one.

One-click set-ups:
* email: SPF (our include merged into an existing record), DKIM (CNAME to EMAIL_DKIM_CNAME_TARGET at each
  selector, when set) and DMARC (p=none, only if there is none), so Lead Orbit can send email from the domain.
* redirect: the domain and www forward (301) to a website.
* website: the domain points to a server's IP and www follows it.
"""
import hashlib
import ipaddress
import re

from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import ValidationFailed
from app.core.logging import get_logger
from app.core.permissions import Perm
from app.models.domains import Domain
from app.services import audit_service
from app.services.domains import catalog, service

log = get_logger(__name__)
# Editable here. URL / URL301 / FRAME are Namecheap's redirects (shown as "Redirect").
EDITABLE = ("A", "AAAA", "CNAME", "MX", "TXT", "CAA", "NS", "URL301", "URL", "ALIAS")
MAX_RECORDS = 150
_NAME = re.compile(r"^(@|\*|(\*\.)?[a-z0-9_](?:[a-z0-9_-]{0,61}[a-z0-9_])?(\.[a-z0-9_](?:[a-z0-9_-]{0,61}[a-z0-9_])?)*)$")
_HOST = re.compile(r"^(?=.{1,253}\.?$)([a-z0-9_](?:[a-z0-9_-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{0,62}\.?$")


def rid(r: dict) -> str:
    return hashlib.sha1(f"{r['name']}|{r['type']}|{r['value']}".encode(), usedforsecurity=False).hexdigest()[:12]


def _with_ids(records: list[dict]) -> list[dict]:
    return [{**r, "id": rid(r)} for r in records]


def _editable(d: Domain) -> None:
    service._active(d)
    if d.nameservers:
        raise ValidationFailed("This domain uses other nameservers, so its records are managed there. Switch back to "
                               "Lead Orbit's DNS to edit them here.", code="CUSTOM_NAMESERVERS")


def _read(d: Domain) -> list[dict]:
    if d.provider != "namecheap":
        return [dict(r) for r in (d.records or service.default_records(d.name))]
    try:
        return catalog.client().get_hosts(d.name)
    except catalog.registrar_errors() as exc:
        raise catalog.unavailable(exc) from exc


def _write(db: Session, d: Domain, records: list[dict], *, actor_id: str, summary: str) -> list[dict]:
    if len(records) > MAX_RECORDS:
        raise ValidationFailed(f"A domain can have at most {MAX_RECORDS} records", code="TOO_MANY_RECORDS")
    clean = [{k: r.get(k) for k in ("name", "type", "value", "priority", "ttl")} for r in records]
    if d.provider == "namecheap":
        try:
            catalog.client().set_hosts(d.name, clean)
        except catalog.registrar_errors() as exc:
            # The zone may be half-saved: keep the last good copy so support (or "undo") can put it back.
            log.error("domain_dns_save_failed", domain=d.name, error=str(exc)[:200])
            raise ValidationFailed("The records couldn't be saved just now. Nothing was changed on your side; try "
                                   "again in a minute.", code="DNS_SAVE_FAILED") from exc
    d.records = clean
    audit_service.record(db, "domain.dns_changed", actor_user_id=actor_id, organization_id=d.organization_id,
                         application_id=d.application_id, target_type="domain", target_id=d.id,
                         summary=f"{d.name}: {summary}"[:255])
    return _with_ids(clean)


def _locked(db: Session, ctx, domain_id: str, write: bool = True) -> Domain:
    from sqlalchemy import select

    ctx.require(Perm.SETTINGS_WRITE if write else Perm.SETTINGS_READ)
    d = service.get(db, ctx, domain_id)
    if write:
        d = db.scalar(select(Domain).where(Domain.id == d.id).with_for_update())
    return d


def list_records(db: Session, ctx, domain_id: str) -> dict:
    d = _locked(db, ctx, domain_id, write=False)
    if d.nameservers:
        return {"custom_nameservers": list(d.nameservers), "records": []}
    service._active(d)
    return {"custom_nameservers": [], "records": _with_ids(_read(d))}


# ------------------------------------------------------------------ validating one record


def _rel(name: str, domain: str) -> str:
    """'@', 'www' or 'mail.eu' from what someone typed ('www.example.com', 'example.com.', '' ...)."""
    n = (name or "").strip().lower().rstrip(".")
    if n in ("", "@", domain):
        return "@"
    if n.endswith("." + domain):
        n = n[: -len(domain) - 1]
    return n


def clean_record(data: dict, domain: str) -> dict:
    rtype = str(data.get("type") or "").upper()
    if rtype == "REDIRECT":
        rtype = "URL301"
    if rtype not in EDITABLE:
        raise ValidationFailed("Choose a record type", code="INVALID_RECORD")
    name = _rel(str(data.get("name") or ""), domain)
    if not _NAME.match(name):
        raise ValidationFailed("The name may use letters, numbers, hyphens and dots (or @ for the domain itself)",
                               code="INVALID_RECORD", details={"field": "name"})
    value = str(data.get("value") or "").strip()
    try:
        ttl = int(data.get("ttl") or 1800)
    except (TypeError, ValueError):
        ttl = 1800
    ttl = max(60, min(ttl, 60000))
    try:
        priority = int(data.get("priority") or 10)
    except (TypeError, ValueError):
        priority = 10
    priority = max(0, min(priority, 65535))

    def bad(msg: str):
        raise ValidationFailed(msg, code="INVALID_RECORD", details={"field": "value"})

    if not value:
        bad("Enter a value")
    if rtype == "A":
        try:
            ipaddress.IPv4Address(value)
        except ValueError:
            bad("An A record points to an IPv4 address, like 203.0.113.10")
    elif rtype == "AAAA":
        try:
            ipaddress.IPv6Address(value)
        except ValueError:
            bad("An AAAA record points to an IPv6 address")
    elif rtype in ("CNAME", "MX", "NS", "ALIAS"):
        value = value.lower()
        if not _HOST.match(value):
            bad("Enter a host name, like mail.example.com")
        value = value.rstrip(".") + "."
        if rtype == "CNAME" and name == "@":
            bad("The domain itself can't be a CNAME. Use an A record, or ALIAS")
        if rtype == "NS" and name == "@":
            bad("Change the domain's own nameservers under Nameservers instead")
    elif rtype in ("URL301", "URL"):
        if not re.match(r"^https?://[^\s/$.?#][^\s]*$", value, re.I):
            bad("Enter the full address, like https://www.example.com")
    elif rtype == "TXT":
        if len(value) > 2048:
            bad("A TXT record can be at most 2048 characters")
        value = value.strip('"')
    elif rtype == "CAA":
        if not re.match(r'^\d{1,3}\s+(issue|issuewild|iodef)\s+"?[^"\s]+"?$', value, re.I):
            bad('A CAA record looks like: 0 issue "letsencrypt.org"')
    return {"name": name, "type": rtype, "value": value, "priority": priority, "ttl": ttl}


def _conflicts(records: list[dict], new: dict) -> None:
    same = [r for r in records if r["name"] == new["name"]]
    if new["type"] == "CNAME" and any(r["type"] != "CNAME" or r["value"] != new["value"] for r in same):
        raise ValidationFailed(f"'{new['name']}' already has other records, so it can't also be a CNAME",
                               code="RECORD_CONFLICT")
    if new["type"] != "CNAME" and any(r["type"] == "CNAME" for r in same):
        raise ValidationFailed(f"'{new['name']}' is a CNAME, which can't have other records next to it",
                               code="RECORD_CONFLICT")
    if any(rid(r) == rid(new) for r in records):
        raise ValidationFailed("That record already exists", code="RECORD_EXISTS")


# ------------------------------------------------------------------ changes


def add_record(db: Session, ctx, domain_id: str, data: dict) -> list[dict]:
    d = _locked(db, ctx, domain_id)
    _editable(d)
    new = clean_record(data, d.name)
    records = _read(d)
    _conflicts(records, new)
    return _write(db, d, records + [new], actor_id=ctx.user.id, summary=f"added {new['type']} {new['name']}")


def update_record(db: Session, ctx, domain_id: str, record_id: str, data: dict) -> list[dict]:
    d = _locked(db, ctx, domain_id)
    _editable(d)
    records = _read(d)
    idx = next((i for i, r in enumerate(records) if rid(r) == record_id), None)
    if idx is None:
        raise ValidationFailed("That record was changed meanwhile. Refresh and try again.", code="RECORD_GONE")
    new = clean_record(data, d.name)
    rest = records[:idx] + records[idx + 1:]
    _conflicts(rest, new)
    rest.insert(idx, new)
    return _write(db, d, rest, actor_id=ctx.user.id, summary=f"changed {new['type']} {new['name']}")


def delete_record(db: Session, ctx, domain_id: str, record_id: str) -> list[dict]:
    d = _locked(db, ctx, domain_id)
    _editable(d)
    records = _read(d)
    gone = next((r for r in records if rid(r) == record_id), None)
    if gone is None:
        raise ValidationFailed("That record was changed meanwhile. Refresh and try again.", code="RECORD_GONE")
    return _write(db, d, [r for r in records if rid(r) != record_id], actor_id=ctx.user.id,
                  summary=f"removed {gone['type']} {gone['name']}")


# ------------------------------------------------------------------ one-click set-ups


def email_records(domain: str, records: list[dict]) -> tuple[list[dict], list[str]]:
    """The zone with Lead Orbit's email records in place, and what was done (in words)."""
    out = [dict(r) for r in records]
    done: list[str] = []
    inc = settings.EMAIL_SPF_INCLUDE
    spf = [r for r in out if r["type"] == "TXT" and r["name"] == "@" and r["value"].lower().startswith("v=spf1")]
    if not spf:
        out.append({"name": "@", "type": "TXT", "value": f"v=spf1 include:{inc} ~all", "priority": 10, "ttl": 1800})
        done.append("Added SPF")
    else:
        rec = spf[0]
        terms = rec["value"].split()
        if f"include:{inc}".lower() not in (t.lower() for t in terms):
            keep = [t for t in terms if not t.lower().lstrip("+-~?").startswith("all")]
            tail = [t for t in terms if t.lower().lstrip("+-~?").startswith("all")] or ["~all"]
            rec["value"] = " ".join(keep + [f"include:{inc}"] + tail)
            done.append("Added Lead Orbit to your SPF record")
        for extra in spf[1:]:  # only one SPF record is allowed
            out.remove(extra)
    target = settings.EMAIL_DKIM_CNAME_TARGET
    if target:
        added = False
        for sel in settings.EMAIL_DKIM_SELECTORS:
            host = f"{sel}._domainkey"
            want = target.format(selector=sel, domain=domain).rstrip(".").lower() + "."
            mine = [r for r in out if r["name"] == host]
            if [(r["type"], r["value"].lower()) for r in mine] == [("CNAME", want)]:
                continue
            out = [r for r in out if r["name"] != host]
            out.append({"name": host, "type": "CNAME", "value": want, "priority": 10, "ttl": 1800})
            added = True
        if added:
            done.append("Added DKIM")
    if not any(r["type"] == "TXT" and r["name"] == "_dmarc" and r["value"].replace(" ", "").lower()
               .startswith("v=dmarc1") for r in out):
        out.append({"name": "_dmarc", "type": "TXT", "value": "v=DMARC1; p=none", "priority": 10, "ttl": 1800})
        done.append("Added DMARC")
    return out, done


def _web(records: list[dict]) -> list[dict]:
    """Without the records that decide where the domain and www point (and the parking page)."""
    return [r for r in records if not (r["name"] in ("@", "www") and r["type"] in ("A", "AAAA", "CNAME", "ALIAS",
                                                                                   "URL", "URL301", "FRAME"))]


def apply_preset(db: Session, ctx, domain_id: str, preset: str, value: str | None = None) -> dict:
    d = _locked(db, ctx, domain_id)
    _editable(d)
    records = _read(d)
    if preset == "email":
        new, done = email_records(d.name, records)
        if not done:
            return {"records": _with_ids(records), "done": ["Email sending was already set up"]}
        summary = "set up email sending"
    elif preset == "redirect":
        url = clean_record({"name": "@", "type": "URL301", "value": value or ""}, d.name)["value"]
        new = _web(records) + [{"name": "@", "type": "URL301", "value": url, "priority": 10, "ttl": 1800},
                               {"name": "www", "type": "URL301", "value": url, "priority": 10, "ttl": 1800}]
        done, summary = [f"{d.name} and www.{d.name} now forward to {url}"], f"redirect to {url}"
    elif preset == "website":
        ip = clean_record({"name": "@", "type": "A", "value": value or ""}, d.name)["value"]
        new = _web(records) + [{"name": "@", "type": "A", "value": ip, "priority": 10, "ttl": 1800},
                               {"name": "www", "type": "CNAME", "value": f"{d.name}.", "priority": 10, "ttl": 1800}]
        done, summary = [f"{d.name} and www.{d.name} now point to {ip}"], f"website at {ip}"
    else:
        raise ValidationFailed("Unknown set-up", code="INVALID_PRESET")
    return {"records": _write(db, d, new, actor_id=ctx.user.id, summary=summary), "done": done}
