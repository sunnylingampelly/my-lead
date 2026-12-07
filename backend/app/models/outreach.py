"""Outreach: cold email sequences to prospects, sent ONLY from the customer's own mailboxes (SMTP + IMAP with an app
password), never through the platform's shared sending (Amazon SES / the campaign engine / system email).

OutreachMailbox (credentials encrypted at rest, daily cap, warm-up, spacing) -> OutreachSequence (steps, schedule,
mailboxes) -> OutreachEnrollment (one prospect address in one sequence) -> OutreachMessage (one step sent: also the
idempotency ledger, unique per enrollment and step) and OutreachReply (replies, auto-replies and bounces read from the
mailbox over IMAP). OutreachAcknowledgement records who accepted the cold-email compliance statement, and when.
"""
from datetime import datetime

from sqlalchemy import BigInteger, Boolean, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.audience import TenantMixin
from app.models.base import Base, JSONText, TimestampMixin, UTCDateTime, uuid_pk
from app.utils.time import utcnow

# Enrollments in these states hold the address: the same address is never in two live sequences of an application.
LIVE_STATUSES = ("queued", "pending_approval", "active", "needs_attention")


class OutreachMailbox(TenantMixin, TimestampMixin, Base):
    __tablename__ = "outreach_mailboxes"
    __table_args__ = (UniqueConstraint("application_id", "email", name="uq_outreach_mailboxes_app_email"),
                      Index("ix_outreach_mailboxes_status", "status", "last_checked_at"))

    id: Mapped[str] = uuid_pk()
    email: Mapped[str] = mapped_column(String(254), nullable=False)
    from_name: Mapped[str] = mapped_column(String(120), nullable=False)
    provider: Mapped[str] = mapped_column(String(20), nullable=False, default="custom")  # preset key
    smtp_host: Mapped[str] = mapped_column(String(253), nullable=False)
    smtp_port: Mapped[int] = mapped_column(Integer, nullable=False)
    smtp_security: Mapped[str] = mapped_column(String(8), nullable=False, default="ssl")  # ssl|starttls
    imap_host: Mapped[str] = mapped_column(String(253), nullable=False)
    imap_port: Mapped[int] = mapped_column(Integer, nullable=False)
    imap_security: Mapped[str] = mapped_column(String(8), nullable=False, default="ssl")  # ssl|starttls
    username: Mapped[str] = mapped_column(String(254), nullable=False)
    password_enc: Mapped[str] = mapped_column(Text, nullable=False)  # crypto.encrypt_str; never returned
    daily_cap: Mapped[int] = mapped_column(Integer, nullable=False, default=30)
    warmup: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    warmup_started_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    min_delay_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=120)
    max_delay_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=360)
    signature: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Sender's postal address / footer line, shown under every cold email (required before launch).
    footer: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="active")  # active|paused|error
    paused_reason: Mapped[str | None] = mapped_column(String(20), nullable=True)  # manual|bounces|auth|imap
    last_error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    last_tested_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    last_sent_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    next_send_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)  # random spacing
    imap_uidvalidity: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    imap_last_uid: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    last_checked_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    created_by_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)


class OutreachSequence(TenantMixin, TimestampMixin, Base):
    __tablename__ = "outreach_sequences"
    __table_args__ = (Index("ix_outreach_sequences_app", "application_id", "created_at"),
                      Index("ix_outreach_sequences_status", "status"))

    id: Mapped[str] = uuid_pk()
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="draft")  # draft|active|paused|completed
    # [{"subject": str, "body": str, "delay_days": int}]: step 1 is sent first, then each after its delay.
    steps: Mapped[list] = mapped_column(JSONText(), nullable=False, default=list)
    mailbox_ids: Mapped[list] = mapped_column(JSONText(), nullable=False, default=list)
    timezone: Mapped[str] = mapped_column(String(64), nullable=False, default="Asia/Kolkata")
    send_days: Mapped[list] = mapped_column(JSONText(), nullable=False, default=lambda: [0, 1, 2, 3, 4])  # Mon=0
    window_start: Mapped[str] = mapped_column(String(5), nullable=False, default="09:30")
    window_end: Mapped[str] = mapped_column(String(5), nullable=False, default="18:30")
    include_guessed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    review_first: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)  # approve step 1 per prospect
    ai_classify: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)  # metered reply classification
    footer: Mapped[str | None] = mapped_column(Text, nullable=True)  # overrides the mailbox footer when set
    launched_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    launched_by_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_by_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)


class OutreachAcknowledgement(TenantMixin, Base):
    """The cold-email compliance statement, accepted once per application before its first launch."""

    __tablename__ = "outreach_acknowledgements"
    __table_args__ = (UniqueConstraint("application_id", name="uq_outreach_acknowledgements_app"),)

    id: Mapped[str] = uuid_pk()
    user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    statement: Mapped[str] = mapped_column(Text, nullable=False)
    version: Mapped[str] = mapped_column(String(10), nullable=False)
    ip_address: Mapped[str | None] = mapped_column(String(64), nullable=True)
    accepted_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)


class OutreachEnrollment(TenantMixin, TimestampMixin, Base):
    __tablename__ = "outreach_enrollments"
    __table_args__ = (UniqueConstraint("sequence_id", "email_key", name="uq_outreach_enrollments_seq_email"),
                      # live_key = email_key while live, else NULL: one live sequence per address per application
                      UniqueConstraint("application_id", "live_key", name="uq_outreach_enrollments_live"),
                      Index("ix_outreach_enrollments_due", "status", "next_send_at"),
                      Index("ix_outreach_enrollments_app_email", "application_id", "email_key"),
                      Index("ix_outreach_enrollments_seq", "sequence_id", "status"))

    id: Mapped[str] = uuid_pk()
    sequence_id: Mapped[str] = mapped_column(ForeignKey("outreach_sequences.id", ondelete="CASCADE"), nullable=False)
    # Erasing a prospect (DPDP) removes its enrollments and their history.
    person_id: Mapped[str] = mapped_column(ForeignKey("prospect_people.id", ondelete="CASCADE"), nullable=False)
    company_id: Mapped[str] = mapped_column(ForeignKey("prospect_companies.id", ondelete="CASCADE"), nullable=False)
    email: Mapped[str] = mapped_column(String(254), nullable=False)
    email_key: Mapped[str] = mapped_column(String(254), nullable=False)  # lower-case
    live_key: Mapped[str | None] = mapped_column(String(254), nullable=True)
    # queued|pending_approval|active|needs_attention|replied|bounced|unsubscribed|completed|stopped|failed
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="queued")
    current_step: Mapped[int] = mapped_column(Integer, nullable=False, default=0)  # the next step to send (0-based)
    next_send_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    last_sent_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    mailbox_id: Mapped[str | None] = mapped_column(ForeignKey("outreach_mailboxes.id", ondelete="SET NULL"),
                                                   nullable=True)
    personal_line: Mapped[str | None] = mapped_column(Text, nullable=True)
    personal_line_status: Mapped[str] = mapped_column(String(10), nullable=False, default="none")  # none|pending|ready|failed
    # {"0": {"subject": ..., "body": ...}}: edits made in review, for this prospect only
    overrides: Mapped[dict | None] = mapped_column(JSONText(), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    approved_by_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    attention: Mapped[str | None] = mapped_column(String(300), nullable=True)  # why it needs attention
    stop_reason: Mapped[str | None] = mapped_column(String(200), nullable=True)
    replied_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    reply_class: Mapped[str | None] = mapped_column(String(20), nullable=True)
    contact_id: Mapped[str | None] = mapped_column(ForeignKey("contacts.id", ondelete="SET NULL"), nullable=True)
    added_by_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)


class OutreachMessage(TenantMixin, Base):
    """One step sent to one enrollment. Unique per (enrollment, step): a step is never sent twice."""

    __tablename__ = "outreach_messages"
    __table_args__ = (UniqueConstraint("enrollment_id", "step", name="uq_outreach_messages_enrollment_step"),
                      Index("ix_outreach_messages_mailbox", "mailbox_id", "sent_at"),
                      Index("ix_outreach_messages_msgid", "message_id_header"),
                      Index("ix_outreach_messages_seq", "sequence_id", "status"))

    id: Mapped[str] = uuid_pk()
    enrollment_id: Mapped[str] = mapped_column(ForeignKey("outreach_enrollments.id", ondelete="CASCADE"),
                                               nullable=False)
    sequence_id: Mapped[str] = mapped_column(ForeignKey("outreach_sequences.id", ondelete="CASCADE"), nullable=False)
    step: Mapped[int] = mapped_column(Integer, nullable=False)
    mailbox_id: Mapped[str | None] = mapped_column(ForeignKey("outreach_mailboxes.id", ondelete="SET NULL"),
                                                   nullable=True)
    to_email: Mapped[str] = mapped_column(String(254), nullable=False)
    subject: Mapped[str | None] = mapped_column(String(500), nullable=True)
    body_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    message_id_header: Mapped[str | None] = mapped_column(String(255), nullable=True)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="queued")  # queued|sending|sent|failed|bounced
    error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)
    sent_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    bounced_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)


class OutreachReply(TenantMixin, Base):
    """An email read from a mailbox over IMAP that answers our outreach: reply, auto_reply or bounce. Mail that
    matches nothing we sent is never stored (the rest of the mailbox stays private)."""

    __tablename__ = "outreach_replies"
    __table_args__ = (UniqueConstraint("mailbox_id", "uid_key", name="uq_outreach_replies_mailbox_uid"),
                      Index("ix_outreach_replies_enrollment", "enrollment_id"),
                      Index("ix_outreach_replies_app", "application_id", "received_at"))

    id: Mapped[str] = uuid_pk()
    mailbox_id: Mapped[str] = mapped_column(ForeignKey("outreach_mailboxes.id", ondelete="CASCADE"), nullable=False)
    uid_key: Mapped[str] = mapped_column(String(60), nullable=False)  # "<uidvalidity>:<uid>"
    enrollment_id: Mapped[str | None] = mapped_column(ForeignKey("outreach_enrollments.id", ondelete="SET NULL"),
                                                      nullable=True)
    message_id: Mapped[str | None] = mapped_column(ForeignKey("outreach_messages.id", ondelete="SET NULL"),
                                                   nullable=True)
    kind: Mapped[str] = mapped_column(String(12), nullable=False)  # reply|auto_reply|bounce
    classification: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # interested|not_interested|out_of_office|unsubscribe|other
    from_email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    subject: Mapped[str | None] = mapped_column(String(500), nullable=True)
    body: Mapped[str | None] = mapped_column(Text, nullable=True)
    message_id_header: Mapped[str | None] = mapped_column(String(500), nullable=True)
    thread_id: Mapped[str | None] = mapped_column(ForeignKey("email_threads.id", ondelete="SET NULL"), nullable=True)
    received_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)
