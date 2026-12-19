""""Sign in with Microsoft" and "Sign in with Google" for Outreach mailboxes: the connect flow, access tokens and
what happens when a grant stops working.

Connect (OAuth 2.0 authorization code flow) is protected like Google Calendar's (services/calendar/connections.py):
* `state` is a JWT signed with SECRET_KEY naming the user, the application, the provider, their login session family
  and a single-use nonce (an outreach_oauth_states row, deleted on first use, ten minutes to live);
* the browser that started the flow holds an httpOnly cookie whose hash is stored with the nonce, so a forwarded
  consent link or a replayed callback is refused, and the login session must still be active;
* PKCE (S256): the verifier never leaves the server (encrypted in the nonce row);
* at the callback the user must still be allowed to manage the application's settings, the application must still
  be on Pro, and the browser is only ever sent back to our own frontend.

The connected account's address is the mailbox's address and its From address: nobody can send as an address they
didn't sign in with. A mailbox already connected with an app password for the same address is switched over (its
sequences keep it). Tokens are encrypted at rest and never returned by the API. A refresh that answers
invalid_grant pauses the mailbox ("Reconnect your Microsoft / Google mailbox") and tells its owners once.
"""
import hashlib
import hmac
import secrets
import time
from datetime import timedelta
from urllib.parse import urlencode

import jwt
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.crypto import decrypt_str, encrypt_str
from app.core.errors import ValidationFailed
from app.core.logging import get_logger
from app.models import User, UserSession
from app.models.outreach import OutreachMailbox, OutreachOAuthState
from app.services.agency import oauth_hop
from app.services.outreach import oauth_api
from app.services.outreach.oauth_api import OAuthError
from app.utils.time import utcnow

log = get_logger(__name__)

STATE_TTL = 600
STATE_TYPE = "outreach_oauth"
BROWSER_COOKIE = "lo_outreach_oauth"
PROVIDERS = ("microsoft", "google")
LABEL = {"microsoft": "Microsoft", "google": "Google"}


class MailboxRevoked(Exception):
    """The mailbox's grant no longer works; the mailbox was paused (the caller commits). kind: revoked or consent."""

    def __init__(self, kind: str = "revoked"):
        super().__init__(kind)
        self.kind = kind


def cookie_path() -> str:
    return f"{settings.API_V1_PREFIX}/integrations/outreach"


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _claims(id_token: str | None) -> dict:
    # Received straight from the token endpoint over TLS: the signature needn't be checked (OIDC Core 3.1.3.7).
    if not id_token:
        return {}
    try:
        return jwt.decode(id_token, options={"verify_signature": False})
    except jwt.PyJWTError:
        return {}


# ------------------------------------------------------------------ start


def start(db: Session, ctx, provider: str, session_id: str | None, mailbox_id: str | None = None,
          agency_host: str | None = None) -> tuple[str, str]:
    """(the provider's consent URL, the browser-binding secret for the cookie). The caller checked permissions."""
    if provider not in PROVIDERS:
        raise ValidationFailed("Unknown provider", code="UNKNOWN_PROVIDER")
    if not oauth_api.configured(provider):
        raise ValidationFailed(f"Sign in with {LABEL[provider]} isn't set up on this server. Use an app password, or "
                               "ask your Lead Orbit admin.", code="OAUTH_NOT_CONFIGURED")
    user = ctx.user
    sess = db.get(UserSession, session_id) if session_id else None
    if user is None or sess is None or sess.user_id != user.id:
        raise ValidationFailed("Sign in again to connect a mailbox.", code="SESSION_REQUIRED")
    hint = None
    if mailbox_id:
        mb = db.get(OutreachMailbox, mailbox_id)
        if mb is None or mb.application_id != ctx.application_id:
            raise ValidationFailed("Mailbox not found", code="MAILBOX_NOT_FOUND")
        hint = mb.email
    now = utcnow()
    db.execute(delete(OutreachOAuthState).where(
        (OutreachOAuthState.expires_at < now) | (OutreachOAuthState.user_id == user.id)))
    verifier = secrets.token_urlsafe(64)
    browser = secrets.token_urlsafe(32)
    row = OutreachOAuthState(user_id=user.id, organization_id=ctx.organization_id, application_id=ctx.application_id,
                             provider=provider, mailbox_id=mailbox_id, session_family_id=sess.family_id,
                             browser_hash=_hash(browser), code_verifier_encrypted=encrypt_str(verifier),
                             created_at=now, expires_at=now + timedelta(seconds=STATE_TTL))
    db.add(row)
    db.flush()
    state = jwt.encode({"typ": STATE_TYPE, "uid": user.id, "app": ctx.application_id, "p": provider,
                        "fam": sess.family_id, "n": row.id, **oauth_hop.state_claims(agency_host),
                        "exp": int(time.time()) + STATE_TTL},
                       settings.SECRET_KEY, algorithm="HS256")
    return oauth_api.authorize_url(provider, state, verifier, login_hint=hint), browser


# ------------------------------------------------------------------ callback


def _back(app_id: str | None, provider: str, result: str, email: str | None = None) -> str:
    base = oauth_hop.frontend_base()
    q = {"tab": "mailboxes", "mailbox_oauth": result, "provider": provider}
    if email:
        q["account"] = email
    if not app_id:
        return f"{base}/apps?" + urlencode({"mailbox_oauth": result, "provider": provider})
    return f"{base}/apps/{app_id}/prospects?" + urlencode(q)


def callback(db: Session, provider: str, *, code: str | None, state: str | None, error: str | None,
             error_description: str | None, browser_secret: str | None, admin_consent: str | None = None,
             tenant: str | None = None) -> str:
    """Finish "Sign in with ...". Returns the frontend URL to send the browser to (always our own frontend)."""
    from app.core.errors import Forbidden, NotFound
    from app.core.permissions import Perm
    from app.services.billing import plans
    from app.services.tenancy import resolve_app_context

    if provider not in PROVIDERS:
        return _back(None, "unknown", "error")
    if admin_consent is not None and not state:
        # The administrator approved (or declined) the app for their organisation (the admin-consent link).
        ok = str(admin_consent).lower() == "true" and not error
        return _back(None, provider, "admin_consented" if ok else "admin_consent")
    try:
        st = jwt.decode(state or "", settings.SECRET_KEY, algorithms=["HS256"])
        if st.get("typ") != STATE_TYPE or not st.get("n") or not st.get("uid") or st.get("p") != provider:
            raise jwt.InvalidTokenError("wrong type")
    except jwt.PyJWTError:
        return _back(None, provider, "invalid_state")
    app_id = st.get("app")
    row = db.get(OutreachOAuthState, st["n"])
    if row is None:
        return _back(app_id, provider, "invalid_state")
    db.delete(row)  # single use, whatever happens next
    db.commit()
    now = utcnow()
    if (row.expires_at < now or row.user_id != st["uid"] or row.session_family_id != st.get("fam")
            or row.application_id != app_id or row.provider != provider
            or not browser_secret or not hmac.compare_digest(row.browser_hash, _hash(browser_secret))):
        log.warning("outreach_oauth_state_rejected", user_id=st.get("uid"))
        return _back(app_id, provider, "invalid_state")
    live = db.scalar(select(UserSession.id).where(
        UserSession.user_id == row.user_id, UserSession.family_id == row.session_family_id,
        UserSession.revoked_at.is_(None), UserSession.expires_at > now).limit(1))
    user = db.get(User, row.user_id)
    if live is None or user is None or not user.is_active or user.deleted_at is not None:
        return _back(app_id, provider, "invalid_state")
    try:
        ctx = resolve_app_context(db, user, row.application_id)
        ctx.require(Perm.SETTINGS_WRITE)
    except (NotFound, Forbidden):
        return _back(app_id, provider, "forbidden")
    if not plans.has_feature(db, ctx.organization_id, "prospects"):
        return _back(app_id, provider, "plan")
    if error or not code:
        desc = f"{error or ''} {error_description or ''}"
        if provider == "microsoft" and any(c in desc for c in oauth_api.ADMIN_CONSENT_CODES):
            return _back(app_id, provider, "admin_consent")
        if "admin" in desc.lower() and "approv" in desc.lower():
            return _back(app_id, provider, "admin_consent")
        return _back(app_id, provider, "cancelled")
    try:
        tok = oauth_api.exchange_code(provider, code[:4000], decrypt_str(row.code_verifier_encrypted))
    except OAuthError as exc:
        log.warning("outreach_oauth_exchange_failed", provider=provider, kind=exc.kind, error=exc.detail[:200])
        return _back(app_id, provider, "admin_consent" if exc.kind == "consent" else "error")
    except ValueError:
        return _back(app_id, provider, "error")
    try:
        return _connect(db, ctx, provider, tok, row.mailbox_id, now)
    except OAuthError as exc:
        log.warning("outreach_oauth_connect_failed", provider=provider, kind=exc.kind, error=exc.detail[:200])
        db.rollback()
        return _back(app_id, provider, "admin_consent" if exc.kind == "consent" else "error")


def _account(provider: str, tok: dict) -> tuple[str | None, str | None, str | None, str | None]:
    """(email, display name, subject id, tenant) of the account that signed in."""
    claims = _claims(tok.get("id_token"))
    if provider == "microsoft":
        me = oauth_api.graph_me(tok["access_token"])
        email = me.get("mail") or claims.get("email") or me.get("userPrincipalName") or claims.get("preferred_username")
        return (str(email).strip().lower() if email and "@" in str(email) else None,
                me.get("displayName") or claims.get("name"), me.get("id") or claims.get("oid"), claims.get("tid"))
    info = oauth_api.google_userinfo(tok["access_token"])
    email = info.get("email") or claims.get("email")
    verified = info.get("email_verified", claims.get("email_verified", True))
    if not email or verified in (False, "false"):
        return None, None, None, None
    return str(email).strip().lower(), info.get("name") or claims.get("name"), info.get("sub") or claims.get("sub"), None


def _revoke_quietly(provider: str, refresh_token: str | None) -> None:
    if provider != "google" or not refresh_token:
        return
    try:
        oauth_api.revoke_google(refresh_token)
    except OAuthError:
        pass


def _connect(db: Session, ctx, provider: str, tok: dict, mailbox_id: str | None, now) -> str:
    from app.services.outreach.service import _audit, default_from_name

    app_id = ctx.application_id
    refresh_token, access = tok.get("refresh_token"), tok.get("access_token")
    if not refresh_token or not access:
        return _back(app_id, provider, "error")
    granted = oauth_api.norm_scopes(tok.get("scope"))
    needed = oauth_api.MS_REQUIRED if provider == "microsoft" else (oauth_api.GMAIL_SEND,)
    if any(s not in granted for s in needed):
        _revoke_quietly(provider, refresh_token)  # don't keep a half-working grant
        return _back(app_id, provider, "missing_scopes")
    email, name, subject, tenant = _account(provider, tok)
    if not email:
        _revoke_quietly(provider, refresh_token)
        return _back(app_id, provider, "no_email")
    mb = None
    if mailbox_id:  # reconnecting: it must be the same account
        mb = db.get(OutreachMailbox, mailbox_id)
        if mb is None or mb.application_id != app_id:
            return _back(app_id, provider, "error")
        if mb.email != email:
            _revoke_quietly(provider, refresh_token)
            return _back(app_id, provider, "wrong_account", email)
    if mb is None:
        mb = db.scalar(select(OutreachMailbox).where(OutreachMailbox.application_id == app_id,
                                                     OutreachMailbox.email == email))
    action = "outreach_mailbox.reconnected" if mb is not None else "outreach_mailbox.connected"
    if mb is None:
        from app.core.errors import ValidationFailed
        from app.services.outreach.service import check_mailbox_limit

        try:
            check_mailbox_limit(db, ctx.organization_id)
        except ValidationFailed:
            _revoke_quietly(provider, refresh_token)
            return _back(app_id, provider, "plan_limit")
        mb = OutreachMailbox(organization_id=ctx.organization_id, application_id=app_id, email=email,
                             from_name=(name or default_from_name(email))[:120],
                             daily_cap=settings.OUTREACH_DEFAULT_DAILY_CAP, warmup=True, warmup_started_at=now,
                             min_delay_seconds=120, max_delay_seconds=360, status="active", forward_replies=True,
                             created_by_id=ctx.user.id if ctx.user else None)
        db.add(mb)
    elif mb.oauth_refresh_enc and mb.auth_type == provider:
        try:  # the previous grant is replaced: don't leave it valid at Google
            old = decrypt_str(mb.oauth_refresh_enc)
            if old != refresh_token:
                _revoke_quietly(provider, old)
        except ValueError:
            pass
    mb.auth_type, mb.provider = provider, ("outlook" if provider == "microsoft" else "gmail")
    mb.smtp_host = mb.smtp_port = mb.smtp_security = mb.imap_host = mb.imap_port = mb.imap_security = None
    mb.username = mb.password_enc = None
    mb.imap_uidvalidity = mb.imap_last_uid = None
    mb.oauth_refresh_enc, mb.oauth_access_enc = encrypt_str(refresh_token), encrypt_str(access)
    mb.oauth_expires_at = now + timedelta(seconds=int(tok.get("expires_in") or 3600))
    mb.oauth_scopes = " ".join(sorted(granted))[:1000]
    mb.oauth_account, mb.oauth_subject, mb.oauth_tenant = email, (str(subject)[:255] if subject else None), (
        str(tenant)[:64] if tenant else None)
    mb.oauth_connected_at, mb.last_tested_at = now, now
    if mb.status == "error" or mb.paused_reason in ("auth", "imap"):
        mb.status, mb.paused_reason = "active", None
    mb.last_error = None
    db.flush()
    _audit(db, ctx, action, "outreach_mailbox", mb.id, f"Signed in with {LABEL[provider]}: {email}")
    db.commit()
    log.info("outreach_mailbox_oauth_connected", provider=provider, mailbox_id=mb.id)
    return _back(app_id, provider, "reconnected" if action.endswith("reconnected") else "connected", email)


# ------------------------------------------------------------------ tokens


def mark_revoked(db: Session, mb: OutreachMailbox, message: str) -> None:
    """The grant stopped working: drop the tokens, pause the mailbox and tell its owners once (caller commits)."""
    from app.services.outreach import sender

    mb.oauth_access_enc = None
    mb.oauth_expires_at = None
    sender.pause_mailbox(db, mb, "auth", message)


def reconnect_message(mb: OutreachMailbox) -> str:
    who = LABEL.get(mb.auth_type, "the")
    return (f"Reconnect your {who} mailbox: Lead Orbit's access to {mb.email} was removed or has expired. Open "
            "Prospects → Mailboxes and choose Reconnect.")


def access_token(db: Session, mb: OutreachMailbox, *, force: bool = False) -> str:
    """A valid access token, refreshed when it is about to expire (the newest refresh token is kept). Raises
    MailboxRevoked (mailbox paused; the caller commits) or OAuthError."""
    if mb.auth_type not in PROVIDERS or not mb.oauth_refresh_enc:
        raise MailboxRevoked()
    now = utcnow()
    from app.utils.time import as_utc

    if (not force and mb.oauth_access_enc and mb.oauth_expires_at
            and as_utc(mb.oauth_expires_at) > now + timedelta(seconds=60)):
        return decrypt_str(mb.oauth_access_enc)
    if not oauth_api.configured(mb.auth_type):
        raise OAuthError("other", f"Sign in with {LABEL[mb.auth_type]} is no longer set up on this server")
    try:
        tok = oauth_api.refresh(mb.auth_type, decrypt_str(mb.oauth_refresh_enc))
    except OAuthError as exc:
        if exc.kind in ("revoked", "consent"):
            msg = reconnect_message(mb) if exc.kind == "revoked" else (
                "Your organisation now requires an administrator to approve Lead Orbit. Ask your IT admin to approve "
                "it once, then reconnect the mailbox.")
            mark_revoked(db, mb, msg)
            raise MailboxRevoked(exc.kind) from exc
        raise
    mb.oauth_access_enc = encrypt_str(tok["access_token"])
    mb.oauth_expires_at = now + timedelta(seconds=int(tok.get("expires_in") or 3600))
    if tok.get("refresh_token"):  # Microsoft rotates it on every refresh; Google may
        mb.oauth_refresh_enc = encrypt_str(tok["refresh_token"])
    db.flush()
    return tok["access_token"]


def call(db: Session, mb: OutreachMailbox, fn, *args, **kwargs):
    """fn(access token, *args) with one forced refresh when the provider refuses the access token."""
    try:
        return fn(access_token(db, mb), *args, **kwargs)
    except OAuthError as exc:
        if exc.kind != "expired_token":
            raise
        return fn(access_token(db, mb, force=True), *args, **kwargs)


def disconnect(db: Session, mb: OutreachMailbox) -> str | None:
    """Revoke the grant at Google (best effort) and forget the tokens. Returns a note for the person (Microsoft has
    no revoke endpoint for a user's consent)."""
    if mb.auth_type == "google" and mb.oauth_refresh_enc and oauth_api.google_configured():
        if not _shared_google_grant(db, mb):
            try:
                oauth_api.revoke_google(decrypt_str(mb.oauth_refresh_enc))
            except (OAuthError, ValueError) as exc:
                log.warning("outreach_oauth_revoke_failed", error=str(exc)[:200])
    mb.oauth_refresh_enc = mb.oauth_access_enc = None
    if mb.auth_type == "microsoft":
        return ("Lead Orbit forgot its access. To remove the app from your Microsoft account too, open "
                "myapps.microsoft.com (work or school) or account.live.com/consent/Manage (personal) and remove "
                "Lead Orbit.")
    return None


def _shared_google_grant(db: Session, mb: OutreachMailbox) -> bool:
    """Revoking at Google ends the whole grant of this Google account to Lead Orbit (Google Calendar sync and other
    mailboxes signed in with the same account too). Then only our tokens are forgotten."""
    from app.models.calendar import CalendarConnection

    others = db.scalar(select(OutreachMailbox.id).where(OutreachMailbox.id != mb.id,
                                                        OutreachMailbox.auth_type == "google",
                                                        OutreachMailbox.oauth_account == mb.oauth_account,
                                                        OutreachMailbox.oauth_refresh_enc.is_not(None)).limit(1))
    cal = db.scalar(select(CalendarConnection.id).where(CalendarConnection.account_email == mb.oauth_account,
                                                        CalendarConnection.status == "connected").limit(1))
    return bool(others or cal)
