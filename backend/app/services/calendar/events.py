"""The booking's event in its host's calendar (Google or Outlook, services/calendar/connections.py): created when
the booking is made, moved when it is rescheduled, deleted when it is cancelled.

Runs in a Celery task after the booking committed (`queue()`), with retries when Google is unavailable; a failure
never affects the booking itself. `sync()` is idempotent: it compares the booking with what `external_refs` says
exists and does what's missing, so a retry or a duplicate task is harmless. New events get a deterministic id
derived from the booking id, so a create that succeeded at Google but timed out here is found again (409) instead of
duplicated. Google is told not to email the visitor (sendUpdates=none): Lead Orbit already sends the confirmation,
reschedule and cancellation emails.

`Booking.external_refs["google"]` = {"event_id", "calendar_id", "connection_id", "user_id"}. A rescheduled booking
hands its event to the new booking (same host: the event is moved; another host: deleted and created again).

Online meetings: on a Google Meet page (host on Google) the event is created with a conferenceData createRequest; on
a Teams page (host on Outlook) as a Teams meeting. The join link is kept in `external_refs["meeting"]` =
{"provider": "google_meet" | "teams" | "zoom", "url"}.

Zoom pages: the booking's meeting is created in the host's Zoom account (any calendar is optional), its id kept in
`external_refs["zoom"]` = {"meeting_id", "connection_id"}; a reschedule moves it (same host) or replaces it, a
cancellation deletes it. Its join link is the meeting link above, and the calendar event's location.

The first time a booking gets its link the visitor is emailed it ("meeting_link"); a rescheduled booking keeps its
link when its event (or Zoom meeting) is moved."""
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.logging import get_logger
from app.models.booking import Booking, BookingPage
from app.models.calendar import CalendarConnection
from app.services.calendar import connections
from app.services.calendar.connections import CalendarRevoked
from app.services.calendar.google import GoogleError, GoogleUnavailable

log = get_logger(__name__)
HOLDING = ("confirmed", "completed", "no_show")
# Booking page location -> the calendar provider that makes its meeting links.
MEETING_PROVIDERS = {"google_meet": "google", "teams": "microsoft"}


def event_id_for(booking_id: str) -> str:
    # Google event ids use base32hex characters (a-v, 0-9), 5 to 1024 long: a uuid's hex digits qualify.
    return "lo" + booking_id.replace("-", "").lower()


def _ref(b: Booking | None) -> dict | None:
    r = (b.external_refs or {}).get("google") if b is not None else None
    return r if isinstance(r, dict) and r.get("event_id") else None


def _set_ref(b: Booking, ref: dict | None) -> None:
    refs = {k: v for k, v in (b.external_refs or {}).items() if k != "google"}
    if ref:
        refs["google"] = ref
    b.external_refs = refs  # a new dict, so SQLAlchemy sees the change


def queue(db: Session, *bookings: Booking) -> None:
    """Hand the bookings' calendar work to the background (call after the commit)."""
    if not connections.any_configured() and not connections.zoom.configured():
        return
    from app.tasks.booking import sync_calendar_event
    from app.workers.dispatch import dispatch

    for b in bookings:
        if b is None:
            continue
        prev = db.get(Booking, b.rescheduled_from_id) if b.rescheduled_from_id else None
        if (_ref(b) or _ref(prev) or _zref(b) or _zref(prev) or connections.active(db, b.host_id) is not None
                or connections.zoom_active(db, b.host_id) is not None):
            dispatch(sync_calendar_event, b.id)


def _zref(b: Booking | None) -> dict | None:
    r = (b.external_refs or {}).get("zoom") if b is not None else None
    return r if isinstance(r, dict) and r.get("meeting_id") else None


def _set_zref(b: Booking, ref: dict | None) -> None:
    refs = {k: v for k, v in (b.external_refs or {}).items() if k != "zoom"}
    if ref:
        refs["zoom"] = ref
    b.external_refs = refs


def _zoom_conn(db: Session, ref: dict) -> CalendarConnection | None:
    c = db.get(CalendarConnection, ref.get("connection_id") or "")
    return c if c is not None and c.status == "connected" and c.provider == "zoom" else None


def _zoom_delete(db: Session, b: Booking, ref: dict) -> None:
    c = _zoom_conn(db, ref)
    if c is not None:
        connections.call(db, c, connections.zoom.delete_meeting, ref["meeting_id"])
    _set_zref(b, None)
    if (meeting_of(b) or {}).get("provider") == "zoom":
        _set_meeting(b, None)


def _sync_zoom(db: Session, b: Booking, page: BookingPage | None, prev: Booking | None) -> None:
    """Make the booking's Zoom meeting match it (before the calendar event, whose location is the join link)."""
    if b.status == "rescheduled":
        return  # the new booking takes the meeting over
    ref = _zref(b)
    minutes = int((b.end_at - b.start_at).total_seconds() // 60)
    if b.status not in HOLDING or page is None or page.location_type != "zoom":
        if ref is not None:
            _zoom_delete(db, b, ref)
        return
    z = connections.zoom_active(db, b.host_id)
    prev_ref = _zref(prev)
    if ref is None and prev_ref is not None:
        if z is not None and prev_ref.get("connection_id") == z.id:
            connections.call(db, z, connections.zoom.update_meeting, prev_ref["meeting_id"], b.start_at, minutes)
            _set_zref(b, prev_ref)
            _set_meeting(b, meeting_of(prev))
            _set_zref(prev, None)
            return
        _zoom_delete(db, prev, prev_ref)  # another host now
    if ref is not None:
        if z is not None and ref.get("connection_id") == z.id:
            connections.call(db, z, connections.zoom.update_meeting, ref["meeting_id"], b.start_at, minutes)
            return
        _zoom_delete(db, b, ref)
    if z is None:
        return
    name = page.name
    m = connections.call(db, z, connections.zoom.create_meeting, f"{name} with {b.name}", b.start_at, minutes,
                         f"Booked through Lead Orbit ({name}).")
    if not m.get("id") or not m.get("join_url"):
        raise GoogleError("Zoom returned no meeting")
    _set_zref(b, {"meeting_id": str(m["id"]), "connection_id": z.id})
    _set_meeting(b, {"provider": "zoom", "url": str(m["join_url"])})
    db.flush()


def meeting_of(b: Booking | None) -> dict | None:
    m = (b.external_refs or {}).get("meeting") if b is not None else None
    return m if isinstance(m, dict) and m.get("url") else None


def _set_meeting(b: Booking, meeting: dict | None) -> None:
    refs = {k: v for k, v in (b.external_refs or {}).items() if k != "meeting"}
    if meeting:
        refs["meeting"] = meeting
    b.external_refs = refs


def meet_url(event: dict | None) -> str | None:
    """The meeting link in a Google (Meet) or Graph (Teams) event (None while it is still being created)."""
    if not event:
        return None
    if (event.get("onlineMeeting") or {}).get("joinUrl"):
        return str(event["onlineMeeting"]["joinUrl"])
    if event.get("hangoutLink"):
        return str(event["hangoutLink"])
    for ep in ((event.get("conferenceData") or {}).get("entryPoints") or []):
        if ep.get("entryPointType") == "video" and ep.get("uri"):
            return str(ep["uri"])
    return None


def _body(db: Session, b: Booking, *, new_meet: bool = False) -> dict:
    from app.services.booking.service import LOCATION_LABELS

    page = db.get(BookingPage, b.page_id)
    name = page.name if page else "Booking"
    rows = [f"Booked through Lead Orbit{f' ({name})' if page else ''}.", "", f"Name: {b.name}"]
    if b.email:
        rows.append(f"Email: {b.email}")
    if b.phone:
        rows.append(f"Phone: {b.phone}")
    for a in (b.answers or {}).values():
        rows.append(f"{a.get('label')}: {a.get('value')}")
    link = f"{settings.FRONTEND_URL.rstrip('/')}/apps/{b.application_id}/bookings?booking={b.id}"
    rows += ["", f"Open in Lead Orbit: {link}"]
    if page is None or page.location_type == "phone":
        location = f"Phone call: {b.phone}" if b.phone else "Phone call"
    elif page.location_type in (*MEETING_PROVIDERS, "zoom", "orbit_meet"):
        location = (meeting_of(b) or {}).get("url") or LOCATION_LABELS[page.location_type]
    else:
        location = page.location_value or LOCATION_LABELS.get(page.location_type, "")
    body = {
        "summary": f"{name} with {b.name}"[:250],
        "description": "\n".join(rows)[:8000],
        "location": location[:500],
        "start": {"dateTime": b.start_at.strftime("%Y-%m-%dT%H:%M:%SZ"), "timeZone": "UTC"},
        "end": {"dateTime": b.end_at.strftime("%Y-%m-%dT%H:%M:%SZ"), "timeZone": "UTC"},
        "attendees": [{"email": b.email, "displayName": b.name[:100]}] if b.email else [],
        "guestsCanInviteOthers": False,
        "reminders": {"useDefault": True},
        "extendedProperties": {"private": {"leadorbit_booking_id": b.id}},
        "status": "confirmed",
    }
    if link.startswith(("http://", "https://")):
        body["source"] = {"title": "Lead Orbit", "url": link}
    if new_meet:
        body["conferenceData"] = {"createRequest": {"requestId": f"{event_id_for(b.id)}m",
                                                    "conferenceSolutionKey": {"type": "hangoutsMeet"}}}
    return body


def _conn_for_ref(db: Session, ref: dict) -> CalendarConnection | None:
    c = db.get(CalendarConnection, ref.get("connection_id") or "")
    return c if c is not None and c.status == "connected" and c.user_id == ref.get("user_id") else None


def _delete(db: Session, ref: dict) -> bool:
    """Delete a referenced event. False when its connection is gone (the event can't be reached any more)."""
    c = _conn_for_ref(db, ref)
    if c is None:
        log.info("calendar_event_unreachable", event_id=ref.get("event_id"))
        return False
    connections.call(db, c, connections.api(c).delete_event, ref["calendar_id"], ref["event_id"])
    return True


def _create(db: Session, c: CalendarConnection, b: Booking, body: dict) -> tuple[dict, dict]:
    eid = event_id_for(b.id)
    mod = connections.api(c)
    try:
        # Google takes our id; Graph treats it as a transactionId (a retry returns the same event) and assigns one.
        event = connections.call(db, c, mod.insert_event, c.calendar_id, {**body, "id": eid})
    except GoogleError as exc:
        if exc.status != 409 or c.provider != "google":
            raise
        event = connections.call(db, c, mod.patch_event, c.calendar_id, eid, body)  # an earlier attempt made it
    if c.provider != "google":
        eid = str((event or {}).get("id") or "")
        if not eid:
            raise GoogleError("The calendar returned no event id")
    return {"event_id": eid, "calendar_id": c.calendar_id, "connection_id": c.id, "user_id": c.user_id}, event


def _update(db: Session, c: CalendarConnection, ref: dict, b: Booking, body: dict) -> tuple[dict, dict]:
    try:
        return ref, connections.call(db, c, connections.api(c).patch_event, ref["calendar_id"], ref["event_id"],
                                     body)
    except GoogleError as exc:
        if exc.status not in (404, 410):
            raise
    return _create(db, c, b, body)  # the host deleted it in Google: put it back


def _locked(db: Session, booking_id: str) -> Booking | None:
    return db.scalar(select(Booking).where(Booking.id == booking_id).with_for_update().execution_options(
        populate_existing=True))


def sync(db: Session, booking_id: str) -> str:
    """Make the host's calendar match the booking. Commits. Raises GoogleUnavailable for the task to retry."""
    b = db.get(Booking, booking_id)
    if b is None:
        return "missing"
    had_link = (meeting_of(b) or {}).get("url")
    try:
        out = _sync(db, b)
        db.commit()
        link = (meeting_of(b) or {}).get("url")
        if link and link != had_link and b.status == "confirmed" and b.email:
            from app.tasks.booking import send_booking_email
            from app.workers.dispatch import dispatch

            dispatch(send_booking_email, b.id, "meeting_link")
        return out
    except CalendarRevoked:
        db.commit()  # the revoked status and the host's notification
        return "revoked"
    except GoogleUnavailable:
        db.rollback()
        raise
    except GoogleError as exc:  # refused for good (e.g. 403 no write access to that calendar): don't retry
        db.rollback()
        log.warning("calendar_event_sync_failed", booking_id=booking_id, status=exc.status, error=str(exc)[:200])
        c = connections.active(db, b.host_id)
        if c is not None:
            connections.record_error(c, exc)
            db.commit()
        return "failed"


def _sync(db: Session, b: Booking) -> str:
    page = db.get(BookingPage, b.page_id)
    _sync_zoom(db, b, page, db.get(Booking, b.rescheduled_from_id) if b.rescheduled_from_id else None)
    ref = _ref(b)
    if b.status not in HOLDING:
        if b.status == "rescheduled":
            return "handed_over"  # the new booking's sync moves or removes this event
        if ref is None:
            return "nothing"
        _delete(db, ref)
        _set_ref(b, None)
        return "deleted"
    c = connections.active(db, b.host_id)
    prev = db.get(Booking, b.rescheduled_from_id) if b.rescheduled_from_id else None
    prev_ref = _ref(prev)
    meet = page is not None and c is not None and MEETING_PROVIDERS.get(page.location_type) == c.provider
    if meet and meeting_of(b) is None and meeting_of(prev) is not None and prev_ref is not None and c is not None \
            and prev_ref.get("connection_id") == c.id:
        _set_meeting(b, meeting_of(prev))  # the moved event keeps its Meet link
    body = _body(db, b, new_meet=meet and meeting_of(b) is None)
    if ref is None and prev_ref is not None:
        if c is not None and prev_ref.get("connection_id") == c.id:
            new_ref, event = _update(db, c, prev_ref, b, body)
            _set_ref(prev, None)
            return _save(db, b, new_ref, "moved", event if meet else None)
        _delete(db, prev_ref)  # another host (or calendar) now: remove it from the old one
        _set_ref(prev, None)
    if c is None:
        if ref is not None and _conn_for_ref(db, ref) is not None:
            _delete(db, ref)  # the booking moved to a host without a calendar
            _set_ref(b, None)
            return "deleted"
        return "no_connection"
    if ref is not None:
        if ref.get("connection_id") == c.id:
            new_ref, event = _update(db, c, ref, b, body)
            return _save(db, b, new_ref, "updated", event if meet else None)
        _delete(db, ref)
    new_ref, event = _create(db, c, b, body)
    return _save(db, b, new_ref, "created", event if meet else None)


def _save(db: Session, b: Booking, ref: dict, outcome: str, event: dict | None = None) -> str:
    """Store the event reference, unless the booking was cancelled while Google was being called: then the event
    goes too."""
    db.flush()
    current = _locked(db, b.id)
    successor = db.get(Booking, current.rescheduled_to_id) if current is not None and current.rescheduled_to_id \
        else None
    if current is None or current.status not in (*HOLDING, "rescheduled") or _ref(successor) is not None:
        c = _conn_for_ref(db, ref)
        if c is not None:
            connections.call(db, c, connections.api(c).delete_event, ref["calendar_id"], ref["event_id"])
        if current is not None:
            _set_ref(current, None)
        return "deleted"
    _set_ref(current, ref)
    url = meet_url(event)
    if url:
        _set_meeting(current, {"provider": "teams" if (event or {}).get("onlineMeeting") else "google_meet",
                               "url": url})
    elif meeting_of(b) is not None and meeting_of(current) is None:
        _set_meeting(current, meeting_of(b))
    return outcome
