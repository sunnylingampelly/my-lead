"""Connecting a business's WhatsApp number (one per application).

Live: Meta's Embedded Signup through Facebook Login for Business. `start()` returns Meta's sign-up URL with a signed,
single-use state (bound to this browser and sign-in, like the Google connections); Meta sends the browser back to
`callback()` with a code, which is exchanged for the business's access token. We then find the WhatsApp Business
Account they shared, take its first number, subscribe our app to its webhooks, register the number for the Cloud API
and store everything (the token encrypted).

Simulation (no Meta keys, or not live): `connect_simulated()` creates a test number that never reaches Meta, so every
WhatsApp feature can be tried and tested end to end."""
import hashlib
import hmac
import secrets
import time
from datetime import timedelta

import httpx
import jwt
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.crypto import encrypt_str
from app.core.errors import NotFound, ValidationFailed
from app.core.logging import get_logger
from app.core.permissions import Perm
from app.models import User, UserSession
from app.models.calendar import CalendarOAuthState
from app.models.whatsapp import WaAccount
from app.providers.whatsapp import client as meta
from app.services import audit_service
from app.services.agency import oauth_hop
from app.utils.time import utcnow

log = get_logger(__name__)
STATE_TYPE = "whatsapp_signup"
STATE_TTL = 900
BROWSER_COOKIE = "lo_wa_signup"


def require_enabled() -> None:
    if not settings.WHATSAPP_ENABLED:
        raise ValidationFailed("WhatsApp isn't switched on yet.", code="WHATSAPP_DISABLED")


def configured() -> bool:
    """The server has Meta's app keys, so real numbers can be connected."""
    return bool(settings.META_APP_ID and settings.META_APP_SECRET and settings.META_CONFIG_ID)


def redirect_uri() -> str:
    return f"{settings.BACKEND_PUBLIC_URL.rstrip('/')}{settings.API_V1_PREFIX}/integrations/whatsapp/callback"


def cookie_path() -> str:
    return f"{settings.API_V1_PREFIX}/integrations/whatsapp"


def get(db: Session, application_id: str) -> WaAccount | None:
    return db.scalar(select(WaAccount).where(WaAccount.application_id == application_id))


def connected(db: Session, ctx) -> WaAccount:
    a = get(db, ctx.application_id)
    if a is None or a.status != "connected":
        raise ValidationFailed("Connect a WhatsApp number first (WhatsApp > Setup).", code="WHATSAPP_NOT_CONNECTED")
    return a


def account_out(db: Session, a: WaAccount | None) -> dict:
    by = db.get(User, a.connected_by_id) if a and a.connected_by_id else None
    return {"enabled": settings.WHATSAPP_ENABLED, "configured": configured(), "live": settings.whatsapp_live,
            "connected": bool(a and a.status == "connected"),
            "account": None if a is None else {
                "id": a.id, "display_phone": a.display_phone, "verified_name": a.verified_name,
                "quality_rating": a.quality_rating, "messaging_limit": a.messaging_limit, "status": a.status,
                "simulated": a.simulated, "waba_id": a.waba_id, "connected_by": (by.full_name or by.email) if by else None,
                "connected_at": a.created_at, "last_error": a.last_error},
            "webhook_url": f"{settings.BACKEND_PUBLIC_URL.rstrip('/')}{settings.API_V1_PREFIX}/public/meta/webhook"}


def status(db: Session, ctx) -> dict:
    ctx.require(Perm.WHATSAPP_READ)
    return account_out(db, get(db, ctx.application_id))


def _hash(v: str) -> str:
    return hashlib.sha256(v.encode()).hexdigest()


def start(db: Session, ctx, session_id: str | None, agency_host: str | None = None) -> tuple[str, str]:
    """Meta's sign-up URL and the browser secret to set as a cookie. Started on an agency's own address, the
    flow finishes there (services/agency/oauth_hop.py)."""
    require_enabled()
    ctx.require(Perm.SETTINGS_WRITE)
    if not configured():
        raise ValidationFailed("Meta isn't set up on this server yet. Use a test number for now.",
                               code="META_NOT_CONFIGURED")
    sess = db.get(UserSession, session_id) if session_id else None
    if sess is None or sess.user_id != ctx.user.id:
        raise ValidationFailed("Sign in again to connect WhatsApp.", code="SESSION_REQUIRED")
    now = utcnow()
    db.execute(delete(CalendarOAuthState).where(CalendarOAuthState.expires_at < now))
    browser = secrets.token_urlsafe(32)
    row = CalendarOAuthState(user_id=ctx.user.id, session_family_id=sess.family_id, browser_hash=_hash(browser),
                             code_verifier_encrypted=encrypt_str(secrets.token_urlsafe(16)), created_at=now,
                             expires_at=now + timedelta(seconds=STATE_TTL))
    db.add(row)
    db.flush()
    state = jwt.encode({"typ": STATE_TYPE, "uid": ctx.user.id, "fam": sess.family_id, "n": row.id,
                        "app": ctx.application_id, "exp": int(time.time()) + STATE_TTL, **oauth_hop.state_claims(agency_host)},
                       settings.SECRET_KEY, algorithm="HS256")
    return meta.signup_url(redirect_uri(), state), browser


def _back(app_id: str | None, result: str) -> str:
    base = oauth_hop.frontend_base()
    return f"{base}/apps/{app_id}/whatsapp/setup?connect={result}" if app_id else f"{base}/?whatsapp={result}"


def callback(db: Session, *, code: str | None, state: str | None, error: str | None,
             browser_secret: str | None) -> str:
    """Finish the sign-up and return where to send the browser."""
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
    db.delete(row)
    db.commit()
    now = utcnow()
    if (row.expires_at < now or row.user_id != st.get("uid") or row.session_family_id != st.get("fam")
            or not browser_secret or not hmac.compare_digest(row.browser_hash, _hash(browser_secret))):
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
        token = meta.exchange_code(code[:2000], redirect_uri())
        wabas = meta.shared_waba_ids(token)
        if not wabas:
            return _back(app_id, "no_account")
        api = meta.MetaWhatsApp(token, wabas[0], "")
        numbers = api.phone_numbers()
        if not numbers:
            return _back(app_id, "no_number")
        n = numbers[0]
        if in_use_elsewhere(db, str(n["id"]), app_id):
            return _back(app_id, "in_use")
        api.phone_number_id = str(n["id"])
        api.subscribe_app()
        pin = f"{secrets.randbelow(10**6):06d}"  # two-step verification PIN; kept (encrypted) for moving the number
        api.register_number(pin)
    except (meta.MetaError, httpx.HTTPError, KeyError, ValueError) as exc:
        log.warning("whatsapp_signup_failed", error=type(exc).__name__, code=getattr(exc, "code", None))
        return _back(app_id, "error")
    a = _save(db, ctx, user, waba_id=wabas[0], number=n, token=token, simulated=False)
    a.pin_encrypted = encrypt_str(pin)
    db.commit()
    return _back(app_id, "connected")


def in_use_elsewhere(db: Session, phone_number_id: str, application_id: str) -> bool:
    """One WhatsApp number belongs to one application: Meta's webhook is routed by the number."""
    return bool(db.scalar(select(WaAccount.id).where(WaAccount.phone_number_id == phone_number_id,
                                                     WaAccount.status == "connected",
                                                     WaAccount.application_id != application_id)))


def _clear_test_period(db: Session, application_id: str) -> None:
    """Moving from a test number to a real one: test conversations, messages and broadcasts are removed so nothing
    from the simulation carries over."""
    from app.models.whatsapp import WaCampaign, WaConversation, WaMessage

    db.execute(delete(WaMessage).where(WaMessage.application_id == application_id))
    db.execute(delete(WaConversation).where(WaConversation.application_id == application_id))
    db.execute(delete(WaCampaign).where(WaCampaign.application_id == application_id))


def _save(db: Session, ctx, user: User, *, waba_id: str, number: dict, token: str | None, simulated: bool) -> WaAccount:
    a = get(db, ctx.application_id)
    if a is not None and a.simulated and not simulated:
        _clear_test_period(db, ctx.application_id)
    if a is None:
        a = WaAccount(organization_id=ctx.organization_id, application_id=ctx.application_id, waba_id=waba_id,
                      phone_number_id=str(number["id"]))
        db.add(a)
    a.waba_id, a.phone_number_id = waba_id, str(number["id"])
    a.display_phone = number.get("display_phone_number")
    a.verified_name = number.get("verified_name")
    a.quality_rating = number.get("quality_rating")
    a.messaging_limit = number.get("messaging_limit_tier")
    a.access_token_encrypted = encrypt_str(token) if token else None
    a.simulated, a.status, a.last_error, a.connected_by_id = simulated, "connected", None, user.id
    db.flush()
    audit_service.record(db, "whatsapp.connected", actor_user_id=user.id, organization_id=ctx.organization_id,
                         application_id=ctx.application_id, target_type="wa_account", target_id=a.id,
                         summary=f"Connected WhatsApp {a.display_phone or ''}".strip())
    return a


def connect_simulated(db: Session, ctx) -> WaAccount:
    """A test number that never reaches Meta: for trying everything before Meta approves the app."""
    require_enabled()
    ctx.require(Perm.SETTINGS_WRITE)
    if settings.whatsapp_live:
        raise ValidationFailed("This server sends real WhatsApp messages; connect your number with Meta instead.",
                               code="LIVE_MODE")
    a = get(db, ctx.application_id)
    if a is not None and a.status == "connected" and not a.simulated:
        raise ValidationFailed("A real WhatsApp number is connected. Disconnect it first.", code="REAL_NUMBER")
    sim = meta.SimulatedWhatsApp(f"sim-waba-{ctx.application_id}", f"sim-phone-{ctx.application_id}")
    return _save(db, ctx, ctx.user, waba_id=sim.waba_id, number=sim.phone_numbers()[0], token=None, simulated=True)


def disconnect(db: Session, ctx) -> None:
    require_enabled()
    ctx.require(Perm.SETTINGS_WRITE)
    a = get(db, ctx.application_id)
    if a is None:
        raise NotFound("No WhatsApp number is connected")
    a.status, a.access_token_encrypted = "disconnected", None
    audit_service.record(db, "whatsapp.disconnected", actor_user_id=ctx.user.id, organization_id=ctx.organization_id,
                         application_id=ctx.application_id, target_type="wa_account", target_id=a.id,
                         summary="Disconnected WhatsApp")
