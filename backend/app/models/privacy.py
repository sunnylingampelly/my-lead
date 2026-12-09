"""DPDP (India's Digital Personal Data Protection Act 2023 and DPDP Rules 2025) records.

Lead Orbit's customers are the Data Fiduciaries; Lead Orbit processes personal data on their behalf. These tables
hold what a fiduciary needs to show and honour consent and data-principal rights:

* consent_events: an append-only ledger of every consent given, withdrawn or updated, per purpose, with the notice
  version and the exact wording shown. Rows are never updated except to pseudonymise the contact reference when the
  contact is erased (the evidence of consent and withdrawal outlives the person's data).
* privacy_settings: the application's privacy notice, grievance contact, request deadline and retention policy.
* privacy_requests (+ privacy_request_events): requests from data principals (access, correction, erasure,
  grievance, nomination, withdrawal) with due dates and an audit trail.
* privacy_verifications: one-time codes and short sessions for the public "Manage my data" page.
* retention_notices: the 48-hour notice sent before an inactive contact is erased by the retention policy.
"""
from datetime import datetime

from sqlalchemy import JSON, Boolean, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.audience import TenantMixin
from app.models.base import Base, UTCDateTime, uuid_pk
from app.utils.time import utcnow


class ConsentEvent(TenantMixin, Base):
    __tablename__ = "consent_events"
    __table_args__ = (
        Index("ix_consent_events_contact", "contact_id", "created_at"),
        Index("ix_consent_events_app_created", "application_id", "created_at"),
        Index("ix_consent_events_subject", "subject_ref"),
    )

    id: Mapped[str] = uuid_pk()
    # No foreign key: the ledger outlives the contact. Set to NULL (and subject_ref filled) when erased.
    contact_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    subject_ref: Mapped[str | None] = mapped_column(String(64), nullable=True)  # pseudonym after erasure
    purpose: Mapped[str] = mapped_column(String(40), nullable=False)
    action: Mapped[str] = mapped_column(String(12), nullable=False)  # given | withdrawn | updated
    # Where it happened: form | form_double_opt_in | booking | chat | import | manual | api | unsubscribe_link |
    # complaint | keyword | carrier | suppression | privacy_portal | erasure | retention | identifier_changed
    source: Mapped[str] = mapped_column(String(30), nullable=False)
    source_ref: Mapped[str | None] = mapped_column(String(64), nullable=True)  # form / page / bot / import id
    source_label: Mapped[str | None] = mapped_column(String(255), nullable=True)
    notice_version: Mapped[str | None] = mapped_column(String(40), nullable=True)
    consent_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    ip_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    user_agent: Mapped[str | None] = mapped_column(String(120), nullable=True)  # a summary, e.g. "Chrome on Android"
    actor_type: Mapped[str] = mapped_column(String(10), nullable=False)  # contact | staff | system
    actor_user_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)


class PrivacySettings(Base):
    __tablename__ = "privacy_settings"
    __table_args__ = (UniqueConstraint("public_key", name="uq_privacy_settings_public_key"),)

    application_id: Mapped[str] = mapped_column(ForeignKey("applications.id", ondelete="CASCADE"), primary_key=True)
    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False)
    # The "Manage my data" page address (/privacy/<public_key>); never the application id.
    public_key: Mapped[str] = mapped_column(String(24), nullable=False)
    notice_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    notice_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    notice_version: Mapped[str] = mapped_column(String(40), nullable=False, default="1")
    contact_name: Mapped[str | None] = mapped_column(String(120), nullable=True)  # grievance officer / DPO
    contact_email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    request_due_days: Mapped[int] = mapped_column(Integer, nullable=False, default=90)
    retention_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    retention_months: Mapped[int] = mapped_column(Integer, nullable=False, default=24)
    updated_by_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow, onupdate=utcnow)


class PrivacyRequest(TenantMixin, Base):
    __tablename__ = "privacy_requests"
    __table_args__ = (
        Index("ix_privacy_requests_app_status", "application_id", "status", "due_at"),
        Index("ix_privacy_requests_contact", "contact_id"),
    )

    id: Mapped[str] = uuid_pk()
    contact_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    subject_label: Mapped[str | None] = mapped_column(String(120), nullable=True)  # masked email or phone
    kind: Mapped[str] = mapped_column(String(20), nullable=False)  # access|correction|erasure|grievance|nomination|withdrawal
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="open")  # open|in_progress|completed|rejected
    source: Mapped[str] = mapped_column(String(12), nullable=False, default="portal")  # portal | staff | system
    message: Mapped[str | None] = mapped_column(Text, nullable=True)
    resolution_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    due_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    resolved_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    handled_by_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow, onupdate=utcnow)


class PrivacyRequestEvent(Base):
    """The audit trail of one request: created, status changes, notes, fulfilment."""

    __tablename__ = "privacy_request_events"
    __table_args__ = (Index("ix_privacy_request_events_request", "request_id", "created_at"),)

    id: Mapped[str] = uuid_pk()
    request_id: Mapped[str] = mapped_column(ForeignKey("privacy_requests.id", ondelete="CASCADE"), nullable=False)
    seq: Mapped[int] = mapped_column(Integer, nullable=False, default=0)  # order within the request
    action: Mapped[str] = mapped_column(String(30), nullable=False)
    note: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    actor_type: Mapped[str] = mapped_column(String(10), nullable=False)  # contact | staff | system
    actor_user_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)


class PrivacyVerification(Base):
    """A code emailed to a data principal, and once verified, a short session for the Manage my data page.
    Only hashes are stored. Rows with no contact exist too, so the page never reveals who is on file."""

    __tablename__ = "privacy_verifications"
    __table_args__ = (
        UniqueConstraint("session_hash", name="uq_privacy_verifications_session"),
        Index("ix_privacy_verifications_app_created", "application_id", "created_at"),
    )

    id: Mapped[str] = uuid_pk()
    application_id: Mapped[str] = mapped_column(ForeignKey("applications.id", ondelete="CASCADE"), nullable=False)
    contact_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    code_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    verified_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    session_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    session_expires_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    ip_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)


class RetentionNotice(TenantMixin, Base):
    __tablename__ = "retention_notices"
    __table_args__ = (UniqueConstraint("contact_id", name="uq_retention_notices_contact"),)

    id: Mapped[str] = uuid_pk()
    contact_id: Mapped[str] = mapped_column(String(36), nullable=False)
    notified_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)
    erase_after: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    # The contact's last activity when notified: newer activity means they came back, and the notice lapses.
    activity_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    delivered: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class PrivacyBreach(TenantMixin, Base):
    """A personal data breach (DPDP Rules 2025, rule 7): the Data Protection Board and the people affected must be
    told without delay, with a detailed report to the Board within 72 hours of becoming aware of it."""

    __tablename__ = "privacy_breaches"
    __table_args__ = (Index("ix_privacy_breaches_app_status", "application_id", "status", "detected_at"),)

    id: Mapped[str] = uuid_pk()
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)  # nature and extent
    detected_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)  # when the business became aware
    occurred_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    data_categories: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    people_affected: Mapped[int | None] = mapped_column(Integer, nullable=True)
    consequences: Mapped[str | None] = mapped_column(Text, nullable=True)  # likely impact on the people affected
    measures: Mapped[str | None] = mapped_column(Text, nullable=True)  # mitigation and safety steps taken
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="open")  # open | reported | closed
    contained_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    board_notified_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    principals_notified_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    board_report_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)  # detailed 72-hour report
    closed_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    reminders: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)  # which deadline alerts were sent
    created_by_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow, onupdate=utcnow)
