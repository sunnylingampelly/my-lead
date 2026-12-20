"""Agencies, Phases 2 to 4 (docs/AGENCY_MODEL.md): client templates, client reports, the agency's brand and custom
domains (white label), and handing a client workspace over to its own organization (or into an agency)."""
from datetime import datetime

from sqlalchemy import JSON, Boolean, ForeignKey, Index, Integer, Numeric, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.audience import TenantMixin
from app.models.base import Base, JSONText, TimestampMixin, UTCDateTime, uuid_pk


class AppTemplate(TimestampMixin, Base):
    """A workspace's setup saved to be applied to other workspaces (services/agency/templates.py). The payload holds
    configuration only (pipelines, fields, forms, workflows, bots, pages, agents...), never contacts, secrets or
    connected accounts, already cleaned when saved."""

    __tablename__ = "app_templates"
    __table_args__ = (Index("ix_app_templates_org", "organization_id", "created_at"),)

    id: Mapped[str] = uuid_pk()
    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(String(500), nullable=True)
    source_application_id: Mapped[str | None] = mapped_column(ForeignKey("applications.id", ondelete="SET NULL"),
                                                               nullable=True)
    schema_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    payload: Mapped[dict] = mapped_column(JSONText(), nullable=False)
    summary: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)  # items per kind, for the list
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_by_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)


class ClientReport(TenantMixin, TimestampMixin, Base):
    """The scheduled report for one client workspace: emailed weekly or monthly, and readable through a share link
    (services/agency/reports.py)."""

    __tablename__ = "client_reports"
    __table_args__ = (UniqueConstraint("application_id", name="uq_client_reports_application_id"),
                      Index("ix_client_reports_next_run", "enabled", "next_run_at"))

    id: Mapped[str] = uuid_pk()
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    frequency: Mapped[str] = mapped_column(String(10), nullable=False, default="monthly")  # weekly|monthly
    recipient_user_ids: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    extra_emails: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    sections: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    ad_spend: Mapped[float | None] = mapped_column(Numeric(12, 2), nullable=True)  # entered by the agency, per period
    ad_spend_currency: Mapped[str | None] = mapped_column(String(3), nullable=True)
    share_token_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, unique=True)
    share_expires_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    last_sent_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    next_run_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    created_by_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)


class AgencyBrand(TimestampMixin, Base):
    """The agency's own brand (white label): shown instead of Lead Orbit to its team, its clients and their
    customers (services/agency/brand.py)."""

    __tablename__ = "agency_brands"

    id: Mapped[str] = uuid_pk()
    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False,
                                                 unique=True)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    logo_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    logo_dark_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    favicon_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    primary_color: Mapped[str] = mapped_column(String(7), nullable=False, default="#4f46e5")
    support_email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    support_url: Mapped[str | None] = mapped_column(String(500), nullable=True)


class AgencyDomain(TimestampMixin, Base):
    """A custom address for the agency's app (e.g. crm.agency.com). It serves the agency's brand once its DNS points
    at us and the verification TXT record is found (services/agency/domains.py)."""

    __tablename__ = "agency_domains"
    __table_args__ = (Index("ix_agency_domains_org", "organization_id"),)

    id: Mapped[str] = uuid_pk()
    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False)
    domain: Mapped[str] = mapped_column(String(253), nullable=False, unique=True)
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="pending")  # pending|active|failed|suspended
    verify_token: Mapped[str] = mapped_column(String(48), nullable=False)
    verified_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    last_checked_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    error: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # When the web server last confirmed it serves this address (infrastructure/scripts/agency-domain.sh sync).
    served_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)


class ClientTransfer(TimestampMixin, Base):
    """Moving a workspace between organizations: an agency handing a client over to the client's own organization
    ("out"), or a business inviting an agency to run one of its workspaces ("in") (services/agency/transfers.py)."""

    __tablename__ = "client_transfers"
    __table_args__ = (Index("ix_client_transfers_app", "application_id", "status"),)

    id: Mapped[str] = uuid_pk()
    application_id: Mapped[str] = mapped_column(ForeignKey("applications.id", ondelete="CASCADE"), nullable=False)
    from_organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"),
                                                      nullable=False)
    to_organization_id: Mapped[str | None] = mapped_column(ForeignKey("organizations.id", ondelete="SET NULL"),
                                                           nullable=True)
    direction: Mapped[str] = mapped_column(String(4), nullable=False)  # out | in
    email: Mapped[str] = mapped_column(String(320), nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="pending")  # pending|done|cancelled
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    requested_by_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    accepted_by_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    moved: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)  # rows moved per table, for the audit
