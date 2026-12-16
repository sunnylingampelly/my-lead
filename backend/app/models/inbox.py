"""Unified inbox, email side: replies from leads to email we sent, grouped into threads next to website chats.

InboundEmail is the intake log: every email that reached an inbound webhook, stored before processing (tenant
unknown until it is matched), with how it was classified (reply, auto-reply, bounce, spam) and matched (reply
token or In-Reply-To). Only real replies become EmailThreadMessage rows in an EmailThread.
"""
from datetime import datetime

from sqlalchemy import JSON, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.mysql import LONGTEXT
from sqlalchemy.orm import Mapped, mapped_column

from app.models.audience import TenantMixin
from app.models.base import Base, TimestampMixin, UTCDateTime, uuid_pk
from app.utils.time import utcnow


class InboundEmail(Base):
    __tablename__ = "inbound_emails"
    __table_args__ = (
        UniqueConstraint("provider", "provider_event_id", name="uq_inbound_emails_provider_event"),
        Index("ix_inbound_emails_app_received", "application_id", "received_at"),
        Index("ix_inbound_emails_status", "status", "received_at"),
        Index("ix_inbound_emails_message_id", "message_id_header"),
    )

    id: Mapped[str] = uuid_pk()
    provider: Mapped[str] = mapped_column(String(20), nullable=False)  # generic|ses|simulation (older rows: brevo)
    provider_event_id: Mapped[str] = mapped_column(String(255), nullable=False)
    # Set once matched to an email we sent.
    organization_id: Mapped[str | None] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"),
                                                        nullable=True)
    application_id: Mapped[str | None] = mapped_column(ForeignKey("applications.id", ondelete="CASCADE"),
                                                       nullable=True)
    # received|replied|ignored|unmatched|duplicate|failed
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="received")
    kind: Mapped[str | None] = mapped_column(String(20), nullable=True)  # reply|auto_reply|bounce|spam
    matched_by: Mapped[str | None] = mapped_column(String(20), nullable=True)  # token|in_reply_to
    email_message_id: Mapped[str | None] = mapped_column(ForeignKey("email_messages.id", ondelete="SET NULL"),
                                                         nullable=True)
    contact_id: Mapped[str | None] = mapped_column(ForeignKey("contacts.id", ondelete="SET NULL"), nullable=True)
    thread_id: Mapped[str | None] = mapped_column(ForeignKey("email_threads.id", ondelete="SET NULL"), nullable=True)
    from_email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    from_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    recipients: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    subject: Mapped[str | None] = mapped_column(String(500), nullable=True)
    message_id_header: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # The parsed message (headers, text, html, references) used for processing.
    parsed: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    # The original payload (raw MIME or provider JSON), kept for audits; never rendered.
    raw: Mapped[str | None] = mapped_column(Text().with_variant(LONGTEXT(), "mysql"), nullable=True)
    error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    received_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)
    processed_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)


class EmailThread(TenantMixin, TimestampMixin, Base):
    """An email conversation with one contact in the inbox: open (needs attention) | closed."""

    __tablename__ = "email_threads"
    __table_args__ = (
        Index("ix_email_threads_app_status", "application_id", "status", "last_message_at"),
        Index("ix_email_threads_app_updated", "application_id", "updated_at"),
        Index("ix_email_threads_contact", "contact_id"),
    )

    id: Mapped[str] = uuid_pk()
    contact_id: Mapped[str | None] = mapped_column(ForeignKey("contacts.id", ondelete="SET NULL"), nullable=True)
    subject: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    from_email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    from_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="open")  # open|closed
    assignee_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True,
                                                    index=True)
    # The sender used for the conversation (replies from the inbox go out from it when still verified).
    sender_id: Mapped[str | None] = mapped_column(ForeignKey("email_senders.id", ondelete="SET NULL"), nullable=True)
    # A reply to cold outreach: answers go out from this mailbox of the customer's (never the shared sending).
    outreach_mailbox_id: Mapped[str | None] = mapped_column(ForeignKey("outreach_mailboxes.id", ondelete="SET NULL"),
                                                            nullable=True)
    unread: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_message_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    last_message_preview: Mapped[str | None] = mapped_column(String(200), nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)


class EmailThreadMessage(TenantMixin, Base):
    """One email in a thread: direction in (the lead's reply) or out (a reply sent from the inbox)."""

    __tablename__ = "email_thread_messages"
    __table_args__ = (Index("ix_email_thread_messages_thread", "thread_id", "created_at"),)

    id: Mapped[str] = uuid_pk()
    thread_id: Mapped[str] = mapped_column(ForeignKey("email_threads.id", ondelete="CASCADE"), nullable=False)
    direction: Mapped[str] = mapped_column(String(3), nullable=False)  # in|out
    from_email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    from_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    to_email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    subject: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # The new text only (quoted history and signature removed), and the whole plain-text body.
    body: Mapped[str] = mapped_column(Text, nullable=False, default="")
    body_full: Mapped[str | None] = mapped_column(Text().with_variant(LONGTEXT(), "mysql"), nullable=True)
    message_id_header: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # in: the email of ours it answered; out: the email the inbox sent.
    email_message_id: Mapped[str | None] = mapped_column(ForeignKey("email_messages.id", ondelete="SET NULL"),
                                                         nullable=True)
    inbound_id: Mapped[str | None] = mapped_column(ForeignKey("inbound_emails.id", ondelete="SET NULL"),
                                                   nullable=True)
    author_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)
