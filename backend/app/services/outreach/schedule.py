"""Sending rules as pure functions of an explicit `now` (easy to test): the sequence's send window in its own time
zone, follow-up timing, a mailbox's daily cap with the warm-up ramp, and random spacing between sends."""
import random
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.core.config import settings
from app.utils.time import as_utc

DAY_NAMES = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


def zone(name: str | None) -> ZoneInfo:
    try:
        return ZoneInfo(name or "Asia/Kolkata")
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("UTC")


def valid_zone(name: str) -> bool:
    try:
        ZoneInfo(name)
        return True
    except (ZoneInfoNotFoundError, ValueError):
        return False


def hm(value: str) -> time:
    h, m = (int(x) for x in value.split(":"))
    return time(h, m)


def in_window(seq, now: datetime) -> bool:
    tz = zone(seq.timezone)
    local = as_utc(now).astimezone(tz)
    days = set(seq.send_days or [])
    return local.weekday() in days and hm(seq.window_start) <= local.time().replace(tzinfo=None) < hm(seq.window_end)


def next_window_start(seq, now: datetime) -> datetime:
    """`now` when inside the window, else the next opening (UTC). Falls back to `now` if no day is allowed."""
    now = as_utc(now)
    if in_window(seq, now):
        return now
    tz = zone(seq.timezone)
    local = now.astimezone(tz)
    days = set(seq.send_days or [])
    start = hm(seq.window_start)
    for add in range(0, 8):
        d: date = local.date() + timedelta(days=add)
        if d.weekday() not in days:
            continue
        opening = datetime.combine(d, start, tzinfo=tz)
        if opening > local:
            return opening.astimezone(now.tzinfo)
    return now


def follow_up_at(seq, last_sent: datetime, delay_days: int) -> datetime:
    return next_window_start(seq, as_utc(last_sent) + timedelta(days=max(0, int(delay_days or 0))))


def daily_cap(mb, now: datetime) -> int:
    """Today's cap: the mailbox's cap, or the warm-up ramp (start, then +step a day) while that is lower."""
    cap = max(1, min(int(mb.daily_cap or settings.OUTREACH_DEFAULT_DAILY_CAP), settings.OUTREACH_MAX_DAILY_CAP))
    if not mb.warmup or mb.warmup_started_at is None:
        return cap
    days = max(0, (as_utc(now) - as_utc(mb.warmup_started_at)).days)
    return min(cap, settings.OUTREACH_WARMUP_START + settings.OUTREACH_WARMUP_STEP * days)


def spacing_seconds(mb, rng: random.Random | None = None) -> int:
    lo = max(settings.OUTREACH_MIN_DELAY_SECONDS, int(mb.min_delay_seconds or 120))
    hi = min(settings.OUTREACH_MAX_DELAY_SECONDS, max(lo, int(mb.max_delay_seconds or lo)))
    return (rng or random).randint(lo, hi)


def window_label(seq) -> str:
    days = sorted(set(seq.send_days or []))
    if days == [0, 1, 2, 3, 4]:
        d = "Mon–Fri"
    elif days == [0, 1, 2, 3, 4, 5]:
        d = "Mon–Sat"
    elif days == list(range(7)):
        d = "Every day"
    else:
        d = ", ".join(DAY_NAMES[x] for x in days)
    return f"{d} {seq.window_start}–{seq.window_end} ({seq.timezone})"
