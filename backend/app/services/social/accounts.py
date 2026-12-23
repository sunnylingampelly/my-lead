"""Connecting a Facebook Page (and the Instagram professional account linked to it) for Messenger and Instagram DMs.

* Facebook Login with a signed state, a single-use nonce row and a browser cookie (as for Google, WhatsApp and lead
  ads). The Pages the person manages wait, encrypted, for a few minutes while they choose one (a "pending" row).
* The chosen Page is subscribed to Meta's message events; its token is kept encrypted. One Page belongs to one
  application (Meta's webhook is routed by Page / Instagram account id).
* A test Page (before Meta approves the app, and in tests) never calls Meta; people's messages can be simulated."""
import hashlib
import hmac
import json
import secrets
import time
import uuid
from datetime import timedelta

import httpx
import jwt
from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.crypto import decrypt_str, encrypt_str
from app.core.errors import NotFound, ValidationFailed
from app.core.logging import get_logger
from app.core.permissions import Perm
from app.models import User, UserSession
from app.models.calendar import CalendarOAuthState
from app.models.social import SocialAccount
from app.providers import meta_leads
from app.providers import meta_social as meta
from app.providers.whatsapp.client import MetaError
from app.services import audit_service
from app.services.agency import oauth_hop
from app.utils.time import utcnow

log = get_logger(__name__)
STATE_TYPE = "meta_social"
STATE_TTL = 900
PENDING_TTL = timedelta(minutes=15)
BROWSER_COOKIE = "lo_meta_social"
AUTH_ERRORS = {"190", "102", "10", "200"}


def configured() -> bool:
    return settings.social_dms_live


def redirect_uri() -> str:
    return f"{settings.BACKEND_PUBLIC_URL.rstrip('/')}{settings.API_V1_PREFIX}/integrations/meta-social/callback"


def cookie_path() -> str:
    return f"{settings.API_V1_PREFIX}/integrations/meta-social"


def _hash(v: str) -> str:
    return hashlib.sha256(v.encode()).hexdigest()


def account_out(a: SocialAccount) -> dict:
    return {"id": a.id, "status": a.status, "page_id": a.page_id, "page_name": a.page_name,
            "ig_user_id": a.ig_user_id, "ig_username": a.ig_username, "simulated": a.simulated,
            "messenger_enabled": a.messenger_enabled, "instagram_enabled": a.instagram_enabled,
            "last_error": a.last_error, "last_message_at": a.last_message_at, "created_at": a.created_at}


def _pending_row(db: Session, application_id: str) -> SocialAccount | None:
    return db.scalar(select(SocialAccount).where(SocialAccount.application_id == application_id,
                                                 SocialAccount.status == "pending").limit(1))


def _pending(p: SocialAccount | None) -> list[dict]:
    if not p or not p.pending_pages_encrypted or not p.pending_expires_at or p.pending_expires_at < utcnow():
        return []
    try:
        return json.loads(decrypt_str(p.pending_pages_encrypted))
    except Exception:  # noqa: BLE001
        return []


def overview(db: Session, ctx) -> dict:
    ctx.require(Perm.SOCIAL_READ)
    rows = list(db.scalars(select(SocialAccount).where(SocialAccount.application_id == ctx.application_id,
                                                       SocialAccount.status != "pending")
                           .order_by(SocialAccount.created_at)))
    shown = [a for a in rows if a.status != "disconnected"]
    return {"live": configured(), "accounts": [account_out(a) for a in shown],
            "choosing_page": bool(_pending(_pending_row(db, ctx.application_id))),
            "webhook_url": f"{settings.BACKEND_PUBLIC_URL.rstrip('/')}{settings.API_V1_PREFIX}/public/meta/webhook"}


def get_account(db: Session, ctx, account_id: str) -> SocialAccount:
    a = db.get(SocialAccount, account_id) if account_id else None
    if a is None or a.application_id != ctx.application_id or a.status == "pending":
        raise NotFound("Account not found")
    return a


def _audit(db: Session, ctx, action: str, a: SocialAccount, summary: str) -> None:
    audit_service.record(db, action, actor_user_id=ctx.user.id if ctx.user else None,
                         organization_id=ctx.organization_id, application_id=ctx.application_id,
                         target_type="social_account", target_id=a.id, summary=summary[:255])


# ------------------------------------------------------------------ Facebook Login


def enabled() -> bool:
    return bool(settings.SOCIAL_DMS_ENABLED)


def require_enabled() -> None:
    if not enabled():
        raise ValidationFailed("Messenger & Instagram messages are coming soon.", code="SOCIAL_DMS_COMING_SOON")


def start(db: Session, ctx, session_id: str | None, agency_host: str | None = None) -> tuple[str, str]:
    require_enabled()
    ctx.require(Perm.SETTINGS_WRITE)
    if not configured():
        raise ValidationFailed("Facebook isn't set up on this server yet. Use a test Page for now.",
                               code="META_NOT_CONFIGURED")
    sess = db.get(UserSession, session_id) if session_id else None
    if sess is None or sess.user_id != ctx.user.id:
        raise ValidationFailed("Sign in again to connect Facebook.", code="SESSION_REQUIRED")
    now = utcnow()
    db.execute(delete(CalendarOAuthState).where(CalendarOAuthState.expires_at < now))
    browser = secrets.token_urlsafe(32)
    row = CalendarOAuthState(user_id=ctx.user.id, session_family_id=sess.family_id, browser_hash=_hash(browser),
                             code_verifier_encrypted=encrypt_str(secrets.token_urlsafe(16)), created_at=now,
                             expires_at=now + timedelta(seconds=STATE_TTL))
    db.add(row)
    db.flush()
    state = jwt.encode({"typ": STATE_TYPE, "uid": ctx.user.id, "fam": sess.family_id, "n": row.id,
                        "app": ctx.application_id, "exp": int(time.time()) + STATE_TTL,
                        **oauth_hop.state_claims(agency_host)},
                       settings.SECRET_KEY, algorithm="HS256")
    return meta.login_url(redirect_uri(), state), browser


def _back(app_id: str | None, result: str) -> str:
    base = oauth_hop.frontend_base()
    return f"{base}/apps/{app_id}/chat/social?social={result}" if app_id else f"{base}/?social={result}"


def callback(db: Session, *, code: str | None, state: str | None, error: str | None,
             browser_secret: str | None) -> str:
    from app.services.tenancy import resolve_app_context

    try:
        st = jwt.decode(state or "", settings.SECRET_KEY, algorithms=["HS256"])
        if st.get("typ") != STATE_TYPE or not st.get("n") or not st.get("app"):
            raise jwt.InvalidTokenError("wrong type")
    except jwt.PyJWTError:
        return _back(None, "invalid_state")
    app_id = st["app"]
    row = db.get(CalendarOAuthState, st["n"])
    if row is None:
        return _back(app_id, "invalid_state")
    # Only the browser that started the sign-in uses up the one-time state, so a leaked link can't cancel it.
    if not browser_secret or not hmac.compare_digest(row.browser_hash, _hash(browser_secret)):
        return _back(app_id, "invalid_state")
    db.delete(row)
    db.commit()
    now = utcnow()
    if row.expires_at < now or row.user_id != st.get("uid") or row.session_family_id != st.get("fam"):
        return _back(app_id, "invalid_state")
    live = db.scalar(select(UserSession.id).where(
        UserSession.user_id == row.user_id, UserSession.family_id == row.session_family_id,
        UserSession.revoked_at.is_(None), UserSession.expires_at > now).limit(1))
    user = db.get(User, row.user_id)
    if live is None or user is None or not user.is_active:
        return _back(app_id, "invalid_state")
    try:
        ctx = resolve_app_context(db, user, app_id)
        ctx.require(Perm.SETTINGS_WRITE)
    except Exception:  # noqa: BLE001 - lost access since starting: refuse
        return _back(app_id, "invalid_state")
    if error or not code:
        return _back(app_id, "cancelled")
    try:
        token = meta_leads.exchange_code(code[:2000], redirect_uri())
        pages = meta.managed_pages(token)
    except (MetaError, httpx.HTTPError, KeyError, ValueError) as exc:
        log.warning("meta_social_login_failed", error=type(exc).__name__, code=getattr(exc, "code", None))
        return _back(app_id, "error")
    if not pages:
        return _back(app_id, "no_pages")
    p = _pending_row(db, app_id)
    if p is None:
        p = SocialAccount(organization_id=ctx.organization_id, application_id=app_id, status="pending",
                          simulated=False)
        db.add(p)
    p.pending_pages_encrypted = encrypt_str(json.dumps(pages))
    p.pending_expires_at = now + PENDING_TTL
    p.connected_by_id = user.id
    db.commit()
    if len(pages) == 1:
        try:
            choose_page(db, ctx, pages[0]["id"])
            db.commit()
            return _back(app_id, "connected")
        except ValidationFailed as exc:
            db.rollback()
            return _back(app_id, "in_use" if exc.code == "PAGE_IN_USE" else "error")
    return _back(app_id, "choose_page")


def in_use_elsewhere(db: Session, page_id: str, application_id: str) -> bool:
    return bool(db.scalar(select(SocialAccount.id).where(SocialAccount.page_id == page_id,
                                                         SocialAccount.status.in_(("connected", "error")),
                                                         SocialAccount.application_id != application_id)))


def pending_pages(db: Session, ctx) -> list[dict]:
    """The Pages to choose from after Facebook Login (names, ids and Instagram handles, never tokens)."""
    ctx.require(Perm.SETTINGS_WRITE)
    return [{"id": x["id"], "name": x["name"], "ig_username": x.get("ig_username"),
             "in_use": in_use_elsewhere(db, x["id"], ctx.application_id)}
            for x in _pending(_pending_row(db, ctx.application_id))]


def choose_page(db: Session, ctx, page_id: str) -> SocialAccount:
    require_enabled()
    ctx.require(Perm.SETTINGS_WRITE)
    p = _pending_row(db, ctx.application_id)
    chosen = next((x for x in _pending(p) if x["id"] == str(page_id)), None)
    if p is None or chosen is None:
        raise ValidationFailed("Sign in with Facebook again and choose the Page.", code="CHOOSE_AGAIN")
    if in_use_elsewhere(db, chosen["id"], ctx.application_id):
        raise ValidationFailed("This Page's messages already go to another Lead Orbit workspace. Disconnect it there "
                               "first.", code="PAGE_IN_USE")
    try:
        meta.MetaSocial(chosen["id"], chosen["access_token"]).subscribe()
    except (MetaError, httpx.HTTPError) as exc:
        raise ValidationFailed(f"Facebook didn't let Lead Orbit receive this Page's messages: {exc}",
                               code="SUBSCRIBE_FAILED") from exc
    # Reconnecting a Page this application had before keeps its conversations.
    a = db.scalar(select(SocialAccount).where(SocialAccount.application_id == ctx.application_id,
                                              SocialAccount.page_id == chosen["id"],
                                              SocialAccount.status != "pending").limit(1))
    if a is None:
        a = p
    else:
        db.delete(p)
    a.page_id, a.page_name = chosen["id"], str(chosen["name"])[:200]
    a.page_token_encrypted = encrypt_str(chosen["access_token"])
    a.ig_user_id = chosen.get("ig_user_id")
    a.ig_username = (chosen.get("ig_username") or None) and str(chosen["ig_username"])[:100]
    if a.ig_user_id:
        # An Instagram account is linked to one Page at a time: a connection that still lists it is out of date.
        db.execute(update(SocialAccount).where(SocialAccount.ig_user_id == a.ig_user_id, SocialAccount.id != a.id)
                   .values(ig_user_id=None, ig_username=None).execution_options(synchronize_session=False))
    a.simulated, a.status, a.last_error = False, "connected", None
    a.pending_pages_encrypted, a.pending_expires_at = None, None
    a.connected_by_id = ctx.user.id if ctx.user else a.connected_by_id
    db.flush()
    _audit(db, ctx, "social.page_connected", a, f"Connected Facebook Page {a.page_name} for Messenger and Instagram")
    return a


def connect_test(db: Session, ctx) -> SocialAccount:
    """A test Page with a test Instagram account that never reach Meta."""
    require_enabled()
    ctx.require(Perm.SETTINGS_WRITE)
    if configured():
        raise ValidationFailed("This server uses real Facebook Pages; connect yours with Facebook instead.",
                               code="LIVE_MODE")
    a = db.scalar(select(SocialAccount).where(SocialAccount.application_id == ctx.application_id,
                                              SocialAccount.simulated.is_(True)).limit(1))
    if a is None:
        suffix = uuid.uuid4().hex[:12]
        a = SocialAccount(organization_id=ctx.organization_id, application_id=ctx.application_id,
                          page_id=f"sim-page-{suffix}", ig_user_id=f"sim-ig-{suffix}", simulated=True)
        db.add(a)
    a.page_name, a.ig_username, a.status, a.last_error = "Test Page", "test.business", "connected", None
    a.connected_by_id = ctx.user.id if ctx.user else None
    db.flush()
    _audit(db, ctx, "social.page_connected", a, "Connected a test Page for Messenger and Instagram")
    return a


def disconnect(db: Session, ctx, account_id: str) -> None:
    ctx.require(Perm.SETTINGS_WRITE)
    a = get_account(db, ctx, account_id)
    if a.status == "disconnected":
        raise NotFound("Account not found")
    try:
        meta.for_account(a).unsubscribe()
    except (MetaError, httpx.HTTPError):
        pass  # best effort: the token may already be revoked
    a.status, a.page_token_encrypted = "disconnected", None
    _audit(db, ctx, "social.page_disconnected", a, f"Disconnected Facebook Page {a.page_name}")


def set_channels(db: Session, ctx, account_id: str, messenger: bool | None, instagram: bool | None) -> SocialAccount:
    require_enabled()
    ctx.require(Perm.SETTINGS_WRITE)
    a = get_account(db, ctx, account_id)
    if messenger is not None:
        a.messenger_enabled = messenger
    if instagram is not None:
        a.instagram_enabled = instagram
    return a


def fail(a: SocialAccount, exc: Exception) -> None:
    a.last_error = f"Facebook: {exc}"[:500]
    if str(getattr(exc, "code", "") or "") in AUTH_ERRORS:
        a.status = "error"  # the token was revoked or a permission lost: reconnect needed
