"""API keys: create (shown once), list, rename, revoke, and authenticate a request.

A key looks like `lo_live_<40 url-safe characters>` (240 bits). Only its SHA-256 hash is stored, so a leaked database
does not leak usable keys; the first characters are kept to tell keys apart. A request made with a key acts in the
key's application with the key's scopes (read, or read and write), never as a person: the services it calls see a
context whose user has no id, and audit entries name the key.
"""
import hashlib
import secrets
from dataclasses import dataclass, field
from datetime import timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.errors import Forbidden, NotFound, Unauthorized, ValidationFailed
from app.core.permissions import Perm, Role
from app.models import Application, Organization
from app.models.developers import API_SCOPES, ApiKey
from app.services import audit_service
from app.services.billing import plans
from app.services.tenancy import AppContext
from app.utils.time import utcnow

KEY_PREFIX = "lo_live_"
FEATURE = "api_access"
MAX_KEYS_PER_APP = 25
# What each scope allows inside the application. Write implies read.
SCOPE_PERMS = {
    "read": frozenset({Perm.APP_READ, Perm.AUDIENCE_READ, Perm.CRM_READ, Perm.FORMS_READ, Perm.CAMPAIGNS_READ,
                       Perm.BOOKINGS_READ, Perm.QUOTES_READ}),
    "write": frozenset({Perm.AUDIENCE_WRITE, Perm.CRM_WRITE, Perm.FORMS_WRITE, Perm.BOOKINGS_WRITE}),
}
_LAST_USED_EVERY = timedelta(seconds=60)  # last_used_at is written at most once a minute per key


def hash_key(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def normalize_scopes(scopes: list[str]) -> list[str]:
    s = set(scopes or [])
    if not s or not s <= set(API_SCOPES):
        raise ValidationFailed("Choose the key's access: read, or read and write", code="INVALID_SCOPES")
    if "write" in s:
        s.add("read")
    return [x for x in API_SCOPES if x in s]


@dataclass(frozen=True)
class ApiActor:
    """Stands in for the user in services called with an API key: no id, a readable name for notes and logs."""

    name: str
    id: None = None
    email: None = None

    @property
    def full_name(self) -> str:
        return f"API key “{self.name}”"


@dataclass(frozen=True)
class ApiKeyContext(AppContext):
    api_key_id: str = ""
    scopes: frozenset[str] = field(default_factory=frozenset)

    def require(self, perm: Perm) -> None:
        if perm not in self.permissions:
            write = perm in SCOPE_PERMS["write"]
            raise Forbidden("This API key is read-only. Create a key with write access to make changes."
                            if write and "write" not in self.scopes else
                            "API keys can't do this.", code="INSUFFICIENT_SCOPE",
                            details={"required": perm.value, "scopes": sorted(self.scopes)})

    def require_scope(self, scope: str) -> None:
        if scope not in self.scopes:
            raise Forbidden("This API key is read-only. Create a key with write access to make changes.",
                            code="INSUFFICIENT_SCOPE", details={"required": scope, "scopes": sorted(self.scopes)})


# ------------------------------------------------------------------ management (signed-in admins)

def _get(db: Session, ctx, key_id: str) -> ApiKey:
    k = db.get(ApiKey, key_id) if key_id else None
    if k is None or k.application_id != ctx.application_id:
        raise NotFound("API key not found")
    return k


def _audit(db: Session, ctx, action: str, k: ApiKey, summary: str) -> None:
    audit_service.record(db, action, actor_user_id=ctx.user.id if ctx.user else None,
                         organization_id=ctx.organization_id, application_id=ctx.application_id,
                         target_type="api_key", target_id=k.id, summary=summary[:255],
                         meta={"key_prefix": k.key_prefix, "scopes": k.scopes})


def list_keys(db: Session, ctx) -> list[ApiKey]:
    ctx.require(Perm.SETTINGS_READ)
    return list(db.scalars(select(ApiKey).where(ApiKey.application_id == ctx.application_id)
                           .order_by(ApiKey.revoked_at.is_not(None), ApiKey.created_at.desc())))


def create_key(db: Session, ctx, name: str, scopes: list[str]) -> tuple[ApiKey, str]:
    """Returns the key row and the key itself. The key is never retrievable again."""
    ctx.require(Perm.SETTINGS_WRITE)
    plans.require_feature(db, ctx.organization_id, FEATURE)
    scopes = normalize_scopes(scopes)
    active = db.scalars(select(ApiKey.id).where(ApiKey.application_id == ctx.application_id,
                                                ApiKey.revoked_at.is_(None))).all()
    if len(active) >= MAX_KEYS_PER_APP:
        raise ValidationFailed(f"An application can have up to {MAX_KEYS_PER_APP} active API keys. "
                               "Revoke one you no longer use.", code="TOO_MANY_KEYS")
    raw = KEY_PREFIX + secrets.token_urlsafe(30)
    k = ApiKey(organization_id=ctx.organization_id, application_id=ctx.application_id, name=name.strip()[:120],
               key_prefix=raw[:len(KEY_PREFIX) + 8], key_hash=hash_key(raw), scopes=scopes,
               created_by_id=ctx.user.id if ctx.user else None)
    db.add(k)
    db.flush()
    _audit(db, ctx, "api_key.created", k, f"Created API key {k.name} ({', '.join(scopes)})")
    return k, raw


def rename_key(db: Session, ctx, key_id: str, name: str) -> ApiKey:
    ctx.require(Perm.SETTINGS_WRITE)
    k = _get(db, ctx, key_id)
    k.name = name.strip()[:120]
    _audit(db, ctx, "api_key.renamed", k, f"Renamed API key to {k.name}")
    return k


def revoke_key(db: Session, ctx, key_id: str) -> ApiKey:
    """Revoking takes effect on the next request. Revoked keys stay listed (greyed out) for the record."""
    ctx.require(Perm.SETTINGS_WRITE)
    k = _get(db, ctx, key_id)
    if k.revoked_at is None:
        k.revoked_at = utcnow()
        _audit(db, ctx, "api_key.revoked", k, f"Revoked API key {k.name}")
    return k


# ------------------------------------------------------------------ authentication (API requests)

def authenticate(db: Session, raw: str) -> ApiKeyContext:
    """Resolve a request's key to its application context. Unknown, malformed and revoked keys are all 401.
    A suspended organization is 403; a Starter organization gets PLAN_FEATURE (422), like the app does."""
    raw = (raw or "").strip()
    if not raw.startswith(KEY_PREFIX) or len(raw) > 200:
        raise Unauthorized("Invalid API key", code="INVALID_API_KEY")
    k = db.scalar(select(ApiKey).where(ApiKey.key_hash == hash_key(raw)))
    if k is None or k.revoked_at is not None:
        raise Unauthorized("Invalid API key", code="INVALID_API_KEY")
    row = db.execute(select(Application, Organization).join(Organization, Organization.id == Application.organization_id)
                     .where(Application.id == k.application_id, Application.deleted_at.is_(None),
                            Organization.deleted_at.is_(None))).first()
    if row is None:
        raise Unauthorized("Invalid API key", code="INVALID_API_KEY")
    app, org = row
    if org.status == "suspended":
        raise Forbidden("This organization is suspended. Contact support.", code="ORG_SUSPENDED")
    plans.require_feature(db, org.id, FEATURE)
    now = utcnow()
    if k.last_used_at is None or k.last_used_at < now - _LAST_USED_EVERY:
        db.execute(update(ApiKey).where(ApiKey.id == k.id).values(last_used_at=now))
        db.commit()
    scopes = frozenset(k.scopes or [])
    perms = frozenset().union(*(SCOPE_PERMS[s] for s in scopes if s in SCOPE_PERMS))
    from app.services.tenancy import HOLD_MESSAGES, held_permissions

    hold = app.client_status if app.client_status in HOLD_MESSAGES else None  # an agency's paused/archived client
    return ApiKeyContext(user=ApiActor(k.name), organization=org, membership=None, role=Role.ADMIN,  # type: ignore[arg-type]
                         permissions=held_permissions(perms, hold), application=app, api_key_id=k.id, scopes=scopes,
                         hold=hold)
