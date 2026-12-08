""""Continue with Google": sign in to (or create) a Lead Orbit account with a Google account.

Flow (developers.google.com/identity/openid-connect/openid-connect, authorization-code flow with PKCE):
1. POST /auth/google/start: a random browser secret goes into an httpOnly SameSite=Lax cookie scoped to
   /api/v1/auth/google; the PKCE verifier and the OIDC nonce are derived from it with SECRET_KEY, and the `state` is a
   JWT (SECRET_KEY, ten minutes) carrying its hash and where to go afterwards. Nothing is stored server-side.
2. GET /auth/google/callback: the state must be ours and match the cookie (so a link started in another browser,
   or a forged callback, gets nowhere); the code is exchanged at Google's token endpoint over TLS, and the ID token's
   iss, aud, exp, nonce and email_verified are checked (its signature needn't be: OIDC Core 3.1.3.7). The account is
   found by the Google subject id, else by email (and linked), else created. The browser is sent to our own frontend
   with a short single-purpose ticket in the URL fragment (never logged by servers, never sent to anyone).
3. POST /auth/google/finish {ticket}: needs the same cookie; opens the session (sets the refresh cookie) or, when the
   account has two-step verification, returns the usual MFA challenge.

Linking to an existing account whose email was never verified resets its password and two-step settings and ends
its sessions: someone may have registered that address before its owner (account pre-hijacking).

Scopes are openid email profile only (non-sensitive). Tests install an httpx.MockTransport in `transport`.
"""
import base64
import hashlib
import hmac
import re
import secrets
import time
from urllib.parse import urlencode

import httpx
import jwt
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import Forbidden, Unauthorized
from app.core.logging import get_logger
from app.core.security import hash_password
from app.models import User, UserRecoveryCode
from app.services import audit_service, auth_service, mail_templates
from app.services.notifications import enqueue_system_email
from app.utils.time import utcnow

log = get_logger(__name__)

AUTHORIZE = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN = "https://oauth2.googleapis.com/token"
ISSUERS = ("https://accounts.google.com", "accounts.google.com")
SCOPES = ("openid", "email", "profile")
COOKIE = "lo_google_signin"
STATE_TYPE = "google_signin"
TICKET_TYPE = "google_ticket"
STATE_TTL = 600
TICKET_TTL = 120

transport: httpx.BaseTransport | None = None  # tests install httpx.MockTransport here


def enabled() -> bool:
    return bool(settings.GOOGLE_SIGN_IN_ENABLED and settings.GOOGLE_OAUTH_CLIENT_ID
                and settings.GOOGLE_OAUTH_CLIENT_SECRET)


def redirect_uri() -> str:
    return f"{settings.BACKEND_PUBLIC_URL.rstrip('/')}{settings.API_V1_PREFIX}/auth/google/callback"


def cookie_path() -> str:
    return f"{settings.API_V1_PREFIX}/auth/google"


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _derive(browser: str, purpose: str) -> str:
    mac = hmac.new(settings.SECRET_KEY.encode(), f"google-signin:{purpose}:{browser}".encode(), hashlib.sha256)
    return base64.urlsafe_b64encode(mac.digest()).rstrip(b"=").decode()


def _pkce(verifier: str) -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()


_NEXT_RE = re.compile(r"^/(?![/\\])[^\s\\]*$")


def safe_next(value: str | None) -> str | None:
    """Only a path on our own frontend ("/apps/x?tab=y"); anything else (//evil.com, https://..., /\\evil) is dropped."""
    if not value or len(value) > 500 or not _NEXT_RE.match(value):
        return None
    return value


class SignInError(Exception):
    """Ends the callback with /login?google_error=<code>."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


# ------------------------------------------------------------------ start


def start(next_path: str | None) -> tuple[str, str]:
    """(Google's consent URL, the browser secret for the cookie)."""
    browser = secrets.token_urlsafe(32)
    state = jwt.encode({"typ": STATE_TYPE, "bh": _hash(browser), "nx": safe_next(next_path),
                        "exp": int(time.time()) + STATE_TTL}, settings.SECRET_KEY, algorithm="HS256")
    q = {"client_id": settings.GOOGLE_OAUTH_CLIENT_ID, "redirect_uri": redirect_uri(), "response_type": "code",
         "scope": " ".join(SCOPES), "state": state, "nonce": _derive(browser, "nonce"),
         "code_challenge": _pkce(_derive(browser, "pkce")), "code_challenge_method": "S256",
         "prompt": "select_account"}
    return f"{AUTHORIZE}?{urlencode(q)}", browser


# ------------------------------------------------------------------ callback


def _back_error(code: str) -> str:
    return f"{settings.FRONTEND_URL.rstrip('/')}/login?" + urlencode({"google_error": code})


def _exchange(code: str, verifier: str) -> dict:
    form = {"client_id": settings.GOOGLE_OAUTH_CLIENT_ID, "client_secret": settings.GOOGLE_OAUTH_CLIENT_SECRET,
            "grant_type": "authorization_code", "code": code, "redirect_uri": redirect_uri(),
            "code_verifier": verifier}
    try:
        with httpx.Client(timeout=httpx.Timeout(15.0, connect=8.0), transport=transport) as c:
            r = c.post(TOKEN, data=form)
    except httpx.HTTPError as exc:
        log.warning("google_signin_token_unreachable", error=type(exc).__name__)
        raise SignInError("error") from exc
    if r.status_code >= 400:
        try:
            err = str(r.json().get("error") or "")
        except ValueError:
            err = ""
        log.warning("google_signin_token_failed", status=r.status_code, error=err[:100])
        raise SignInError("error")
    try:
        data = r.json()
    except ValueError as exc:
        raise SignInError("error") from exc
    return data if isinstance(data, dict) else {}


def _claims(id_token: str | None, nonce: str) -> dict:
    """The ID token arrived straight from Google's token endpoint over TLS, so its signature needn't be checked
    (OIDC Core 3.1.3.7); everything else is."""
    if not id_token:
        raise SignInError("error")
    try:
        c = jwt.decode(id_token, options={"verify_signature": False})
    except jwt.PyJWTError as exc:
        raise SignInError("error") from exc
    aud = c.get("aud")
    auds = aud if isinstance(aud, list) else [aud]
    now = time.time()
    if (c.get("iss") not in ISSUERS or settings.GOOGLE_OAUTH_CLIENT_ID not in auds
            or not isinstance(c.get("exp"), (int, float)) or c["exp"] < now - 60
            or not c.get("nonce") or not hmac.compare_digest(str(c["nonce"]), nonce) or not c.get("sub")):
        log.warning("google_signin_id_token_rejected")
        raise SignInError("error")
    email = str(c.get("email") or "").strip().lower()
    if not email or c.get("email_verified") not in (True, "true"):
        raise SignInError("unverified_email")
    c["email"] = email
    return c


def _name(claims: dict) -> str:
    name = " ".join(str(claims.get("name") or "").split())
    if not name:
        name = " ".join(p for p in (claims.get("given_name"), claims.get("family_name")) if p)
    return (name or claims["email"].split("@")[0])[:150]


def _reset_credentials(db: Session, user: User) -> None:
    """The address was never verified, so whoever registered it may not own it: nothing they set survives."""
    user.password_hash = hash_password(secrets.token_urlsafe(32))
    user.has_password = False
    user.mfa_secret = None
    user.mfa_enabled_at = None
    user.mfa_pending_secret = None
    user.mfa_pending_at = None
    db.execute(delete(UserRecoveryCode).where(UserRecoveryCode.user_id == user.id))
    auth_service.revoke_all_sessions(db, user.id, reason="google_link_unverified")


def _resolve(db: Session, claims: dict, ip: str | None) -> tuple[User, str]:
    """(the account, what happened: signed_in | linked | created). Raises SignInError."""
    sub, email = str(claims["sub"]), claims["email"]
    now = utcnow()
    user = db.scalar(select(User).where(User.google_sub == sub))
    if user is not None:
        if user.deleted_at is not None:
            raise SignInError("unavailable")
        return user, "signed_in"
    user = db.scalar(select(User).where(User.email == email))
    if user is not None:
        if user.deleted_at is not None:
            raise SignInError("unavailable")
        if user.google_sub and user.google_sub != sub:
            raise SignInError("other_google")
        unverified = user.email_verified_at is None
        if unverified:
            _reset_credentials(db, user)
        user.google_sub, user.google_linked_at = sub, now
        auth_service._mark_verified(db, user)
        audit_service.record(db, "user.google_linked", actor_user_id=user.id, target_type="user", target_id=user.id,
                             ip_address=ip, meta={"credentials_reset": unverified})
        return user, "linked_unverified" if unverified else "linked"
    user = User(email=email, full_name=_name(claims), password_hash=hash_password(secrets.token_urlsafe(32)),
                has_password=False, google_sub=sub, google_linked_at=now)
    db.add(user)
    db.flush()
    audit_service.record(db, "user.registered", actor_user_id=user.id, target_type="user", target_id=user.id,
                         ip_address=ip, meta={"method": "google"})
    auth_service._mark_verified(db, user)
    return user, "created"


def _ticket(user: User, browser: str) -> str:
    return jwt.encode({"typ": TICKET_TYPE, "uid": user.id, "bh": _hash(browser),
                       "exp": int(time.time()) + TICKET_TTL}, settings.SECRET_KEY, algorithm="HS256")


def callback(db: Session, *, code: str | None, state: str | None, error: str | None, browser: str | None,
             ip: str | None) -> str:
    """Finish Google's side. Returns the frontend URL to send the browser to (always our own frontend)."""
    if not enabled():
        return _back_error("disabled")
    try:
        st = jwt.decode(state or "", settings.SECRET_KEY, algorithms=["HS256"])
        if st.get("typ") != STATE_TYPE or not st.get("bh"):
            raise jwt.InvalidTokenError("wrong type")
    except jwt.PyJWTError:
        return _back_error("invalid_state")
    if not browser or not hmac.compare_digest(str(st["bh"]), _hash(browser)):
        log.warning("google_signin_browser_mismatch")
        return _back_error("invalid_state")
    if error or not code:
        return _back_error("cancelled" if (error or "") == "access_denied" or not error else "error")
    try:
        tok = _exchange(code[:4000], _derive(browser, "pkce"))
        claims = _claims(tok.get("id_token"), _derive(browser, "nonce"))
        user, outcome = _resolve(db, claims, ip)
        if not user.is_active:
            db.rollback()
            raise SignInError("suspended")
        db.commit()
    except SignInError as exc:
        db.rollback()
        return _back_error(exc.code)
    except IntegrityError:
        # The same Google account finished twice at once: the first one won.
        db.rollback()
        return _back_error("error")
    if outcome == "created" or outcome == "linked_unverified":
        auth_service.send_welcome_email(user)
    elif outcome == "linked":
        enqueue_system_email("google_linked", user.email, user.full_name,
                             mail_templates.google_linked_email(user.full_name, f"{settings.FRONTEND_URL}/account",
                                                                ip=ip))
    q = {"next": st["nx"]} if safe_next(st.get("nx")) else {}
    if outcome == "created":
        q["new"] = "1"
    base = f"{settings.FRONTEND_URL.rstrip('/')}/login"
    return (f"{base}?{urlencode(q)}" if q else base) + "#" + urlencode({"google": _ticket(user, browser)})


# ------------------------------------------------------------------ finish


def finish(db: Session, *, ticket: str, browser: str | None, user_agent: str | None,
           ip: str | None) -> auth_service.IssuedTokens | auth_service.MfaChallenge:
    invalid = Unauthorized("That Google sign-in has expired. Please try again.", code="GOOGLE_TICKET_INVALID")
    try:
        t = jwt.decode(ticket, settings.SECRET_KEY, algorithms=["HS256"])
    except jwt.PyJWTError as exc:
        raise invalid from exc
    if t.get("typ") != TICKET_TYPE or not browser or not hmac.compare_digest(str(t.get("bh")), _hash(browser)):
        raise invalid
    user = db.get(User, t.get("uid"))
    if user is None or user.deleted_at is not None:
        raise invalid
    if not user.is_active:
        raise Forbidden("This account has been suspended", code="ACCOUNT_SUSPENDED")
    if user.mfa_enabled:
        from app.services import mfa_service

        return auth_service.MfaChallenge(user=user, token=mfa_service.create_challenge(db, user, ip))
    user.last_login_at = utcnow()
    issued = auth_service.issue_session(db, user, family_id=None, user_agent=user_agent, ip=ip)
    audit_service.record(db, "user.login", actor_user_id=user.id, target_type="user", target_id=user.id,
                         ip_address=ip, meta={"method": "google"})
    return issued
