from datetime import datetime

from sqlalchemy import ForeignKey, Index, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, UTCDateTime, uuid_pk
from app.utils.time import utcnow


class Notification(Base):
    """In-app notification for one user. Links point inside the app; content never includes
    contact personal data."""

    __tablename__ = "notifications"
    __table_args__ = (Index("ix_notifications_user_created", "user_id", "created_at"),
                      Index("ix_notifications_user_unread", "user_id", "read_at"))

    id: Mapped[str] = uuid_pk()
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    organization_id: Mapped[str | None] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"),
                                                        nullable=True)
    application_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    type: Mapped[str] = mapped_column(String(40), nullable=False)  # import_completed|import_failed|member_joined|...
    level: Mapped[str] = mapped_column(String(10), nullable=False, default="info")  # info|success|warning|error
    title: Mapped[str] = mapped_column(String(160), nullable=False)
    body: Mapped[str | None] = mapped_column(String(500), nullable=True)
    link: Mapped[str | None] = mapped_column(String(255), nullable=True)
    read_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)


class EmailAlertSend(Base):
    """When the last alert email went to a user for one alert key (sha256 of type + link). Used only to throttle
    alert emails; see app.services.email_alerts. No foreign key on purpose: the row is written from its own session
    after another transaction committed, and must never wait on a lock some other open transaction holds on the
    user row (rows of deleted users are harmless hashes and timestamps)."""

    __tablename__ = "email_alert_sends"
    __table_args__ = (Index("ix_email_alert_sends_user_type_sent", "user_id", "type", "sent_at"),)

    user_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    alert_key: Mapped[str] = mapped_column(String(64), primary_key=True)
    type: Mapped[str] = mapped_column(String(40), nullable=False)
    sent_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)


class WebPushSubscription(Base):
    """One browser/device that receives a user's alerts as push notifications (see app.services.web_push). The
    endpoint is the push service URL the browser gave us; p256dh and auth are its public encryption keys (not
    secrets we own). Deleted when the push service says it is gone (404/410) or after repeated failures."""

    __tablename__ = "web_push_subscriptions"
    __table_args__ = (Index("ix_web_push_subscriptions_user", "user_id"),
                      UniqueConstraint("endpoint_hash", name="uq_web_push_subscriptions_endpoint_hash"))

    id: Mapped[str] = uuid_pk()
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    # Endpoints can be long; uniqueness is on their sha256 (an index on the full URL would exceed MySQL's limit).
    endpoint_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    endpoint: Mapped[str] = mapped_column(String(1024), nullable=False)
    p256dh: Mapped[str] = mapped_column(String(255), nullable=False)
    auth: Mapped[str] = mapped_column(String(64), nullable=False)
    user_agent: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)
    last_success_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    failure_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
