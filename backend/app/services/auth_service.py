"""Registration, login, refresh-token rotation, email verification and password reset."""
import hashlib
import hmac
import secrets
from dataclasses import dataclass
from datetime import timedelta
from urllib.parse import quote

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import AppError, Conflict, Forbidden, Unauthorized, ValidationFailed
from app.core.security import (
    DUMMY_PASSWORD_HASH,
    create_access_token,
    generate_token,
    hash_password,
    hash_token,
    password_needs_rehash,
    verify_password,
)
from app.models import EmailVerification, PasswordReset, User, UserSession
from app.models.base import new_uuid
from app.services import audit_service, mail_templates
from app.services.agency import brand as brand_links
from app.services.notifications import enqueue_system_email
from app.utils.time import utcnow


@dataclass
class IssuedTokens:
    user: User
    access_token: str
    expires_in: int
    refresh_token: str
    session: UserSession


def get_user_by_email(db: Session, email: str) -> User | None:
    return db.scalar(select(User).where(User.email == email.strip().lower(), User.deleted_at.is_(None)))


# ---------------------------------------------------------------- registration & verification

def register(db: Session, *, email: str, password: str, full_name: str, ip: str | None = None) -> User:
    if db.scalar(select(User.id).where(User.email == email)):
        raise Conflict("An account with this email already exists", code="EMAIL_TAKEN")
    user = User(email=email, password_hash=hash_password(password), full_name=full_name)
    db.add(user)
    db.flush()
    audit_service.record(db, "user.registered", actor_user_id=user.id, target_type="user", target_id=user.id,
                         ip_address=ip)
    return user


def _code_hash(record_id: str, code: str) -> str:
    """Keyed hash: a 6-digit code can't be recovered from a database copy without the server secret."""
    return hmac.new(settings.SECRET_KEY.encode(), f"{record_id}:{code}".encode(), hashlib.sha256).hexdigest()


def create_email_verification(db: Session, user: User) -> tuple[str, str]:
    """(link token, 6-digit code) for a new verification email. Older links and codes stop working."""
    db.execute(
        update(EmailVerification)
        .where(EmailVerification.user_id == user.id, EmailVerification.used_at.is_(None))
        .values(used_at=utcnow())
    )
    token = generate_token()
    code = f"{secrets.randbelow(1_000_000):06d}"
    now = utcnow()
    record = EmailVerification(id=new_uuid(), user_id=user.id, email=user.email, token_hash=hash_token(token),
                               created_at=now, expires_at=now + timedelta(hours=settings.EMAIL_VERIFICATION_TTL_HOURS),
                               code_expires_at=now + timedelta(minutes=settings.EMAIL_CODE_TTL_MINUTES),
                               code_attempts=0)
    record.code_hash = _code_hash(record.id, code)
    db.add(record)
    return token, code


def send_verification_email(user: User, token: str, code: str | None = None) -> None:
    with mail_templates.branded(brand_links.user_org(user.id)):
        url = f"{brand_links.user_frontend(user.id)}/verify-email?token={quote(token)}"
        enqueue_system_email("email_verification", user.email, user.full_name,
                             mail_templates.verification_email(user.full_name, url, code))


def _mark_verified(db: Session, user: User) -> bool:
    """True when this call verified the address (so the welcome email goes out once)."""
    if user.email_verified_at is not None:
        return False
    user.email_verified_at = utcnow()
    audit_service.record(db, "user.email_verified", actor_user_id=user.id, target_type="user", target_id=user.id)
    _welcome_credit(db, user)
    return True


def _welcome_credit(db: Session, user: User) -> None:
    """Live payments: an organization created before the email was verified gets its welcome credit now."""
    from app.services.billing import wallet

    wallet.try_welcome_credit(db, user)


def verify_email(db: Session, token: str) -> tuple[User, bool]:
    record = db.scalar(select(EmailVerification).where(EmailVerification.token_hash == hash_token(token)))
    if record is None or record.used_at is not None or record.expires_at < utcnow():
        raise ValidationFailed("This verification link is invalid or has expired", code="INVALID_TOKEN")
    user = db.get(User, record.user_id)
    if user is None or user.email != record.email:
        raise ValidationFailed("This verification link is invalid or has expired", code="INVALID_TOKEN")
    record.used_at = utcnow()
    return user, _mark_verified(db, user)


def verify_email_code(db: Session, user: User, code: str) -> bool:
    """Check the 6-digit code from the newest verification email. Wrong tries are counted (and committed) so the
    code is dead after EMAIL_CODE_MAX_ATTEMPTS; a new email gives a new code."""
    code = "".join(ch for ch in (code or "") if ch.isdigit())
    record = db.scalar(select(EmailVerification).where(EmailVerification.user_id == user.id,
                                                       EmailVerification.used_at.is_(None))
                       .order_by(EmailVerification.created_at.desc()).limit(1).with_for_update())
    now = utcnow()
    if record is None or record.code_hash is None or record.email != user.email:
        raise ValidationFailed("That code isn't valid any more. Send a new code.", code="INVALID_CODE")
    if (record.code_expires_at or record.expires_at) < now:
        raise ValidationFailed("That code has expired. Send a new code.", code="CODE_EXPIRED")
    if record.code_attempts >= settings.EMAIL_CODE_MAX_ATTEMPTS:
        raise ValidationFailed("Too many wrong tries. Send a new code.", code="TOO_MANY_ATTEMPTS")
    if len(code) != 6 or not hmac.compare_digest(record.code_hash, _code_hash(record.id, code)):
        record.code_attempts += 1
        left = settings.EMAIL_CODE_MAX_ATTEMPTS - record.code_attempts
        db.commit()
        if left <= 0:
            raise ValidationFailed("Too many wrong tries. Send a new code.", code="TOO_MANY_ATTEMPTS")
        raise ValidationFailed(f"That code isn't right. {left} {'try' if left == 1 else 'tries'} left.",
                               code="WRONG_CODE")
    record.used_at = now
    return _mark_verified(db, user)


def send_welcome_email(user: User) -> None:
    with mail_templates.branded(brand_links.user_org(user.id)):
        enqueue_system_email("welcome", user.email, user.full_name,
                             mail_templates.welcome_email(user.full_name, f"{brand_links.user_frontend(user.id)}/"),
                             idempotency_key=f"welcome:{user.id}")


def send_password_changed_email(user: User, *, via_reset: bool, ip: str | None) -> None:
    with mail_templates.branded(brand_links.user_org(user.id)):
        base = brand_links.user_frontend(user.id)
        enqueue_system_email("password_changed", user.email, user.full_name,
                             mail_templates.password_changed_email(user.full_name, f"{base}/forgot-password",
                                                                   via_reset=via_reset, ip=ip))


def send_mfa_changed_email(user: User, *, enabled: bool, ip: str | None) -> None:
    with mail_templates.branded(brand_links.user_org(user.id)):
        base = brand_links.user_frontend(user.id)
        enqueue_system_email("mfa_changed", user.email, user.full_name,
                             mail_templates.mfa_changed_email(user.full_name, enabled, f"{base}/account", ip=ip))


# ---------------------------------------------------------------- sessions

def issue_session(db: Session, user: User, *, family_id: str | None, user_agent: str | None,
                  ip: str | None) -> IssuedTokens:
    refresh = generate_token(48)
    now = utcnow()
    session = UserSession(
        id=new_uuid(),
        user_id=user.id,
        family_id=family_id or new_uuid(),
        refresh_token_hash=hash_token(refresh),
        user_agent=(user_agent or "")[:255] or None,
        ip_address=ip,
        created_at=now,
        last_used_at=now,
        expires_at=now + timedelta(days=settings.REFRESH_TOKEN_TTL_DAYS),
    )
    db.add(session)
    access, ttl = create_access_token(user.id, session.id, user.is_platform_admin)
    return IssuedTokens(user=user, access_token=access, expires_in=ttl, refresh_token=refresh, session=session)


@dataclass
class MfaChallenge:
    """Password accepted, second factor still needed. No session exists yet."""
    user: User
    token: str


def login(db: Session, *, email: str, password: str, user_agent: str | None,
          ip: str | None) -> IssuedTokens | MfaChallenge:
    user = get_user_by_email(db, email)
    if user is None:
        verify_password(password, DUMMY_PASSWORD_HASH)  # equalise timing
        raise Unauthorized("Incorrect email or password", code="INVALID_CREDENTIALS")
    if not verify_password(password, user.password_hash):
        audit_service.record(db, "user.login_failed", actor_user_id=user.id, target_type="user", target_id=user.id,
                             ip_address=ip)
        db.commit()
        if not user.has_password:
            raise Unauthorized("This account signs in with Google. Use Continue with Google, or reset your password "
                               "to set one.", code="GOOGLE_ACCOUNT")
        raise Unauthorized("Incorrect email or password", code="INVALID_CREDENTIALS")
    if not user.is_active:
        raise Forbidden("This account has been suspended", code="ACCOUNT_SUSPENDED")
    if password_needs_rehash(user.password_hash):
        user.password_hash = hash_password(password)
    if user.mfa_enabled:
        from app.services import mfa_service

        return MfaChallenge(user=user, token=mfa_service.create_challenge(db, user, ip))
    user.last_login_at = utcnow()
    issued = issue_session(db, user, family_id=None, user_agent=user_agent, ip=ip)
    audit_service.record(db, "user.login", actor_user_id=user.id, target_type="user", target_id=user.id,
                         ip_address=ip)
    return issued


def complete_mfa_login(db: Session, *, token: str, code: str, user_agent: str | None, ip: str | None) -> IssuedTokens:
    """Second login step: a valid challenge token plus a TOTP or recovery code opens the session."""
    from app.services import mfa_service

    user, method = mfa_service.verify_challenge(db, token, code, ip=ip)
    user.last_login_at = utcnow()
    issued = issue_session(db, user, family_id=None, user_agent=user_agent, ip=ip)
    audit_service.record(db, "user.login", actor_user_id=user.id, target_type="user", target_id=user.id,
                         ip_address=ip, meta={"mfa": method})
    return issued


def refresh(db: Session, *, refresh_token: str, user_agent: str | None, ip: str | None) -> IssuedTokens:
    """Rotate a refresh token. Presenting an already-rotated token revokes the entire family,
    because it means the token was copied."""
    session = db.scalar(
        select(UserSession).where(UserSession.refresh_token_hash == hash_token(refresh_token)).with_for_update()
    )
    if session is None:
        raise Unauthorized("Session expired. Please sign in again.", code="INVALID_REFRESH_TOKEN")
    now = utcnow()
    if session.revoked_at is not None:
        # Lost response: the browser sent this token, we rotated it, but the reply never arrived (a reload or
        # navigation aborted the request), so the browser still holds the old token. Within a short grace
        # window, and only while the successor has never been used, accept it once more: retire the unused
        # successor and issue a new one. A successor that was already used means the token was copied.
        successor = db.get(UserSession, session.replaced_by_id) if session.replaced_by_id else None
        grace = timedelta(seconds=settings.REFRESH_REUSE_GRACE_SECONDS)
        if (session.revoked_reason == "rotated" and session.revoked_at >= now - grace and successor is not None
                and successor.revoked_at is None and not _session_used(successor) and session.expires_at >= now):
            user = db.get(User, session.user_id)
            if user is not None and user.is_active and user.deleted_at is None:
                issued = issue_session(db, user, family_id=session.family_id, user_agent=user_agent, ip=ip)
                successor.revoked_at, successor.revoked_reason = now, "superseded"
                successor.replaced_by_id = issued.session.id
                session.replaced_by_id = issued.session.id
                return issued
        if session.revoked_reason == "rotated":
            revoke_family(db, session.user_id, session.family_id, reason="reuse_detected")
            audit_service.record(db, "user.refresh_token_reuse", actor_user_id=session.user_id,
                                 target_type="session", target_id=session.id, ip_address=ip)
            db.commit()
        raise Unauthorized("Session expired. Please sign in again.", code="INVALID_REFRESH_TOKEN")
    if session.expires_at < now:
        raise Unauthorized("Session expired. Please sign in again.", code="INVALID_REFRESH_TOKEN")
    user = db.get(User, session.user_id)
    if user is None or not user.is_active or user.deleted_at is not None:
        raise Unauthorized("Session expired. Please sign in again.", code="INVALID_REFRESH_TOKEN")
    issued = issue_session(db, user, family_id=session.family_id, user_agent=user_agent, ip=ip)
    session.revoked_at = now
    session.revoked_reason = "rotated"
    session.replaced_by_id = issued.session.id
    return issued


def revoke_family(db: Session, user_id: str, family_id: str, reason: str) -> None:
    db.execute(
        update(UserSession)
        .where(UserSession.user_id == user_id, UserSession.family_id == family_id, UserSession.revoked_at.is_(None))
        .values(revoked_at=utcnow(), revoked_reason=reason)
    )


def revoke_all_sessions(db: Session, user_id: str, reason: str, except_session_id: str | None = None) -> None:
    stmt = update(UserSession).where(UserSession.user_id == user_id, UserSession.revoked_at.is_(None))
    if except_session_id:
        stmt = stmt.where(UserSession.id != except_session_id)
    db.execute(stmt.values(revoked_at=utcnow(), revoked_reason=reason))
    # Apps connected to the account (the Claude connector) are signed out too: a password reset ends every way in.
    from app.services.connector.oauth import revoke_user_grants

    revoke_user_grants(db, user_id, reason)


def logout(db: Session, *, session_id: str | None, refresh_token: str | None) -> None:
    session = None
    if refresh_token:
        session = db.scalar(select(UserSession).where(UserSession.refresh_token_hash == hash_token(refresh_token)))
    if session is None and session_id:
        session = db.get(UserSession, session_id)
    if session is not None:
        revoke_family(db, session.user_id, session.family_id, reason="logout")


def get_active_session(db: Session, session_id: str) -> UserSession | None:
    s = db.get(UserSession, session_id)
    now = utcnow()
    if s is None or s.revoked_at is not None or s.expires_at < now:
        return None
    # Record the first use of a session's access token (one write per session, then every 5 minutes). Refresh
    # relies on it: a session that has been used was delivered, so replaying its predecessor is theft.
    if s.last_used_at is None or s.last_used_at <= s.created_at or s.last_used_at < now - timedelta(minutes=5):
        s.last_used_at = now
        db.commit()
    return s


def _session_used(s: UserSession) -> bool:
    return s.last_used_at is not None and s.last_used_at > s.created_at


def was_rotated(db: Session, session_id: str, user_id: str) -> bool:
    """True when the session ended only because its refresh token was rotated (its family lives on)."""
    s = db.get(UserSession, session_id)
    return bool(s and s.user_id == user_id and s.revoked_reason == "rotated" and s.expires_at >= utcnow())


# ---------------------------------------------------------------- password reset / change

def request_password_reset(db: Session, *, email: str, ip: str | None) -> None:
    """Always succeeds from the caller's point of view to prevent account enumeration."""
    user = get_user_by_email(db, email)
    if user is None or not user.is_active:
        return
    db.execute(
        update(PasswordReset)
        .where(PasswordReset.user_id == user.id, PasswordReset.used_at.is_(None))
        .values(used_at=utcnow())
    )
    token = generate_token()
    now = utcnow()
    db.add(PasswordReset(user_id=user.id, token_hash=hash_token(token), created_at=now, request_ip=ip,
                         expires_at=now + timedelta(minutes=settings.PASSWORD_RESET_TTL_MINUTES)))
    audit_service.record(db, "user.password_reset_requested", actor_user_id=user.id, target_type="user",
                         target_id=user.id, ip_address=ip)
    db.commit()
    url = f"{brand_links.user_frontend(user.id)}/reset-password?token={quote(token)}"
    with mail_templates.branded(brand_links.user_org(user.id)):
        enqueue_system_email("password_reset", user.email, user.full_name,
                             mail_templates.password_reset_email(user.full_name, url, ip=ip, at=now))


def reset_password(db: Session, *, token: str, new_password: str, ip: str | None) -> User:
    record = db.scalar(select(PasswordReset).where(PasswordReset.token_hash == hash_token(token)).with_for_update())
    if record is None or record.used_at is not None or record.expires_at < utcnow():
        raise ValidationFailed("This reset link is invalid or has expired", code="INVALID_TOKEN")
    user = db.get(User, record.user_id)
    if user is None or not user.is_active:
        raise ValidationFailed("This reset link is invalid or has expired", code="INVALID_TOKEN")
    record.used_at = utcnow()
    user.password_hash = hash_password(new_password)
    user.has_password = True
    # Completing a reset proves inbox ownership.
    if user.email_verified_at is None:
        user.email_verified_at = utcnow()
        _welcome_credit(db, user)
    revoke_all_sessions(db, user.id, reason="password_reset")
    audit_service.record(db, "user.password_reset", actor_user_id=user.id, target_type="user", target_id=user.id,
                         ip_address=ip)
    return user


def require_password_set(user: User) -> None:
    """Accounts created with Google have no password until one is set through the reset-password email."""
    if not user.has_password:
        raise AppError("You sign in with Google and haven't set a password yet. Set one first (Account, Password).",
                       code="PASSWORD_NOT_SET")


def change_password(db: Session, user: User, *, current_password: str, new_password: str,
                    current_session_id: str | None) -> None:
    require_password_set(user)
    if not verify_password(current_password, user.password_hash):
        raise AppError("Current password is incorrect", code="INVALID_PASSWORD")
    if current_password == new_password:
        raise ValidationFailed("New password must be different from the current password")
    user.password_hash = hash_password(new_password)
    revoke_all_sessions(db, user.id, reason="password_changed", except_session_id=current_session_id)
    audit_service.record(db, "user.password_changed", actor_user_id=user.id, target_type="user", target_id=user.id)
