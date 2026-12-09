"""Two workflow building blocks: the "Send to a webhook" step and the "A date is reached" trigger.

Webhook step (node type "webhook", Pro: part of API and webhooks)
* POSTs JSON {"event": "workflow.step", "workflow": {...}, "run_id", "step_id", "contact": {...}} to an https URL
  the editor chose, with an optional custom header (for example an API key the receiver expects) and
  `X-LeadOrbit-Workflow: <workflow id>`. The same SSRF rules as developer webhooks apply, checked when the
  workflow is published and again before every call. Redirects are not followed; 10 second timeout.
* 2xx: done. A timeout, connection error, 429 or 5xx is retried after 5, 30 and 120 minutes (the person waits on
  the step), then the step fails and the journey continues. Other 4xx fail at once and the journey continues.

Date trigger (kind "date_reached")
* Fires for every contact whose date field (a custom contact field of type date, stored "YYYY-MM-DD") is
  `offset_days` from today in the application's time zone, at `time` (HH:MM, default 09:00) local time.
  Negative offsets fire before the date (a reminder 7 days before a renewal), positive ones after.
* `yearly`: only the month and day count (birthdays, anniversaries); 29 February is celebrated on 28 February in
  other years. Each year is a new entry, so it repeats every year.
* Checked when it is due and then hourly for the rest of the day (contacts added or changed later that day still
  get it); enrollment is unique per contact, field and date, so nobody enters twice for the same date.
"""
import json
import re
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.models import Application, Contact
from app.models.audience import ContactAttributeDefinition
from app.utils.time import as_utc, utcnow

log = get_logger(__name__)

WEBHOOK_TIMEOUT = 10.0
WEBHOOK_RETRIES = (timedelta(minutes=5), timedelta(minutes=30), timedelta(hours=2))
HEADER_NAME_RE = re.compile(r"^[A-Za-z0-9-]{1,60}$")
RESERVED_HEADERS = {"host", "content-length", "content-type", "transfer-encoding", "connection", "user-agent",
                    "x-leadorbit-workflow"}
TIME_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
SCAN_LIMIT = 5000


# ------------------------------------------------------------------ webhook step


def webhook_issue(db: Session, ctx, d: dict) -> str | None:
    from app.services.billing import plans
    from app.services.developers.webhooks import UnsafeUrl, check_url

    if not plans.has_feature(db, ctx.organization_id, "api_access"):
        return "Webhook steps are part of Pro (API and webhooks). Upgrade to Pro to use them."
    if not (d.get("url") or "").strip():
        return "Enter the URL to send to"
    try:
        check_url(d["url"])
    except UnsafeUrl as exc:
        return str(exc)
    name = (d.get("header_name") or "").strip()
    if name and (not HEADER_NAME_RE.match(name) or name.lower() in RESERVED_HEADERS):
        return "Use a simple header name, for example Authorization or X-Api-Key"
    if name and not (d.get("header_value") or "").strip():
        return "Enter the header value, or remove the header name"
    if len(str(d.get("header_value") or "")) > 500:
        return "Keep the header value under 500 characters"
    return None


def webhook_payload(db: Session, w, run_id: str, node_id: str, contact: Contact) -> dict:
    from app.services.developers import serializers

    return {"event": "workflow.step", "sent_at": utcnow().isoformat(),
            "workflow": {"id": w.id, "name": w.name, "application_id": w.application_id},
            "run_id": run_id, "step_id": node_id, "contact": serializers.contact(contact)}


def run_webhook(db: Session, w, run, node: dict, contact: Contact, tries: int) -> tuple[str, str, datetime | None]:
    """(outcome, detail, retry_at). outcome: done | failed | waiting (retry at retry_at)."""
    from app.services.billing import plans
    from app.services.developers import webhooks as wh

    d = node.get("data") or {}
    if not plans.has_feature(db, w.organization_id, "api_access"):
        return "failed", "Webhook steps are part of Pro", None
    try:
        url = wh.check_url(d.get("url") or "")
    except wh.UnsafeUrl as exc:
        return "failed", str(exc), None
    headers = {"Content-Type": "application/json", "User-Agent": wh.USER_AGENT, "X-LeadOrbit-Workflow": w.id}
    name = (d.get("header_name") or "").strip()
    if name and HEADER_NAME_RE.match(name) and name.lower() not in RESERVED_HEADERS:
        headers[name] = str(d.get("header_value") or "")
    body = json.dumps(webhook_payload(db, w, run.id, node["id"], contact), default=str).encode()
    host = url.split("/")[2]
    try:
        status, _ = wh._post(url, body, headers, WEBHOOK_TIMEOUT)
    except Exception as exc:  # noqa: BLE001 - network errors of any kind are retried
        status, err = 0, type(exc).__name__
    else:
        err = f"HTTP {status}"
    if 200 <= status < 300:
        return "done", f"Sent to {host} (HTTP {status})", None
    retryable = status == 0 or status == 429 or status >= 500
    if retryable and tries < len(WEBHOOK_RETRIES):
        at = utcnow() + WEBHOOK_RETRIES[tries]
        return "waiting", f"{host} answered {err}; trying again at {at.isoformat(timespec='minutes')}", at
    return "failed", f"{host} answered {err}" + (" after several tries" if retryable else ""), None


def preview_webhook(d: dict) -> str:
    url = (d.get("url") or "").strip()
    host = url.split("/")[2] if url.count("/") >= 2 else "?"
    return f"Would send the contact's details to {host}"


# ------------------------------------------------------------------ date trigger


def date_fields(db: Session, app_id: str) -> dict[str, str]:
    return dict(db.execute(select(ContactAttributeDefinition.key, ContactAttributeDefinition.label).where(
        ContactAttributeDefinition.application_id == app_id, ContactAttributeDefinition.data_type == "date")).all())


def date_issue(db: Session, app_id: str, d: dict) -> str | None:
    if d.get("field") not in date_fields(db, app_id):
        return "Choose a date field (add one under Contacts → Custom fields if you have none)"
    try:
        off = int(d.get("offset_days") or 0)
    except (TypeError, ValueError):
        return "Enter how many days before or after"
    if not -365 <= off <= 365:
        return "Choose up to 365 days before or after"
    if d.get("time") and not TIME_RE.match(str(d["time"])):
        return "Enter the time as HH:MM"
    return None


def _tz(db: Session, app_id: str) -> ZoneInfo:
    app = db.get(Application, app_id)
    try:
        return ZoneInfo(app.timezone if app and app.timezone else "UTC")
    except Exception:  # noqa: BLE001 - an unknown zone falls back to UTC
        return ZoneInfo("UTC")


def fire_moment(db: Session, app_id: str, d: dict, now: datetime | None = None) -> tuple[date, datetime]:
    """(today in the app's zone, today's firing moment in UTC)."""
    local_now = as_utc(now or utcnow()).astimezone(_tz(db, app_id))
    hh, mm = (int(x) for x in (d.get("time") or "09:00").split(":"))
    local = local_now.replace(hour=hh, minute=mm, second=0, microsecond=0)
    return local_now.date(), local.astimezone(UTC)


def date_due(db: Session, w, d: dict, now: datetime | None = None) -> bool:
    """Scan at the firing moment, then at most hourly for the rest of the local day."""
    now = as_utc(now or utcnow())
    _, at = fire_moment(db, w.application_id, d, now)
    if now < at:
        return False
    last = as_utc(w.trigger_cursor)
    return last is None or last < at or now - last >= timedelta(hours=1)


def date_candidates(db: Session, w, d: dict, now: datetime | None = None) -> list[tuple[str, str]]:
    field = d.get("field")
    if field not in date_fields(db, w.application_id):
        return []
    today, _ = fire_moment(db, w.application_id, d, now)
    target = today - timedelta(days=int(d.get("offset_days") or 0))
    value = func.json_unquote(func.json_extract(Contact.attributes, f'$."{field}"'))
    q = select(Contact.id).where(Contact.application_id == w.application_id, Contact.status != "blocked")
    if d.get("yearly"):
        md = target.strftime("%m-%d")
        days = [md]
        if md == "02-28" and not _leap(target.year):
            days.append("02-29")
        q = q.where(or_(*[func.substr(value, 6, 5) == x for x in days]), func.length(value) >= 10)
        key = f"date:{field}:{target.year}"
    else:
        q = q.where(func.substr(value, 1, 10) == target.isoformat())
        key = f"date:{field}:{target.isoformat()}"
    return [(cid, key) for cid in db.scalars(q.limit(SCAN_LIMIT))]


def _leap(y: int) -> bool:
    return y % 4 == 0 and (y % 100 != 0 or y % 400 == 0)


def preview_date(db: Session, app_id: str, d: dict) -> str:
    label = date_fields(db, app_id).get(d.get("field") or "", "a date field")
    off = int(d.get("offset_days") or 0)
    when = "on the date" if off == 0 else (f"{-off} days before" if off < 0 else f"{off} days after")
    return f"{label}: {when}{', every year' if d.get('yearly') else ''} at {d.get('time') or '09:00'}"
