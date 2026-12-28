"""Websites built in Lead Orbit (the Puck editor in the app; services/sites). A site has pages whose content is Puck's
JSON; publishing copies each page's draft to its published copy, which the server renders to HTML itself from Lead
Orbit's own blocks (services/sites/render.py), so no customer HTML or script is ever served."""
from datetime import datetime

from sqlalchemy import JSON, Boolean, ForeignKey, Index, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.audience import TenantMixin
from app.models.base import Base, TimestampMixin, UTCDateTime, uuid_pk


class Site(TenantMixin, TimestampMixin, Base):
    __tablename__ = "sites"
    __table_args__ = (UniqueConstraint("subdomain", name="uq_sites_subdomain"),
                      UniqueConstraint("custom_domain", name="uq_sites_custom_domain"),
                      Index("ix_sites_app", "application_id"))

    id: Mapped[str] = uuid_pk()
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    subdomain: Mapped[str] = mapped_column(String(63), nullable=False)  # <subdomain>.SITES_BASE_DOMAIN
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="draft")  # draft|published
    template: Mapped[str | None] = mapped_column(String(40), nullable=True)
    # Look and shared parts: colours, font, logo, navigation button, footer, social links, chat widget.
    theme: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    settings: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    # A connected domain (www. is served too). From a domain bought in Lead Orbit (domain_id) its DNS is set
    # automatically; another domain is verified by a TXT record and its pointing at Lead Orbit.
    custom_domain: Mapped[str | None] = mapped_column(String(253), nullable=True)
    domain_id: Mapped[str | None] = mapped_column(ForeignKey("domains.id", ondelete="SET NULL"), nullable=True)
    domain_status: Mapped[str | None] = mapped_column(String(20), nullable=True)  # pending|active|failed
    domain_token: Mapped[str | None] = mapped_column(String(40), nullable=True)
    domain_checked_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    domain_served_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    published_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    created_by_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)


class SitePage(TenantMixin, TimestampMixin, Base):
    __tablename__ = "site_pages"
    __table_args__ = (UniqueConstraint("site_id", "slug", name="uq_site_pages_site_slug"),
                      Index("ix_site_pages_site", "site_id", "position"))

    id: Mapped[str] = uuid_pk()
    site_id: Mapped[str] = mapped_column(ForeignKey("sites.id", ondelete="CASCADE"), nullable=False)
    title: Mapped[str] = mapped_column(String(120), nullable=False)
    slug: Mapped[str] = mapped_column(String(80), nullable=False)  # "" is the home page
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    show_in_nav: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    seo_title: Mapped[str | None] = mapped_column(String(120), nullable=True)
    seo_description: Mapped[str | None] = mapped_column(String(300), nullable=True)
    data: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)  # Puck data (draft)
    published_data: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    published_title: Mapped[str | None] = mapped_column(String(120), nullable=True)
