"""Lead Orbit Meet: browser video meetings, mostly one per booking (booking pages with the "Lead Orbit Meet"
location), also started by hand. See services/meetings/.

Media flows peer to peer between the two browsers (WebRTC); Lead Orbit carries only the call set-up messages
(signalling, over a WebSocket) and hands out relay credentials (Cloudflare TURN) for calls that can't connect
directly. Nothing of the audio or video passes through, or is stored on, Lead Orbit's servers.

* `Meeting`: the room. Guests join from its public link (/m/<token>) without an account; hosts from the app.
* `MeetingParticipant`: one join of one person (a reconnect is the same row), with when they were there and how
  their connection was made (direct / relay), which shows how often calls need the paid relay.
* Recording (audio only, with everyone's consent): each browser records its own microphone in self-contained pieces
  (`MeetingRecording`), uploaded during the call; after it, AI notes (transcript, summary, action items, a follow-up
  email draft) are made through OpenRouter and charged from the wallet (services/meetings/notes.py). Audio is
  deleted after MEET_RECORDING_RETENTION_DAYS; the transcript and notes stay."""
from datetime import datetime

from sqlalchemy import JSON, ForeignKey, Index, Integer, String, Text, UniqueConstraint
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
    # Recording: off | pending (asking everyone's consent; paused) | on | declined (someone said no)
    recording: Mapped[str] = mapped_column(String(10), nullable=False, default="off")
    recording_started_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    recording_deleted_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    # AI notes: none | queued | processing | ready | failed | no_credit
    notes_status: Mapped[str] = mapped_column(String(12), nullable=False, default="none")
    # [{"speaker", "role", "start_ms", "text"}] in time order
    transcript: Mapped[list | None] = mapped_column(JSON, nullable=True)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    # {"key_points": [...], "action_items": [{"title", "owner", "due_in_days", "task_id"}], "follow_up_email":
    #  {"subject", "body"}, "next_step", "sentiment"}
    notes: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    notes_charge: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    notes_error: Mapped[str | None] = mapped_column(String(255), nullable=True)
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
    consent: Mapped[str | None] = mapped_column(String(10), nullable=True)  # granted | declined (to recording)
    consent_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)


class MeetingRecording(TenantMixin, Base):
    """One self-contained piece (WebM/Opus, about a minute) of one participant's own microphone."""

    __tablename__ = "meeting_recordings"
    __table_args__ = (UniqueConstraint("participant_id", "seq", name="uq_meeting_recordings_piece"),
                      Index("ix_meeting_recordings_meeting", "meeting_id", "offset_ms"))

    id: Mapped[str] = uuid_pk()
    meeting_id: Mapped[str] = mapped_column(ForeignKey("meetings.id", ondelete="CASCADE"), nullable=False)
    participant_id: Mapped[str] = mapped_column(ForeignKey("meeting_participants.id", ondelete="CASCADE"),
                                                nullable=False)
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    offset_ms: Mapped[int] = mapped_column(Integer, nullable=False)  # from the start of the recording
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    storage_key: Mapped[str | None] = mapped_column(String(300), nullable=True)  # None once deleted
    bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    text: Mapped[str | None] = mapped_column(Text, nullable=True)  # its transcript
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
