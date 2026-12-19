"""The agency's brand and address (white label, docs/AGENCY_MODEL.md 6.4).

* `brand_for(db, org_id)`: the brand a white-labelled organization shows instead of Lead Orbit, or None.
* `display_name(db, org_id)`: who a client-facing message is from (the brand, else the organization's name).
* `app_url(db, org_id)`: the address of the app for that organization's people and clients: its verified custom
  domain when it has one, else FRONTEND_URL. Every link a client or their customer sees should be built from it.
* `public_url(db, org_id)`: the same for public pages (forms, booking pages, meeting links, unsubscribe...).
* `get_settings` / `update_settings` / `upload_image`: the brand profile in the agency's settings. Images (logo, logo
  for dark backgrounds, favicon) are checked by their content, never their name, capped at 2 MB, and served from
  /api/v1/public/brand/images/<random name>. SVG is refused (it can carry scripts).
* `public_brand(db, host)`: what the app shows on a host: the agency's brand on its active custom domain, else
  nothing (Lead Orbit).
"""
import re
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import NotFound, ValidationFailed
from app.core.permissions import Perm
from app.models import Organization
from app.models.agency import AgencyBrand, AgencyDomain
from app.services import audit_service

DEFAULT_COLOR = "#4f46e5"
IMAGE_PREFIX = "agency/brand/"
IMAGE_URL = "/api/v1/public/brand/images/"
IMAGE_MAX_BYTES = 2 * 1024 * 1024
IMAGE_TYPES = {  # extension -> (content type, magic-byte check); the file name is never trusted
    "png": ("image/png", lambda b: b.startswith(b"\x89PNG\r\n\x1a\n")),
    "jpg": ("image/jpeg", lambda b: b.startswith(b"\xff\xd8\xff")),
    "webp": ("image/webp", lambda b: b[:4] == b"RIFF" and b[8:12] == b"WEBP"),
    "ico": ("image/x-icon", lambda b: b[:4] == b"\x00\x00\x01\x00"),
}
IMAGE_NAME = re.compile(r"^[0-9a-f]{32}\.(png|jpg|webp|ico)$")
IMAGE_KINDS = {"logo": "logo_url", "logo_dark": "logo_dark_url", "favicon": "favicon_url"}
COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")


def has_white_label(db: Session, organization_id: str | None) -> bool:
    if not organization_id:
        return False
    from app.services.billing import plans

    return plans.has_feature(db, organization_id, "agency")


def brand_for(db: Session, organization_id: str | None) -> AgencyBrand | None:
    """The organization's brand, only while it is on the Agency plan (white label is part of it)."""
    if not organization_id:
        return None
    b = db.scalar(select(AgencyBrand).where(AgencyBrand.organization_id == organization_id))
    return b if b is not None and has_white_label(db, organization_id) else None


def display_name(db: Session, organization_id: str) -> str:
    b = brand_for(db, organization_id)
    if b is not None:
        return b.name
    org = db.get(Organization, organization_id)
    return org.name if org else settings.APP_NAME


def active_domain(db: Session, organization_id: str | None) -> str | None:
    if not organization_id or not has_white_label(db, organization_id):
        return None
    return db.scalar(select(AgencyDomain.domain).where(AgencyDomain.organization_id == organization_id,
                                                       AgencyDomain.status == "active")
                     .order_by(AgencyDomain.verified_at).limit(1))


def app_url(db: Session, organization_id: str | None) -> str:
    domain = active_domain(db, organization_id)
    return f"https://{domain}" if domain else settings.FRONTEND_URL.rstrip("/")


def public_url(db: Session, organization_id: str | None) -> str:
    """Public pages are served by the same app, so the agency's domain serves them too."""
    domain = active_domain(db, organization_id)
    return f"https://{domain}" if domain else settings.FRONTEND_URL.rstrip("/")


def frontend_base(organization_id: str | None) -> str:
    """Base of app and page links for an organization (no session needed; cached): its live custom domain, else
    FRONTEND_URL. For links its people, clients and their customers see."""
    from app.core import host_org

    domain = host_org.org_domain(organization_id)
    return f"https://{domain}" if domain else settings.FRONTEND_URL.rstrip("/")


def backend_base(organization_id: str | None) -> str:
    """The same for links served by the API (/api/v1/public/..., /embed/...): the custom domain serves those too.
    Keep BACKEND_PUBLIC_URL for webhooks, OAuth callbacks and embed code pasted into websites (long-lived)."""
    from app.core import host_org

    domain = host_org.org_domain(organization_id)
    return f"https://{domain}" if domain else settings.BACKEND_PUBLIC_URL.rstrip("/")


def user_org(user_id: str) -> str | None:
    """The agency a person's own account emails (verify, reset, welcome) come from: the one whose address the request
    came in on, or the only organization the person belongs to. None: Lead Orbit."""
    from app.core import host_org
    from app.core.database import SessionLocal
    from app.models import OrganizationMember

    org = host_org.current.get()
    if org is None:
        with SessionLocal() as db:
            orgs = set(db.scalars(select(OrganizationMember.organization_id)
                                  .where(OrganizationMember.user_id == user_id)))
        org = orgs.pop() if len(orgs) == 1 else None
    return org


def user_frontend(user_id: str) -> str:
    """Base of links in a person's own account emails: the agency's address (see user_org), else FRONTEND_URL."""
    return frontend_base(user_org(user_id))


# ------------------------------------------------------------------ the brand profile (agency settings)


def _require(db: Session, ctx, manage: bool) -> None:
    ctx.require(Perm.AGENCY_MANAGE if manage else Perm.AGENCY_READ)
    from app.services.billing import plans

    plans.require_feature(db, ctx.organization_id, "agency")


def _row(db: Session, organization_id: str) -> AgencyBrand | None:
    return db.scalar(select(AgencyBrand).where(AgencyBrand.organization_id == organization_id))


def _out(db: Session, organization_id: str, b: AgencyBrand | None) -> dict:
    org = db.get(Organization, organization_id)
    return {"exists": b is not None, "name": b.name if b else (org.name if org else ""),
            "logo_url": b.logo_url if b else None, "logo_dark_url": b.logo_dark_url if b else None,
            "favicon_url": b.favicon_url if b else None, "primary_color": b.primary_color if b else DEFAULT_COLOR,
            "support_email": b.support_email if b else None, "support_url": b.support_url if b else None,
            "app_url": app_url(db, organization_id)}


def get_settings(db: Session, ctx) -> dict:
    _require(db, ctx, manage=False)
    return _out(db, ctx.organization_id, _row(db, ctx.organization_id))


def _ensure(db: Session, ctx) -> AgencyBrand:
    b = _row(db, ctx.organization_id)
    if b is None:
        org = db.get(Organization, ctx.organization_id)
        b = AgencyBrand(organization_id=ctx.organization_id, name=(org.name if org else "")[:80] or "Our agency",
                        primary_color=DEFAULT_COLOR)
        db.add(b)
        db.flush()
    return b


def update_settings(db: Session, ctx, data: dict) -> dict:
    _require(db, ctx, manage=True)
    b = _ensure(db, ctx)
    if data.get("name") is not None:
        name = data["name"].strip()
        if len(name) < 2:
            raise ValidationFailed("Enter your agency's name", code="NAME_REQUIRED")
        b.name = name[:80]
    if data.get("primary_color") is not None:
        if not COLOR.match(data["primary_color"]):
            raise ValidationFailed("Choose a colour like #4f46e5", code="INVALID_COLOR")
        b.primary_color = data["primary_color"].lower()
    if "support_email" in data:
        b.support_email = (data["support_email"] or "").strip().lower() or None
    if "support_url" in data:
        url = (data["support_url"] or "").strip() or None
        if url and not re.match(r"^https?://[^\s/]+\.[^\s]+$", url):
            raise ValidationFailed("Enter a web address starting with https://", code="INVALID_URL")
        b.support_url = url
    from app.core import host_org

    host_org.clear()  # emails and pages pick the new brand up
    audit_service.record(db, "agency.brand_updated", actor_user_id=ctx.user.id, organization_id=ctx.organization_id,
                         target_type="agency_brand", target_id=b.id, summary=f"Brand settings: {b.name}")
    return _out(db, ctx.organization_id, b)


def upload_image(db: Session, ctx, kind: str, data: bytes) -> dict:
    _require(db, ctx, manage=True)
    if kind not in IMAGE_KINDS:
        raise ValidationFailed("Choose a logo, a dark logo or a favicon", code="INVALID_KIND")
    if len(data) > IMAGE_MAX_BYTES:
        raise ValidationFailed("Images can be up to 2 MB", code="FILE_TOO_LARGE")
    ext = next((e for e, (_, ok) in IMAGE_TYPES.items() if ok(data)), None)
    if ext is None or (ext == "ico" and kind != "favicon"):
        raise ValidationFailed("Upload a PNG, JPG or WebP image" + (" (or an ICO file)" if kind == "favicon" else ""),
                               code="UNSUPPORTED_FILE")
    from app.integrations.storage import get_storage

    name = f"{uuid.uuid4().hex}.{ext}"
    get_storage().put(IMAGE_PREFIX + name, data, IMAGE_TYPES[ext][0])
    b = _ensure(db, ctx)
    setattr(b, IMAGE_KINDS[kind], IMAGE_URL + name)
    audit_service.record(db, "agency.brand_image", actor_user_id=ctx.user.id, organization_id=ctx.organization_id,
                         target_type="agency_brand", target_id=b.id, summary=f"Uploaded the brand's {kind}",
                         meta={"bytes": len(data)})
    return _out(db, ctx.organization_id, b)


def remove_image(db: Session, ctx, kind: str) -> dict:
    _require(db, ctx, manage=True)
    if kind not in IMAGE_KINDS:
        raise ValidationFailed("Choose a logo, a dark logo or a favicon", code="INVALID_KIND")
    b = _row(db, ctx.organization_id)
    if b is not None:
        setattr(b, IMAGE_KINDS[kind], None)
    return _out(db, ctx.organization_id, b)


def read_image(name: str) -> tuple[bytes, str]:
    if not IMAGE_NAME.match(name or ""):
        raise NotFound("Image not found")
    from app.integrations.storage import get_storage

    try:
        data = get_storage().get(IMAGE_PREFIX + name)
    except Exception as exc:  # noqa: BLE001 - missing file on disk or in S3
        raise NotFound("Image not found") from exc
    return data, IMAGE_TYPES[name.rsplit(".", 1)[1]][0]


# ------------------------------------------------------------------ the brand by host (public)


def public_brand(db: Session, host: str | None) -> dict:
    """What the app shows on this host. On an agency's active custom domain: its brand, with self sign-up off."""
    from app.services.agency import domains

    org_id = domains.org_for_host(db, host)
    if org_id is None:
        return {"white_label": False}
    b = _row(db, org_id)
    org = db.get(Organization, org_id)
    return {"white_label": True, "name": b.name if b else (org.name if org else ""),
            "logo_url": b.logo_url if b else None, "logo_dark_url": b.logo_dark_url if b else None,
            "favicon_url": b.favicon_url if b else None,
            "primary_color": b.primary_color if b else DEFAULT_COLOR,
            "support_email": b.support_email if b else None, "support_url": b.support_url if b else None,
            "sign_up": False}
