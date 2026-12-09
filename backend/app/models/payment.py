"""Wallet top-ups through a payment provider's hosted page, the organization's billing (tax) profile, the
GST tax invoices issued for confirmed payments, and refunds of those payments (with their credit notes or refund
receipts)."""
from datetime import datetime

from sqlalchemy import JSON, Boolean, ForeignKey, Index, Integer, Numeric, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UTCDateTime, uuid_pk
from app.utils.time import utcnow


class Payment(TimestampMixin, Base):
    __tablename__ = "payments"
    __table_args__ = (UniqueConstraint("provider", "provider_ref", name="uq_payments_provider_ref"),
                      Index("ix_payments_org_time", "organization_id", "created_at"))

    id: Mapped[str] = uuid_pk()
    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False)
    provider: Mapped[str] = mapped_column(String(20), nullable=False)  # stripe | razorpay
    # The wallet credit (taxable value). The customer pays gross_amount = amount + tax_amount.
    amount: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)
    tax_amount: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False, default=0, server_default="0")
    gross_amount: Mapped[float | None] = mapped_column(Numeric(12, 2), nullable=True)  # None on older rows: = amount
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending")  # pending|paid|failed|expired
    provider_ref: Mapped[str | None] = mapped_column(String(128), nullable=True)
    checkout_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    paid_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    failure_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # meta["tax"]: the GST breakdown and buyer snapshot fixed at checkout, used for the invoice.
    meta: Mapped[dict] = mapped_column("metadata", JSON, nullable=False, default=dict)
    created_by_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)


class BillingProfile(TimestampMixin, Base):
    """Who invoices are made out to. Required before an organization's first INR top-up."""

    __tablename__ = "billing_profiles"

    id: Mapped[str] = uuid_pk()
    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False,
                                                 unique=True)
    legal_name: Mapped[str] = mapped_column(String(200), nullable=False)
    gstin: Mapped[str | None] = mapped_column(String(15), nullable=True)  # None: unregistered (B2C)
    address: Mapped[str] = mapped_column(String(500), nullable=False)
    city: Mapped[str | None] = mapped_column(String(100), nullable=True)
    state_code: Mapped[str | None] = mapped_column(String(2), nullable=True)  # GST state code (India)
    pin_code: Mapped[str | None] = mapped_column(String(10), nullable=True)
    country: Mapped[str] = mapped_column(String(2), nullable=False, default="IN")
    email: Mapped[str] = mapped_column(String(320), nullable=False)
    # UAE buyers: Tax Registration Number (15 digits, starts with 100) and emirate. Invoices are reverse charge.
    trn: Mapped[str | None] = mapped_column(String(15), nullable=True)
    emirate: Mapped[str | None] = mapped_column(String(40), nullable=True)
    updated_by_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)


class InvoiceSequence(Base):
    """The last number used per series and Indian financial year. Incremented under a row lock in the same
    transaction that confirms the payment, so numbers are gap-free and unique."""

    __tablename__ = "invoice_sequences"

    series: Mapped[str] = mapped_column(String(12), primary_key=True)  # invoice | receipt | credit_note | refund
    financial_year: Mapped[str] = mapped_column(String(7), primary_key=True)  # 2026-27
    last_number: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class Invoice(Base):
    """An issued tax invoice (or credit note). Immutable: every value printed on the PDF is stored here, and the
    PDF is regenerated from these values. Kept if the organization is deleted (tax records)."""

    __tablename__ = "invoices"
    __table_args__ = (UniqueConstraint("number", name="uq_invoices_number"),
                      UniqueConstraint("payment_id", "doc_type", name="uq_invoices_payment_doc"),
                      Index("ix_invoices_org_issued", "organization_id", "issued_at"))

    id: Mapped[str] = uuid_pk()
    organization_id: Mapped[str | None] = mapped_column(ForeignKey("organizations.id", ondelete="SET NULL"),
                                                        nullable=True)
    payment_id: Mapped[str | None] = mapped_column(ForeignKey("payments.id", ondelete="SET NULL"), nullable=True)
    # invoice (tax invoice or payment receipt) | credit_note (refund, GST-registered) | refund (refund receipt)
    doc_type: Mapped[str] = mapped_column(String(12), nullable=False, default="invoice")
    original_invoice_id: Mapped[str | None] = mapped_column(ForeignKey("invoices.id", ondelete="SET NULL"),
                                                            nullable=True)  # credit notes, refund receipts
    number: Mapped[str] = mapped_column(String(20), nullable=False)
    financial_year: Mapped[str] = mapped_column(String(7), nullable=False)
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    issued_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    # intra_state (CGST+SGST/UTGST) | inter_state (IGST) | export_lut (zero-rated)
    tax_treatment: Mapped[str] = mapped_column(String(12), nullable=False)
    place_of_supply: Mapped[str] = mapped_column(String(80), nullable=False)
    sac: Mapped[str] = mapped_column(String(10), nullable=False)
    description: Mapped[str] = mapped_column(String(255), nullable=False)
    taxable_value: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)
    gst_rate: Mapped[float] = mapped_column(Numeric(5, 2), nullable=False)
    cgst: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False, default=0)
    sgst: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False, default=0)  # SGST or UTGST
    igst: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False, default=0)
    total: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)
    seller: Mapped[dict] = mapped_column(JSON, nullable=False)  # snapshot: legal_name, gstin, address, state, pan, lut
    buyer: Mapped[dict] = mapped_column(JSON, nullable=False)  # snapshot of the billing profile
    payment_reference: Mapped[str | None] = mapped_column(String(160), nullable=True)
    emailed_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)


class PaymentRefund(TimestampMixin, Base):
    """A refund of a paid top-up back to the customer's payment method, started by a platform admin.

    `amount` is what goes back to the customer (inclusive of GST, at most the gross paid less earlier refunds);
    `wallet_amount` is the wallet credit taken back for it (the taxable share). The wallet is debited when the refund
    is accepted by the provider and credited back if the provider later cancels or rejects it. The credit note
    (GST-registered) or refund receipt is issued once the provider reports the refund as successful."""

    __tablename__ = "payment_refunds"
    __table_args__ = (UniqueConstraint("provider", "provider_refund_ref", name="uq_payment_refunds_provider_ref"),
                      Index("ix_payment_refunds_payment", "payment_id", "created_at"),
                      Index("ix_payment_refunds_status", "status", "created_at"))

    id: Mapped[str] = uuid_pk()
    organization_id: Mapped[str | None] = mapped_column(ForeignKey("organizations.id", ondelete="SET NULL"),
                                                        nullable=True)
    payment_id: Mapped[str] = mapped_column(ForeignKey("payments.id", ondelete="CASCADE"), nullable=False)
    provider: Mapped[str] = mapped_column(String(20), nullable=False)  # cashfree
    # The refund_id we send to the provider (letters and digits only, 3-40 characters).
    provider_refund_ref: Mapped[str] = mapped_column(String(40), nullable=False)
    provider_refund_id: Mapped[str | None] = mapped_column(String(64), nullable=True)  # cf_refund_id
    amount: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)
    wallet_amount: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="pending")  # pending|success|failed
    provider_status: Mapped[str | None] = mapped_column(String(30), nullable=True)
    reason: Mapped[str] = mapped_column(String(200), nullable=False)
    allow_negative: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    failure_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # The credit note or refund receipt (issued on success).
    document_id: Mapped[str | None] = mapped_column(ForeignKey("invoices.id", ondelete="SET NULL"), nullable=True)
    processed_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    meta: Mapped[dict] = mapped_column("metadata", JSON, nullable=False, default=dict)
    created_by_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)


class PaymentMandate(TimestampMixin, Base):
    """A UPI AutoPay mandate (Cashfree on-demand subscription): lets Lead Orbit top up the wallet without the
    customer paying by hand, for a Pro renewal the wallet cannot cover and when the balance falls below a level
    they choose. Each debit is an ordinary Payment, credited only once Cashfree's API confirms it."""

    __tablename__ = "payment_mandates"
    __table_args__ = (UniqueConstraint("provider", "subscription_ref", name="uq_payment_mandates_ref"),
                      Index("ix_payment_mandates_org", "organization_id", "status"))

    id: Mapped[str] = uuid_pk()
    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False)
    provider: Mapped[str] = mapped_column(String(20), nullable=False, default="cashfree")
    subscription_ref: Mapped[str] = mapped_column(String(128), nullable=False)  # our subscription_id at Cashfree
    provider_id: Mapped[str | None] = mapped_column(String(128), nullable=True)  # cf_subscription_id
    # pending (waiting for the customer / bank) | active | on_hold | cancelled | failed | expired
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending")
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="INR")
    max_amount: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)  # largest single debit (incl. GST)
    auto_renew: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    auto_recharge: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    recharge_below: Mapped[float | None] = mapped_column(Numeric(12, 2), nullable=True)
    recharge_amount: Mapped[float | None] = mapped_column(Numeric(12, 2), nullable=True)  # wallet credit, excl. GST
    activated_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    cancelled_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    last_charge_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    meta: Mapped[dict] = mapped_column("metadata", JSON, nullable=False, default=dict)
    created_by_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
