"""Hosts' busy times from Google Calendar (FreeBusy API), for computing free booking slots.

Busy times are cached per host in fixed 14-day UTC buckets (`calendar_busy_cache`) for CALENDAR_BUSY_CACHE_SECONDS,
so a visitor paging through weeks and the re-check made while booking share entries: typically one Google call per
host every few minutes. Missing neighbouring buckets are fetched in one call. When Google can't be reached the slots
fall back to Lead Orbit's own bookings (logged, and remembered for NEGATIVE_TTL seconds so every request doesn't wait
for a timeout). Runs in its own database session: it may commit (cache rows, refreshed tokens, a revoked grant)
without touching the caller's transaction, which may be holding booking locks."""
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.models.calendar import CalendarBusyCache, CalendarConnection
from app.services.calendar import connections
from app.services.calendar.connections import CalendarRevoked
from app.services.calendar.google import GoogleError
from app.utils.time import utcnow

log = get_logger(__name__)
NEGATIVE_TTL = 30
BUCKET = timedelta(days=14)
MAX_FETCH = 4  # buckets per FreeBusy call (56 days; Google refuses much longer ranges)
EPOCH = datetime(2024, 1, 1, tzinfo=UTC)  # a Monday

Interval = tuple[datetime, datetime]


def buckets(start: datetime, end: datetime) -> list[datetime]:
    """Start times of the fixed buckets covering start..end."""
    first = EPOCH + BUCKET * ((start.astimezone(UTC) - EPOCH) // BUCKET)
    out = []
    b = first
    while b < end:
        out.append(b)
        b += BUCKET
    return out or [first]


def _parse(v: str) -> datetime:
    return datetime.fromisoformat(str(v).replace("Z", "+00:00")).astimezone(UTC)


def _fetch(db: Session, c: CalendarConnection, ws: datetime, we: datetime) -> list[Interval]:
    ids = ["primary"] + ([c.calendar_id] if c.calendar_id and c.calendar_id != "primary" else [])
    cals = connections.call(db, c, connections.api(c).free_busy, ids, ws, we)
    out: list[Interval] = []
    ok = False
    for cid in ids:
        info = cals.get(cid) or {}
        if info.get("errors"):
            log.info("calendar_freebusy_calendar_error", user_id=c.user_id, reason=str(info["errors"])[:120])
            continue
        ok = True
        for b in info.get("busy") or []:
            try:
                out.append((_parse(b["start"]), _parse(b["end"])))
            except (KeyError, ValueError, TypeError):
                continue
    if not ok:
        raise GoogleError("FreeBusy answered with errors for every calendar")
    return sorted(out)


def _store(db: Session, c: CalendarConnection, starts: list[datetime], busy: list[Interval] | None) -> None:
    now = utcnow()
    try:
        db.execute(delete(CalendarBusyCache).where(
            CalendarBusyCache.connection_id == c.id,
            CalendarBusyCache.range_start.in_(starts) | (CalendarBusyCache.fetched_at < now - timedelta(hours=1))))
        for s in starts:
            e = s + BUCKET
            part = None if busy is None else [[bs.isoformat(), be.isoformat()] for bs, be in busy
                                              if bs < e and be > s]
            db.add(CalendarBusyCache(connection_id=c.id, range_start=s, range_end=e, fetched_at=now, busy=part))
        db.commit()
    except SQLAlchemyError:  # another request stored the same buckets first
        db.rollback()


def _cached(db: Session, c: CalendarConnection, starts: list[datetime], *,
            any_age: bool = False) -> dict[datetime, list[Interval] | None]:
    """{bucket start: busy (None = Google was unreachable)} for fresh cache entries (`any_age`: also older ones)."""
    now = utcnow()
    out: dict[datetime, list[Interval] | None] = {}
    for row in db.scalars(select(CalendarBusyCache).where(CalendarBusyCache.connection_id == c.id,
                                                          CalendarBusyCache.range_start.in_(starts))):
        ttl = settings.CALENDAR_BUSY_CACHE_SECONDS if row.busy is not None else NEGATIVE_TTL
        if row.fetched_at > now - timedelta(seconds=ttl) or (any_age and row.busy is not None):
            out[row.range_start] = None if row.busy is None else [(_parse(s), _parse(e)) for s, e in row.busy]
    return out


def _for_connection(db: Session, c: CalendarConnection, start: datetime, end: datetime, *,
                    cached_only: bool = False) -> list[Interval] | None:
    starts = buckets(start, end)
    have = _cached(db, c, starts, any_age=cached_only)
    if any(v is None for v in have.values()):
        return None  # Google failed moments ago: don't wait for it again yet
    missing = [s for s in starts if s not in have]
    if cached_only:
        return None if missing else sorted({iv for v in have.values() for iv in v or []})
    result: list[Interval] = [iv for v in have.values() for iv in v or []]
    # Fetch runs of consecutive missing buckets, MAX_FETCH at a time.
    runs: list[list[datetime]] = []
    for s in missing:
        if runs and runs[-1][-1] + BUCKET == s and len(runs[-1]) < MAX_FETCH:
            runs[-1].append(s)
        else:
            runs.append([s])
    for run in runs:
        try:
            got = _fetch(db, c, run[0], run[-1] + BUCKET)
        except CalendarRevoked:
            db.commit()  # the revoked status and the host's notification
            return None
        except GoogleError as exc:
            log.warning("calendar_busy_unavailable", user_id=c.user_id, error=str(exc)[:200], status=exc.status)
            connections.record_error(c, exc)
            db.commit()
            _store(db, c, run, None)
            return None
        db.commit()  # a refreshed access token
        _store(db, c, run, got)
        result.extend(got)
    return sorted(set(result))


def for_hosts(hosts: list[str], start: datetime, end: datetime, *,
              cached_only: bool = False) -> dict[str, list[Interval]]:
    """{host id: calendar busy intervals} for hosts with a working connection and "check for conflicts" on. Hosts
    whose calendar couldn't be read are left out (their Lead Orbit bookings still count).

    `cached_only`: never call Google or write anything, just read the cache. Used while booking, when the caller
    holds row locks on the hosts (a write here, e.g. the "reconnect your calendar" notification referencing the
    users row, would wait on those locks forever); the booking warms the cache with `for_hosts` before locking."""
    if not hosts or not connections.any_configured():
        return {}
    out: dict[str, list[Interval]] = {}
    try:
        with SessionLocal() as db:
            conns = list(db.scalars(select(CalendarConnection).where(
                CalendarConnection.user_id.in_(hosts),
                CalendarConnection.provider.in_([p for p, m in connections.PROVIDERS.items() if m.configured()]),
                CalendarConnection.status == "connected", CalendarConnection.check_conflicts.is_(True))))
            for c in conns:
                try:
                    busy = _for_connection(db, c, start, end, cached_only=cached_only)
                except Exception:  # noqa: BLE001 - never let calendar trouble break the booking page
                    log.exception("calendar_busy_failed", user_id=c.user_id)
                    db.rollback()
                    continue
                if busy is not None:
                    out[c.user_id] = busy
    except SQLAlchemyError:
        log.exception("calendar_busy_db_failed")
    return out


def subtract(intervals: list[Interval], holes: list[Interval]) -> list[Interval]:
    """`intervals` minus every hole (both lists of (start, end))."""
    out: list[Interval] = []
    for s, e in intervals:
        pieces = [(s, e)]
        for hs, he in holes:
            nxt = []
            for ps, pe in pieces:
                if he <= ps or hs >= pe:
                    nxt.append((ps, pe))
                    continue
                if ps < hs:
                    nxt.append((ps, hs))
                if he < pe:
                    nxt.append((he, pe))
            pieces = nxt
        out.extend(pieces)
    return out
