"""Saved views: a named set of list filters (the page's query string) a person keeps for the Leads or Deals list,
optionally shared with everyone in the application. See services/saved_views.py."""
from sqlalchemy import Boolean, ForeignKey, Index, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.audience import TenantMixin
from app.models.base import Base, TimestampMixin, uuid_pk


class SavedView(TenantMixin, TimestampMixin, Base):
    __tablename__ = "saved_views"
    __table_args__ = (Index("ix_saved_views_app_page", "application_id", "page"),)

    id: Mapped[str] = uuid_pk()
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    page: Mapped[str] = mapped_column(String(20), nullable=False)  # leads | deals
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    query: Mapped[str] = mapped_column(String(1000), nullable=False, default="")  # e.g. owner=me&stage=...
    shared: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)  # everyone in the application
