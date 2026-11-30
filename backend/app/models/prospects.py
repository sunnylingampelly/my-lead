"""Prospecting: find companies that fit an ideal-customer profile, research their websites, find decision makers
and verified email addresses. Tenant-scoped, except the per-domain email cache (public DNS facts).

Flow: ProspectSearch (the profile, run on demand or on a schedule) -> ProspectRun (one execution, its cost)
-> ProspectCompany (deduplicated by domain per application) -> ProspectSignal (facts with evidence) and
ProspectPerson (decision makers, their email and how sure we are it works). Companies and people can be
promoted into the CRM; ProspectExclusion is the application's do-not-contact list for prospecting.
"""
from datetime import datetime

from sqlalchemy import Boolean, Float, ForeignKey, Index, Integer, Numeric, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.audience import TenantMixin
from app.models.base import Base, JSONText, TimestampMixin, UTCDateTime, uuid_pk
from app.utils.time import utcnow


class ProspectSearch(TenantMixin, TimestampMixin, Base):
    __tablename__ = "prospect_searches"
    __table_args__ = (Index("ix_prospect_searches_due", "status", "next_run_at"),
                      Index("ix_prospect_searches_app", "application_id", "created_at"))

    id: Mapped[str] = uuid_pk()
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")  # active|paused
    # {"keywords": [...], "locations": [{"city", "country"}], "size": "...", "titles": [...], "hiring": [...]}
    criteria: Mapped[dict] = mapped_column(JSONText(), nullable=False)
    source: Mapped[str] = mapped_column(String(20), nullable=False, default="auto")  # auto|osm|dataforseo
    max_per_run: Mapped[int] = mapped_column(Integer, nullable=False, default=50)
    schedule: Mapped[str] = mapped_column(String(10), nullable=False, default="manual")  # manual|daily|weekly
    auto_verify: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    next_run_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    last_run_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    companies_found: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_by_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)


class ProspectRun(TenantMixin, Base):
    __tablename__ = "prospect_runs"
    __table_args__ = (Index("ix_prospect_runs_search", "search_id", "started_at"),)

    id: Mapped[str] = uuid_pk()
    search_id: Mapped[str] = mapped_column(ForeignKey("prospect_searches.id", ondelete="CASCADE"), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="running")  # running|done|failed|no_credit
    source: Mapped[str] = mapped_column(String(20), nullable=False)
    simulated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    queries: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    found: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    new_companies: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cost_usd: Mapped[float] = mapped_column(Numeric(12, 6), nullable=False, default=0)
    error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    started_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)


class ProspectCompany(TenantMixin, TimestampMixin, Base):
    __tablename__ = "prospect_companies"
    __table_args__ = (UniqueConstraint("application_id", "domain", name="uq_prospect_companies_app_domain"),
                      Index("ix_prospect_companies_app_score", "application_id", "fit_score"),
                      Index("ix_prospect_companies_research", "research_status", "updated_at"),
                      Index("ix_prospect_companies_search", "search_id"))

    id: Mapped[str] = uuid_pk()
    search_id: Mapped[str | None] = mapped_column(ForeignKey("prospect_searches.id", ondelete="SET NULL"),
                                                  nullable=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    domain: Mapped[str] = mapped_column(String(253), nullable=False)  # lower-case, no scheme or www
    website: Mapped[str | None] = mapped_column(String(500), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(40), nullable=True)
    address: Mapped[str | None] = mapped_column(String(500), nullable=True)
    city: Mapped[str | None] = mapped_column(String(100), nullable=True)
    country: Mapped[str | None] = mapped_column(String(2), nullable=True)
    category: Mapped[str | None] = mapped_column(String(120), nullable=True)
    rating: Mapped[float | None] = mapped_column(Float, nullable=True)
    reviews: Mapped[int | None] = mapped_column(Integer, nullable=True)
    source: Mapped[str] = mapped_column(String(20), nullable=False)  # osm|dataforseo|simulated
    source_ref: Mapped[str | None] = mapped_column(String(120), nullable=True)
    matched_keyword: Mapped[str | None] = mapped_column(String(120), nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    tech: Mapped[list] = mapped_column(JSONText(), nullable=False, default=list)
    # queued|done|unreachable|challenged|failed
    research_status: Mapped[str] = mapped_column(String(16), nullable=False, default="queued")
    research_error: Mapped[str | None] = mapped_column(String(300), nullable=True)
    researched_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="new")  # new|excluded|promoted
    fit_score: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    crm_company_id: Mapped[str | None] = mapped_column(ForeignKey("crm_companies.id", ondelete="SET NULL"), nullable=True)


class ProspectSignal(TenantMixin, Base):
    """One fact about a company, with how sure we are and where it came from."""

    __tablename__ = "prospect_signals"
    __table_args__ = (Index("ix_prospect_signals_company", "company_id", "code"),)

    id: Mapped[str] = uuid_pk()
    company_id: Mapped[str] = mapped_column(ForeignKey("prospect_companies.id", ondelete="CASCADE"), nullable=False)
    code: Mapped[str] = mapped_column(String(40), nullable=False)  # hiring|tech|ads|booking|careers_page|...
    label: Mapped[str] = mapped_column(String(200), nullable=False)
    value: Mapped[str | None] = mapped_column(String(500), nullable=True)
    confidence: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)
    evidence_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)


class ProspectPerson(TenantMixin, TimestampMixin, Base):
    __tablename__ = "prospect_people"
    __table_args__ = (Index("ix_prospect_people_company", "company_id"),
                      Index("ix_prospect_people_app_email", "application_id", "email"))

    id: Mapped[str] = uuid_pk()
    company_id: Mapped[str] = mapped_column(ForeignKey("prospect_companies.id", ondelete="CASCADE"), nullable=False)
    full_name: Mapped[str | None] = mapped_column(String(160), nullable=True)  # None for a general inbox
    first_name: Mapped[str | None] = mapped_column(String(80), nullable=True)
    last_name: Mapped[str | None] = mapped_column(String(80), nullable=True)
    title: Mapped[str | None] = mapped_column(String(160), nullable=True)
    seniority: Mapped[str] = mapped_column(String(12), nullable=False, default="other")  # owner|exec|manager|other|inbox
    email: Mapped[str | None] = mapped_column(String(254), nullable=True)
    email_source: Mapped[str | None] = mapped_column(String(16), nullable=True)  # published|pattern
    # none|guess|verified|risky|invalid|unknown
    email_status: Mapped[str] = mapped_column(String(12), nullable=False, default="none")
    verifier: Mapped[str | None] = mapped_column(String(20), nullable=True)
    verified_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    source_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="new")  # new|excluded|promoted
    contact_id: Mapped[str | None] = mapped_column(ForeignKey("contacts.id", ondelete="SET NULL"), nullable=True)


class ProspectEmailDomain(Base):
    """Per-domain email facts shared by all tenants (public DNS / published-address patterns)."""

    __tablename__ = "prospect_email_domains"

    domain: Mapped[str] = mapped_column(String(253), primary_key=True)
    mail_host: Mapped[str] = mapped_column(String(12), nullable=False)  # google|microsoft|gateway|other|none
    pattern: Mapped[str | None] = mapped_column(String(20), nullable=True)
    pattern_source: Mapped[str | None] = mapped_column(String(16), nullable=True)  # published|default
    catch_all: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    checked_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)


class ProspectExclusion(TenantMixin, Base):
    """Do-not-contact for prospecting: a whole domain (and its subdomains) or one address."""

    __tablename__ = "prospect_exclusions"
    __table_args__ = (UniqueConstraint("application_id", "kind", "value", name="uq_prospect_exclusions"),)

    id: Mapped[str] = uuid_pk()
    kind: Mapped[str] = mapped_column(String(8), nullable=False)  # domain|email
    value: Mapped[str] = mapped_column(String(254), nullable=False)
    reason: Mapped[str | None] = mapped_column(String(200), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)
