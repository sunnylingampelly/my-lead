from datetime import datetime

from sqlalchemy import JSON, BigInteger, Boolean, ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, SoftDeleteMixin, TimestampMixin, UTCDateTime, uuid_pk


class User(TimestampMixin, SoftDeleteMixin, Base):
    __tablename__ = "users"

    id: Mapped[str] = uuid_pk()
    email: Mapped[str] = mapped_column(String(320), nullable=False, unique=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    full_name: Mapped[str] = mapped_column(String(150), nullable=False)
    timezone: Mapped[str] = mapped_column(String(64), nullable=False, default="UTC")
    email_verified_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    is_platform_admin: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # Platform staff role: super_admin (full control) | support (read-only) | None. Kept in step with is_platform_admin.
    platform_role: Mapped[str | None] = mapped_column(String(20), nullable=True)
    last_login_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    # Remembered so the UI can reopen the last organization/application the user worked in.
    last_organization_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    last_application_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    # Two-factor authentication (TOTP). Secrets are Fernet-encrypted (app.core.crypto). A pending secret is one
    # being set up that has not yet been confirmed with a code.
    mfa_secret: Mapped[str | None] = mapped_column(String(255), nullable=True)
    mfa_enabled_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    mfa_pending_secret: Mapped[str | None] = mapped_column(String(255), nullable=True)
    mfa_pending_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    # Last accepted TOTP time step: a code is never accepted twice (replay protection).
    mfa_last_step: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    mfa_failed_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    mfa_locked_until: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    # Email alerts per category ({"leads": false, ...}); a missing category means on. See app.services.email_alerts.
    email_alert_prefs: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # Push alerts per category, same keys and default (on) as email_alert_prefs. See app.services.web_push.
    push_alert_prefs: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # "Continue with Google": the linked Google account's stable subject id (never matched by email after linking).
    google_sub: Mapped[str | None] = mapped_column(String(255), nullable=True, unique=True)
    google_linked_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    # False for accounts created with Google until a password is set (password_hash is then an unusable random hash).
    has_password: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="1")

    sessions: Mapped[list["UserSession"]] = relationship(back_populates="user", cascade="all, delete-orphan")

    @property
    def email_verified(self) -> bool:
        return self.email_verified_at is not None

    @property
    def mfa_enabled(self) -> bool:
        return self.mfa_enabled_at is not None and bool(self.mfa_secret)

    @property
    def google_linked(self) -> bool:
        return bool(self.google_sub)


class UserRecoveryCode(Base):
    """One-time two-factor recovery codes. Only a SHA-256 hash of each code is stored."""

    __tablename__ = "user_recovery_codes"

    id: Mapped[str] = uuid_pk()
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    code_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)


class UserSession(Base):
    """A refresh-token session. Tokens rotate on every refresh; reuse of a rotated token
    revokes the whole family (likely theft)."""

    __tablename__ = "user_sessions"
    __table_args__ = (Index("ix_user_sessions_user_family", "user_id", "family_id"),)

    id: Mapped[str] = uuid_pk()
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    family_id: Mapped[str] = mapped_column(String(36), nullable=False)
    refresh_token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    user_agent: Mapped[str | None] = mapped_column(String(255), nullable=True)
    ip_address: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    last_used_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    revoked_reason: Mapped[str | None] = mapped_column(String(50), nullable=True)
    replaced_by_id: Mapped[str | None] = mapped_column(String(36), nullable=True)

    user: Mapped[User] = relationship(back_populates="sessions")


class EmailVerification(Base):
    __tablename__ = "email_verifications"

    id: Mapped[str] = uuid_pk()
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    email: Mapped[str] = mapped_column(String(320), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    # The 6-digit code in the same email (keyed hash; shorter life and a few attempts only).
    code_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    code_expires_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    code_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")


class PasswordReset(Base):
    __tablename__ = "password_resets"

    id: Mapped[str] = uuid_pk()
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    request_ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
