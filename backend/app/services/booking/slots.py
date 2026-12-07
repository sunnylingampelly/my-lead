"""Free slots for a booking page, computed on the server.

Rules, in order: the host's weekly hours (or that day's override: a host-specific override wins over a page-wide
one; an override with no ranges closes the day), the slot interval, the minimum notice, the max days ahead (counted in
the application's timezone), the page's max bookings per day, and the host's other bookings on any page and busy
times in their connected Google Calendar (with this page's buffers before and after the new booking). A slot is
free when at least one host is free.

Availability is wall-clock time in the application's timezone; slots are UTC datetimes. Times that don't exist on
a daylight-saving change day are skipped. `compute()` is pure so it can be tested without a database."""
from collections.abc import Iterable
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.booking import Booking, BookingPage
from app.schemas.booking import minutes

# Bookings that hold their time (cancelled and rescheduled ones released it).
HOLDING = ("confirmed", "completed", "no_show")
MAX_RANGE_DAYS = 42


def zone(name: str | None, fallback: str = "UTC") -> ZoneInfo:
    try:
        return ZoneInfo(name or fallback)
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo(fallback)


def valid_zone(name: str | None) -> bool:
    if not name or len(name) > 64:
        return False
    try:
        ZoneInfo(name)
        return True
    except (ZoneInfoNotFoundError, ValueError):
        return False


def day_ranges(page: BookingPage, host_id: str, d: date) -> list[tuple[int, int]]:
    """The host's open ranges (minutes from local midnight) on a local date."""
    key = d.isoformat()
    host_ovr = page_ovr = None
    for o in page.overrides or []:
        if o.get("date") != key:
            continue
        if o.get("host_id") == host_id:
            host_ovr = o
        elif not o.get("host_id"):
            page_ovr = o
    o = host_ovr if host_ovr is not None else page_ovr
    ranges = o.get("ranges") or [] if o is not None else \
        ((page.availability or {}).get(host_id) or {}).get(str(d.weekday())) or []
    return [(minutes(r["start"]), minutes(r["end"])) for r in ranges]


def local_to_utc(d: date, minute: int, tz: ZoneInfo) -> datetime | None:
    naive = datetime(d.year, d.month, d.day) + timedelta(minutes=minute)
    utc = naive.replace(tzinfo=tz).astimezone(UTC)
    if utc.astimezone(tz).replace(tzinfo=None) != naive:
        return None  # skipped by a daylight-saving change
    return utc


def compute(page: BookingPage, tz: ZoneInfo, now: datetime, first_day: date, last_day: date, hosts: list[str],
            busy: dict[str, list[tuple[datetime, datetime]]], per_day: dict[date, int]) -> dict[datetime, list[str]]:
    """{slot start (UTC): free host ids in page order} for local dates first_day..last_day."""
    dur = page.duration_minutes
    step = page.slot_interval_minutes or dur
    earliest = now + timedelta(minutes=page.min_notice_minutes or 0)
    today = now.astimezone(tz).date()
    last_allowed = today + timedelta(days=page.max_days_ahead)
    before = timedelta(minutes=page.buffer_before_minutes or 0)
    after = timedelta(minutes=page.buffer_after_minutes or 0)
    length = timedelta(minutes=dur)
    out: dict[datetime, list[str]] = {}
    d = max(first_day, today)
    end_day = min(last_day, last_allowed)
    while d <= end_day:
        if not (page.max_per_day and per_day.get(d, 0) >= page.max_per_day):
            for h in hosts:
                taken = busy.get(h, ())
                for s, e in day_ranges(page, h, d):
                    m = s
                    while m + dur <= e:
                        start = local_to_utc(d, m, tz)
                        m += step
                        if start is None or start < earliest:
                            continue
                        end = start + length
                        if any(start - before < be and end + after > bs for bs, be in taken):
                            continue
                        out.setdefault(start, []).append(h)
        d += timedelta(days=1)
    return dict(sorted(out.items()))


# ------------------------------------------------------------------ loading what compute() needs


def load_busy(db: Session, hosts: Iterable[str], start: datetime, end: datetime, *, exclude_id: str | None = None,
              lock: bool = False) -> dict[str, list[tuple[datetime, datetime]]]:
    """Every holding booking of these hosts (on any page) overlapping start..end, padded a day each side for
    buffers, plus the busy times in the hosts' connected Google Calendars. `lock` makes it a locking read, which
    sees the latest committed rows (not the transaction's snapshot): used while booking.

    Google busy times that Lead Orbit bookings cover are dropped: those bookings' own calendar events would
    otherwise block the time twice, and the booking being rescheduled (`exclude_id`) would still block its old
    time through its event."""
    from app.services.calendar import busy as calendar_busy

    hosts = list(hosts)
    if not hosts:
        return {}
    lo, hi = start - timedelta(days=1), end + timedelta(days=1)
    q = select(Booking.host_id, Booking.start_at, Booking.end_at, Booking.id).where(
        Booking.host_id.in_(hosts), Booking.status.in_(HOLDING), Booking.start_at < hi, Booking.end_at > lo)
    if lock:
        q = q.with_for_update()
    out: dict[str, list[tuple[datetime, datetime]]] = {}
    own: dict[str, list[tuple[datetime, datetime]]] = {}
    for h, s, e, bid in db.execute(q):
        own.setdefault(h, []).append((s, e))
        if bid != exclude_id:
            out.setdefault(h, []).append((s, e))
    for h, intervals in calendar_busy.for_hosts(hosts, lo, hi, cached_only=lock).items():
        out.setdefault(h, []).extend(calendar_busy.subtract(intervals, own.get(h, [])))
    return out


def load_per_day(db: Session, page: BookingPage, tz: ZoneInfo, start: datetime, end: datetime, *,
                 exclude_id: str | None = None, lock: bool = False) -> dict[date, int]:
    if not page.max_per_day:
        return {}
    q = select(Booking.start_at, Booking.id).where(
        Booking.page_id == page.id, Booking.status.in_(HOLDING),
        Booking.start_at >= start - timedelta(days=1), Booking.start_at < end + timedelta(days=1))
    if lock:
        q = q.with_for_update()
    out: dict[date, int] = {}
    for s, bid in db.execute(q):
        if bid != exclude_id:
            d = s.astimezone(tz).date()
            out[d] = out.get(d, 0) + 1
    return out


def available(db: Session, page: BookingPage, tz: ZoneInfo, hosts: list[str], now: datetime, first_day: date,
              last_day: date, *, exclude_id: str | None = None, lock: bool = False) -> dict[datetime, list[str]]:
    """Free slots between two local dates (application timezone)."""
    start = local_to_utc(first_day, 0, tz) or datetime.combine(first_day, datetime.min.time(), UTC)
    end = start + timedelta(days=(last_day - first_day).days + 1)
    busy = load_busy(db, hosts, start, end, exclude_id=exclude_id, lock=lock)
    per_day = load_per_day(db, page, tz, start, end, exclude_id=exclude_id, lock=lock)
    return compute(page, tz, now, first_day, last_day, hosts, busy, per_day)


def for_visitor(db: Session, page: BookingPage, app_tz: ZoneInfo, hosts: list[str], now: datetime,
                visitor_tz: ZoneInfo, first: date, days: int, *, exclude_id: str | None = None) -> dict[str, list[str]]:
    """{visitor-local date: [slot start ISO (UTC)]} for `days` visitor-local dates from `first`."""
    days = max(1, min(days, MAX_RANGE_DAYS))
    last = first + timedelta(days=days - 1)
    found = available(db, page, app_tz, hosts, now, first - timedelta(days=1), last + timedelta(days=1),
                      exclude_id=exclude_id)
    out: dict[str, list[str]] = {}
    for s in found:
        d = s.astimezone(visitor_tz).date()
        if first <= d <= last:
            out.setdefault(d.isoformat(), []).append(s.strftime("%Y-%m-%dT%H:%M:%SZ"))
    return out
