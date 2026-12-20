"""Custom domains for white label (docs/AGENCY_MODEL.md 6.4): an agency serves the app at its own address, e.g.
crm.agency.com.

* The agency adds the domain, then creates two DNS records: a CNAME to settings.AGENCY_DOMAIN_TARGET (so the name
  reaches this server) and a TXT record at `_leadorbit-verify.<domain>` holding the domain's token (proof that the
  agency controls the domain, so nobody can claim someone else's name that happens to point here).
* `check` looks both up. A domain whose records are found becomes active; an active domain whose records disappear
  becomes failed (the brand falls back to the normal address); a DNS outage changes nothing.
* Caddy issues certificates on demand and first asks `/api/v1/public/domains/allowed?domain=`, which says yes only
  for active domains of organizations still on the Agency plan (`allowed`). Without that anyone could make the
  server request certificates for any name pointed at it.
* `org_for_host` tells which agency a request's host belongs to (brand by host, sign-up closed there).
* Rechecked by Celery beat (`recheck_due`): pending domains hourly for 3 days, active and failed ones daily.
"""
import re
import secrets
from datetime import timedelta
from urllib.parse import urlsplit

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core import host_org
from app.core.config import settings
from app.core.errors import Conflict, Forbidden, NotFound, ValidationFailed
from app.core.logging import get_logger
from app.core.permissions import Perm
from app.models.agency import AgencyDomain
from app.services import audit_service
from app.services.agency import brand as brand_svc
from app.utils.time import utcnow

log = get_logger(__name__)

TXT_PREFIX = "_leadorbit-verify"
TXT_VALUE = "lo-verify="
PENDING_FOR = timedelta(days=3)
RECHECK_ACTIVE = timedelta(hours=20)
_LABEL = re.compile(r"^(?!-)[a-z0-9-]{1,63}(?<!-)$")
_IP = re.compile(r"^[0-9.]+$|:")


class DnsLookupError(Exception):
    pass


def _resolve(name: str, rtype: str) -> list[str]:
    """Record values as text ([] when there are none). Tests replace this function."""
    from app.services.email import domains as email_domains

    try:
        return email_domains._resolve(name, rtype)
    except email_domains.DnsLookupError as exc:
        raise DnsLookupError(str(exc)) from exc


# ------------------------------------------------------------------ names


def _host(url: str | None) -> str:
    if not url:
        return ""
    return (urlsplit(url if "//" in url else f"//{url}").hostname or "").lower().strip(".")


def _ours() -> set[str]:
    """Names that are Lead Orbit's own (and every name under them): never an agency's custom domain."""
    names = {_host(settings.FRONTEND_URL), _host(settings.BACKEND_PUBLIC_URL), _host(settings.WEBSITE_URL),
             (settings.COOKIE_DOMAIN or "").lower().strip("."), "localhost"}
    target = (settings.AGENCY_DOMAIN_TARGET or "").lower().strip(".")
    if target.count(".") >= 2:  # domains.leadorbit.si -> leadorbit.si
        names.add(target.split(".", 1)[1])
    names.add(target)
    for n in list(names):  # app.leadorbit.si -> leadorbit.si too
        if n.count(".") >= 2:
            names.add(n.split(".", 1)[1])
    return {n for n in names if n}


def normalize(raw: str) -> str:
    """A bare lowercase host name (IDNA for non-ASCII), or ValidationFailed."""
    s = (raw or "").strip().lower()
    host = _host(s) if ("/" in s or ":" in s) else s.strip(".")
    try:
        host = host.encode("idna").decode("ascii")
    except UnicodeError as exc:
        raise ValidationFailed("Enter a domain name like crm.youragency.com", code="INVALID_DOMAIN") from exc
    labels = host.split(".")
    if len(host) > 253 or len(labels) < 2 or not all(_LABEL.match(x) for x in labels) or _IP.search(host) \
            or labels[-1].isdigit():
        raise ValidationFailed("Enter a domain name like crm.youragency.com", code="INVALID_DOMAIN")
    if any(host == o or host.endswith("." + o) for o in _ours()):
        raise ValidationFailed("Use a domain your agency owns, like crm.youragency.com", code="INVALID_DOMAIN")
    return host


def records(d: AgencyDomain) -> list[dict]:
    return [{"type": "CNAME", "name": d.domain, "value": settings.AGENCY_DOMAIN_TARGET},
            {"type": "TXT", "name": f"{TXT_PREFIX}.{d.domain}", "value": f"{TXT_VALUE}{d.verify_token}"}]


def out(d: AgencyDomain) -> dict:
    return {"id": d.id, "domain": d.domain, "status": d.status, "error": d.error,
            "verified_at": d.verified_at.isoformat() if d.verified_at else None,
            "last_checked_at": d.last_checked_at.isoformat() if d.last_checked_at else None,
            "live": live(d), "records": records(d), "url": f"https://{d.domain}"}


def live(d: AgencyDomain) -> bool:
    """Verified and actually served: with the sync script, only once it has set the address up on the server."""
    return d.status == "active" and (settings.AGENCY_DOMAIN_SERVING == "on_demand" or d.served_at is not None)


# ------------------------------------------------------------------ the agency's side


def _require(db: Session, ctx, manage: bool) -> None:
    ctx.require(Perm.AGENCY_MANAGE if manage else Perm.AGENCY_READ)
    from app.services.billing import plans

    plans.require_feature(db, ctx.organization_id, "agency")


def list_domains(db: Session, ctx) -> list[dict]:
    _require(db, ctx, manage=False)
    rows = db.scalars(select(AgencyDomain).where(AgencyDomain.organization_id == ctx.organization_id)
                      .order_by(AgencyDomain.created_at))
    return [out(d) for d in rows]


def add_domain(db: Session, ctx, raw: str) -> dict:
    _require(db, ctx, manage=True)
    domain = normalize(raw)
    existing = db.scalar(select(AgencyDomain).where(AgencyDomain.domain == domain))
    if existing is not None:
        if existing.organization_id == ctx.organization_id:
            return out(existing)
        raise Conflict("This domain is already in use", code="DOMAIN_TAKEN")
    n = db.scalar(select(func.count(AgencyDomain.id)).where(AgencyDomain.organization_id == ctx.organization_id))
    if n >= settings.AGENCY_MAX_DOMAINS:
        raise ValidationFailed(f"Up to {settings.AGENCY_MAX_DOMAINS} domains. Remove one to add another.",
                               code="TOO_MANY_DOMAINS")
    d = AgencyDomain(organization_id=ctx.organization_id, domain=domain, status="pending",
                     verify_token=secrets.token_hex(16))
    db.add(d)
    db.flush()
    audit_service.record(db, "agency.domain_added", actor_user_id=ctx.user.id, organization_id=ctx.organization_id,
                         target_type="agency_domain", target_id=d.id, summary=f"Added the domain {domain}")
    return out(d)


def _get(db: Session, ctx, domain_id: str) -> AgencyDomain:
    d = db.get(AgencyDomain, domain_id)
    if d is None or d.organization_id != ctx.organization_id:
        raise NotFound("Domain not found")
    return d


def check_now(db: Session, ctx, domain_id: str) -> dict:
    _require(db, ctx, manage=True)
    d = _get(db, ctx, domain_id)
    if d.last_checked_at and utcnow() - d.last_checked_at < timedelta(seconds=10):
        return out(d)  # "Check again" pressed twice
    was = d.status
    check(db, d)
    if d.status != was:
        audit_service.record(db, "agency.domain_status", actor_user_id=ctx.user.id,
                             organization_id=ctx.organization_id, target_type="agency_domain", target_id=d.id,
                             summary=f"{d.domain} is now {d.status}", meta={"from": was, "to": d.status})
    return out(d)


def remove_domain(db: Session, ctx, domain_id: str) -> None:
    _require(db, ctx, manage=True)
    d = _get(db, ctx, domain_id)
    if d.status == "suspended":  # else removing and adding it again would lift the suspension
        raise Forbidden("This domain was suspended by Lead Orbit. Contact support.", code="DOMAIN_SUSPENDED")
    audit_service.record(db, "agency.domain_removed", actor_user_id=ctx.user.id, organization_id=ctx.organization_id,
                         target_type="agency_domain", target_id=d.id, summary=f"Removed the domain {d.domain}")
    db.delete(d)
    host_org.clear()


# ------------------------------------------------------------------ checking DNS


def _server_ips() -> set[str]:
    if settings.AGENCY_DOMAIN_IPS:
        return set(settings.AGENCY_DOMAIN_IPS)
    return set(_resolve(settings.AGENCY_DOMAIN_TARGET, "A"))


def check(db: Session, d: AgencyDomain) -> None:
    """Look the records up and move the domain's status. Never touches a suspended domain."""
    now = utcnow()
    d.last_checked_at = now
    host_org.clear()  # the domain may start or stop serving its agency
    if d.status == "suspended":
        return
    try:
        txt = _resolve(f"{TXT_PREFIX}.{d.domain}", "TXT")
        ips = set(_resolve(d.domain, "A"))
        ours = _server_ips()
    except DnsLookupError as exc:
        d.error = "We couldn't reach the domain's DNS just now. We'll try again."
        log.info("agency_domain_dns_error", domain=d.domain, error=str(exc))
        return
    problems = []
    if f"{TXT_VALUE}{d.verify_token}" not in {t.strip() for t in txt}:
        problems.append(f"The TXT record at {TXT_PREFIX}.{d.domain} wasn't found")
    if not ips:
        problems.append(f"{d.domain} doesn't point anywhere yet: add the CNAME record")
    elif not ours or not ips <= ours:
        problems.append(f"{d.domain} points somewhere else: its CNAME must be {settings.AGENCY_DOMAIN_TARGET}")
    if problems:
        d.error = ("; ".join(problems) + ". DNS changes can take up to an hour.")[:255]
        if d.status == "active":
            d.status = "failed"
        return
    d.error = None
    if d.status != "active":
        d.status, d.verified_at, d.served_at = "active", now, None  # the server sets it up (again) first


def recheck_due(db: Session) -> int:
    """Celery beat: pending domains hourly for 3 days, active and failed ones about daily."""
    now = utcnow()
    n = 0
    for d in db.scalars(select(AgencyDomain).where(AgencyDomain.status.in_(("pending", "active", "failed")))
                        .order_by(AgencyDomain.last_checked_at).limit(500)):
        last = d.last_checked_at
        if d.status == "pending":
            due = d.created_at >= now - PENDING_FOR and (last is None or now - last >= timedelta(minutes=55))
        else:
            due = last is None or now - last >= RECHECK_ACTIVE
        if not due:
            continue
        before = d.status
        check(db, d)
        if d.status != before:
            log.info("agency_domain_status", domain=d.domain, before=before, after=d.status)
        db.commit()
        n += 1
    return n


# ------------------------------------------------------------------ requests on a custom domain


def _active(db: Session, host: str) -> AgencyDomain | None:
    host = (host or "").split(":", 1)[0].strip().lower().rstrip(".")
    if not host or "." not in host:
        return None
    d = db.scalar(select(AgencyDomain).where(AgencyDomain.domain == host, AgencyDomain.status == "active"))
    return d if d is not None and brand_svc.has_white_label(db, d.organization_id) else None


def to_serve(db: Session) -> list[str]:
    """The addresses the web server should serve: active domains of agencies that still have white label."""
    rows = db.scalars(select(AgencyDomain).where(AgencyDomain.status == "active").order_by(AgencyDomain.domain))
    return [d.domain for d in rows if brand_svc.has_white_label(db, d.organization_id)]


def mark_served(db: Session, domain: str, served: bool) -> bool:
    """The sync script set an address up on the server (served) or took it down. False if the domain is unknown."""
    d = db.scalar(select(AgencyDomain).where(AgencyDomain.domain == domain.strip().lower()))
    if d is None:
        return False
    d.served_at = utcnow() if served else None
    if served and d.status == "active":
        log.info("agency_domain_served", domain=d.domain)
    return True


def allowed(db: Session, host: str) -> bool:
    """Caddy's on-demand TLS "ask": may the server get a certificate for this name?"""
    return _active(db, host) is not None


def org_for_host(db: Session, host: str | None) -> str | None:
    """The agency whose custom domain this request came in on, or None (Lead Orbit's own hosts and unknown ones)."""
    d = _active(db, host or "")
    return d.organization_id if d is not None else None
