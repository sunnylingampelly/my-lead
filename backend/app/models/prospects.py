"""Prospecting: find companies that fit an ideal-customer profile from free and open sources, read their public
websites, find decision makers, business emails and phones. Tenant-scoped, except the per-domain email cache (public
DNS facts) and the optional local Overture Maps places dataset (ProspectPlace).

Flow: ProspectSearch (the profile, run on demand or on a schedule) -> ProspectRun (one execution, its cost)
-> ProspectCompany (deduplicated by domain per application) -> ProspectSignal (facts with evidence) and
ProspectPerson (decision makers, their email and how sure we are it works) and ProspectFact (every email, phone,
social profile, job and other value found, with where and when and how it was found). Companies and people can be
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
    # auto|osm|wikidata|overture (older searches may say "dataforseo": treated as auto)
    source: Mapped[str] = mapped_column(String(20), nullable=False, default="auto")
    max_per_run: Mapped[int] = mapped_column(Integer, nullable=False, default=50)
    schedule: Mapped[str] = mapped_column(String(10), nullable=False, default="manual")  # manual|daily|weekly
    auto_verify: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)  # check emails (free DNS)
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
    # {"sources": {"osm": n, "wikidata": n, ...}, "merged": n, "notes": [...]}
    stats: Mapped[dict | None] = mapped_column(JSONText(), nullable=True)
    started_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)


class ProspectCompany(TenantMixin, TimestampMixin, Base):
    __tablename__ = "prospect_companies"
    __table_args__ = (UniqueConstraint("application_id", "domain", name="uq_prospect_companies_app_domain"),
                      Index("ix_prospect_companies_app_score", "application_id", "fit_score"),
                      Index("ix_prospect_companies_research", "research_status", "updated_at"),
                      Index("ix_prospect_companies_search", "search_id"),
                      Index("ix_prospect_companies_dedupe", "application_id", "dedupe_key"))

    id: Mapped[str] = uuid_pk()
    search_id: Mapped[str | None] = mapped_column(ForeignKey("prospect_searches.id", ondelete="SET NULL"),
                                                  nullable=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    # lower-case, no scheme or www; None until a website is identified
    domain: Mapped[str | None] = mapped_column(String(253), nullable=True)
    dedupe_key: Mapped[str | None] = mapped_column(String(255), nullable=True)  # normalised name|city
    website: Mapped[str | None] = mapped_column(String(500), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(40), nullable=True)  # E.164 when valid
    phone_valid: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    phone_type: Mapped[str | None] = mapped_column(String(20), nullable=True)  # mobile|fixed_line|toll_free|...
    address: Mapped[str | None] = mapped_column(String(500), nullable=True)
    city: Mapped[str | None] = mapped_column(String(100), nullable=True)
    country: Mapped[str | None] = mapped_column(String(2), nullable=True)
    category: Mapped[str | None] = mapped_column(String(120), nullable=True)
    industry: Mapped[str | None] = mapped_column(String(120), nullable=True)
    employees: Mapped[int | None] = mapped_column(Integer, nullable=True)
    latitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    longitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    logo_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    rating: Mapped[float | None] = mapped_column(Float, nullable=True)
    reviews: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # the first source: osm|wikidata|overture|simulated (older rows: dataforseo)
    source: Mapped[str] = mapped_column(String(20), nullable=False)
    source_ref: Mapped[str | None] = mapped_column(String(120), nullable=True)
    # every source record merged into this company: [{"source", "ref", "url", "at"}]
    sources: Mapped[list | None] = mapped_column(JSONText(), nullable=True)
    # where each shown value came from: {"website": {"source", "url", "method", "at"}, "phone": {...}, ...}
    field_sources: Mapped[dict | None] = mapped_column(JSONText(), nullable=True)
    matched_keyword: Mapped[str | None] = mapped_column(String(120), nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    tech: Mapped[list] = mapped_column(JSONText(), nullable=False, default=list)
    # queued|crawling|done|blocked (robots.txt)|no_website|unreachable|challenged|failed
    research_status: Mapped[str] = mapped_column(String(16), nullable=False, default="queued")
    research_error: Mapped[str | None] = mapped_column(String(300), nullable=True)
    crawl_pages: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    crawl_log: Mapped[list | None] = mapped_column(JSONText(), nullable=True)  # [{"url", "result"}]
    researched_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="new")  # new|excluded|promoted
    fit_score: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    score_breakdown: Mapped[list | None] = mapped_column(JSONText(), nullable=True)  # [{"code", "label", "points", "max"}]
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
    email_source_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # none|valid_domain|role|pattern_guess|no_mx|invalid_syntax|disposable (free checks, no SMTP probing);
    # older rows: guess|verified|risky|invalid|unknown
    email_status: Mapped[str] = mapped_column(String(16), nullable=False, default="none")
    email_checks: Mapped[dict | None] = mapped_column(JSONText(), nullable=True)  # mx, free_mail, role, ...
    verifier: Mapped[str | None] = mapped_column(String(20), nullable=True)
    verified_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    source_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    method: Mapped[str | None] = mapped_column(String(20), nullable=True)  # jsonld|name_title|inline|sentence
    linkedin_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="new")  # new|excluded|promoted
    contact_id: Mapped[str | None] = mapped_column(ForeignKey("contacts.id", ondelete="SET NULL"), nullable=True)


class ProspectEmailDomain(Base):
    """Per-domain email facts shared by all tenants (public DNS / published-address patterns)."""

    __tablename__ = "prospect_email_domains"

    domain: Mapped[str] = mapped_column(String(253), primary_key=True)
    mail_host: Mapped[str] = mapped_column(String(12), nullable=False)  # google|microsoft|gateway|other|none
    pattern: Mapped[str | None] = mapped_column(String(20), nullable=True)
    pattern_source: Mapped[str | None] = mapped_column(String(16), nullable=True)  # published|default
    catch_all: Mapped[bool | None] = mapped_column(Boolean, nullable=True)  # unknown: we never probe SMTP
    has_a: Mapped[bool | None] = mapped_column(Boolean, nullable=True)  # no MX but an address record (RFC 5321)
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


class ProspectFact(TenantMixin, Base):
    """One value found about a company (email, phone, social profile, job, ...) with its provenance: the source,
    the exact URL, how it was extracted and when. Deleted with the company (erasure)."""

    __tablename__ = "prospect_facts"
    __table_args__ = (Index("ix_prospect_facts_company", "company_id", "kind"),)

    id: Mapped[str] = uuid_pk()
    company_id: Mapped[str] = mapped_column(ForeignKey("prospect_companies.id", ondelete="CASCADE"), nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)  # email|phone|social|job|careers|website|logo
    value: Mapped[str] = mapped_column(String(500), nullable=False)
    label: Mapped[str | None] = mapped_column(String(160), nullable=True)  # e.g. linkedin, mobile, job location
    status: Mapped[str | None] = mapped_column(String(16), nullable=True)  # email check / phone validity
    detail: Mapped[dict | None] = mapped_column(JSONText(), nullable=True)
    source: Mapped[str] = mapped_column(String(20), nullable=False)  # website|osm|wikidata|overture|pattern|...
    source_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    method: Mapped[str | None] = mapped_column(String(24), nullable=True)  # mailto|text|obfuscated|cloudflare|...
    found_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)


class ProspectPlace(Base):
    """Optional local Overture Maps places (imported by an admin with `python -m app.cli import-overture-places`).
    Shared by all tenants: open data (CDLA Permissive 2.0), no customer data."""

    __tablename__ = "prospect_places"
    __table_args__ = (Index("ix_prospect_places_geo", "country", "latitude", "longitude"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True)  # Overture GERS id
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    category: Mapped[str | None] = mapped_column(String(120), nullable=True)
    categories: Mapped[str | None] = mapped_column(String(500), nullable=True)  # primary + alternates, space-separated
    website: Mapped[str | None] = mapped_column(String(500), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(40), nullable=True)
    email: Mapped[str | None] = mapped_column(String(254), nullable=True)
    socials: Mapped[list | None] = mapped_column(JSONText(), nullable=True)
    address: Mapped[str | None] = mapped_column(String(500), nullable=True)
    city: Mapped[str | None] = mapped_column(String(100), nullable=True)
    region: Mapped[str | None] = mapped_column(String(100), nullable=True)
    country: Mapped[str | None] = mapped_column(String(2), nullable=True)
    latitude: Mapped[float] = mapped_column(Float, nullable=False)
    longitude: Mapped[float] = mapped_column(Float, nullable=False)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    release: Mapped[str | None] = mapped_column(String(40), nullable=True)
    imported_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)
