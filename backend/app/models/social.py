"""Messenger and Instagram DMs in the inbox (Meta). See services/social/.

* `SocialAccount`: a Facebook Page connected with Facebook Login, and the Instagram professional account linked to it
  (if any). The Page token is encrypted at rest. `simulated` accounts never reach Meta (before Meta approves the
  app, demos, tests).
* `SocialConversation`: one thread per person, channel and Page. The person is known by Meta's page-scoped id
  (PSID on Messenger, IGSID on Instagram); there is no email or phone, so a contact is linked only when the person
  shares one in a message or a team member saves them as a contact. `last_inbound_at` opens the 24-hour window.
* `SocialMessage`: every message in or out, with Meta's message id (unique, so a webhook retry is stored once)."""
from datetime import datetime

from sqlalchemy import JSON, Boolean, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.audience import TenantMixin
from app.models.base import Base, TimestampMixin, UTCDateTime, uuid_pk
from app.utils.time import utcnow


class SocialAccount(TenantMixin, TimestampMixin, Base):
    __tablename__ = "social_accounts"
    __table_args__ = (Index("ix_social_accounts_page", "page_id"), Index("ix_social_accounts_ig", "ig_user_id"),
                      Index("ix_social_accounts_app", "application_id", "status"))

    id: Mapped[str] = uuid_pk()
    page_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    page_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    page_token_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    ig_user_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    ig_username: Mapped[str | None] = mapped_column(String(100), nullable=True)
    messenger_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    instagram_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    simulated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending")  # pending|connected|disconnected|error
    last_error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # The Pages offered after Facebook Login, encrypted, while the person chooses one.
    pending_pages_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    pending_expires_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    connected_by_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    last_message_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)


class SocialConversation(TenantMixin, TimestampMixin, Base):
    __tablename__ = "social_conversations"
    __table_args__ = (UniqueConstraint("account_id", "channel", "external_user_id",
                                       name="uq_social_conversations_account_channel_user"),
                      Index("ix_social_conversations_app_last", "application_id", "status", "last_message_at"))

    id: Mapped[str] = uuid_pk()
    account_id: Mapped[str] = mapped_column(ForeignKey("social_accounts.id", ondelete="CASCADE"), nullable=False)
    channel: Mapped[str] = mapped_column(String(12), nullable=False)  # messenger | instagram
    external_user_id: Mapped[str] = mapped_column(String(64), nullable=False)  # PSID / IGSID
    contact_id: Mapped[str | None] = mapped_column(ForeignKey("contacts.id", ondelete="SET NULL"), nullable=True,
                                                   index=True)
    name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    username: Mapped[str | None] = mapped_column(String(100), nullable=True)  # Instagram handle
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="open")  # open | closed
    assignee_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True,
                                                    index=True)
    last_inbound_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    last_message_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    preview: Mapped[str | None] = mapped_column(String(200), nullable=True)
    unread: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    closed_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)


class SocialMessage(TenantMixin, Base):
    __tablename__ = "social_messages"
    __table_args__ = (UniqueConstraint("application_id", "external_id", name="uq_social_messages_app_external"),
                      Index("ix_social_messages_conversation", "conversation_id", "created_at"))

    id: Mapped[str] = uuid_pk()
    conversation_id: Mapped[str | None] = mapped_column(ForeignKey("social_conversations.id", ondelete="CASCADE"),
                                                        nullable=True)
    direction: Mapped[str] = mapped_column(String(3), nullable=False)  # in | out
    body: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Attachments: [{"type": "image"|"video"|"audio"|"file", "url": <Meta CDN url>, "storage_key", "mime_type",
    # "filename"}]; the file is copied to Lead Orbit's storage when it arrives (Meta's links expire).
    attachments: Mapped[list | None] = mapped_column(JSON, nullable=True)
    external_id: Mapped[str | None] = mapped_column(String(200), nullable=True)  # Meta's message id (mid)
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="sent")  # received|sending|sent|delivered|read|failed
    error_message: Mapped[str | None] = mapped_column(String(500), nullable=True)
    tag: Mapped[str | None] = mapped_column(String(20), nullable=True)  # HUMAN_AGENT when sent after 24 hours
    author_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)
