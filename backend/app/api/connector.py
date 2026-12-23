"""The Claude connector over HTTP: OAuth discovery metadata, the MCP endpoint, the OAuth endpoints Claude calls
(register, token, revoke), and the signed-in endpoints behind the app's consent page and connections list.

Paths (production serves them on the app's own host, e.g. https://leadorbit.si):
- POST /mcp                                     the MCP server (Bearer: a connector access token or an API key)
- GET  /.well-known/oauth-protected-resource    RFC 9728: which authorization server protects /mcp
- GET  /.well-known/oauth-authorization-server  RFC 8414: the OAuth endpoints
- POST /api/v1/oauth/register | token | revoke  for the client, no sign-in
- GET  /api/v1/oauth/authorize-info, POST /api/v1/oauth/authorize   the consent page (signed in)
- GET/DELETE /api/v1/apps/{app_id}/connector/connections            connected apps in Settings
- PUT /api/v1/apps/{app_id}/connector/settings                       an admin turns AI connectors on or off
"""
import json
from typing import Annotated, Any
from urllib.parse import parse_qsl, urlsplit

from fastapi import APIRouter, Depends, Query, Request, Response, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app.api.deps import DB, AppCtx, CurrentUser
from app.core.config import settings
from app.core.errors import AppError, Unauthorized
from app.core.logging import get_logger
from app.core.permissions import Perm
from app.core.rate_limit import hit_key, rate_limit
from app.services.connector import mcp, oauth
from app.services.developers import api_keys

log = get_logger(__name__)
MAX_BODY = 1_000_000

root = APIRouter(tags=["Claude connector"], include_in_schema=False)  # mounted at /
public = APIRouter(prefix="/oauth", tags=["Claude connector"])  # under /api/v1, no sign-in
router = APIRouter(tags=["Claude connector"])  # under /api/v1, signed in


def _base() -> str:
    return settings.BACKEND_PUBLIC_URL.rstrip("/")


def resource_url() -> str:
    return f"{_base()}/mcp"


def _host(url: str | None) -> str:
    try:
        return (urlsplit(url or "").hostname or "").lower()
    except ValueError:
        return ""


def own_hosts() -> set[str]:
    """The names this server answers to, from settings only: the request's Host header is chosen by the caller (a DNS
    rebinding page sends its own), so it is never trusted here."""
    hosts = {_host(settings.BACKEND_PUBLIC_URL), _host(settings.FRONTEND_URL)}
    return {h for h in hosts | {h.lower() for h in settings.CONNECTOR_EXTRA_HOSTS} if h}


def origin_allowed(request: Request) -> bool:
    """MCP over HTTP: check the Origin header (DNS rebinding). Server-to-server clients send none. A browser may
    call from this app, a trusted client's site (claude.ai) or a developer's own computer (MCP Inspector)."""
    origin = request.headers.get("origin")
    if not origin:
        return True
    host = _host(origin)
    trusted = own_hosts() | {h.lower() for h in settings.CONNECTOR_REDIRECT_HOSTS} | oauth.LOOPBACK_HOSTS
    return bool(host) and host in trusted


def resource_metadata_url() -> str:
    return f"{_base()}/.well-known/oauth-protected-resource"


def authorization_server_metadata() -> dict:
    api = f"{_base()}{settings.API_V1_PREFIX}/oauth"
    return {
        "issuer": _base(),
        "authorization_endpoint": f"{settings.FRONTEND_URL.rstrip('/')}/oauth/authorize",
        "token_endpoint": f"{api}/token",
        "registration_endpoint": f"{api}/register",
        "revocation_endpoint": f"{api}/revoke",
        "response_types_supported": ["code"],
        "grant_types_supported": ["authorization_code", "refresh_token"],
        "code_challenge_methods_supported": ["S256"],
        "token_endpoint_auth_methods_supported": ["none"],
        "revocation_endpoint_auth_methods_supported": ["none"],
        "scopes_supported": ["read", "write"],
    }


# ------------------------------------------------------------------ discovery

@root.get("/.well-known/oauth-protected-resource")
@root.get("/.well-known/oauth-protected-resource/mcp")
def protected_resource():
    return {"resource": resource_url(), "authorization_servers": [_base()], "scopes_supported": ["read", "write"],
            "bearer_methods_supported": ["header"], "resource_name": "Lead Orbit"}


@root.get("/.well-known/oauth-authorization-server")
@root.get("/.well-known/oauth-authorization-server/mcp")
def authorization_server():
    return authorization_server_metadata()


# ------------------------------------------------------------------ the MCP endpoint

def _unauthorized(message: str, error: str = "invalid_token") -> JSONResponse:
    challenge = f'Bearer realm="Lead Orbit", resource_metadata="{resource_metadata_url()}"'
    if error:
        challenge += f', error="{error}", error_description="{message}"'
    return JSONResponse({"jsonrpc": "2.0", "id": None, "error": {"code": -32001, "message": message}},
                        status_code=401, headers={"WWW-Authenticate": challenge})


def _mcp_context(db, request: Request):
    header = request.headers.get("authorization") or ""
    scheme, _, raw = header.partition(" ")
    raw = raw.strip()
    if scheme.lower() != "bearer" or not raw:
        return None, _unauthorized("Sign in to Lead Orbit to use this connector", error="")
    try:
        if raw.startswith(api_keys.KEY_PREFIX):
            ctx = api_keys.authenticate(db, raw)
            hit_key(f"apikey:{ctx.api_key_id}", settings.PUBLIC_API_RATE_LIMIT_PER_MINUTE, 60)
        else:
            ctx = oauth.authenticate(db, raw)
            hit_key(f"connector:{ctx.grant_id}", settings.PUBLIC_API_RATE_LIMIT_PER_MINUTE, 60)
    except Unauthorized as exc:
        return None, _unauthorized(exc.message)
    return ctx, None


def _too_large(request: Request, limit: int) -> bool:
    try:
        return int(request.headers.get("content-length") or 0) > limit
    except ValueError:
        return True


@root.post("/mcp", dependencies=[Depends(rate_limit("mcp", 600))])
@root.post("/mcp/", dependencies=[Depends(rate_limit("mcp", 600))])
async def mcp_endpoint(request: Request, db: DB):
    if _too_large(request, MAX_BODY):
        return JSONResponse(mcp._error(None, -32600, "Request too large"), status_code=413)
    if not origin_allowed(request):
        return JSONResponse(mcp._error(None, -32600, "Origin not allowed"), status_code=403)
    version = request.headers.get("mcp-protocol-version")
    if version and version not in mcp.PROTOCOL_VERSIONS:
        return JSONResponse(mcp._error(None, -32600, f"Unsupported MCP-Protocol-Version: {version[:40]}. Supported: "
                                                     + ", ".join(mcp.PROTOCOL_VERSIONS)), status_code=400)
    ctx, denied = _mcp_context(db, request)
    if denied is not None:
        return denied
    if not oauth.connectors_enabled(db, ctx.application_id):
        return JSONResponse(mcp._error(None, -32001, oauth.CONNECTORS_OFF_MESSAGE), status_code=403)
    body = await request.body()
    if len(body) > MAX_BODY:
        return JSONResponse(mcp._error(None, -32600, "Request too large"), status_code=413)
    try:
        msg: Any = json.loads(body or b"null")
    except (ValueError, RecursionError):
        return JSONResponse(mcp._error(None, -32700, "Parse error"), status_code=400)
    try:
        if isinstance(msg, list):  # a batch (older protocol versions): each call counts against the rate limit
            msg = msg[:20]
            key = f"apikey:{ctx.api_key_id}" if hasattr(ctx, "api_key_id") else f"connector:{ctx.grant_id}"
            for _ in msg[1:]:
                hit_key(key, settings.PUBLIC_API_RATE_LIMIT_PER_MINUTE, 60)
            out = [r for r in (mcp.handle(db, ctx, m) for m in msg) if r is not None]
            return JSONResponse(out) if out else Response(status_code=202)
        result = mcp.handle(db, ctx, msg)
    except AppError:
        raise
    except Exception:
        db.rollback()
        log.exception("mcp_request_failed")
        rid = msg.get("id") if isinstance(msg, dict) else None
        return JSONResponse(mcp._error(rid, -32603, "Internal error"), status_code=500)
    if result is None:
        return Response(status_code=202)
    return JSONResponse(result, headers={"Cache-Control": "no-store"})


@root.get("/mcp")
@root.delete("/mcp")
def mcp_other():
    """No server-sent event stream and no sessions: every request is a single POST."""
    return Response(status_code=405, headers={"Allow": "POST"})


# ------------------------------------------------------------------ OAuth endpoints for the client

async def _params(request: Request) -> dict:
    """The request's parameters, form encoded (the standard) or JSON."""
    if _too_large(request, 20_000):
        raise oauth.OAuthError("invalid_request", "Request too large")
    raw = await request.body()
    if len(raw) > 20_000:
        raise oauth.OAuthError("invalid_request", "Request too large")
    ctype = (request.headers.get("content-type") or "").split(";")[0].strip().lower()
    if ctype == "application/json":
        try:
            data = json.loads(raw or b"{}")
        except ValueError as exc:
            raise oauth.OAuthError("invalid_request", "Invalid JSON") from exc
        if not isinstance(data, dict):
            raise oauth.OAuthError("invalid_request", "Send a JSON object")
        return data
    return dict(parse_qsl(raw.decode("utf-8", "replace"), keep_blank_values=True))


def _oauth_error(exc: oauth.OAuthError) -> JSONResponse:
    return JSONResponse(exc.body(), status_code=exc.status_code, headers={"Cache-Control": "no-store"})


@public.post("/register", status_code=status.HTTP_201_CREATED,
             dependencies=[Depends(rate_limit("oauth_register", 20, 3600))])
async def register(request: Request, db: DB):
    try:
        if _too_large(request, 20_000):
            raise oauth.OAuthError("invalid_client_metadata", "Request too large")
        raw = await request.body()
        if len(raw) > 20_000:
            raise oauth.OAuthError("invalid_client_metadata", "Request too large")
        try:
            body = json.loads(raw or b"{}")
        except ValueError as exc:
            raise oauth.OAuthError("invalid_client_metadata", "Send the client metadata as JSON") from exc
        out = oauth.register_client(db, body)
    except oauth.OAuthError as exc:
        return _oauth_error(exc)
    db.commit()
    return JSONResponse(out, status_code=201, headers={"Cache-Control": "no-store"})


@public.post("/token", dependencies=[Depends(rate_limit("oauth_token", 60))])
async def token(request: Request, db: DB):
    try:
        p = await _params(request)
        oauth.check_resource(p.get("resource"), own_hosts())
        grant = p.get("grant_type")
        if grant == "authorization_code":
            out = oauth.exchange_code(db, client_id=p.get("client_id"), code=p.get("code"),
                                      redirect_uri=p.get("redirect_uri"), code_verifier=p.get("code_verifier"))
        elif grant == "refresh_token":
            out = oauth.refresh(db, client_id=p.get("client_id"), refresh_token=p.get("refresh_token"))
        else:
            raise oauth.OAuthError("unsupported_grant_type", "Use authorization_code or refresh_token")
    except oauth.OAuthError as exc:
        db.commit()  # a used code stays used even when the exchange fails
        return _oauth_error(exc)
    db.commit()
    return JSONResponse(out, headers={"Cache-Control": "no-store", "Pragma": "no-cache"})


@public.post("/revoke", dependencies=[Depends(rate_limit("oauth_revoke", 60))])
async def revoke(request: Request, db: DB):
    try:
        p = await _params(request)
    except oauth.OAuthError as exc:
        return _oauth_error(exc)
    oauth.revoke_token(db, p.get("token"))
    db.commit()
    return Response(status_code=200)


# ------------------------------------------------------------------ the consent page (signed in)

class AuthorizeIn(BaseModel):
    client_id: str = Field(max_length=64)
    redirect_uri: str = Field(max_length=2000)
    approve: bool
    application_id: str | None = Field(default=None, max_length=36)
    allow_write: bool = False
    code_challenge: str | None = Field(default=None, max_length=128)
    code_challenge_method: str | None = Field(default=None, max_length=10)
    state: str | None = Field(default=None, max_length=2000)
    resource: str | None = Field(default=None, max_length=2000)


@router.get("/oauth/authorize-info")
def authorize_info(user: CurrentUser, db: DB, client_id: Annotated[str, Query(max_length=64)],
                   redirect_uri: Annotated[str, Query(max_length=2000)]):
    return oauth.authorize_info(db, user, client_id, redirect_uri)


@router.post("/oauth/authorize")
def authorize(body: AuthorizeIn, user: CurrentUser, db: DB):
    """Approve or decline; returns the client's redirect URI (with a code, or with error=access_denied)."""
    if not body.approve:
        return {"redirect_to": oauth.deny(db, body.client_id, body.redirect_uri, body.state)}
    try:
        oauth.check_resource(body.resource, own_hosts())
    except oauth.OAuthError as exc:
        from app.core.errors import ValidationFailed

        raise ValidationFailed("This sign-in link is for a different server than Lead Orbit.",
                               code="OAUTH_INVALID_TARGET") from exc
    if not body.application_id:
        from app.core.errors import ValidationFailed

        raise ValidationFailed("Choose a workspace to connect", code="WORKSPACE_REQUIRED")
    url = oauth.approve(db, user, client_id=body.client_id, redirect_uri=body.redirect_uri,
                        code_challenge=body.code_challenge or "", code_challenge_method=body.code_challenge_method or "",
                        state=body.state, application_id=body.application_id, allow_write=body.allow_write)
    db.commit()
    return {"redirect_to": url}


# ------------------------------------------------------------------ connections (Settings)

@router.get("/apps/{app_id}/connector")
def connector_info(ctx: AppCtx, db: DB):
    """The URL to add in Claude, whether AI connectors are on, and this application's connected apps."""
    return {"mcp_url": resource_url(), "enabled": oauth.connectors_enabled(db, ctx.application_id),
            "can_manage": ctx.has(Perm.SETTINGS_WRITE), "connections": oauth.list_connections(db, ctx)}


class ConnectorSettingsIn(BaseModel):
    enabled: bool


@router.put("/apps/{app_id}/connector/settings")
def connector_settings(body: ConnectorSettingsIn, ctx: AppCtx, db: DB):
    """Turn AI connectors (Claude, Cursor, other MCP apps, API keys on /mcp) on or off for this application. Off
    blocks new connections and every request; existing connections work again when it is turned back on."""
    oauth.set_connectors_enabled(db, ctx, body.enabled)
    db.commit()
    return {"enabled": oauth.connectors_enabled(db, ctx.application_id)}


@router.delete("/apps/{app_id}/connector/connections/{grant_id}", status_code=status.HTTP_204_NO_CONTENT)
def disconnect(grant_id: str, ctx: AppCtx, db: DB):
    oauth.disconnect(db, ctx, grant_id)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
