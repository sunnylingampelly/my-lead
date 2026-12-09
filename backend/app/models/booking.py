"""Booking pages (appointment scheduling): a page per kind of appointment (clinic consultation, site visit,
counselling session...) with its hosts, weekly availability, date overrides and booking rules, and the bookings
visitors make on it.

Times: availability is wall-clock time in the application's timezone; bookings are stored in UTC.

Double booking: an active booking holds `slot_key` ("<host id>|<start UTC>"), unique across the table, and booking
locks the host's users row (SELECT ... FOR UPDATE) while it re-checks overlaps, so two visitors can't take the same
host at the same time even on different pages. Cancelled and rescheduled bookings release the key (NULL).

Calendar sync (Google; models/calendar.py, services/calendar/): each host can connect their Google Calendar. Its busy
times are read alongside `bookings` when computing slots, and each booking's event is created, moved and deleted in
the host's calendar, its id kept in `Booking.external_refs`.
Every table is tenant-scoped.
"""
from datetime import datetime

from sqlalchemy import JSON, Boolean, ForeignKey, Index, Integer, Numeric, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.audience import TenantMixin
from app.models.base import Base, TimestampMixin, UTCDateTime, uuid_pk

LOCATION_TYPES = ("phone", "video", "in_person", "google_meet", "teams", "zoom", "orbit_meet")
BOOKING_STATUSES = ("confirmed", "cancelled", "rescheduled", "no_show", "completed")


class BookingPage(TenantMixin, TimestampMixin, Base):
    __tablename__ = "booking_pages"
    __table_args__ = (
        UniqueConstraint("public_id", name="uq_booking_pages_public_id"),
        # Slugs make the public link (/embed/book/<slug>), so they are unique platform-wide.
        UniqueConstraint("slug", name="uq_booking_pages_slug"),
        Index("ix_booking_pages_app_created", "application_id", "created_at"),
    )

    id: Mapped[str] = uuid_pk()
    # Stable random id used by the public API and embed code (the slug can be renamed).
    public_id: Mapped[str] = mapped_column(String(24), nullable=False)
    slug: Mapped[str] = mapped_column(String(80), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    duration_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=30)
    # Minutes between possible start times; NULL = the duration.
    slot_interval_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # phone | video | in_person | google_meet | teams | zoom | orbit_meet (each booking gets its own Meet / Teams link
    # from the host's Google / Outlook calendar, a Zoom meeting from the host's Zoom account, or a Lead Orbit Meet
    # room: services/meetings/)
    location_type: Mapped[str] = mapped_column(String(12), nullable=False, default="phone")
    # The video link text or the address; unused for phone (the host calls the number the visitor gives) and Meet.
    location_value: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # Ordered user ids. With several hosts, bookings rotate between them (round robin).
    host_ids: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    # Index in host_ids of the host who gets the next booking when several are free.
    rr_cursor: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # {user_id: {"0": [{"start": "09:00", "end": "17:00"}], ..., "6": []}}: weekday 0 = Monday, wall-clock time in
    # the application's timezone.
    availability: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    # [{"date": "2026-12-25", "host_id": null | user id, "ranges": [] (closed) | [{"start", "end"}], "label": ""}]
    overrides: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    buffer_before_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    buffer_after_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    min_notice_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=240)
    max_days_ahead: Mapped[int] = mapped_column(Integer, nullable=False, default=30)
    max_per_day: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # {"email": "required"|"optional", "phone": "required"|"optional"|"hidden",
    #  "custom": [{"id", "label", "type": "text"|"textarea"|"select", "required", "options"}]}  (name is always asked)
    questions: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    confirmation_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    color: Mapped[str] = mapped_column(String(7), nullable=False, default="#4f46e5")
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    # Paid appointments (INR): the visitor gets a UPI payment link (the application's UPI ID in CRM settings >
    # Quotes and payments) after booking; the team confirms the payment. NULL = free.
    price: Mapped[float | None] = mapped_column(Numeric(12, 2), nullable=True)
    last_booked_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    created_by_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)


class Booking(TenantMixin, TimestampMixin, Base):
    __tablename__ = "bookings"
    __table_args__ = (
        UniqueConstraint("slot_key", name="uq_bookings_slot_key"),
        UniqueConstraint("manage_token", name="uq_bookings_manage_token"),
        Index("ix_bookings_app_start", "application_id", "start_at"),
        Index("ix_bookings_host_start", "host_id", "start_at"),
        Index("ix_bookings_page_start", "page_id", "start_at"),
        Index("ix_bookings_contact", "contact_id"),
        Index("ix_bookings_status_start", "status", "start_at"),
    )

    id: Mapped[str] = uuid_pk()
    page_id: Mapped[str] = mapped_column(ForeignKey("booking_pages.id", ondelete="CASCADE"), nullable=False)
    contact_id: Mapped[str | None] = mapped_column(ForeignKey("contacts.id", ondelete="SET NULL"), nullable=True)
    host_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    start_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    end_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="confirmed")
    # "<host id>|<start UTC ISO>" while the booking holds the slot; NULL once cancelled or rescheduled.
    slot_key: Mapped[str | None] = mapped_column(String(80), nullable=True)
    # Snapshot of who booked (the contact may be edited or merged later).
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # Custom question answers {question id: {"label": ..., "value": ...}}.
    answers: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    visitor_timezone: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # Unguessable token in the visitor's cancel / reschedule links (no login needed).
    manage_token: Mapped[str] = mapped_column(String(64), nullable=False)
    rescheduled_from_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    rescheduled_to_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    cancelled_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    cancel_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    cancelled_by: Mapped[str | None] = mapped_column(String(12), nullable=True)  # visitor|team
    task_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    reminder_24h_sent_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    reminder_1h_sent_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    page_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    ip_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # Calendar sync: {"google": {"event_id", "calendar_id", "connection_id", "user_id"}} (services/calendar/events.py),
    # and the online meeting made with the event: {"meeting": {"provider": "google_meet", "url"}}.
    external_refs: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
