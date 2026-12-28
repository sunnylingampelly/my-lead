"""Domains bought inside Lead Orbit (registered in Lead Orbit's Namecheap account, paid from the wallet) and the
registrant details saved for the next purchase. See services/domains/service.py."""
from datetime import datetime

from sqlalchemy import JSON, Boolean, ForeignKey, Index, Integer, Numeric, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UTCDateTime, uuid_pk


class Domain(TimestampMixin, Base):
    """A domain the organization owns through Lead Orbit. It stays the organization's when the workspace that bought
    it is deleted (application_id becomes NULL and auto-renew stops), since it is registered for a year or more."""

    __tablename__ = "domains"
    __table_args__ = (UniqueConstraint("name", name="uq_domains_name"),
                      Index("ix_domains_app", "application_id", "status"),
                      Index("ix_domains_expires", "status", "expires_at"))

    id: Mapped[str] = uuid_pk()
    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False,
                                                 index=True)
    application_id: Mapped[str | None] = mapped_column(ForeignKey("applications.id", ondelete="SET NULL"),
                                                       nullable=True)
    name: Mapped[str] = mapped_column(String(253), nullable=False)  # lower case, no trailing dot
    tld: Mapped[str] = mapped_column(String(63), nullable=False)
    # pending (bought, not yet confirmed) | active | expired | failed (not registered; refunded)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending")
    provider: Mapped[str] = mapped_column(String(20), nullable=False, default="namecheap")  # namecheap|simulation
    provider_ref: Mapped[str | None] = mapped_column(String(40), nullable=True)  # Namecheap DomainID
    years: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    registered_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    auto_renew: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    privacy: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    locked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    premium: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # Lead Orbit's yearly renewal price when bought (wallet currency at purchase is in `currency`).
    renew_price: Mapped[float | None] = mapped_column(Numeric(12, 2), nullable=True)
    currency: Mapped[str | None] = mapped_column(String(3), nullable=True)
    # Custom nameservers (empty: Lead Orbit's DNS, editable in the app).
    nameservers: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    # The DNS records as last saved (Namecheap replaces the whole zone on each save, so this is also the undo copy;
    # in simulation it is the zone itself).
    records: Mapped[list | None] = mapped_column(JSON, nullable=True)
    # Days-before-expiry of the last reminder sent (30, 7, 1), so each is sent once a term.
    last_reminder_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    renewal_failed_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    renewal_error: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_by_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)


class DomainContact(TimestampMixin, Base):
    """The registrant (owner) details used for the organization's domains, saved after the first purchase. WHOIS
    privacy hides them from the public where the extension allows it."""

    __tablename__ = "domain_contacts"
    __table_args__ = (UniqueConstraint("organization_id", name="uq_domain_contacts_org"),)

    id: Mapped[str] = uuid_pk()
    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False)
    first_name: Mapped[str] = mapped_column(String(60), nullable=False)
    last_name: Mapped[str] = mapped_column(String(60), nullable=False)
    organization: Mapped[str | None] = mapped_column(String(120), nullable=True)
    email: Mapped[str] = mapped_column(String(255), nullable=False)
    phone: Mapped[str] = mapped_column(String(30), nullable=False)  # E.164
    address1: Mapped[str] = mapped_column(String(120), nullable=False)
    address2: Mapped[str | None] = mapped_column(String(120), nullable=True)
    city: Mapped[str] = mapped_column(String(60), nullable=False)
    state: Mapped[str] = mapped_column(String(60), nullable=False)
    postal_code: Mapped[str] = mapped_column(String(16), nullable=False)
    country: Mapped[str] = mapped_column(String(2), nullable=False)
