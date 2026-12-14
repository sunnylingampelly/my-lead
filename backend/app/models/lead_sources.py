"""Lead sources: inbound lead webhooks (JustDial, IndiaMART, 99acres, MagicBricks, Housing.com, Google Ads lead
forms, Zapier/Make, a customer's own website). Each source has an unguessable public key in its URL; anything
posted there becomes (or updates) a contact. The delivery log keeps the most recent payloads per source so
customers can see what arrived and why something failed. Every table is tenant-scoped.
"""
from datetime import datetime

from sqlalchemy import JSON, Boolean, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.audience import TenantMixin
from app.models.base import Base, JSONText, TimestampMixin, UTCDateTime, uuid_pk
from app.utils.time import utcnow

LEAD_SOURCE_KINDS = ("generic", "facebook", "google_ads", "justdial", "indiamart", "99acres", "magicbricks", "housing",
                     "zapier")
DELIVERY_KEEP = 50  # deliveries kept per source; older ones are trimmed as new ones arrive


class LeadSource(TenantMixin, TimestampMixin, Base):
    __tablename__ = "lead_sources"
    __table_args__ = (
        UniqueConstraint("public_key", name="uq_lead_sources_public_key"),
        Index("ix_lead_sources_app_created", "application_id", "created_at"),
        Index("ix_lead_sources_pull_due", "pull_enabled", "next_pull_at"),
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
    # IndiaMART sources only: pull leads with the seller's Lead Manager CRM key (Pull API), for sellers who can't
    # set up IndiaMART's push. The key is Fernet-encrypted (app.core.crypto) and never returned; the hint is its
    # last four characters. See services/lead_sources/indiamart.py.
    pull_key_encrypted: Mapped[str | None] = mapped_column(String(500), nullable=True)
    pull_key_hint: Mapped[str | None] = mapped_column(String(8), nullable=True)
    pull_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # ok | error | rate_limited | paused (repeated key failures turned pulling off)
    pull_status: Mapped[str | None] = mapped_column(String(20), nullable=True)
    pull_error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # Leads up to this time have been pulled; the next window starts here (minus an overlap).
    pull_cursor: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    last_pulled_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)  # last call to IndiaMART
    next_pull_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    pull_auth_failures: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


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


class LeadSourceExternalId(TenantMixin, Base):
    """A portal's own id for a lead (IndiaMART's UNIQUE_QUERY_ID), once per source: the same enquiry pulled twice
    (overlapping windows) or both pushed and pulled becomes one lead. Kept for good, unlike the delivery log."""

    __tablename__ = "lead_source_external_ids"
    __table_args__ = (UniqueConstraint("source_id", "external_id", name="uq_lead_source_external_ids_source_ext"),)

    id: Mapped[str] = uuid_pk()
    source_id: Mapped[str] = mapped_column(ForeignKey("lead_sources.id", ondelete="CASCADE"), nullable=False)
    external_id: Mapped[str] = mapped_column(String(64), nullable=False)
    # push | pull
    via: Mapped[str] = mapped_column(String(8), nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)


class MetaLeadPage(TenantMixin, TimestampMixin, Base):
    """The Facebook Page behind a "Facebook & Instagram lead ads" source (one per source). Meta's leadgen webhook is
    routed by page_id, so a Page feeds one source at a time. The Page token is Fernet-encrypted and never returned.
    Between the Facebook Login callback and the person choosing a Page, the Pages they manage wait (encrypted) in
    pending_pages_encrypted for a few minutes."""

    __tablename__ = "meta_lead_pages"
    __table_args__ = (UniqueConstraint("source_id", name="uq_meta_lead_pages_source"),
                      Index("ix_meta_lead_pages_page", "page_id"))

    id: Mapped[str] = uuid_pk()
    source_id: Mapped[str] = mapped_column(ForeignKey("lead_sources.id", ondelete="CASCADE"), nullable=False)
    page_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    page_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    page_token_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    simulated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # pending (signed in, no Page chosen yet) | connected | disconnected | error
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending")
    last_error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # Lead form ids to accept; empty = every form on the Page.
    form_ids: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    pending_pages_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    pending_expires_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    connected_by_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    last_lead_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    # Leads created before this time have been fetched by the poller (missed webhooks are picked up from here).
    polled_until: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
