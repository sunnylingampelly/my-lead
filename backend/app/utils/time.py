from datetime import UTC, datetime


def utcnow() -> datetime:
    return datetime.now(UTC)


def as_utc(value: datetime | None) -> datetime | None:
    """Treat naive datetimes read from the database as UTC."""
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def local_text(value: datetime | None, tz_name: str | None, fmt: str = "%d %b %Y, %I:%M %p") -> str:
    """A time for people: in the application's time zone with its abbreviation (e.g. "12 Dec 2026, 03:30 PM IST")."""
    from zoneinfo import ZoneInfo

    if value is None:
        return ""
    try:
        tz = ZoneInfo(tz_name or "UTC")
    except Exception:  # noqa: BLE001 - an unknown zone name: UTC
        tz = ZoneInfo("UTC")
    local = as_utc(value).astimezone(tz)
    return f"{local.strftime(fmt).lstrip('0')} {local.tzname() or ''}".strip()


def app_timezone(db, application_id: str | None) -> str:
    """The application's time zone name (UTC when unknown)."""
    if not application_id:
        return "UTC"
    from app.models import Application

    app = db.get(Application, application_id)
    return (app.timezone if app else None) or "UTC"
