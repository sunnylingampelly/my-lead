"""The Claude connector (MCP): OAuth clients that registered themselves, one-time authorization codes, and the
connections a person approved. A connection belongs to one person in one application; its access and refresh tokens
are stored only as SHA-256 hashes (shown to the client once), like API keys.
"""
from datetime import datetime

from sqlalchemy import JSON, ForeignKey, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.audience import TenantMixin
from app.models.base import Base, TimestampMixin, UTCDateTime, uuid_pk

CONNECTOR_SCOPES = ("read", "write")


class OAuthClient(TimestampMixin, Base):
    """A client (Claude, Claude Code, another MCP client) registered through Dynamic Client Registration."""

    __tablename__ = "oauth_clients"
    __table_args__ = (UniqueConstraint("client_id", name="uq_oauth_clients_client_id"),)

    id: Mapped[str] = uuid_pk()
    client_id: Mapped[str] = mapped_column(String(64), nullable=False)
    client_name: Mapped[str] = mapped_column(String(120), nullable=False)
    redirect_uris: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    last_used_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)


class OAuthCode(TenantMixin, Base):
    """A one-time authorization code (PKCE), valid for a few minutes."""

    __tablename__ = "oauth_codes"
    __table_args__ = (UniqueConstraint("code_hash", name="uq_oauth_codes_code_hash"),)

    id: Mapped[str] = uuid_pk()
    code_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    client_id: Mapped[str] = mapped_column(String(64), nullable=False)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    redirect_uri: Mapped[str] = mapped_column(String(2000), nullable=False)
    code_challenge: Mapped[str] = mapped_column(String(128), nullable=False)
    scopes: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)


class ConnectorGrant(TenantMixin, TimestampMixin, Base):
    """A person's approved connection: what the client may do in one application, and its current tokens."""

    __tablename__ = "connector_grants"
    __table_args__ = (
        UniqueConstraint("access_hash", name="uq_connector_grants_access_hash"),
        UniqueConstraint("refresh_hash", name="uq_connector_grants_refresh_hash"),
        Index("ix_connector_grants_app_user", "application_id", "user_id"),
        Index("ix_connector_grants_prev_refresh_hash", "prev_refresh_hash"),
    )

    id: Mapped[str] = uuid_pk()
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    client_id: Mapped[str] = mapped_column(String(64), nullable=False)
    client_name: Mapped[str] = mapped_column(String(120), nullable=False)
    scopes: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    access_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    access_expires_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    refresh_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    refresh_expires_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    # The refresh token this one replaced, and when. If that old token is ever used again it was copied: the
    # connection ends (refresh token reuse detection), except within a few seconds of the swap (a client retry).
    prev_refresh_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    rotated_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    last_used_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
