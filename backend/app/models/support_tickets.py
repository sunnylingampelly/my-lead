"""Help and support: tickets people raise from the app (Help > Contact support), answered by platform staff in the
admin console. See services/support.py.

* `SupportTicket`: one problem, with a category, a subject, a status and a priority. Belongs to the person who raised
  it (and the organization they were working in, when there was one).
* `SupportMessage`: the conversation. The first message is the description; staff can also add internal notes the
  customer never sees.
* `SupportAttachment`: optional files (screenshots, a PDF, a short screen recording) on a message, kept in the
  platform's file storage."""
from datetime import datetime

from sqlalchemy import Boolean, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UTCDateTime, uuid_pk
from app.utils.time import utcnow


class SupportTicket(TimestampMixin, Base):
    __tablename__ = "support_tickets"
    __table_args__ = (UniqueConstraint("number", name="uq_support_tickets_number"),
                      Index("ix_support_tickets_status_activity", "status", "last_activity_at"),
                      Index("ix_support_tickets_user", "user_id", "last_activity_at"))

    id: Mapped[str] = uuid_pk()
    number: Mapped[int] = mapped_column(Integer, nullable=False, )  # shown as LO-1001; unique (uq_support_tickets_number)
    organization_id: Mapped[str | None] = mapped_column(ForeignKey("organizations.id", ondelete="SET NULL"),
                                                        nullable=True, index=True)
    application_id: Mapped[str | None] = mapped_column(ForeignKey("applications.id", ondelete="SET NULL"),
                                                       nullable=True)
    user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    requester_name: Mapped[str | None] = mapped_column(String(160), nullable=True)
    requester_email: Mapped[str] = mapped_column(String(320), nullable=False)
    category: Mapped[str] = mapped_column(String(40), nullable=False)
    subject: Mapped[str] = mapped_column(String(200), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="open")  # open|in_progress|waiting|resolved|closed
    priority: Mapped[str] = mapped_column(String(10), nullable=False, default="normal")  # low|normal|high|urgent
    assigned_to_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    page_url: Mapped[str | None] = mapped_column(String(500), nullable=True)  # where they were in the app
    user_agent: Mapped[str | None] = mapped_column(String(300), nullable=True)
    last_activity_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)
    customer_unread: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)  # a staff reply they haven't seen
    staff_unread: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)  # new ticket or customer reply
    resolved_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    first_response_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)  # staff's first reply


class SupportMessage(Base):
    __tablename__ = "support_messages"

    id: Mapped[str] = uuid_pk()
    ticket_id: Mapped[str] = mapped_column(ForeignKey("support_tickets.id", ondelete="CASCADE"), nullable=False,
                                           index=True)
    author_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    author_role: Mapped[str] = mapped_column(String(10), nullable=False)  # customer|staff
    body: Mapped[str] = mapped_column(Text, nullable=False)
    internal: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)  # staff-only note
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)


class SupportAttachment(Base):
    __tablename__ = "support_attachments"

    id: Mapped[str] = uuid_pk()
    ticket_id: Mapped[str] = mapped_column(ForeignKey("support_tickets.id", ondelete="CASCADE"), nullable=False,
                                           index=True)
    message_id: Mapped[str | None] = mapped_column(ForeignKey("support_messages.id", ondelete="CASCADE"),
                                                   nullable=True)
    filename: Mapped[str] = mapped_column(String(200), nullable=False)
    content_type: Mapped[str] = mapped_column(String(100), nullable=False)
    size: Mapped[int] = mapped_column(Integer, nullable=False)
    storage_key: Mapped[str | None] = mapped_column(String(300), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)


class SupportSavedReply(TimestampMixin, Base):
    """A reply staff reuse (e.g. "How to verify your sender"). {first_name} becomes the customer's first name."""
    __tablename__ = "support_saved_replies"

    id: Mapped[str] = uuid_pk()
    title: Mapped[str] = mapped_column(String(80), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    created_by_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
