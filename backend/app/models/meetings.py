"""Lead Orbit Meet: browser video meetings, mostly one per booking (booking pages with the "Lead Orbit Meet"
location), also started by hand. See services/meetings/.

Media flows peer to peer between the two browsers (WebRTC); Lead Orbit carries only the call set-up messages
(signalling, over a WebSocket) and hands out relay credentials (Cloudflare TURN) for calls that can't connect
directly. Nothing of the audio or video passes through, or is stored on, Lead Orbit's servers.

* `Meeting`: the room. Guests join from its public link (/m/<token>) without an account; hosts from the app.
* `MeetingParticipant`: one join of one person (a reconnect is the same row), with when they were there and how
  their connection was made (direct / relay), which shows how often calls need the paid relay."""
from datetime import datetime

from sqlalchemy import JSON, ForeignKey, Index, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.audience import TenantMixin
from app.models.base import Base, TimestampMixin, UTCDateTime, uuid_pk

MEETING_STATUSES = ("scheduled", "live", "ended", "cancelled")


class Meeting(TenantMixin, TimestampMixin, Base):
    __tablename__ = "meetings"
    __table_args__ = (
        UniqueConstraint("token", name="uq_meetings_token"),
        UniqueConstraint("booking_id", name="uq_meetings_booking"),
        Index("ix_meetings_app_start", "application_id", "scheduled_start"),
        Index("ix_meetings_status_start", "status", "scheduled_start"),
    )

    id: Mapped[str] = uuid_pk()
    token: Mapped[str] = mapped_column(String(43), nullable=False)  # the public room link
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    booking_id: Mapped[str | None] = mapped_column(ForeignKey("bookings.id", ondelete="SET NULL"), nullable=True)
    contact_id: Mapped[str | None] = mapped_column(ForeignKey("contacts.id", ondelete="SET NULL"), nullable=True)
    host_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    guest_name: Mapped[str | None] = mapped_column(String(160), nullable=True)
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="scheduled")
    scheduled_start: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    scheduled_end: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)  # both people in
    ended_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    host_joined_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    guest_joined_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    # Seconds both people were in the room together.
    together_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # Set by the no-show check: "guest" (the booked person never came) or "host".
    no_show: Mapped[str | None] = mapped_column(String(8), nullable=True)
    guest_waiting_notified_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    created_by_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)


class MeetingParticipant(TenantMixin, Base):
    __tablename__ = "meeting_participants"
    __table_args__ = (Index("ix_meeting_participants_meeting", "meeting_id", "joined_at"),)

    id: Mapped[str] = uuid_pk()
    meeting_id: Mapped[str] = mapped_column(ForeignKey("meetings.id", ondelete="CASCADE"), nullable=False)
    role: Mapped[str] = mapped_column(String(8), nullable=False)  # host | guest
    user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    joined_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)  # first time connected
    left_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=0)  # connected time, all sessions
    # How the browser reached the other person: {"type": "host|srflx|prflx|relay", "protocol": "udp|tcp|tls",
    # "relay_protocol", "rtt_ms", "network": "wifi|cellular|..."} (the last report).
    connection: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    user_agent: Mapped[str | None] = mapped_column(String(300), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
