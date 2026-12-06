"""Lead sources: inbound lead webhooks (JustDial, IndiaMART, 99acres, MagicBricks, Housing.com, Google Ads lead
forms, Zapier/Make, a customer's own website). Each source has an unguessable public key in its URL; anything
posted there becomes (or updates) a contact. The delivery log keeps the most recent payloads per source so
customers can see what arrived and why something failed. Every table is tenant-scoped.
"""
from datetime import datetime

from sqlalchemy import JSON, Boolean, ForeignKey, Index, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.audience import TenantMixin
from app.models.base import Base, JSONText, TimestampMixin, UTCDateTime, uuid_pk
from app.utils.time import utcnow

LEAD_SOURCE_KINDS = ("generic", "google_ads", "justdial", "indiamart", "99acres", "magicbricks", "housing", "zapier")
DELIVERY_KEEP = 50  # deliveries kept per source; older ones are trimmed as new ones arrive


class LeadSource(TenantMixin, TimestampMixin, Base):
    __tablename__ = "lead_sources"
    __table_args__ = (
        UniqueConstraint("public_key", name="uq_lead_sources_public_key"),
        Index("ix_lead_sources_app_created", "application_id", "created_at"),
    )

    id: Mapped[str] = uuid_pk()
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    kind: Mapped[str] = mapped_column(String(20), nullable=False, default="generic")
    # The secret in the webhook URL (never the primary key). Rotating it breaks the old URL.
    public_key: Mapped[str] = mapped_column(String(48), nullable=False)
    # Google Ads lead form webhooks send this "key" back in every payload (`google_key`); it must match.
    verify_key: Mapped[str | None] = mapped_column(String(100), nullable=True)
    # Incoming field name (normalised: lower case, non-alphanumerics as "_") -> target:
    # a contact field (first_name, email, phone, ...), "full_name", "message", "attr:<custom key>", "tag",
    # "note" or "ignore". Unlisted fields are mapped automatically.
    field_mapping: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    tag_ids: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    owner_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    notify_user_ids: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    last_received_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    received_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_by_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)


class LeadSourceDelivery(TenantMixin, Base):
    """One received payload. Only the newest DELIVERY_KEEP rows per source are kept."""

    __tablename__ = "lead_source_deliveries"
    __table_args__ = (Index("ix_lead_source_deliveries_source_created", "source_id", "created_at"),)

    id: Mapped[str] = uuid_pk()
    source_id: Mapped[str] = mapped_column(ForeignKey("lead_sources.id", ondelete="CASCADE"), nullable=False)
    # ok | error | rejected
    status: Mapped[str] = mapped_column(String(12), nullable=False)
    message: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # created | updated | None
    outcome: Mapped[str | None] = mapped_column(String(12), nullable=True)
    is_test: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    payload: Mapped[dict | list | None] = mapped_column(JSONText(), nullable=True)
    contact_id: Mapped[str | None] = mapped_column(ForeignKey("contacts.id", ondelete="SET NULL"), nullable=True)
    ip_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)
