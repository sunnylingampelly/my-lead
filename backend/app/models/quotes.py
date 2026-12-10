"""Quotations and UPI payment requests sent from deals.

* crm_quote_settings: per application: the seller details printed on quotes (name, address, GSTIN), numbering,
  default terms and validity, and the UPI ID payments go to (straight to the business; Lead Orbit never holds money).
* crm_quotes: a numbered quotation for a deal with line items, totals, a public link the buyer opens to view,
  download (PDF), accept or decline, and pay by UPI.
* crm_payment_requests: "please pay ₹X" links from a deal (on their own or for an accepted quote). The payer pays by
  UPI and enters the transaction reference (UTR); the team checks it in their bank account and confirms.
"""
from datetime import date, datetime

from sqlalchemy import JSON, Boolean, Date, ForeignKey, Index, Integer, Numeric, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.audience import TenantMixin
from app.models.base import Base, UTCDateTime, uuid_pk
from app.utils.time import utcnow


class QuoteSettings(Base):
    __tablename__ = "crm_quote_settings"

    application_id: Mapped[str] = mapped_column(ForeignKey("applications.id", ondelete="CASCADE"), primary_key=True)
    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False)
    business_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    address: Mapped[str | None] = mapped_column(Text, nullable=True)
    gstin: Mapped[str | None] = mapped_column(String(15), nullable=True)
    email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(40), nullable=True)
    prefix: Mapped[str] = mapped_column(String(12), nullable=False, default="Q-")
    next_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    validity_days: Mapped[int] = mapped_column(Integer, nullable=False, default=15)
    default_tax_pct: Mapped[float] = mapped_column(Numeric(5, 2), nullable=False, default=0)
    terms: Mapped[str | None] = mapped_column(Text, nullable=True)
    upi_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    payee_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    # Move deals from quotes and payments: an accepted quote takes the deal to its last open stage with the quote's
    # total as the amount; payments confirmed for the full amount mark it won (services/crm/quotes.py).
    auto_deal_rules: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow, onupdate=utcnow)


class Quote(TenantMixin, Base):
    __tablename__ = "crm_quotes"
    __table_args__ = (
        UniqueConstraint("application_id", "number", name="uq_crm_quotes_app_number"),
        UniqueConstraint("token", name="uq_crm_quotes_token"),
        Index("ix_crm_quotes_deal", "deal_id", "created_at"),
        Index("ix_crm_quotes_app_status", "application_id", "status", "created_at"),
    )

    id: Mapped[str] = uuid_pk()
    deal_id: Mapped[str] = mapped_column(ForeignKey("crm_deals.id", ondelete="CASCADE"), nullable=False)
    contact_id: Mapped[str | None] = mapped_column(ForeignKey("contacts.id", ondelete="SET NULL"), nullable=True)
    number: Mapped[str] = mapped_column(String(30), nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    # draft | sent | accepted | declined (expired is worked out from valid_until)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="draft")
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="INR")
    # [{name, description, quantity, unit_price, discount_pct, tax_pct}]
    items: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    subtotal: Mapped[float] = mapped_column(Numeric(16, 2), nullable=False, default=0)
    discount_total: Mapped[float] = mapped_column(Numeric(16, 2), nullable=False, default=0)
    tax_total: Mapped[float] = mapped_column(Numeric(16, 2), nullable=False, default=0)
    total: Mapped[float] = mapped_column(Numeric(16, 2), nullable=False, default=0)
    buyer: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)  # name, company, email, phone, gstin, address
    seller: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)  # snapshot when sent
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    terms: Mapped[str | None] = mapped_column(Text, nullable=True)
    valid_until: Mapped[date | None] = mapped_column(Date, nullable=True)
    token: Mapped[str] = mapped_column(String(43), nullable=False)
    sent_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    viewed_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    accepted_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    accepted_by: Mapped[str | None] = mapped_column(String(120), nullable=True)
    declined_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    decline_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_by_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow, onupdate=utcnow)


class PaymentRequest(TenantMixin, Base):
    __tablename__ = "crm_payment_requests"
    __table_args__ = (
        UniqueConstraint("token", name="uq_crm_payment_requests_token"),
        Index("ix_crm_payment_requests_deal", "deal_id", "created_at"),
        Index("ix_crm_payment_requests_booking", "booking_id"),
        Index("ix_crm_payment_requests_app_status", "application_id", "status", "created_at"),
    )

    id: Mapped[str] = uuid_pk()
    # A deal's payment link, or the payment for a paid booking (exactly one of the two).
    deal_id: Mapped[str | None] = mapped_column(ForeignKey("crm_deals.id", ondelete="CASCADE"), nullable=True)
    booking_id: Mapped[str | None] = mapped_column(ForeignKey("bookings.id", ondelete="CASCADE"), nullable=True)
    quote_id: Mapped[str | None] = mapped_column(ForeignKey("crm_quotes.id", ondelete="SET NULL"), nullable=True)
    contact_id: Mapped[str | None] = mapped_column(ForeignKey("contacts.id", ondelete="SET NULL"), nullable=True)
    amount: Mapped[float] = mapped_column(Numeric(16, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="INR")
    note: Mapped[str | None] = mapped_column(String(200), nullable=True)
    upi_id: Mapped[str] = mapped_column(String(100), nullable=False)
    payee_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    # pending | claimed (payer entered a reference) | paid (team confirmed) | cancelled
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="pending")
    token: Mapped[str] = mapped_column(String(43), nullable=False)
    reference: Mapped[str | None] = mapped_column(String(40), nullable=True)
    payer_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    claimed_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    paid_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    confirmed_by_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    sent_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    created_by_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow, onupdate=utcnow)
