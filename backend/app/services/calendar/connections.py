"""Each host's calendar connection (Google Calendar or Outlook / Microsoft 365, one per person): connect (OAuth 2.0
authorization code flow with PKCE), settings, disconnect, access tokens, and what happens when the provider stops
honouring the grant.

Connect is protected three ways:
* the `state` is a JWT signed with SECRET_KEY naming the user, their login session family and a single-use nonce
  (a `calendar_oauth_states` row, deleted on first use, 10 minutes to live);
* the browser that started the flow gets an httpOnly cookie whose hash is stored with the nonce, so a consent link
  forwarded to someone else (or a callback replayed in another browser) is refused, and the login session must
  still be active;
* PKCE (S256): the code verifier never leaves the server (encrypted in the nonce row), so an intercepted code is
  useless.

Tokens are encrypted at rest (core/crypto.py). When a refresh answers `invalid_grant` (the person revoked access
in their Google account, changed their password, or the grant expired) the connection is marked "revoked", its
tokens are dropped and the host gets one notification asking them to reconnect."""
import hashlib
import hmac
import secrets
import time
from collections.abc import Callable
from datetime import timedelta

import jwt
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.crypto import decrypt_str, encrypt_str
from app.core.errors import NotFound, ValidationFailed
from app.core.logging import get_logger
from app.models import User, UserSession
from app.models.calendar import CalendarBusyCache, CalendarConnection, CalendarOAuthState
from app.services.agency import oauth_hop
from app.services.calendar import google, microsoft, zoom
from app.services.calendar.google import GoogleAuthError, GoogleError
from app.utils.time import utcnow

log = get_logger(__name__)

PROVIDER = "google"
# Provider modules share one interface (see microsoft.py).
PROVIDERS = {"google": google, "microsoft": microsoft}
# Zoom connects the same way but isn't a calendar: never in busy times, calendar events or "one calendar per person".
ALL = {**PROVIDERS, "zoom": zoom}
LABELS = {"google": "Google Calendar", "microsoft": "Outlook Calendar", "zoom": "Zoom"}
STATE_TTL = 600
STATE_TYPE = "gcal_oauth"
BROWSER_COOKIE = "lo_gcal_oauth"


class CalendarRevoked(Exception):
    """The host's grant no longer works; the connection was marked revoked."""


def cookie_path(provider: str = PROVIDER) -> str:
    return f"{settings.API_V1_PREFIX}/integrations/{provider}" + ("" if provider == "zoom" else "-calendar")


def api(c: CalendarConnection | str):
    """The provider module (google / microsoft / zoom) of a connection or provider name."""
    return ALL.get(c if isinstance(c, str) else c.provider, google)


def zoom_get(db: Session, user_id: str) -> CalendarConnection | None:
    return db.scalar(select(CalendarConnection).where(CalendarConnection.user_id == user_id,
                                                      CalendarConnection.provider == "zoom"))


def zoom_active(db: Session, user_id: str | None) -> CalendarConnection | None:
    """The user's working Zoom connection, or None."""
    if not user_id or not zoom.configured():
        return None
    c = zoom_get(db, user_id)
    return c if c is not None and c.status == "connected" else None


def any_configured() -> bool:
    return any(m.configured() for m in PROVIDERS.values())


def get(db: Session, user_id: str) -> CalendarConnection | None:
    """The user's calendar connection (of a provider set up on this server), newest first."""
    rows = db.scalars(select(CalendarConnection).where(CalendarConnection.user_id == user_id)
                      .order_by(CalendarConnection.created_at.desc()))
    return next((c for c in rows if c.provider in PROVIDERS and api(c).configured()), None)


def active(db: Session, user_id: str | None) -> CalendarConnection | None:
    """The user's working connection, or None (not configured, not connected or revoked)."""
    if not user_id or not any_configured():
        return None
    c = get(db, user_id)
    return c if c is not None and c.status == "connected" else None


def _scopes(c: CalendarConnection | None) -> set[str]:
    return set((c.scopes or "").split()) if c else set()


def status(db: Session, user: User) -> dict:
    c = get(db, user.id)
    granted = _scopes(c)
    return {
        "configured": any_configured(),
        "providers": {p: m.configured() for p, m in PROVIDERS.items()},
        "provider": c.provider if c else None,
        "status": c.status if c else "not_connected",
        "connected": bool(c and c.status == "connected"),
        "account_email": c.account_email if c else None,
        "calendar_id": c.calendar_id if c else None,
        "calendar_name": (c.calendar_name or ("Primary calendar" if c.calendar_id == "primary" else c.calendar_id))
        if c else None,
        "check_conflicts": bool(c.check_conflicts) if c else True,
        "can_list_calendars": bool(c) and api(c).SCOPE_CALENDAR_LIST in granted,
        "last_error": c.last_error if c else None,
        "connected_at": c.connected_at.isoformat() if c and c.connected_at else None,
        "zoom": _zoom_status(db, user),
    }


def _zoom_status(db: Session, user: User) -> dict:
    z = zoom_get(db, user.id) if zoom.configured() else None
    return {"configured": zoom.configured(), "status": z.status if z else "not_connected",
            "connected": bool(z and z.status == "connected"), "account_email": z.account_email if z else None}


def host_statuses(db: Session, user_ids: list[str]) -> dict[str, str]:
    """{user id: "connected" | "revoked" | "not_connected"} for the booking page editor."""
    if not user_ids:
        return {}
    on = [p for p, m in PROVIDERS.items() if m.configured()]
    rows = db.execute(select(CalendarConnection.user_id, CalendarConnection.status).where(
        CalendarConnection.user_id.in_(user_ids), CalendarConnection.provider.in_(on))
        .order_by(CalendarConnection.created_at)).all()
    found = dict(rows)
    return {u: found.get(u, "not_connected") for u in user_ids}


def host_providers(db: Session, user_ids: list[str]) -> dict[str, str | None]:
    """{user id: "google" | "microsoft" | None}: whose connected calendar each host uses."""
    return {u: (c.provider if (c := active(db, u)) is not None else None) for u in user_ids}


# ------------------------------------------------------------------ connect


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def start(db: Session, user: User, session_id: str | None, provider: str = PROVIDER,
          agency_host: str | None = None) -> tuple[str, str]:
    """(The provider's consent URL, browser-binding secret for the cookie)."""
    if provider not in ALL or not api(provider).configured():
        raise ValidationFailed(f"{LABELS.get(provider, 'This calendar')} isn't set up on this server.",
                               code="CALENDAR_NOT_CONFIGURED")
    current = get(db, user.id) if provider in PROVIDERS else None
    if current is not None and current.provider != provider and current.status == "connected":
        raise ValidationFailed(f"Disconnect {LABELS[current.provider]} first: bookings sync with one calendar.",
                               code="OTHER_CALENDAR_CONNECTED")
    sess = db.get(UserSession, session_id) if session_id else None
    if sess is None or sess.user_id != user.id:
        raise ValidationFailed("Sign in again to connect your calendar.", code="SESSION_REQUIRED")
    now = utcnow()
    db.execute(delete(CalendarOAuthState).where(
        (CalendarOAuthState.expires_at < now) | (CalendarOAuthState.user_id == user.id)))
    verifier = secrets.token_urlsafe(64)  # 86 chars, within PKCE's 43..128
    browser = secrets.token_urlsafe(32)
    row = CalendarOAuthState(user_id=user.id, session_family_id=sess.family_id, browser_hash=_hash(browser),
                             code_verifier_encrypted=encrypt_str(verifier), created_at=now,
                             expires_at=now + timedelta(seconds=STATE_TTL))
    db.add(row)
    db.flush()
    state = jwt.encode({"typ": STATE_TYPE, "uid": user.id, "fam": sess.family_id, "n": row.id, "p": provider,
                        **oauth_hop.state_claims(agency_host),
                        "exp": int(time.time()) + STATE_TTL}, settings.SECRET_KEY, algorithm="HS256")
    return api(provider).authorize_url(state, verifier), browser


def _back(result: str) -> str:
    return f"{oauth_hop.frontend_base()}/account?calendar={result}#calendar"


def _claims_from_id_token(id_token: str | None) -> dict:
    # Received straight from Google's token endpoint over TLS, so the signature needn't be checked (OIDC Core 3.1.3.7).
    if not id_token:
        return {}
    try:
        return jwt.decode(id_token, options={"verify_signature": False})
    except jwt.PyJWTError:
        return {}


def callback(db: Session, *, code: str | None, state: str | None, error: str | None,
             browser_secret: str | None, provider: str = PROVIDER) -> str:
    """Finish "Connect Google / Outlook Calendar". Returns the Account page URL to send the browser to."""
    mod = api(provider)
    try:
        st = jwt.decode(state or "", settings.SECRET_KEY, algorithms=["HS256"])
        if (st.get("typ") != STATE_TYPE or not st.get("n") or not st.get("uid")
                or st.get("p", PROVIDER) != provider):
            raise jwt.InvalidTokenError("wrong type")
    except jwt.PyJWTError:
        return _back("invalid_state")
    row = db.get(CalendarOAuthState, st["n"])
    if row is None:
        return _back("invalid_state")
    db.delete(row)  # single use, whatever happens next
    db.commit()
    now = utcnow()
    if (row.expires_at < now or row.user_id != st["uid"] or row.session_family_id != st.get("fam")
            or not browser_secret or not hmac.compare_digest(row.browser_hash, _hash(browser_secret))):
        log.warning("calendar_oauth_state_rejected", user_id=st.get("uid"))
        return _back("invalid_state")
    live_session = db.scalar(select(UserSession.id).where(
        UserSession.user_id == row.user_id, UserSession.family_id == row.session_family_id,
        UserSession.revoked_at.is_(None), UserSession.expires_at > now).limit(1))
    user = db.get(User, row.user_id)
    if live_session is None or user is None or not user.is_active or user.deleted_at is not None:
        return _back("invalid_state")
    if error or not code:
        return _back("cancelled")
    try:
        verifier = decrypt_str(row.code_verifier_encrypted)
        tok = mod.exchange_code(code[:4000], verifier)
    except (GoogleError, ValueError) as exc:
        log.warning("calendar_oauth_exchange_failed", error=str(exc)[:200])
        return _back("error")
    granted = microsoft.granted_scopes(tok.get("scope")) if provider == "microsoft" \
        else set(str(tok.get("scope") or "").split())
    refresh_token, access_token = tok.get("refresh_token"), tok.get("access_token")
    if not refresh_token or not access_token:
        return _back("error")
    if (not zoom.scopes_ok(granted)) if provider == "zoom" else any(s not in granted for s in mod.REQUIRED_SCOPES):
        # Granular consent: the person unticked what booking sync needs. Don't keep a half-working grant.
        try:
            mod.revoke(refresh_token)
        except GoogleError:
            pass
        return _back("missing_scopes")
    claims = _claims_from_id_token(tok.get("id_token"))
    email = str(tok.get("email") or claims.get("email") or claims.get("preferred_username") or "")[:320] or None
    others = [] if provider == "zoom" else db.scalars(select(CalendarConnection).where(
        CalendarConnection.user_id == user.id, CalendarConnection.provider.in_(
            [p for p in PROVIDERS if p != provider])))
    for other in others:
        if other.status == "connected" and api(other).configured():
            return _back("other_connected")  # one calendar per person
        db.delete(other)  # a revoked one of the other provider
    c = db.scalar(select(CalendarConnection).where(CalendarConnection.user_id == user.id,
                                                   CalendarConnection.provider == provider))
    if c is None:
        c = CalendarConnection(user_id=user.id, provider=provider, calendar_id="primary", check_conflicts=True)
        db.add(c)
    elif c.refresh_token_encrypted:
        try:  # the previous grant is replaced: don't leave it valid at the provider
            old = decrypt_str(c.refresh_token_encrypted)
            if old != refresh_token:
                mod.revoke(old)
        except (GoogleError, ValueError):
            pass
    if c.account_email and email and c.account_email.lower() != email.lower():
        c.calendar_id, c.calendar_name = "primary", None  # another Google account: its calendars differ
    c.status, c.account_email, c.scopes = "connected", email, " ".join(sorted(granted))[:1000]
    c.refresh_token_encrypted = encrypt_str(refresh_token)
    c.access_token_encrypted = encrypt_str(access_token)
    c.access_token_expires_at = now + timedelta(seconds=int(tok.get("expires_in") or 3600))
    c.last_error = c.last_error_at = c.revoked_notified_at = None
    c.connected_at = now
    db.flush()
    db.execute(delete(CalendarBusyCache).where(CalendarBusyCache.connection_id == c.id))
    from app.services import audit_service

    audit_service.record(db, "calendar.connected", actor_user_id=user.id, target_type="user", target_id=user.id,
                         summary=f"Connected {LABELS[provider]}")
    db.commit()
    log.info("calendar_connected", user_id=user.id)
    return _back("connected")


# ------------------------------------------------------------------ settings / disconnect


def _require(db: Session, user: User) -> CalendarConnection:
    c = get(db, user.id)
    if c is None:
        raise NotFound("No calendar is connected")
    return c


def calendars(db: Session, user: User) -> list[dict]:
    c = _require(db, user)
    primary = {"id": "primary", "name": "Primary calendar", "primary": True}
    if c.status != "connected" or api(c).SCOPE_CALENDAR_LIST not in _scopes(c):
        return [primary]
    try:
        items = call(db, c, api(c).calendar_list)
    except CalendarRevoked as exc:
        db.commit()
        raise ValidationFailed(f"Your {LABELS[c.provider]} connection stopped working. Reconnect it.",
                               code="CALENDAR_REVOKED") from exc
    except GoogleError as exc:
        raise ValidationFailed("Couldn't load your calendars. Try again in a minute.",
                               code="CALENDAR_UNAVAILABLE") from exc
    out = [primary]
    for it in items:
        if it.get("primary") or it.get("accessRole") not in ("owner", "writer") or it.get("deleted"):
            continue
        out.append({"id": str(it.get("id"))[:255], "name": str(it.get("summaryOverride") or it.get("summary") or
                                                                it.get("id"))[:255], "primary": False})
    return out


def update(db: Session, user: User, *, calendar_id: str | None = None, check_conflicts: bool | None = None) -> None:
    c = _require(db, user)
    if calendar_id is not None and calendar_id != c.calendar_id:
        match = next((x for x in calendars(db, user) if x["id"] == calendar_id), None)
        if match is None:
            raise ValidationFailed("Choose one of your calendars that you can add events to.",
                                   code="INVALID_CALENDAR", details={"field": "calendar_id"})
        c.calendar_id, c.calendar_name = match["id"], None if match["primary"] else match["name"]
    if check_conflicts is not None:
        c.check_conflicts = check_conflicts
    db.execute(delete(CalendarBusyCache).where(CalendarBusyCache.connection_id == c.id))


def disconnect(db: Session, user: User, provider: str | None = None) -> None:
    """Revoke the grant at the provider (best effort) and forget the tokens. Events (and Zoom meetings) already
    created stay."""
    c = zoom_get(db, user.id) if provider == "zoom" else get(db, user.id)
    if c is None:
        raise NotFound("Zoom isn't connected" if provider == "zoom" else "No calendar is connected")
    if c.refresh_token_encrypted:
        try:
            api(c).revoke(decrypt_str(c.refresh_token_encrypted))
        except (GoogleError, ValueError) as exc:
            log.warning("calendar_revoke_failed", error=str(exc)[:200])  # still forget it on our side
    db.delete(c)
    log.info("calendar_disconnected", user_id=user.id)


# ------------------------------------------------------------------ tokens


def mark_revoked(db: Session, c: CalendarConnection, reason: str) -> None:
    """The grant stopped working: drop the tokens and tell the host once. The caller commits."""
    from app.services.notification_service import notify

    c.status = "revoked"
    c.refresh_token_encrypted = c.access_token_encrypted = None
    c.access_token_expires_at = None
    c.last_error, c.last_error_at = reason[:255], utcnow()
    db.execute(delete(CalendarBusyCache).where(CalendarBusyCache.connection_id == c.id))
    if c.revoked_notified_at is None:
        c.revoked_notified_at = utcnow()
        label = LABELS.get(c.provider, "Calendar")
        notify(db, c.user_id, type_="calendar_disconnected", title=f"{label} disconnected",
               body=("Lead Orbit can no longer reach your Zoom account, so new bookings on Zoom pages get no meeting. "
                     "Reconnect it on your Account page.") if c.provider == "zoom" else
               (f"Lead Orbit can no longer reach your {label}, so bookings aren't checked against it or "
                "added to it. Reconnect it on your Account page."), link="/account#calendar", level="warning")
    log.warning("calendar_grant_revoked", user_id=c.user_id, reason=reason[:100])


def access_token(db: Session, c: CalendarConnection, *, force: bool = False) -> str:
    """A valid access token, refreshed when it is about to expire. Raises CalendarRevoked (connection marked
    revoked; the caller commits) or GoogleError."""
    if c.status != "connected" or not c.refresh_token_encrypted:
        raise CalendarRevoked()
    now = utcnow()
    if (not force and c.access_token_encrypted and c.access_token_expires_at
            and c.access_token_expires_at > now + timedelta(seconds=60)):
        return decrypt_str(c.access_token_encrypted)
    try:
        tok = api(c).refresh(decrypt_str(c.refresh_token_encrypted))
    except GoogleAuthError as exc:
        if exc.reason == "invalid_grant":
            mark_revoked(db, c, f"{LABELS.get(c.provider, 'Calendar')} access was revoked or expired")
            raise CalendarRevoked() from exc
        raise GoogleError(str(exc), exc.status, exc.reason) from exc  # e.g. invalid_client: a server setup problem
    if not tok.get("access_token"):
        raise GoogleError("The calendar provider returned no access token")
    c.access_token_encrypted = encrypt_str(tok["access_token"])
    c.access_token_expires_at = now + timedelta(seconds=int(tok.get("expires_in") or 3600))
    if tok.get("refresh_token"):  # rotated (always with Microsoft)
        c.refresh_token_encrypted = encrypt_str(tok["refresh_token"])
    db.flush()
    return tok["access_token"]


def call[T](db: Session, c: CalendarConnection, fn: Callable[..., T], *args, **kwargs) -> T:
    """fn(access token, *args) with one forced refresh if Google refuses the access token."""
    try:
        return fn(access_token(db, c), *args, **kwargs)
    except GoogleAuthError:
        return fn(access_token(db, c, force=True), *args, **kwargs)


def record_error(c: CalendarConnection, exc: Exception) -> None:
    c.last_error, c.last_error_at = str(exc)[:255] or type(exc).__name__, utcnow()
