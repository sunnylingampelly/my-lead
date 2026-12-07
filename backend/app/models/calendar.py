"""Calendar sync for booking pages: each host connects their own Google Calendar.

* `CalendarConnection`: one per user and provider. The refresh token (and the short-lived access token) are
  encrypted at rest (core/crypto.py). A connection whose grant Google revoked or expired stays as a row with
  status "revoked" (tokens cleared) so the host is told once and the Account page can say "reconnect".
* `CalendarOAuthState`: one pending "Connect Google Calendar" attempt: single use, expires after 10 minutes, holds
  the PKCE code verifier (encrypted) and the hash of the browser-binding cookie.
* `CalendarBusyCache`: the host's busy intervals from Google's FreeBusy API for a day-aligned UTC window, kept for
  a couple of minutes so browsing a booking page doesn't call Google on every request.

Connections belong to a user, not a tenant: a person who hosts in several organizations connects once. What a
tenant can see of it is only "connected / not connected" for its own hosts (booking page editor)."""
from datetime import datetime

from sqlalchemy import JSON, Boolean, ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UTCDateTime, uuid_pk

CALENDAR_STATUSES = ("connected", "revoked")


class CalendarConnection(TimestampMixin, Base):
    __tablename__ = "calendar_connections"
    __table_args__ = (UniqueConstraint("user_id", "provider", name="uq_calendar_connections_user_provider"),)

    id: Mapped[str] = uuid_pk()
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    provider: Mapped[str] = mapped_column(String(16), nullable=False, default="google")
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="connected")  # connected|revoked
    account_email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    refresh_token_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    access_token_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    access_token_expires_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    scopes: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    # Where new booking events go ("primary" = the account's main calendar).
    calendar_id: Mapped[str] = mapped_column(String(255), nullable=False, default="primary")
    calendar_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Read the host's busy times from Google when computing free slots.
    check_conflicts: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    last_error: Mapped[str | None] = mapped_column(String(255), nullable=True)
    last_error_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    # Set when the host was told the grant stopped working (once per connection).
    revoked_notified_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    connected_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)


class CalendarOAuthState(Base):
    __tablename__ = "calendar_oauth_states"
    __table_args__ = (Index("ix_calendar_oauth_states_expires", "expires_at"),)

    id: Mapped[str] = uuid_pk()  # the nonce carried in the signed state
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    session_family_id: Mapped[str] = mapped_column(String(36), nullable=False)
    browser_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    code_verifier_encrypted: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)


class CalendarBusyCache(Base):
    __tablename__ = "calendar_busy_cache"
    __table_args__ = (UniqueConstraint("connection_id", "range_start", "range_end", name="uq_calendar_busy_cache_key"),
                      Index("ix_calendar_busy_cache_fetched", "fetched_at"))

    id: Mapped[str] = uuid_pk()
    connection_id: Mapped[str] = mapped_column(ForeignKey("calendar_connections.id", ondelete="CASCADE"),
                                               nullable=False)
    range_start: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    range_end: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    # [["<start ISO>", "<end ISO>"], ...] or null when Google couldn't be reached (a short negative cache).
    busy: Mapped[list | None] = mapped_column(JSON, nullable=True)
    fetched_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
