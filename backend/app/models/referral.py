"""Referrals (services/referrals.py): a business refers another one with its link; both get wallet credit once the
new business has paid for its first top-up and the payment wasn't refunded within the hold period."""
from datetime import datetime

from sqlalchemy import JSON, ForeignKey, Index, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UTCDateTime, uuid_pk


class Referral(TimestampMixin, Base):
    __tablename__ = "referrals"
    __table_args__ = (Index("ix_referrals_referrer", "referrer_organization_id", "status"),
                      Index("ix_referrals_due", "status", "reward_at"))

    id: Mapped[str] = uuid_pk()
    referrer_organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"),
                                                          nullable=False)
    # One referral per new business.
    referred_organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"),
                                                          nullable=False, unique=True)
    referred_user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    code: Mapped[str] = mapped_column(String(16), nullable=False)
    # pending (signed up) | qualified (paid; credit after the hold) | review (looks linked to the referrer: a super
    # admin decides) | rewarded | void (see void_reason)
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="pending")
    qualifying_payment_id: Mapped[str | None] = mapped_column(ForeignKey("payments.id", ondelete="SET NULL"),
                                                              nullable=True)
    qualified_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    reward_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    rewarded_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    void_reason: Mapped[str | None] = mapped_column(String(160), nullable=True)
    # What each side received, in its own wallet's currency.
    referrer_reward: Mapped[float | None] = mapped_column(Numeric(14, 2), nullable=True)
    referrer_currency: Mapped[str | None] = mapped_column(String(3), nullable=True)
    friend_reward: Mapped[float | None] = mapped_column(Numeric(14, 2), nullable=True)
    friend_currency: Mapped[str | None] = mapped_column(String(3), nullable=True)
    # The duplicate check (referrals.linked_signals): {"signals": [{"kind", "strength", "detail"}], "at"}, plus the
    # super admin's decision {"decision": "approved"|"rejected", "note"} when one was needed.
    checks: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    reviewed_by_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
