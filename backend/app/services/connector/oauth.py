"""Signing a person in to the Claude connector with OAuth 2.1: Dynamic Client Registration (RFC 7591), the
authorization code flow with PKCE (S256 only), refresh tokens that rotate on every use, and revocation (RFC 7009).

How a connection is made:
1. The client (Claude) registers itself at /api/v1/oauth/register and gets a client_id (public client, no secret).
2. It sends the person to the app's /oauth/authorize page. Signed in, they pick a workspace (application) and
   whether Claude may make changes, then approve. The app asks the API for a one-time code and sends the browser
   back to the client's redirect URI with it.
3. The client swaps the code (with its PKCE verifier) for an access token (1 hour) and a refresh token (30 days)
   at /api/v1/oauth/token.
4. Every MCP request carries the access token. It acts as that person, in that application, with the permissions
   they have there, narrowed to what the connection allows (read, or read and write: the same scopes as API keys).
   A sales rep still sees only their own records; removing someone from the workspace ends their connections.

Codes and tokens are stored only as SHA-256 hashes. Connections work on every plan (API keys stay on Pro).
"""
import base64
import hashlib
import secrets
from dataclasses import dataclass, field, replace
from datetime import timedelta
from urllib.parse import urlencode, urlsplit

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import AppError, Forbidden, NotFound, Unauthorized, ValidationFailed
from app.core.permissions import Perm
from app.models import ApplicationSettings, User
from app.models.connector import CONNECTOR_SCOPES, ConnectorGrant, OAuthClient, OAuthCode
from app.services import audit_service
from app.services.developers.api_keys import SCOPE_PERMS
from app.services.tenancy import AppContext, resolve_app_context, resolve_org_context
from app.utils.time import utcnow

ACCESS_PREFIX = "lo_oat_"
REFRESH_PREFIX = "lo_ort_"
CODE_PREFIX = "lo_oac_"
ACCESS_TTL = timedelta(hours=1)
REFRESH_TTL = timedelta(days=30)
CODE_TTL = timedelta(minutes=10)
MAX_REDIRECT_URIS = 10
_LAST_USED_EVERY = timedelta(seconds=60)
_LOOPBACK = {"localhost", "127.0.0.1", "[::1]", "::1"}
LOOPBACK_HOSTS = frozenset(_LOOPBACK)
# A refresh token that was already swapped and comes back after this long was copied by someone: end the connection.
# Within it, it is most likely the client retrying a refresh whose answer it lost, so it is only refused.
REUSE_GRACE = timedelta(seconds=30)
CONNECTORS_OFF_MESSAGE = ("An admin of this workspace has turned off AI connectors. They can turn them back on in "
                          "Settings > Integrations.")


class OAuthError(Exception):
    """An error in OAuth's own format ({"error": ..., "error_description": ...}), for the token, registration and
    revocation endpoints."""

    def __init__(self, error: str, description: str, status_code: int = 400):
        super().__init__(description)
        self.error, self.description, self.status_code = error, description, status_code

    def body(self) -> dict:
        return {"error": self.error, "error_description": self.description}


def _hash(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def _scope_str(scopes) -> str:
    return " ".join(s for s in CONNECTOR_SCOPES if s in set(scopes or []))


def check_resource(resource: str | None, hosts: set[str]) -> None:
    """RFC 8707: a client may say which server the token is for. It must be this MCP server (/mcp on one of this
    server's host names); a token asked for anything else is refused, so it can't be replayed elsewhere."""
    if resource in (None, ""):
        return
    try:
        u = urlsplit(str(resource))
    except ValueError:
        u = None
    host = (u.hostname or "").lower() if u else ""
    if (u is None or u.scheme not in ("https", "http") or u.query or u.fragment or u.path.rstrip("/") not in ("", "/mcp")
            or host not in {h.lower() for h in hosts if h}):
        raise OAuthError("invalid_target", "This server only issues tokens for its own MCP endpoint (/mcp)")


# ------------------------------------------------------------------ the workspace switch

def connectors_enabled(db: Session, application_id: str) -> bool:
    """Whether people may connect AI apps (Claude, Cursor...) to this application. On unless an admin turned it off."""
    extra = db.scalar(select(ApplicationSettings.extra).where(ApplicationSettings.application_id == application_id))
    return (extra or {}).get("ai_connectors_enabled", True) is not False


def set_connectors_enabled(db: Session, ctx: AppContext, enabled: bool) -> None:
    ctx.require(Perm.SETTINGS_WRITE)
    s = db.scalar(select(ApplicationSettings).where(ApplicationSettings.application_id == ctx.application_id))
    if s is None:
        raise NotFound("Workspace settings not found")
    if ((s.extra or {}).get("ai_connectors_enabled", True) is not False) == enabled:
        return
    s.extra = {**(s.extra or {}), "ai_connectors_enabled": bool(enabled)}  # a new dict, so the JSON change is saved
    audit_service.record(db, "connector.setting_changed", actor_user_id=ctx.user.id,
                         organization_id=ctx.organization_id, application_id=ctx.application_id,
                         target_type="application", target_id=ctx.application_id,
                         summary="AI connectors turned " + ("on" if enabled else "off"),
                         meta={"enabled": bool(enabled)})


# ------------------------------------------------------------------ client registration (RFC 7591)

def valid_redirect_uri(uri: str) -> bool:
    """https to a trusted client's host (settings.CONNECTOR_REDIRECT_HOSTS, e.g. claude.ai), or http on this computer
    (Claude Code and desktop clients listen on a loopback port). Other hosts could phish a consent, so they are
    refused, and so are non-ASCII host names (look-alike letters)."""
    if not isinstance(uri, str) or len(uri) > 2000 or any(c in uri for c in " \t\r\n"):
        return False
    try:
        u = urlsplit(uri)
        _ = u.port  # a malformed port raises
    except ValueError:
        return False
    host = (u.hostname or "").lower()
    if u.fragment or not host or not host.isascii():
        return False
    if host in _LOOPBACK:
        return u.scheme in ("http", "https")
    return u.scheme == "https" and host in {h.lower() for h in settings.CONNECTOR_REDIRECT_HOSTS}


def register_client(db: Session, body: dict) -> dict:
    if not isinstance(body, dict):
        raise OAuthError("invalid_client_metadata", "Send the client metadata as a JSON object")
    uris = body.get("redirect_uris")
    if not isinstance(uris, list) or not uris or len(uris) > MAX_REDIRECT_URIS:
        raise OAuthError("invalid_redirect_uri", f"Give between 1 and {MAX_REDIRECT_URIS} redirect_uris")
    bad = [u for u in uris if not valid_redirect_uri(u)]
    if bad:
        raise OAuthError("invalid_redirect_uri", "Redirect URIs must go back to Claude (claude.ai or claude.com) "
                         "or to http on localhost")
    grants = body.get("grant_types") or ["authorization_code", "refresh_token"]
    if not isinstance(grants, list) or "authorization_code" not in grants:
        raise OAuthError("invalid_client_metadata", "This server supports the authorization_code grant")
    if body.get("response_types") not in (None, ["code"]):
        raise OAuthError("invalid_client_metadata", "This server supports response_type code only")
    name = body.get("client_name")
    name = (name.strip() if isinstance(name, str) else "")[:120] or "MCP client"
    c = OAuthClient(client_id="lo_client_" + secrets.token_urlsafe(24), client_name=name,
                    redirect_uris=list(dict.fromkeys(uris)))
    db.add(c)
    db.flush()
    return {"client_id": c.client_id, "client_name": c.client_name, "redirect_uris": c.redirect_uris,
            "grant_types": ["authorization_code", "refresh_token"], "response_types": ["code"],
            "token_endpoint_auth_method": "none", "client_id_issued_at": int(c.created_at.timestamp())
            if c.created_at else int(utcnow().timestamp())}


def _client(db: Session, client_id: str | None) -> OAuthClient | None:
    if not client_id or not isinstance(client_id, str) or len(client_id) > 64:
        return None
    return db.scalar(select(OAuthClient).where(OAuthClient.client_id == client_id))


def check_client(db: Session, client_id: str | None, redirect_uri: str | None) -> OAuthClient:
    """The client and redirect URI of an authorization request. Problems here are shown to the person and never
    redirected (the redirect URI is not trusted yet)."""
    c = _client(db, client_id)
    if c is None:
        raise ValidationFailed("This app isn't registered with Lead Orbit. Remove the connector in Claude and add "
                               "it again.", code="OAUTH_UNKNOWN_CLIENT")
    if not redirect_uri or redirect_uri not in (c.redirect_uris or []):
        raise ValidationFailed("This sign-in link has a return address the app didn't register.",
                               code="OAUTH_BAD_REDIRECT")
    return c


# ------------------------------------------------------------------ the consent page (signed in)

def workspaces(db: Session, user: User) -> list[dict]:
    """The applications this person can connect: every one they can open, with what they could allow there."""
    from app.services.application_service import list_applications
    from app.services.organization_service import list_my_organizations

    out = []
    for org in list_my_organizations(db, user):
        if getattr(org, "support_access_expires_at", None) is not None:
            continue  # staff support sessions are never connected to anything
        try:
            octx = resolve_org_context(db, user, org.id)
        except AppError:
            continue  # suspended, or the address belongs to another agency
        for a in list_applications(db, octx):
            perms = set(a.permissions)
            if not perms & {p.value for p in SCOPE_PERMS["read"]}:
                continue
            out.append({"id": a.id, "name": a.name, "organization": {"id": org.id, "name": org.name},
                        "role": a.role, "can_write": bool(perms & {p.value for p in SCOPE_PERMS["write"]}),
                        "connectors_enabled": connectors_enabled(db, a.id)})
    return out


def authorize_info(db: Session, user: User, client_id: str | None, redirect_uri: str | None) -> dict:
    c = check_client(db, client_id, redirect_uri)
    return {"client": {"name": c.client_name, "redirect_host": urlsplit(redirect_uri).hostname},
            "workspaces": workspaces(db, user)}


def _redirect(uri: str, params: dict) -> str:
    sep = "&" if urlsplit(uri).query else "?"
    return uri + sep + urlencode({k: v for k, v in params.items() if v is not None})


def deny(db: Session, client_id: str, redirect_uri: str, state: str | None) -> str:
    check_client(db, client_id, redirect_uri)
    return _redirect(redirect_uri, {"error": "access_denied", "error_description": "The person declined",
                                    "state": state})


def approve(db: Session, user: User, *, client_id: str, redirect_uri: str, code_challenge: str,
            code_challenge_method: str, state: str | None, application_id: str, allow_write: bool) -> str:
    """Make a one-time code for this person, client and workspace; returns where to send the browser."""
    c = check_client(db, client_id, redirect_uri)
    if code_challenge_method != "S256" or not code_challenge or not 43 <= len(code_challenge) <= 128:
        raise ValidationFailed("This sign-in link is missing its PKCE challenge (S256).", code="OAUTH_PKCE_REQUIRED")
    ctx = resolve_app_context(db, user, application_id)
    if ctx.support:
        raise Forbidden("Support sessions can't connect apps.", code="PERMISSION_DENIED")
    if not ctx.permissions & SCOPE_PERMS["read"]:
        raise Forbidden("You can't read anything in this workspace.", code="PERMISSION_DENIED")
    if not connectors_enabled(db, ctx.application_id):
        raise Forbidden(CONNECTORS_OFF_MESSAGE, code="CONNECTORS_OFF")
    scopes = ["read"]
    if allow_write and ctx.permissions & SCOPE_PERMS["write"]:
        scopes.append("write")
    now = utcnow()
    db.execute(delete(OAuthCode).where(OAuthCode.expires_at < now))  # tidy up old codes
    raw = CODE_PREFIX + secrets.token_urlsafe(32)
    c.last_used_at = now
    db.add(OAuthCode(organization_id=ctx.organization_id, application_id=ctx.application_id, code_hash=_hash(raw),
                     client_id=c.client_id, user_id=user.id, redirect_uri=redirect_uri, code_challenge=code_challenge,
                     scopes=scopes, expires_at=now + CODE_TTL, created_at=now))
    db.flush()
    return _redirect(redirect_uri, {"code": raw, "state": state})


# ------------------------------------------------------------------ the token endpoint

def _pkce_ok(verifier: str | None, challenge: str) -> bool:
    if not verifier or not 43 <= len(verifier) <= 128:
        return False
    digest = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return secrets.compare_digest(digest, challenge)


def _issue(g: ConnectorGrant) -> dict:
    access = ACCESS_PREFIX + secrets.token_urlsafe(32)
    refresh = REFRESH_PREFIX + secrets.token_urlsafe(40)
    now = utcnow()
    g.access_hash, g.access_expires_at = _hash(access), now + ACCESS_TTL
    g.refresh_hash, g.refresh_expires_at = _hash(refresh), now + REFRESH_TTL
    return {"access_token": access, "token_type": "Bearer", "expires_in": int(ACCESS_TTL.total_seconds()),
            "refresh_token": refresh, "scope": _scope_str(g.scopes)}


def exchange_code(db: Session, *, client_id: str | None, code: str | None, redirect_uri: str | None,
                  code_verifier: str | None) -> dict:
    c = _client(db, client_id)
    if c is None:
        raise OAuthError("invalid_client", "Unknown client_id", 401)
    row = db.scalar(select(OAuthCode).where(OAuthCode.code_hash == _hash(code or ""))) if code else None
    now = utcnow()
    if row is None or row.client_id != c.client_id or row.used_at is not None or row.expires_at < now:
        raise OAuthError("invalid_grant", "The authorization code is invalid, used or expired")
    # One use only, even when the rest fails; the conditional update makes two requests at once fail too.
    claimed = db.execute(update(OAuthCode).where(OAuthCode.id == row.id, OAuthCode.used_at.is_(None))
                         .values(used_at=now)).rowcount
    if claimed != 1:
        raise OAuthError("invalid_grant", "The authorization code is invalid, used or expired")
    if redirect_uri != row.redirect_uri:
        raise OAuthError("invalid_grant", "redirect_uri does not match the authorization request")
    if not _pkce_ok(code_verifier, row.code_challenge):
        raise OAuthError("invalid_grant", "PKCE verification failed")
    user = db.get(User, row.user_id)
    if user is None or user.deleted_at is not None or not user.is_active:
        raise OAuthError("invalid_grant", "The account is no longer active")
    # A new approval replaces this person's earlier connection of the same client to the same workspace.
    db.execute(update(ConnectorGrant).where(
        ConnectorGrant.application_id == row.application_id, ConnectorGrant.user_id == row.user_id,
        ConnectorGrant.client_id == c.client_id, ConnectorGrant.revoked_at.is_(None)).values(revoked_at=now))
    g = ConnectorGrant(organization_id=row.organization_id, application_id=row.application_id, user_id=row.user_id,
                       client_id=c.client_id, client_name=c.client_name, scopes=list(row.scopes or ["read"]),
                       access_hash="", access_expires_at=now, refresh_hash="", refresh_expires_at=now)
    out = _issue(g)
    db.add(g)
    c.last_used_at = now
    db.flush()
    audit_service.record(db, "connector.connected", actor_user_id=row.user_id, organization_id=row.organization_id,
                         application_id=row.application_id, target_type="connector_grant", target_id=g.id,
                         summary=f"Connected {c.client_name} ({', '.join(g.scopes)})"[:255],
                         meta={"client_id": c.client_id, "scopes": g.scopes})
    return out


def refresh(db: Session, *, client_id: str | None, refresh_token: str | None) -> dict:
    h = _hash(refresh_token or "")
    g = db.scalar(select(ConnectorGrant).where(ConnectorGrant.refresh_hash == h)) if refresh_token else None
    if g is None and refresh_token:
        old = db.scalar(select(ConnectorGrant).where(ConnectorGrant.prev_refresh_hash == h))
        if old is not None and old.revoked_at is None and \
                (old.rotated_at is None or old.rotated_at < utcnow() - REUSE_GRACE):
            # The token was already swapped, so two parties hold copies: one of them is not the client.
            _end(db, old, None, f"{old.client_name} disconnected: an old sign-in token was used again")
    if g is None or g.revoked_at is not None or g.refresh_expires_at < utcnow() or \
            (client_id and client_id != g.client_id):
        raise OAuthError("invalid_grant", "The refresh token is invalid, revoked or expired")
    user = db.get(User, g.user_id)
    if user is None or user.deleted_at is not None or not user.is_active:
        raise OAuthError("invalid_grant", "The account is no longer active")
    # Swap only if this token is still the current one, in one statement: of two refreshes with the same token at
    # the same moment exactly one wins, and the loser keeps an old token that reuse detection then recognises.
    access = ACCESS_PREFIX + secrets.token_urlsafe(32)
    new_refresh = REFRESH_PREFIX + secrets.token_urlsafe(40)
    now = utcnow()
    swapped = db.execute(update(ConnectorGrant).where(
        ConnectorGrant.id == g.id, ConnectorGrant.refresh_hash == h, ConnectorGrant.revoked_at.is_(None)).values(
        access_hash=_hash(access), access_expires_at=now + ACCESS_TTL, refresh_hash=_hash(new_refresh),
        refresh_expires_at=now + REFRESH_TTL, prev_refresh_hash=h, rotated_at=now)).rowcount
    if swapped != 1:
        raise OAuthError("invalid_grant", "The refresh token is invalid, revoked or expired")
    return {"access_token": access, "token_type": "Bearer", "expires_in": int(ACCESS_TTL.total_seconds()),
            "refresh_token": new_refresh, "scope": _scope_str(g.scopes)}


def revoke_token(db: Session, token: str | None) -> None:
    """RFC 7009: revoking either token ends the whole connection. Unknown tokens are not an error."""
    if not token:
        return
    h = _hash(token)
    g = db.scalar(select(ConnectorGrant).where((ConnectorGrant.access_hash == h) | (ConnectorGrant.refresh_hash == h)))
    if g is not None and g.revoked_at is None:
        _end(db, g, g.user_id, f"{g.client_name} disconnected itself")


# ------------------------------------------------------------------ MCP requests

@dataclass(frozen=True)
class ConnectorContext(AppContext):
    """The person's own context in the application, narrowed to what the connection allows."""

    grant_id: str = ""
    client_name: str = ""
    scopes: frozenset[str] = field(default_factory=frozenset)

    def require(self, perm: Perm) -> None:
        if perm not in self.permissions and perm in SCOPE_PERMS["write"] and "write" not in self.scopes:
            raise Forbidden("This connection is read-only. Reconnect Lead Orbit in Claude and turn on "
                            "\"Allow changes\" to make changes.", code="INSUFFICIENT_SCOPE",
                            details={"required": perm.value})
        super().require(perm)


def authenticate(db: Session, raw: str) -> ConnectorContext:
    raw = (raw or "").strip()
    if not raw.startswith(ACCESS_PREFIX) or len(raw) > 200:
        raise Unauthorized("Invalid access token", code="INVALID_TOKEN")
    g = db.scalar(select(ConnectorGrant).where(ConnectorGrant.access_hash == _hash(raw)))
    now = utcnow()
    if g is None or g.revoked_at is not None:
        raise Unauthorized("Invalid access token", code="INVALID_TOKEN")
    if g.access_expires_at < now:
        raise Unauthorized("Access token expired", code="TOKEN_EXPIRED")
    user = db.get(User, g.user_id)
    if user is None or user.deleted_at is not None or not user.is_active:
        raise Unauthorized("The account is no longer active", code="INVALID_TOKEN")
    try:
        ctx = resolve_app_context(db, user, g.application_id)
    except NotFound as exc:  # removed from the workspace, or the workspace was deleted
        raise Unauthorized("You no longer have access to this workspace", code="INVALID_TOKEN") from exc
    if ctx.support:
        raise Unauthorized("Invalid access token", code="INVALID_TOKEN")
    scopes = frozenset(g.scopes or [])
    allowed = frozenset().union(*(SCOPE_PERMS[s] for s in scopes if s in SCOPE_PERMS))
    if g.last_used_at is None or g.last_used_at < now - _LAST_USED_EVERY:
        db.execute(update(ConnectorGrant).where(ConnectorGrant.id == g.id).values(last_used_at=now))
        db.commit()
    base = replace(ctx, permissions=ctx.permissions & allowed)
    return ConnectorContext(**{f: getattr(base, f) for f in base.__dataclass_fields__},
                            grant_id=g.id, client_name=g.client_name, scopes=scopes)


# ------------------------------------------------------------------ the person's connections (settings)

def _grant_out(g: ConnectorGrant, user: User | None) -> dict:
    return {"id": g.id, "client_name": g.client_name, "scopes": list(g.scopes or []),
            "user": {"id": user.id, "name": user.full_name or user.email, "email": user.email} if user else None,
            "created_at": g.created_at, "last_used_at": g.last_used_at}


def list_connections(db: Session, ctx: AppContext) -> list[dict]:
    """Active connections in this application: your own, or everyone's for people who manage settings."""
    q = select(ConnectorGrant).where(ConnectorGrant.application_id == ctx.application_id,
                                     ConnectorGrant.revoked_at.is_(None),
                                     ConnectorGrant.refresh_expires_at > utcnow())
    if Perm.SETTINGS_WRITE not in ctx.permissions:
        q = q.where(ConnectorGrant.user_id == ctx.user.id)
    rows = list(db.scalars(q.order_by(ConnectorGrant.created_at.desc())))
    users = {u.id: u for u in db.scalars(select(User).where(User.id.in_({g.user_id for g in rows})))} if rows else {}
    return [_grant_out(g, users.get(g.user_id)) for g in rows]


def _end(db: Session, g: ConnectorGrant, actor_id: str | None, summary: str) -> None:
    g.revoked_at = utcnow()
    audit_service.record(db, "connector.disconnected", actor_user_id=actor_id, organization_id=g.organization_id,
                         application_id=g.application_id, target_type="connector_grant", target_id=g.id,
                         summary=summary[:255], meta={"client_id": g.client_id})


_REVOKE_REASONS = {"password_reset": "the password was reset", "password_changed": "the password was changed",
                   "mfa_enabled": "two-step sign-in was turned on",
                   "google_link_unverified": "the account was claimed with Google sign-in"}


def revoke_user_grants(db: Session, user_id: str, reason: str) -> None:
    """Sign every connected app out of this account (password reset or change, sign out everywhere)."""
    for g in db.scalars(select(ConnectorGrant).where(ConnectorGrant.user_id == user_id,
                                                     ConnectorGrant.revoked_at.is_(None))):
        _end(db, g, user_id, f"{g.client_name} disconnected: {_REVOKE_REASONS.get(reason, 'signed out everywhere')}")


def disconnect(db: Session, ctx: AppContext, grant_id: str) -> None:
    g = db.get(ConnectorGrant, grant_id) if grant_id else None
    if g is None or g.application_id != ctx.application_id or g.revoked_at is not None:
        raise NotFound("Connection not found")
    if g.user_id != ctx.user.id:
        ctx.require(Perm.SETTINGS_WRITE)
    _end(db, g, ctx.user.id, f"Disconnected {g.client_name}")


# ------------------------------------------------------------------ housekeeping

def purge_old_records(db: Session) -> dict:
    """Data retention (scheduled): expired codes, connections ended or expired over 30 days ago, and registered
    clients that no connection uses and that were never used, or not for 90 days."""
    now = utcnow()
    codes = db.execute(delete(OAuthCode).where(OAuthCode.expires_at < now)).rowcount
    cutoff = now - timedelta(days=30)
    grants = db.execute(delete(ConnectorGrant).where(
        (ConnectorGrant.revoked_at < cutoff) | (ConnectorGrant.refresh_expires_at < cutoff))).rowcount
    in_use = select(ConnectorGrant.client_id).distinct()
    signing_in = select(OAuthCode.client_id).distinct()  # codes left after the purge above are still valid
    clients = db.execute(delete(OAuthClient).where(
        OAuthClient.client_id.not_in(in_use), OAuthClient.client_id.not_in(signing_in),
        OAuthClient.created_at < now - timedelta(days=7),
        OAuthClient.last_used_at.is_(None) | (OAuthClient.last_used_at < now - timedelta(days=90)))).rowcount
    return {"codes": codes, "grants": grants, "clients": clients}
