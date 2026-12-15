"""IndiaMART Pull API: fetch leads with the seller's Lead Manager CRM key, for sellers who can't set up IndiaMART's
push (webhook) integration.

GET {INDIAMART_PULL_URL}?glusr_crm_key=KEY&start_time=..&end_time=.. answers
{"CODE": 200, "STATUS": "SUCCESS", "MESSAGE": "", "TOTAL_RECORDS": n, "RESPONSE": [{UNIQUE_QUERY_ID, QUERY_TYPE,
QUERY_TIME, SENDER_NAME, SENDER_MOBILE, SENDER_EMAIL, SENDER_COMPANY, SENDER_CITY, ...}, ...]}. Times are IST.
IndiaMART's limits: a window of at most 7 days, one call per key every 5 minutes (CODE 429; more than 5 calls in a
minute blocks the key for 15 minutes), 401 for a wrong or expired key (a key unused for 7 days expires), 204 when
the window has no leads, 400 for bad dates, 500 when IndiaMART is down.

Each enabled source is pulled by the beat task (app.tasks.lead_sources) every INDIAMART_PULL_INTERVAL_MINUTES.
A cursor (pull_cursor) remembers how far leads were fetched; every window starts INDIAMART_PULL_OVERLAP_MINUTES
before it so late-indexed leads aren't missed. Overlap duplicates, and leads that also arrive by push, are dropped
on UNIQUE_QUERY_ID (lead_source_external_ids). Leads then go through the webhook intake pipeline unchanged.
Repeated key failures pause pulling and tell the source's notify list."""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx
from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.crypto import decrypt_str
from app.core.logging import get_logger
from app.core.permissions import Perm
from app.models.lead_sources import LeadSource
from app.services.lead_sources import intake
from app.services.notification_service import notify
from app.utils.time import as_utc, utcnow

log = get_logger(__name__)

IST = timezone(timedelta(hours=5, minutes=30), "IST")
MIN_INTERVAL_MINUTES = 5  # IndiaMART: one call per key every 5 minutes
MAX_WINDOW = timedelta(days=7) - timedelta(minutes=1)  # IndiaMART: start and end at most 7 days apart
FIRST_PULL = timedelta(days=1)  # a new key starts with the last day of leads
RETENTION = timedelta(days=365)


def interval_minutes() -> int:
    return max(MIN_INTERVAL_MINUTES, int(settings.INDIAMART_PULL_INTERVAL_MINUTES or 0))


def fmt_time(dt: datetime) -> str:
    """IndiaMART's timestamp format, in IST: DD-MM-YYYYHH:MM:SS (as documented, no space)."""
    return as_utc(dt).astimezone(IST).strftime("%d-%m-%Y%H:%M:%S")


# ------------------------------------------------------------------ the HTTP call

@dataclass
class Fetched:
    code: int  # IndiaMART's CODE (200, 204, 400, 401, 429, 500), or 0 when IndiaMART couldn't be reached
    message: str
    records: list[dict]


def _http_get(url: str, params: dict, timeout: float) -> tuple[int, Any]:
    """The only network call (tests replace it). Returns (HTTP status, parsed JSON or None)."""
    with httpx.Client(timeout=timeout, follow_redirects=False) as client:
        r = client.get(url, params=params, headers={"Accept": "application/json"})
    try:
        return r.status_code, r.json()
    except ValueError:
        return r.status_code, None


def fetch(key: str, start: datetime, end: datetime) -> Fetched:
    params = {"glusr_crm_key": key, "start_time": fmt_time(start), "end_time": fmt_time(end)}
    try:
        status, body = _http_get(settings.INDIAMART_PULL_URL, params, settings.INDIAMART_PULL_TIMEOUT_SECONDS)
    except httpx.TimeoutException:
        return Fetched(0, "IndiaMART didn't answer in time. Lead Orbit will try again.", [])
    except httpx.HTTPError:
        return Fetched(0, "Couldn't reach IndiaMART. Lead Orbit will try again.", [])
    if not isinstance(body, dict):
        return Fetched(status if status >= 400 else 500,
                       f"IndiaMART sent a response Lead Orbit couldn't read (HTTP {status}).", [])
    try:
        code = int(body.get("CODE") or status)
    except (TypeError, ValueError):
        code = status
    if code == 200 and str(body.get("STATUS") or "").upper() == "FAILURE":
        code = 400
    resp = body.get("RESPONSE")
    records = [r for r in resp if isinstance(r, dict)] if isinstance(resp, list) else \
        [resp] if isinstance(resp, dict) and resp else []
    return Fetched(code, str(body.get("MESSAGE") or "").strip()[:400], records)


# ------------------------------------------------------------------ pulling one source

@dataclass
class PullResult:
    status: str  # ok | error | rate_limited | paused | skipped (pulled less than 5 minutes ago)
    message: str
    created: int = 0
    updated: int = 0
    duplicates: int = 0
    failed: int = 0
    window_start: datetime | None = None
    window_end: datetime | None = None


def _claim(db: Session, source_id: str, now: datetime) -> bool:
    """Take the source's 5-minute pull slot atomically (beat and "Pull now" never both call IndiaMART)."""
    cutoff = now - timedelta(minutes=MIN_INTERVAL_MINUTES)
    res = db.execute(update(LeadSource)
                     .where(LeadSource.id == source_id,
                            or_(LeadSource.last_pulled_at.is_(None), LeadSource.last_pulled_at <= cutoff))
                     .values(last_pulled_at=now)
                     .execution_options(synchronize_session=False))
    return res.rowcount == 1


def window(source: LeadSource, now: datetime, backfill: bool = False) -> tuple[datetime, datetime]:
    if backfill:
        return now - MAX_WINDOW, now
    cursor = as_utc(source.pull_cursor) or (now - FIRST_PULL)
    start = max(cursor - timedelta(minutes=max(0, settings.INDIAMART_PULL_OVERLAP_MINUTES)),
                now - RETENTION + timedelta(days=1))
    start = min(start, now - timedelta(minutes=1))
    return start, min(now, start + MAX_WINDOW)


def pull_source(db: Session, source: LeadSource, *, backfill: bool = False) -> PullResult:
    """Pull one source now (if its 5-minute slot is free). Commits: the slot is committed before IndiaMART is
    called, so no row lock is held during the request, and the leads and status are committed after."""
    now = utcnow()
    if not _claim(db, source.id, now):
        db.rollback()
        return PullResult("skipped", "IndiaMART allows one pull every 5 minutes.")
    db.commit()
    db.refresh(source)
    if source.kind != "indiamart" or not source.pull_key_encrypted:
        return PullResult("error", "No IndiaMART CRM key is saved.")
    try:
        key = decrypt_str(source.pull_key_encrypted)
    except ValueError:
        return _finish_error(db, source, now, 0, "The saved CRM key can't be read. Save the key again.", None, None)
    start, end = window(source, now, backfill)
    got = fetch(key, start, end)

    if got.code in (200, 204):
        res = PullResult("ok", got.message, window_start=start, window_end=end)
        if got.records:
            for r in intake.receive(db, source, got.records, ip=None, via="pull"):
                if r.duplicate:
                    res.duplicates += 1
                elif r.delivery is not None and r.delivery.status == "ok":
                    res.created += r.delivery.outcome == "created"
                    res.updated += r.delivery.outcome == "updated"
                else:
                    res.failed += 1
        # "Leads before ... will be available after 24 hours from the key generation time": keep the cursor so
        # that window is read again once IndiaMART has it.
        pending = got.code == 204 and "available after" in got.message.lower()
        if not pending:
            if backfill:
                source.pull_cursor = max(as_utc(source.pull_cursor) or end, end)
            else:
                source.pull_cursor = end
        source.pull_status, source.pull_error, source.pull_auth_failures = "ok", None, 0
        catching_up = not backfill and end < now
        source.next_pull_at = now + timedelta(minutes=MIN_INTERVAL_MINUTES if catching_up else interval_minutes())
        new = res.created + res.updated
        res.message = (f"{new} new lead{'s' if new != 1 else ''} from IndiaMART" if new
                       else "No new leads in this period") + (f", {res.failed} couldn't be added" if res.failed else "")
        db.commit()
        return res

    msg = got.message or {401: "IndiaMART refused the CRM key.", 429: "IndiaMART says too many requests.",
                          500: "IndiaMART had an error. Lead Orbit will try again."}.get(got.code,
                                                                                         f"IndiaMART error {got.code}")
    return _finish_error(db, source, now, got.code, msg, start, end)


def _finish_error(db: Session, source: LeadSource, now: datetime, code: int, msg: str,
                  start: datetime | None, end: datetime | None) -> PullResult:
    status = "error"
    if code == 429:
        status = "rate_limited"
        text = f"Rate limited by IndiaMART: {msg}"
        source.next_pull_at = now + timedelta(minutes=max(MIN_INTERVAL_MINUTES,
                                                          settings.INDIAMART_PULL_RATE_LIMIT_BACKOFF_MINUTES))
    elif code == 401:
        source.pull_auth_failures = (source.pull_auth_failures or 0) + 1
        text = f"IndiaMART refused the CRM key: {msg}"
        source.next_pull_at = now + timedelta(minutes=interval_minutes())
        if source.pull_auth_failures >= max(1, settings.INDIAMART_PULL_PAUSE_AFTER_AUTH_FAILURES):
            status = "paused"
            source.pull_enabled = False
            text = (f"Pulling is paused: IndiaMART refused the CRM key {source.pull_auth_failures} times in a row "
                    f"({msg}). Generate a new key in IndiaMART Lead Manager and save it here.")
    else:
        text = f"Couldn't pull from IndiaMART: {msg}"
        source.next_pull_at = now + timedelta(minutes=interval_minutes())
    text = text[:500]
    changed = (source.pull_status, source.pull_error) != (status, text)
    source.pull_status, source.pull_error = status, text
    if changed:  # a failure that repeats every few minutes is logged once, not 50 times over the real leads
        last = source.last_received_at
        payload = {"pull": {"code": code, "message": msg[:400],
                            "from": start.isoformat() if start else None, "to": end.isoformat() if end else None}}
        intake.log_delivery(db, source, "rejected" if code == 401 else "error", text, payload)
        source.last_received_at = last  # a failed pull is not a received lead
        intake.trim_log(db, source.id)
    if status == "paused":
        _notify_paused(db, source)
    db.commit()
    return PullResult(status, text, window_start=start, window_end=end)


def _notify_paused(db: Session, source: LeadSource) -> None:
    from app.services.forms.service import members_with

    members = members_with(db, source.organization_id, source.application_id, Perm.LEAD_SOURCES_READ)
    ids = [u for u in (source.notify_user_ids or []) if u in members]
    if not ids:
        ids = [u for u in (source.owner_id, source.created_by_id) if u and u in members][:1]
    for uid in dict.fromkeys(ids):
        notify(db, uid, type_="lead_source_pull_paused",
               title=f"IndiaMART lead pulling paused for {source.name}"[:160],
               body="IndiaMART keeps refusing the CRM key, so new IndiaMART leads aren't being fetched. "
                    "Save a new key from IndiaMART Lead Manager to resume.",
               link=f"/apps/{source.application_id}/lead-sources/{source.id}", level="error",
               organization_id=source.organization_id, application_id=source.application_id)


# ------------------------------------------------------------------ the beat task

def due_source_ids(db: Session, now: datetime, limit: int) -> list[str]:
    from app.models import Application, Organization

    q = (select(LeadSource.id)
         .join(Application, Application.id == LeadSource.application_id)
         .join(Organization, Organization.id == LeadSource.organization_id)
         .where(LeadSource.kind == "indiamart", LeadSource.pull_enabled.is_(True), LeadSource.enabled.is_(True),
                LeadSource.pull_key_encrypted.is_not(None),
                or_(LeadSource.next_pull_at.is_(None), LeadSource.next_pull_at <= now),
                Application.deleted_at.is_(None), Organization.status != "suspended")
         .order_by(LeadSource.next_pull_at)
         .limit(limit))
    return list(db.scalars(q))


def tick() -> dict:
    """Pull every source that is due. Each source in its own session: one failure never stops the others."""
    from app.core.database import SessionLocal

    with SessionLocal() as db:
        ids = due_source_ids(db, utcnow(), max(1, settings.INDIAMART_PULL_BATCH))
    out = {"due": len(ids), "pulled": 0, "leads": 0, "errors": 0}
    for sid in ids:
        with SessionLocal() as db:
            s = db.get(LeadSource, sid)
            if s is None:
                continue
            try:
                r = pull_source(db, s)
            except Exception:  # noqa: BLE001 - one broken source must not stop the rest
                db.rollback()
                log.exception("indiamart_pull_failed", source_id=sid)
                out["errors"] += 1
                continue
            if r.status != "skipped":
                out["pulled"] += 1
            out["leads"] += r.created + r.updated
            out["errors"] += r.status in ("error", "rate_limited", "paused")
    return out
