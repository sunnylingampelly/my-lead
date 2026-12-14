"""WhatsApp Business (Meta Cloud API). See services/whatsapp/.

* `WaAccount`: the business's WhatsApp number, connected through Meta's Embedded Signup (one per application). The
  Meta access token is encrypted at rest. `simulated` accounts never reach Meta (development, demos, tests).
* `WaTemplate`: a message template submitted to Meta for approval (needed to message people outside the 24-hour
  customer-service window, and for every bulk send).
* `WaConversation`: one thread per contact and number. `last_inbound_at` opens the 24-hour window for free-form
  replies.
* `WaMessage`: every message in or out, with Meta's delivery status. Campaign sends carry `campaign_id` (unique per
  campaign and contact, so a relaunch never sends twice).
* `WaCampaign`: a bulk send of one approved template to an audience (Pro)."""
from datetime import datetime
from decimal import Decimal

from sqlalchemy import JSON, Boolean, ForeignKey, Index, Integer, Numeric, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.audience import TenantMixin
from app.models.base import Base, TimestampMixin, UTCDateTime, uuid_pk
from app.utils.time import utcnow


class WaAccount(TenantMixin, TimestampMixin, Base):
    __tablename__ = "wa_accounts"
    __table_args__ = (UniqueConstraint("application_id", name="uq_wa_accounts_app"),
                      Index("ix_wa_accounts_phone_number", "phone_number_id"))

    id: Mapped[str] = uuid_pk()
    waba_id: Mapped[str] = mapped_column(String(64), nullable=False)
    phone_number_id: Mapped[str] = mapped_column(String(64), nullable=False)
    display_phone: Mapped[str | None] = mapped_column(String(40), nullable=True)
    verified_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    quality_rating: Mapped[str | None] = mapped_column(String(20), nullable=True)  # GREEN | YELLOW | RED
    messaging_limit: Mapped[str | None] = mapped_column(String(40), nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="connected")  # connected|disconnected
    access_token_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    pin_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)  # two-step PIN set at registration
    simulated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    connected_by_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    last_error: Mapped[str | None] = mapped_column(String(500), nullable=True)


class WaTemplate(TenantMixin, TimestampMixin, Base):
    __tablename__ = "wa_templates"
    __table_args__ = (UniqueConstraint("application_id", "name", "language", name="uq_wa_templates_app_name_lang"),)

    id: Mapped[str] = uuid_pk()
    name: Mapped[str] = mapped_column(String(120), nullable=False)  # lowercase_with_underscores (Meta's rule)
    language: Mapped[str] = mapped_column(String(10), nullable=False, default="en")
    category: Mapped[str] = mapped_column(String(20), nullable=False)  # MARKETING | UTILITY | AUTHENTICATION
    # {"header": {"type": "TEXT", "text": "..."} | None, "body": "Hi {{1}}", "footer": str | None,
    #  "buttons": [{"type": "QUICK_REPLY"|"URL"|"PHONE_NUMBER", "text": ..., "url"/"phone": ...}],
    #  "examples": ["Asha", ...]}
    components: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    variable_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # draft | pending | approved | rejected | paused | disabled
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="draft")
    meta_template_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    rejected_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    submitted_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    created_by_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)


class WaConversation(TenantMixin, TimestampMixin, Base):
    __tablename__ = "wa_conversations"
    __table_args__ = (UniqueConstraint("application_id", "wa_id", name="uq_wa_conversations_app_waid"),
                      Index("ix_wa_conversations_app_last", "application_id", "last_message_at"))

    id: Mapped[str] = uuid_pk()
    account_id: Mapped[str] = mapped_column(ForeignKey("wa_accounts.id", ondelete="CASCADE"), nullable=False)
    contact_id: Mapped[str | None] = mapped_column(ForeignKey("contacts.id", ondelete="SET NULL"), nullable=True,
                                                   index=True)
    wa_id: Mapped[str] = mapped_column(String(32), nullable=False)  # the person's number, digits only (Meta format)
    profile_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="open")  # open | closed
    assignee_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    last_inbound_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    last_message_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    preview: Mapped[str | None] = mapped_column(String(200), nullable=True)
    unread: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class WaCampaign(TenantMixin, TimestampMixin, Base):
    __tablename__ = "wa_campaigns"
    __table_args__ = (Index("ix_wa_campaigns_app_status", "application_id", "status"),)

    id: Mapped[str] = uuid_pk()
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    template_id: Mapped[str | None] = mapped_column(ForeignKey("wa_templates.id", ondelete="SET NULL"), nullable=True)
    # Template variables: {"1": {"field": "first_name", "fallback": "there"} | {"text": "Diwali"}}
    variables: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    audience: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="draft")
    hidden: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)  # automation step sends
    scheduled_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    recipient_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    excluded: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    currency: Mapped[str | None] = mapped_column(String(3), nullable=True)
    launched_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_by_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)


class WaMessage(TenantMixin, Base):
    __tablename__ = "wa_messages"
    __table_args__ = (UniqueConstraint("campaign_id", "contact_id", name="uq_wa_messages_campaign_contact"),
                      UniqueConstraint("idempotency_key", name="uq_wa_messages_idempotency_key"),
                      Index("ix_wa_messages_conversation", "conversation_id", "created_at"),
                      Index("ix_wa_messages_provider_id", "provider_message_id"),
                      Index("ix_wa_messages_campaign_status", "campaign_id", "status"))

    id: Mapped[str] = uuid_pk()
    conversation_id: Mapped[str | None] = mapped_column(ForeignKey("wa_conversations.id", ondelete="CASCADE"),
                                                        nullable=True)
    campaign_id: Mapped[str | None] = mapped_column(ForeignKey("wa_campaigns.id", ondelete="CASCADE"), nullable=True)
    contact_id: Mapped[str | None] = mapped_column(ForeignKey("contacts.id", ondelete="SET NULL"), nullable=True)
    to_wa_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    direction: Mapped[str] = mapped_column(String(3), nullable=False)  # in | out
    kind: Mapped[str] = mapped_column(String(20), nullable=False, default="text")  # text|template|image|document|...
    body: Mapped[str | None] = mapped_column(Text, nullable=True)
    template_id: Mapped[str | None] = mapped_column(ForeignKey("wa_templates.id", ondelete="SET NULL"), nullable=True)
    template_vars: Mapped[list | None] = mapped_column(JSON, nullable=True)
    media: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    category: Mapped[str | None] = mapped_column(String(20), nullable=True)  # marketing|utility|authentication|service
    provider_message_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="queued")
    error_code: Mapped[str | None] = mapped_column(String(40), nullable=True)
    error_message: Mapped[str | None] = mapped_column(String(500), nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    fee: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False, default=0)  # Lead Orbit's fee (wallet)
    author_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)
    sent_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    delivered_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    read_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    failed_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    next_attempt_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)  # campaign retry
    claimed_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)  # set when a sender takes it
    # One send per key (automation: workflow run + step), so a retried step never messages the person twice.
    idempotency_key: Mapped[str | None] = mapped_column(String(100), nullable=True)
