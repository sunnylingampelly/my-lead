"""First-run onboarding: the industry an application sells to, the setup pack applied for it (with the ids of
what the pack created, so applying again is a no-op), the sample records it added, and per-user dismissal of the
dashboard's getting-started checklist."""
from datetime import datetime

from sqlalchemy import JSON, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.audience import TenantMixin
from app.models.base import Base, TimestampMixin, UTCDateTime, uuid_pk
from app.utils.time import utcnow


class ApplicationOnboarding(TenantMixin, TimestampMixin, Base):
    __tablename__ = "application_onboarding"
    __table_args__ = (UniqueConstraint("application_id", name="uq_application_onboarding_app"),)

    id: Mapped[str] = uuid_pk()
    industry: Mapped[str | None] = mapped_column(String(30), nullable=True)  # services/onboarding/packs.INDUSTRIES
    # {item key: {"ids": [...]}}: what the setup pack created or changed, so a re-apply skips it.
    applied: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    applied_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    # {"contact_ids": [...], "deal_ids": [...], "task_ids": [...], "tag_id": str, "tag_created": bool}
    sample: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)


class ChecklistDismissal(Base):
    """A user hid the getting-started checklist of an application (kept on the server, so it follows them)."""

    __tablename__ = "checklist_dismissals"
    __table_args__ = (UniqueConstraint("user_id", "application_id", name="uq_checklist_dismissals_user_app"),)

    id: Mapped[str] = uuid_pk()
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    application_id: Mapped[str] = mapped_column(ForeignKey("applications.id", ondelete="CASCADE"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)
