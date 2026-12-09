"""Google Sheets sync: an application's Google account (connected once by an admin) and its feeds, each appending a
row to a spreadsheet Lead Orbit created whenever an event happens (a form submission, a new contact, a booking, a
won deal, a payment...). See services/integrations/sheets.py.

Lead Orbit only asks for `drive.file`: it can open and edit the spreadsheets it created, nothing else in the
person's Drive. Tokens are encrypted at rest (core/crypto.py)."""
from datetime import datetime

from sqlalchemy import JSON, Boolean, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.audience import TenantMixin
from app.models.base import Base, TimestampMixin, UTCDateTime, uuid_pk

SHEET_EVENTS = ("form.submitted", "contact.created", "lead.received", "booking.created", "deal.created", "deal.won",
                "payment.received")


class SheetsConnection(TenantMixin, TimestampMixin, Base):
    __tablename__ = "sheets_connections"

    # One per application.
    application_id: Mapped[str] = mapped_column(ForeignKey("applications.id", ondelete="CASCADE"), primary_key=True)
    connected_by_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="connected")  # connected|revoked
    account_email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    refresh_token_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    access_token_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    access_token_expires_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    last_error: Mapped[str | None] = mapped_column(String(255), nullable=True)


class SheetFeed(TenantMixin, TimestampMixin, Base):
    __tablename__ = "sheet_feeds"
    __table_args__ = (Index("ix_sheet_feeds_app_event", "application_id", "event", "enabled"),)

    id: Mapped[str] = uuid_pk()
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    event: Mapped[str] = mapped_column(String(40), nullable=False)
    # form.submitted feeds can be limited to one form (its answers become columns).
    form_id: Mapped[str | None] = mapped_column(ForeignKey("lead_forms.id", ondelete="CASCADE"), nullable=True)
    spreadsheet_id: Mapped[str] = mapped_column(String(100), nullable=False)
    spreadsheet_url: Mapped[str] = mapped_column(String(300), nullable=False)
    sheet_name: Mapped[str] = mapped_column(String(100), nullable=False, default="Sheet1")
    # [{"label": "Email", "path": "contact.email"}, ...]: the header row, in order.
    columns: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    rows_sent: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_row_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    last_error: Mapped[str | None] = mapped_column(String(255), nullable=True)
    last_error_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    created_by_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
