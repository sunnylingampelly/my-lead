"""Lead Orbit Meet rooms: created for each booking on a "Lead Orbit Meet" booking page (or started by hand), joined by
guests from the public link without an account and by hosts from the app, moved with a rescheduled booking and
cancelled with a cancelled one. Attendance lands on the contact's timeline, and a booked person who never joins is
marked a no-show (booking status, a follow-up task for the host, an email inviting them to book again)."""
import secrets
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import Conflict, NotFound, ValidationFailed
from app.core.logging import get_logger
from app.core.permissions import Perm
from app.models import Contact, CrmTask, Organization, User
from app.models.booking import Booking, BookingPage
from app.models.meetings import Meeting, MeetingParticipant, MeetingRecording
from app.services.agency import brand as brand_links
from app.services.email import tokens
from app.utils.time import utcnow

log = get_logger(__name__)
PROVIDER = "orbit_meet"
NO_SHOW_AFTER = timedelta(minutes=10)
OPEN_BEFORE = timedelta(minutes=30)  # guests can wait in the room this early
LATE_AFTER = timedelta(hours=6)      # ...and join until this long after the booked end
TOKEN_PURPOSE = "mt"


def join_url(m: Meeting) -> str:
    return f"{brand_links.frontend_base(m.organization_id)}/m/{m.token}"


def ws_token(p: MeetingParticipant) -> str:
    return tokens.make(TOKEN_PURPOSE, p.id)


def participant_for(token: str) -> str | None:
    return tokens.read(TOKEN_PURPOSE, token or "")


def _new_token() -> str:
    return secrets.token_urlsafe(18)  # 24 characters, unguessable


def _set_ref(b: Booking, m: Meeting | None) -> None:
    refs = {k: v for k, v in (b.external_refs or {}).items() if k != "meeting"}
    if m is not None:
        refs["meeting"] = {"provider": PROVIDER, "url": join_url(m)}
    b.external_refs = refs


# ------------------------------------------------------------------ bookings


def for_booking(db: Session, page: BookingPage, b: Booking, rescheduled_from: Booking | None = None) -> Meeting:
    """The room of a booking on a Lead Orbit Meet page: a rescheduled booking keeps its room (and link)."""
    m = db.scalar(select(Meeting).where(Meeting.booking_id == rescheduled_from.id)) if rescheduled_from else None
    if m is None:
        m = Meeting(organization_id=b.organization_id, application_id=b.application_id, token=_new_token(),
                    title=f"{page.name} with {b.name}"[:200], status="scheduled")
        db.add(m)
    m.booking_id, m.contact_id, m.host_id, m.guest_name = b.id, b.contact_id, b.host_id, b.name
    m.scheduled_start, m.scheduled_end = b.start_at, b.end_at
    if m.status == "cancelled":
        m.status = "scheduled"
    db.flush()
    _set_ref(b, m)
    return m


def cancel_for_booking(db: Session, b: Booking) -> None:
    m = db.scalar(select(Meeting).where(Meeting.booking_id == b.id))
    if m is not None and m.status in ("scheduled", "live"):
        m.status = "cancelled"


# ------------------------------------------------------------------ joining


def by_token(db: Session, token: str) -> Meeting:
    m = db.scalar(select(Meeting).where(Meeting.token == (token or "")[:43])) if token else None
    if m is None:
        raise NotFound("This meeting link isn't valid")
    return m


def _business(db: Session, m: Meeting) -> str:
    from app.models import ApplicationSettings

    s = db.scalar(select(ApplicationSettings).where(ApplicationSettings.application_id == m.application_id))
    if s and s.business_name:
        return s.business_name
    org = db.get(Organization, m.organization_id)
    return org.name if org else settings.APP_NAME


def _closed_reason(m: Meeting, now: datetime | None = None) -> str | None:
    now = now or utcnow()
    if m.status == "cancelled":
        return "cancelled"
    if m.scheduled_end and now > m.scheduled_end + LATE_AFTER:
        return "over"
    return None


def public_info(db: Session, token: str) -> dict:
    m = by_token(db, token)
    host = db.get(User, m.host_id) if m.host_id else None
    page = None
    if m.booking_id:
        b = db.get(Booking, m.booking_id)
        page = db.get(BookingPage, b.page_id) if b else None
    return {"title": m.title, "business": _business(db, m), "host_name": (host.full_name or None) if host else None,
            "guest_name": m.guest_name, "scheduled_start": m.scheduled_start, "scheduled_end": m.scheduled_end,
            "status": m.status, "closed": _closed_reason(m), "opens_at": (m.scheduled_start - OPEN_BEFORE)
            if m.scheduled_start else None, "booking_page_url": _page_url(page),
            "registration": _policy(db, m)["registration"]}


def _policy(db: Session, m: Meeting) -> dict:
    from app.services.meetings import policy

    return policy.for_meeting(db, m)


def _page_url(page: BookingPage | None) -> str | None:
    if page is None:
        return None
    from app.services.booking.service import hosted_url

    return hosted_url(page)


def _join(db: Session, m: Meeting, role: str, name: str, user_id: str | None, ua: str | None,
          resume: str | None) -> dict:
    from app.services.meetings import ice

    why = _closed_reason(m)
    if why == "cancelled":
        raise Conflict("This meeting was cancelled", code="MEETING_CANCELLED")
    if why == "over":
        raise Conflict("This meeting is over", code="MEETING_OVER")
    p = None
    if resume:
        pid = participant_for(resume)
        p = db.get(MeetingParticipant, pid) if pid else None
        if p is not None and (p.meeting_id != m.id or p.role != role or (user_id and p.user_id != user_id)):
            p = None
    if p is None:
        p = MeetingParticipant(organization_id=m.organization_id, application_id=m.application_id,
                               meeting_id=m.id, role=role, user_id=user_id, name=name[:160], connection={},
                               user_agent=(ua or "")[:300] or None, created_at=utcnow())
        db.add(p)
        db.flush()
    elif name:
        p.name = name[:160]
    rules = _policy(db, m)
    return {"participant_id": p.id, "role": role, "name": p.name, "token": ws_token(p),
            "business": _business(db, m), "registration": rules["registration"],
            "can_record": role == "host" and rules["recording"],
            "ws_path": f"{settings.API_V1_PREFIX}/public/meet/ws", "ice_servers": ice.ice_servers(),
            "meeting": {"id": m.id, "title": m.title, "scheduled_start": m.scheduled_start,
                        "scheduled_end": m.scheduled_end, "status": m.status}}


def join_guest(db: Session, token: str, name: str, ua: str | None, resume: str | None) -> dict:
    m = by_token(db, token)
    name = (name or "").strip() or (m.guest_name or "Guest")
    return _join(db, m, "guest", name, None, ua, resume)


def get(db: Session, ctx, meeting_id: str) -> Meeting:
    ctx.require(Perm.BOOKINGS_READ)
    m = db.get(Meeting, meeting_id) if meeting_id else None
    if m is None or m.application_id != ctx.application_id:
        raise NotFound("Meeting not found")
    return m


def join_host(db: Session, ctx, meeting_id: str, ua: str | None, resume: str | None) -> dict:
    m = get(db, ctx, meeting_id)
    name = ctx.user.full_name or ctx.user.email
    return _join(db, m, "host", name, ctx.user.id, ua, resume)


# ------------------------------------------------------------------ presence (called from the WebSocket session)


def entered(db: Session, pid: str, others: list[dict]) -> Meeting | None:
    """A participant's socket connected. Returns the meeting (None if it can't be joined any more)."""
    p = db.get(MeetingParticipant, pid)
    m = db.get(Meeting, p.meeting_id) if p else None
    if m is None or _closed_reason(m) is not None:
        return None
    now = utcnow()
    p.joined_at = p.joined_at or now
    p.left_at = None
    if p.role == "host":
        m.host_joined_at = m.host_joined_at or now
    else:
        m.guest_joined_at = m.guest_joined_at or now
        if not any(o.get("role") == "host" for o in others):
            _guest_waiting(db, m, p)
    if others:
        m.started_at = m.started_at or now
        m.status = "live"
    elif m.status == "ended":
        m.status = "live"
    db.commit()
    return m


def _guest_waiting(db: Session, m: Meeting, p: MeetingParticipant) -> None:
    """Tell the host their guest is in the room (once per meeting)."""
    from app.services.notification_service import notify

    if m.guest_waiting_notified_at is not None or not m.host_id:
        return
    m.guest_waiting_notified_at = utcnow()
    notify(db, m.host_id, type_="meeting_guest_waiting", title=f"{p.name} is waiting in your meeting",
           body=m.title, link=f"/apps/{m.application_id}/meetings/{m.id}/room", level="info",
           organization_id=m.organization_id, application_id=m.application_id)


def left(db: Session, pid: str, seconds: int, together: int, empty: bool) -> None:
    p = db.get(MeetingParticipant, pid)
    m = db.get(Meeting, p.meeting_id) if p else None
    if p is None or m is None:
        return
    p.left_at = utcnow()
    p.seconds = (p.seconds or 0) + max(0, seconds)
    m.together_seconds = (m.together_seconds or 0) + max(0, together)
    if empty and m.status == "live":
        m.status, m.ended_at = "ended", utcnow()
    db.commit()


def connection_report(db: Session, pid: str, report: dict) -> None:
    p = db.get(MeetingParticipant, pid)
    if p is None:
        return
    keep = ("type", "protocol", "relay_protocol", "rtt_ms", "network", "remote_type")
    p.connection = {k: report[k] for k in keep if k in report and isinstance(report[k], str | int | float)}
    db.commit()


# ------------------------------------------------------------------ team side


def meeting_out(db: Session, m: Meeting) -> dict:
    host = db.get(User, m.host_id) if m.host_id else None
    parts = list(db.scalars(select(MeetingParticipant).where(MeetingParticipant.meeting_id == m.id)
                            .order_by(MeetingParticipant.created_at)))
    return {"id": m.id, "title": m.title, "status": m.status, "url": join_url(m), "booking_id": m.booking_id,
            "contact_id": m.contact_id, "host": {"id": host.id, "name": host.full_name or host.email} if host else None,
            "guest_name": m.guest_name, "scheduled_start": m.scheduled_start, "scheduled_end": m.scheduled_end,
            "started_at": m.started_at, "ended_at": m.ended_at, "host_joined_at": m.host_joined_at,
            "guest_joined_at": m.guest_joined_at, "together_seconds": m.together_seconds, "no_show": m.no_show,
            "recording": m.recording, "recorded": m.recording_started_at is not None,
            "recording_deleted_at": m.recording_deleted_at, "notes_status": m.notes_status, "summary": m.summary,
            "notes": m.notes, "notes_charge": m.notes_charge, "notes_error": m.notes_error,
            "notes_draft": bool((m.notes or {}).get("draft_for_review")),
            "transcript": m.transcript or [],
            "participants": [{"id": p.id, "role": p.role, "name": p.name, "joined_at": p.joined_at,
                              "left_at": p.left_at, "seconds": p.seconds, "connection": p.connection or {},
                              "consent": p.consent, "consent_at": p.consent_at}
                             for p in parts if p.joined_at],
            "created_at": m.created_at}


def list_meetings(db: Session, ctx, *, when: str = "upcoming", limit: int = 100) -> list[dict]:
    ctx.require(Perm.BOOKINGS_READ)
    from app.services import visibility

    q = select(Meeting).where(Meeting.application_id == ctx.application_id)
    if visibility.own_records_only(ctx):
        q = q.where(Meeting.host_id == ctx.user.id)
    now = utcnow()
    if when == "upcoming":
        q = q.where(Meeting.status.in_(("scheduled", "live")),
                    (Meeting.scheduled_end.is_(None)) | (Meeting.scheduled_end >= now - timedelta(hours=1)))
        q = q.order_by(Meeting.scheduled_start)
    else:
        q = q.where((Meeting.status.in_(("ended", "cancelled"))) | (Meeting.scheduled_end < now - timedelta(hours=1)))
        q = q.order_by(Meeting.scheduled_start.desc())
    return [meeting_out(db, m) for m in db.scalars(q.limit(max(1, min(limit, 300))))]


def create_now(db: Session, ctx, *, title: str, contact_id: str | None, minutes: int) -> Meeting:
    """A meeting started by hand (not from a booking): share its link with anyone."""
    ctx.require(Perm.BOOKINGS_WRITE)
    contact = None
    if contact_id:
        contact = db.get(Contact, contact_id)
        if contact is None or contact.application_id != ctx.application_id:
            raise ValidationFailed("Contact not found", code="INVALID_REFERENCE", details={"field": "contact_id"})
    now = utcnow()
    m = Meeting(organization_id=ctx.organization_id, application_id=ctx.application_id, token=_new_token(),
                title=(title or "").strip()[:200] or "Meeting", contact_id=contact.id if contact else None,
                host_id=ctx.user.id, guest_name=(contact.full_name if contact else None) or None, status="scheduled",
                scheduled_start=now, scheduled_end=now + timedelta(minutes=minutes), created_by_id=ctx.user.id)
    db.add(m)
    db.flush()
    return m


def end(db: Session, ctx, meeting_id: str) -> Meeting:
    ctx.require(Perm.BOOKINGS_WRITE)
    m = get(db, ctx, meeting_id)
    if m.status in ("scheduled", "live"):
        m.status, m.ended_at = ("ended" if m.started_at else "cancelled"), utcnow()
    return m


def relay_stats(db: Session, ctx, days: int = 30) -> dict:
    """How calls connected over the last `days`: the share needing the (paid) relay, by network type."""
    ctx.require(Perm.BOOKINGS_READ)
    since = utcnow() - timedelta(days=days)
    rows = db.scalars(select(MeetingParticipant.connection).where(
        MeetingParticipant.application_id == ctx.application_id, MeetingParticipant.joined_at >= since))
    total = relay = 0
    by_network: dict[str, list[int]] = {}
    for c in rows:
        if not c or not c.get("type"):
            continue
        total += 1
        is_relay = c.get("type") == "relay"
        relay += is_relay
        n = by_network.setdefault(str(c.get("network") or "unknown"), [0, 0])
        n[0] += 1
        n[1] += is_relay
    return {"days": days, "connections": total, "relayed": relay,
            "relay_rate": round(relay / total, 3) if total else None,
            "by_network": {k: {"connections": v[0], "relayed": v[1]} for k, v in by_network.items()}}


# ------------------------------------------------------------------ no-shows and attendance (beat)


def sweep(db: Session, now: datetime | None = None) -> dict:
    """Mark no-shows (10 minutes after the start, the booked person never joined) and close finished meetings with
    their attendance on the contact's timeline. Idempotent."""
    from app.services.audience import consent as consent_svc
    from app.services.crm.common import system_ctx

    now = now or utcnow()
    out = {"no_show": 0, "completed": 0}
    due = list(db.scalars(select(Meeting).where(Meeting.status.in_(("scheduled", "live")),
                                                Meeting.no_show.is_(None),
                                                Meeting.scheduled_start <= now - NO_SHOW_AFTER).limit(500)))
    for m in due:
        b = db.get(Booking, m.booking_id) if m.booking_id else None
        if m.guest_joined_at is None and b is not None and b.status == "confirmed":
            _guest_no_show(db, m, b)
            out["no_show"] += 1
        elif m.guest_joined_at is not None and m.host_joined_at is None:
            m.no_show = "host"
            if m.host_id:
                from app.services.notification_service import notify

                notify(db, m.host_id, type_="meeting_missed", level="warning",
                       title=f"{m.guest_name or 'Your guest'} waited in a meeting you missed", body=m.title,
                       link=f"/apps/{m.application_id}/meetings", organization_id=m.organization_id,
                       application_id=m.application_id)
        db.commit()
    finished = list(db.scalars(select(Meeting).where(
        Meeting.status.in_(("live", "ended")), Meeting.started_at.is_not(None),
        Meeting.scheduled_end <= now - timedelta(minutes=30), Meeting.no_show.is_(None)).limit(500)))
    for m in finished:
        if m.status == "live":
            m.status, m.ended_at = "ended", m.ended_at or now
        m.no_show = "none"  # attendance recorded: nothing left to check
        b = db.get(Booking, m.booking_id) if m.booking_id else None
        if b is not None and b.status == "confirmed":
            b.status = "completed"
        from app.services.meetings import notes

        if m.recording_started_at is not None and m.notes_status == "none":
            db.commit()
            notes.queue(db, m)  # recorded: the AI notes are made now
        from app.services.crm.common import record_event

        record_event(db, m.organization_id, m.application_id, "meeting_held", contact_id=m.contact_id,
                     data={"meeting_id": m.id, "booking_id": m.booking_id,
                           "minutes": max(1, round((m.together_seconds or 0) / 60))})
        if m.contact_id and db.get(Contact, m.contact_id):
            mins = max(1, round((m.together_seconds or 0) / 60))
            consent_svc.record_activity(db, system_ctx(db, m.organization_id, m.application_id), m.contact_id,
                                        "meeting_held", f"Meeting held: {m.title} ({mins} min)"[:255],
                                        {"meeting_id": m.id, "booking_id": m.booking_id, "minutes": mins})
        out["completed"] += 1
        db.commit()
    return out


def _guest_no_show(db: Session, m: Meeting, b: Booking) -> None:
    from app.services.audience import consent as consent_svc
    from app.services.crm.common import record_event, system_ctx

    m.no_show = "guest"
    b.status = "no_show"
    record_event(db, b.organization_id, b.application_id, "booking_no_show", contact_id=b.contact_id,
                 data={"booking_id": b.id, "meeting_id": m.id, "booking_page_id": b.page_id})
    page = db.get(BookingPage, b.page_id)
    if b.contact_id and db.get(Contact, b.contact_id):
        consent_svc.record_activity(db, system_ctx(db, b.organization_id, b.application_id), b.contact_id,
                                    "booking_no_show", f"Missed {page.name if page else 'a meeting'}"[:255],
                                    {"booking_id": b.id, "meeting_id": m.id})
    if b.host_id:
        db.add(CrmTask(organization_id=b.organization_id, application_id=b.application_id,
                       title=f"Follow up: {b.name} missed {page.name if page else 'the meeting'}"[:200],
                       type="call", priority="high", due_at=utcnow() + timedelta(hours=2),
                       notes=f"{b.name} didn't join the meeting. They've been emailed a link to book a new time.",
                       assignee_id=b.host_id, contact_id=b.contact_id, status="open"))
    if b.email:
        from app.tasks.booking import send_booking_email
        from app.workers.dispatch import dispatch

        db.flush()
        dispatch(send_booking_email, b.id, "no_show")


# ------------------------------------------------------------------ recording (with everyone's consent)


def _recording_state(db: Session, m: Meeting, present: list[str]) -> str:
    """Recompute the room's recording state from who is in it now and what each of them answered."""
    if m.recording in ("off", "declined"):
        return m.recording
    people = [db.get(MeetingParticipant, pid) for pid in present]
    people = [p for p in people if p is not None and p.meeting_id == m.id]
    if any(p.consent == "declined" for p in people):
        m.recording = "declined"
    elif people and all(p.consent == "granted" for p in people):
        m.recording = "on"
        m.recording_started_at = m.recording_started_at or utcnow()
    else:
        m.recording = "pending"
    return m.recording


def set_recording(db: Session, pid: str, on: bool, present: list[str]) -> str | None:
    """The host starts (asks everyone) or stops recording. None when this participant may not."""
    p = db.get(MeetingParticipant, pid)
    m = db.get(Meeting, p.meeting_id) if p else None
    if p is None or m is None or p.role != "host":
        return None
    if on and not _policy(db, m)["recording"]:
        return None  # recording is turned off for this business (settings, or a US clinic)
    if on:
        p.consent, p.consent_at = "granted", utcnow()  # asking is the host's own agreement
        for other in present:
            if other != pid:
                o = db.get(MeetingParticipant, other)
                if o is not None and o.consent == "declined":
                    o.consent = None  # ask again
        m.recording = "pending"
        state = _recording_state(db, m, present)
    else:
        m.recording = state = "off"
    db.commit()
    return state


def give_consent(db: Session, pid: str, granted: bool, present: list[str]) -> str | None:
    p = db.get(MeetingParticipant, pid)
    m = db.get(Meeting, p.meeting_id) if p else None
    if p is None or m is None or m.recording not in ("pending", "on"):
        return None
    p.consent, p.consent_at = ("granted" if granted else "declined"), utcnow()
    state = _recording_state(db, m, present)
    db.commit()
    return state


def recording_for_room(db: Session, meeting_id: str, present: list[str]) -> str:
    """Someone joined or left: a newcomer who hasn't agreed pauses recording until they answer."""
    m = db.get(Meeting, meeting_id)
    if m is None:
        return "off"
    state = _recording_state(db, m, present)
    db.commit()
    return state


def save_piece(db: Session, pid: str, *, seq: int, offset_ms: int, duration_ms: int, data: bytes) -> dict:
    """One recorded piece of a participant's own microphone (they agreed to recording)."""
    from app.integrations.storage import build_key, get_storage

    p = db.get(MeetingParticipant, pid)
    m = db.get(Meeting, p.meeting_id) if p else None
    if p is None or m is None:
        raise NotFound("Meeting not found")
    if p.consent != "granted" or m.recording_started_at is None or m.recording_deleted_at is not None:
        raise Conflict("Recording isn't on for you", code="NOT_RECORDING")
    if _policy(db, m)["recording_locked"]:
        raise Conflict("Recording is turned off for this business", code="NOT_RECORDING")
    if not data or len(data) > 8 * 1024 * 1024:
        raise ValidationFailed("That recording piece is empty or too large", code="INVALID_PIECE")
    existing = db.scalar(select(MeetingRecording).where(MeetingRecording.participant_id == p.id,
                                                        MeetingRecording.seq == seq))
    if existing is not None:
        return {"ok": True, "duplicate": True}
    key = get_storage().put(build_key(m.organization_id, m.application_id, "meetings", "webm"), data,
                            "audio/webm")
    db.add(MeetingRecording(organization_id=m.organization_id, application_id=m.application_id, meeting_id=m.id,
                            participant_id=p.id, seq=seq, offset_ms=max(0, offset_ms),
                            duration_ms=max(0, min(duration_ms, 15 * 60_000)), storage_key=key, bytes=len(data),
                            created_at=utcnow()))
    db.commit()
    return {"ok": True}


def delete_old_audio(db: Session, now: datetime | None = None) -> int:
    """Audio is kept MEET_RECORDING_RETENTION_DAYS (the transcript and notes stay)."""
    from app.integrations.storage import get_storage

    now = now or utcnow()
    cutoff = now - timedelta(days=settings.MEET_RECORDING_RETENTION_DAYS)
    done = 0
    for r in db.scalars(select(MeetingRecording).where(MeetingRecording.storage_key.is_not(None),
                                                       MeetingRecording.created_at < cutoff).limit(500)):
        try:
            get_storage().delete(r.storage_key)
        except Exception as exc:  # noqa: BLE001 - retried on the next run
            log.warning("meet_audio_delete_failed", error=str(exc)[:100])
            continue
        r.storage_key = None
        m = db.get(Meeting, r.meeting_id)
        if m is not None and m.recording_deleted_at is None:
            m.recording_deleted_at = now
        done += 1
    db.commit()
    return done
