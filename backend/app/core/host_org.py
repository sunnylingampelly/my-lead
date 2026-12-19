"""The agency whose own address a request came in on (white label, docs/AGENCY_MODEL.md 6.4).

An agency's custom domain (crm.agency.com) is for that agency's team and clients only. The `HostOrg` middleware
looks the request's host up (Lead Orbit's own hosts are skipped without a lookup; others are cached for 30
seconds) and keeps the agency's organization id in a context variable for the rest of the request:

* `tenancy.resolve_org_context` / `resolve_app_context` refuse every other organization there (`require_same`);
* signing in there, and every signed-in request, needs membership of that organization or a pending invitation
  to it (`allows_user`);
* the organization list shows only that organization.

Background jobs never run inside a request, so the variable is unset there and nothing changes for them.
"""
import contextvars
import time
from urllib.parse import urlsplit

from sqlalchemy import select

from app.core.config import settings

current: contextvars.ContextVar[str | None] = contextvars.ContextVar("host_org_id", default=None)
_cache: dict[str, tuple[str | None, float]] = {}
TTL = 30.0


def clear() -> None:
    """Forget cached hosts (a domain was added, verified, failed or removed in this process)."""
    _cache.clear()
    _org_cache.clear()
    _brand_cache.clear()


def _hostname(url: str | None) -> str:
    return (urlsplit(url).hostname or "").lower() if url else ""


def _ours(host: str) -> bool:
    if not host or "." not in host or host in ("localhost", "127.0.0.1", "testserver"):
        return True
    return host in {_hostname(settings.FRONTEND_URL), _hostname(settings.BACKEND_PUBLIC_URL),
                    _hostname(settings.WEBSITE_URL)} or host == (settings.COOKIE_DOMAIN or "").lower().strip(".") \
        or bool(settings.COOKIE_DOMAIN and host.endswith("." + settings.COOKIE_DOMAIN.lower().strip(".")))


def lookup(host: str) -> str | None:
    host = (host or "").split(":", 1)[0].strip().lower().rstrip(".")
    if _ours(host):
        return None
    hit = _cache.get(host)
    now = time.monotonic()
    if hit is not None and hit[1] > now:
        return hit[0]
    from app.core.database import SessionLocal
    from app.services.agency import domains

    with SessionLocal() as db:
        org_id = domains.org_for_host(db, host)
    if len(_cache) > 5000:
        _cache.clear()
    _cache[host] = (org_id, now + TTL)
    return org_id


def require_same(organization_id: str | None) -> None:
    """On an agency's address, anything of another organization is not found."""
    org = current.get()
    if org is not None and organization_id != org:
        from app.core.errors import NotFound

        raise NotFound("Not found")


def allows_user(db, user) -> bool:
    """On an agency's address: is this person one of its members, or invited to it?"""
    org = current.get()
    if org is None:
        return True
    from app.models import Invitation, OrganizationMember
    from app.utils.time import utcnow

    if db.scalar(select(OrganizationMember.user_id).where(OrganizationMember.organization_id == org,
                                                          OrganizationMember.user_id == user.id)):
        return True
    return db.scalar(select(Invitation.id).where(Invitation.organization_id == org,
                                                 Invitation.email == (user.email or "").lower(),
                                                 Invitation.status == "pending",
                                                 Invitation.expires_at > utcnow()).limit(1)) is not None


def wrong_address_error():
    from app.core.errors import Forbidden

    return Forbidden(f"This address is only for this workspace's team and clients. Sign in at "
                     f"{settings.FRONTEND_URL.rstrip('/')} instead.", code="WRONG_ADDRESS")


class HostOrg:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        host = ""
        for key, value in scope.get("headers") or ():
            if key == b"host":
                host = value.decode("latin-1")
                break
        org = None if _ours(host.split(":", 1)[0].lower()) else await _lookup_async(host)
        token = current.set(org)
        try:
            await self.app(scope, receive, send)
        finally:
            current.reset(token)


async def _lookup_async(host: str) -> str | None:
    from starlette.concurrency import run_in_threadpool

    return await run_in_threadpool(lookup, host)


# ------------------------------------------------------------------ an organization's own address (for links)

_org_cache: dict[str, tuple[str | None, float]] = {}


def org_domain(organization_id: str | None) -> str | None:
    """The agency's live custom domain (cached 30 s), or None. Links that its people, clients and their customers
    see are built on it (services/agency/brand.py frontend_base / backend_base)."""
    if not organization_id:
        return None
    hit = _org_cache.get(organization_id)
    now = time.monotonic()
    if hit is not None and hit[1] > now:
        return hit[0]
    from app.core.database import SessionLocal
    from app.services.agency import brand

    with SessionLocal() as db:
        domain = brand.active_domain(db, organization_id)
    if len(_org_cache) > 5000:
        _org_cache.clear()
    _org_cache[organization_id] = (domain, now + TTL)
    return domain


_brand_cache: dict[str, tuple[dict | None, float]] = {}


def org_brand(organization_id: str | None) -> dict | None:
    """{"name", "color", "support_email"} of an organization with white label (cached 30 s), or None."""
    if not organization_id:
        return None
    hit = _brand_cache.get(organization_id)
    now = time.monotonic()
    if hit is not None and hit[1] > now:
        return hit[0]
    from app.core.database import SessionLocal
    from app.services.agency import brand

    with SessionLocal() as db:
        b = brand.brand_for(db, organization_id)
        out = {"name": b.name, "color": b.primary_color, "support_email": b.support_email} if b else None
    if len(_brand_cache) > 5000:
        _brand_cache.clear()
    _brand_cache[organization_id] = (out, now + TTL)
    return out
