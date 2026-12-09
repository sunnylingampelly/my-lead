"""Emails the platform's administrators when something breaks: an API crash, a background job that failed for good,
the scheduler or worker stopping, a late or failed backup.

* Sent straight through the system email provider (not the Celery queue: a stalled worker must still be reported),
  in a daemon thread so a request never waits on it.
* The same alert (its `key`: kind and place, never user data) goes out at most once per OPS_ALERT_THROTTLE_MINUTES,
  and at most MAX_PER_HOUR alerts per hour in total, so a crash loop can't flood an inbox.
* The newest 50 alerts are kept in Redis for the admin area.
* Details are scrubbed of email addresses, phone-like numbers and long tokens before they leave the server.
"""
import json
import re
import threading
import time
from html import escape

from app.core.config import settings
from app.core.logging import get_logger

log = get_logger(__name__)

MAX_PER_HOUR = 20
RECENT_KEY = "ops:alerts:recent"
_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+")
_PHONE_RE = re.compile(r"\+?\d[\d\s-]{8,}\d")
_TOKEN_RE = re.compile(r"\b[A-Za-z0-9_\-]{32,}\b")

_mem: dict[str, float] = {}
_mem_recent: list[dict] = []
_lock = threading.Lock()


def scrub(text: str, limit: int = 600) -> str:
    text = _EMAIL_RE.sub("[email]", str(text or ""))
    text = _PHONE_RE.sub("[number]", text)
    text = _TOKEN_RE.sub("[token]", text)
    return text[:limit]


def _redis():
    if settings.ENVIRONMENT == "test" or settings.CELERY_TASK_ALWAYS_EAGER:
        return None
    try:
        import redis

        r = redis.Redis.from_url(settings.REDIS_URL, socket_connect_timeout=0.5, socket_timeout=0.5)
        r.ping()
        return r
    except Exception:
        return None


def _claim(key: str) -> bool:
    """True when this alert may be sent now (not throttled)."""
    ttl = max(settings.OPS_ALERT_THROTTLE_MINUTES, 1) * 60
    hour = int(time.time() // 3600)
    r = _redis()
    if r is not None:
        try:
            if not r.set(f"ops:alert:{key}"[:200], "1", nx=True, ex=ttl):
                return False
            n = r.incr(f"ops:alerts:hour:{hour}")
            r.expire(f"ops:alerts:hour:{hour}", 3700)
            return n <= MAX_PER_HOUR
        except Exception:
            log.warning("ops_alert_redis_failed")
    now = time.time()
    with _lock:
        if _mem.get(key, 0) > now:
            return False
        _mem[key] = now + ttl
        count = sum(1 for a in _mem_recent if a.get("at", 0) > now - 3600)
        return count < MAX_PER_HOUR


def _remember(entry: dict) -> None:
    r = _redis()
    if r is not None:
        try:
            r.lpush(RECENT_KEY, json.dumps(entry))
            r.ltrim(RECENT_KEY, 0, 49)
            return
        except Exception:
            log.warning("ops_alert_redis_failed")
    with _lock:
        _mem_recent.insert(0, entry)
        del _mem_recent[50:]


def recent(limit: int = 20) -> list[dict]:
    r = _redis()
    if r is not None:
        try:
            return [json.loads(x) for x in r.lrange(RECENT_KEY, 0, limit - 1)]
        except Exception:
            log.warning("ops_alert_redis_failed")
    with _lock:
        return list(_mem_recent[:limit])


def recipients() -> list[str]:
    if settings.OPS_ALERT_EMAILS:
        return [e.strip().lower() for e in settings.OPS_ALERT_EMAILS if e and "@" in e]
    from sqlalchemy import select

    from app.core.database import SessionLocal
    from app.models import User

    try:
        with SessionLocal() as db:
            return list(db.scalars(select(User.email).where(User.platform_role == "super_admin",
                                                            User.is_active.is_(True), User.deleted_at.is_(None))))
    except Exception:
        log.exception("ops_alert_recipients_failed")
        return []


def _email(title: str, detail: str, rows: list[tuple[str, str]]) -> tuple[str, str, str]:
    from app.services import mail_templates as mt

    subject = f"[{settings.APP_NAME} alert] {title}"
    body = (mt.p(escape(detail)) + mt.details_table(rows)
            + mt.p("Open the admin area for backups and recent alerts. This alert won't repeat for "
                   f"{settings.OPS_ALERT_THROTTLE_MINUTES} minutes."))
    html = mt.render(title=title, body_html=body, preheader=detail[:120],
                     cta=("Open admin", f"{settings.FRONTEND_URL.rstrip('/')}/admin"), show_link=False,
                     footer=f"Operations alert for {settings.APP_NAME} administrators ({settings.ENVIRONMENT}).")
    text = "\n".join([title, "", detail, ""] + [f"{k}: {v}" for k, v in rows])
    return subject, html, text


def _deliver(subject: str, html: str, text: str, to: list[str]) -> None:
    from app.providers.email.base import OutboundEmail
    from app.providers.email.factory import get_system_email_provider

    try:
        provider = get_system_email_provider()
        for addr in to:
            provider.send(OutboundEmail(to_email=addr, to_name=None, subject=subject, html=html, text=text,
                                        from_email=settings.SYSTEM_EMAIL_FROM_ADDRESS,
                                        from_name=settings.SYSTEM_EMAIL_FROM_NAME,
                                        reply_to=settings.SYSTEM_EMAIL_REPLY_TO, tags=("system:ops_alert",)))
    except Exception:
        log.exception("ops_alert_send_failed")


def alert(key: str, title: str, detail: str, *, rows: list[tuple[str, str]] | None = None,
          severity: str = "error", force: bool = False) -> bool:
    """Record and email an alert. Returns True when an email was sent (or queued in a thread)."""
    if not settings.OPS_ALERTS_ENABLED and not force:
        return False
    detail = scrub(detail)
    if not force and not _claim(key):
        return False
    rows = [(k, scrub(v, 300)) for k, v in (rows or [])]
    entry = {"at": time.time(), "key": key[:120], "title": title[:150], "detail": detail, "severity": severity}
    _remember(entry)
    log.warning("ops_alert", key=key[:120], title=title[:150])
    to = recipients()
    if not to:
        return False
    rows = rows + [("Environment", settings.ENVIRONMENT), ("Server", settings.BACKEND_PUBLIC_URL)]
    subject, html, text = _email(title, detail, rows)
    if settings.ENVIRONMENT == "test" or settings.CELERY_TASK_ALWAYS_EAGER:
        _deliver(subject, html, text, to)
    else:
        threading.Thread(target=_deliver, args=(subject, html, text, to), daemon=True).start()
    return True


def report_exception(where: str, exc: BaseException, place: str) -> bool:
    """An unhandled error in the API (`where`="api", place=route) or a background job ("task", task name)."""
    kind = type(exc).__name__
    label = "The API hit an unexpected error" if where == "api" else "A background job failed"
    return alert(f"{where}:{place}:{kind}", f"{label}: {kind}", f"{kind}: {exc}",
                 rows=[("Where", f"{'Route' if where == 'api' else 'Job'} {place}"), ("Error", kind)])


def reset_for_tests() -> None:
    with _lock:
        _mem.clear()
        _mem_recent.clear()
