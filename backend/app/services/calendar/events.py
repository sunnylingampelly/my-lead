"""The booking's event in its host's Google Calendar: created when the booking is made, moved when it is
rescheduled, deleted when it is cancelled.

Runs in a Celery task after the booking committed (`queue()`), with retries when Google is unavailable; a failure
never affects the booking itself. `sync()` is idempotent: it compares the booking with what `external_refs` says
exists and does what's missing, so a retry or a duplicate task is harmless. New events get a deterministic id
derived from the booking id, so a create that succeeded at Google but timed out here is found again (409) instead of
duplicated. Google is told not to email the visitor (sendUpdates=none): Lead Orbit already sends the confirmation,
reschedule and cancellation emails.

`Booking.external_refs["google"]` = {"event_id", "calendar_id", "connection_id", "user_id"}. A rescheduled booking
hands its event to the new booking (same host: the event is moved; another host: deleted and created again)."""
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.logging import get_logger
from app.models.booking import Booking, BookingPage
from app.models.calendar import CalendarConnection
from app.services.calendar import connections, google
from app.services.calendar.connections import CalendarRevoked
from app.services.calendar.google import GoogleError, GoogleUnavailable

log = get_logger(__name__)
HOLDING = ("confirmed", "completed", "no_show")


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
    if not google.configured():
        return
    from app.tasks.booking import sync_calendar_event
    from app.workers.dispatch import dispatch

    for b in bookings:
        if b is None:
            continue
        prev = db.get(Booking, b.rescheduled_from_id) if b.rescheduled_from_id else None
        if _ref(b) or _ref(prev) or connections.active(db, b.host_id) is not None:
            dispatch(sync_calendar_event, b.id)


def _body(db: Session, b: Booking) -> dict:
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
    connections.call(db, c, google.delete_event, ref["calendar_id"], ref["event_id"])
    return True


def _create(db: Session, c: CalendarConnection, b: Booking, body: dict) -> dict:
    eid = event_id_for(b.id)
    try:
        connections.call(db, c, google.insert_event, c.calendar_id, {**body, "id": eid})
    except GoogleError as exc:
        if exc.status != 409:
            raise
        connections.call(db, c, google.patch_event, c.calendar_id, eid, body)  # an earlier attempt created it
    return {"event_id": eid, "calendar_id": c.calendar_id, "connection_id": c.id, "user_id": c.user_id}


def _update(db: Session, c: CalendarConnection, ref: dict, b: Booking, body: dict) -> dict:
    try:
        connections.call(db, c, google.patch_event, ref["calendar_id"], ref["event_id"], body)
        return ref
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
    try:
        out = _sync(db, b)
        db.commit()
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
    ref = _ref(b)
    if b.status not in HOLDING:
        if b.status == "rescheduled":
            return "handed_over"  # the new booking's sync moves or removes this event
        if ref is None:
            return "nothing"
        _delete(db, ref)
        _set_ref(b, None)
        return "deleted"
    body = _body(db, b)
    c = connections.active(db, b.host_id)
    prev = db.get(Booking, b.rescheduled_from_id) if b.rescheduled_from_id else None
    prev_ref = _ref(prev)
    if ref is None and prev_ref is not None:
        if c is not None and prev_ref.get("connection_id") == c.id:
            new_ref = _update(db, c, prev_ref, b, body)
            _set_ref(prev, None)
            return _save(db, b, new_ref, "moved")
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
            return _save(db, b, _update(db, c, ref, b, body), "updated")
        _delete(db, ref)
    return _save(db, b, _create(db, c, b, body), "created")


def _save(db: Session, b: Booking, ref: dict, outcome: str) -> str:
    """Store the event reference, unless the booking was cancelled while Google was being called: then the event
    goes too."""
    db.flush()
    current = _locked(db, b.id)
    successor = db.get(Booking, current.rescheduled_to_id) if current is not None and current.rescheduled_to_id \
        else None
    if current is None or current.status not in (*HOLDING, "rescheduled") or _ref(successor) is not None:
        c = _conn_for_ref(db, ref)
        if c is not None:
            connections.call(db, c, google.delete_event, ref["calendar_id"], ref["event_id"])
        if current is not None:
            _set_ref(current, None)
        return "deleted"
    _set_ref(current, ref)
    return outcome
