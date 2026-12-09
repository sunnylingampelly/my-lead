"""Outbound webhooks: endpoints (URL, signing secret, events, on/off), signed delivery with retries, the delivery
log and "send a test event".

Delivery
* Each event becomes one WebhookDelivery per subscribed, enabled endpoint, sent as a JSON POST with
  `X-LeadOrbit-Signature: t=<unix time>,v1=<hex HMAC-SHA256 of "<t>.<raw body>" with the endpoint secret>`.
* Any 2xx is success. Anything else (or a timeout / connection error) is retried with backoff
  (1 min, 5 min, 30 min, 2 h, 6 h: six attempts in all). Redirects are not followed.
* WEBHOOK_DISABLE_AFTER_FAILURES failed attempts in a row turn the endpoint off and tell the people who manage it.
* The newest DELIVERY_KEEP finished deliveries per endpoint are kept.

Safety (SSRF): only https URLs (plain http too in tests), no credentials in the URL, and the host must resolve
only to public addresses: private, loopback, link-local (incl. cloud metadata), CGNAT, multicast and reserved
ranges are refused, both when the URL is saved and again before every attempt.
"""
import hashlib
import hmac
import ipaddress
import json
import secrets
import socket
import time
import uuid
from datetime import timedelta
from urllib.parse import urlsplit

import httpx
from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.crypto import decrypt_str, encrypt_str
from app.core.errors import NotFound, ValidationFailed
from app.core.logging import get_logger
from app.core.permissions import Perm
from app.models.developers import DELIVERY_KEEP, WEBHOOK_EVENTS, WebhookDelivery, WebhookEndpoint
from app.services import audit_service
from app.services.billing import plans
from app.utils.time import utcnow

log = get_logger(__name__)

FEATURE = "api_access"
MAX_ENDPOINTS_PER_APP = 10
BACKOFF = (timedelta(minutes=1), timedelta(minutes=5), timedelta(minutes=30), timedelta(hours=2), timedelta(hours=6))
MAX_ATTEMPTS = len(BACKOFF) + 1
SIGNATURE_HEADER = "X-LeadOrbit-Signature"
USER_AGENT = "LeadOrbit-Webhooks/1.0"
EVENT_LABELS = {
    "contact.created": "Contact created",
    "contact.updated": "Contact updated",
    "deal.created": "Deal created",
    "deal.stage_changed": "Deal moved to another stage",
    "deal.won": "Deal won",
    "deal.lost": "Deal lost",
    "form.submitted": "Lead form submitted",
    "lead.received": "Lead received from a lead source",
    "booking.created": "Booking created",
    "booking.rescheduled": "Booking rescheduled",
    "booking.cancelled": "Booking cancelled",
    "quote.accepted": "Quote accepted",
    "payment.received": "Payment received (UPI, confirmed by your team)",
}
_BLOCKED_HOST_SUFFIXES = (".localhost", ".local", ".internal", ".localdomain", ".home.arpa")


class UnsafeUrl(ValueError):
    pass


# ------------------------------------------------------------------ URL safety

def _resolve(host: str, port: int) -> list[str]:
    """Every address the host resolves to. Patched in tests (no network)."""
    infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return list(dict.fromkeys(info[4][0] for info in infos))


def _public_ip(value: str) -> bool:
    try:
        ip = ipaddress.ip_address(value.split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return ip.is_global and not ip.is_multicast and not ip.is_reserved and not ip.is_link_local


def check_url(url: str) -> str:
    """Validate an endpoint URL for SSRF safety. Returns it trimmed; raises UnsafeUrl with a readable reason."""
    url = (url or "").strip()
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError as exc:
        raise UnsafeUrl("Enter a valid URL") from exc
    allowed = ("https", "http") if settings.ENVIRONMENT == "test" else ("https",)
    if parts.scheme not in allowed:
        raise UnsafeUrl("The URL must start with https://")
    if parts.username or parts.password:
        raise UnsafeUrl("Remove the user name and password from the URL")
    host = (parts.hostname or "").rstrip(".").lower()
    if not host or "." not in host and ":" not in host:
        raise UnsafeUrl("Enter a URL with a public host name")
    if host == "localhost" or host.endswith(_BLOCKED_HOST_SUFFIXES):
        raise UnsafeUrl("Webhooks can't be sent to internal addresses")
    try:
        ipaddress.ip_address(host)
        addrs = [host]
    except ValueError:
        try:
            addrs = _resolve(host, port or (443 if parts.scheme == "https" else 80))
        except (OSError, UnicodeError) as exc:
            raise UnsafeUrl("We couldn't find that host. Check the URL.") from exc
    if not addrs or not all(_public_ip(a) for a in addrs):
        raise UnsafeUrl("Webhooks can't be sent to private, local or internal addresses")
    return url


# ------------------------------------------------------------------ endpoints (signed-in admins)

def _secret() -> str:
    return "whsec_" + secrets.token_urlsafe(32)


def secret_of(e: WebhookEndpoint) -> str:
    return decrypt_str(e.secret_encrypted)


def _events(events: list[str]) -> list[str]:
    chosen = set(events or [])
    if not chosen:
        raise ValidationFailed("Choose at least one event", code="EVENTS_REQUIRED")
    unknown = chosen - set(WEBHOOK_EVENTS)
    if unknown:
        raise ValidationFailed(f"Unknown event: {sorted(unknown)[0]}", code="INVALID_EVENT")
    return [e for e in WEBHOOK_EVENTS if e in chosen]


def _valid_url(url: str) -> str:
    try:
        return check_url(url)
    except UnsafeUrl as exc:
        raise ValidationFailed(str(exc), code="INVALID_WEBHOOK_URL") from exc


def _audit(db: Session, ctx, action: str, e: WebhookEndpoint, summary: str) -> None:
    audit_service.record(db, action, actor_user_id=ctx.user.id if ctx.user else None,
                         organization_id=ctx.organization_id, application_id=ctx.application_id,
                         target_type="webhook_endpoint", target_id=e.id, summary=summary[:255],
                         meta={"url": e.url[:300], "events": e.events})


def get_endpoint(db: Session, ctx, endpoint_id: str) -> WebhookEndpoint:
    e = db.get(WebhookEndpoint, endpoint_id) if endpoint_id else None
    if e is None or e.application_id != ctx.application_id:
        raise NotFound("Webhook endpoint not found")
    return e


def list_endpoints(db: Session, ctx) -> list[WebhookEndpoint]:
    ctx.require(Perm.SETTINGS_READ)
    return list(db.scalars(select(WebhookEndpoint).where(WebhookEndpoint.application_id == ctx.application_id)
                           .order_by(WebhookEndpoint.created_at)))


def create_endpoint(db: Session, ctx, *, url: str, events: list[str], description: str | None = None,
                    enabled: bool = True, internal: bool = False) -> WebhookEndpoint:
    """`internal`: made by an integration through the public API (REST hooks): the API key's write scope was
    checked by the caller instead of the settings permission."""
    if not internal:
        ctx.require(Perm.SETTINGS_WRITE)
    plans.require_feature(db, ctx.organization_id, FEATURE)
    n = db.scalar(select(func.count(WebhookEndpoint.id)).where(
        WebhookEndpoint.application_id == ctx.application_id)) or 0
    if n >= MAX_ENDPOINTS_PER_APP:
        raise ValidationFailed(f"An application can have up to {MAX_ENDPOINTS_PER_APP} webhook endpoints",
                               code="TOO_MANY_ENDPOINTS")
    e = WebhookEndpoint(organization_id=ctx.organization_id, application_id=ctx.application_id, url=_valid_url(url),
                        description=(description or "").strip()[:200] or None, secret_encrypted=encrypt_str(_secret()),
                        events=_events(events), enabled=enabled, failure_count=0,
                        created_by_id=ctx.user.id if ctx.user else None)
    db.add(e)
    db.flush()
    _audit(db, ctx, "webhook_endpoint.created", e, f"Added webhook endpoint {e.url}")
    return e


def update_endpoint(db: Session, ctx, endpoint_id: str, values: dict) -> WebhookEndpoint:
    ctx.require(Perm.SETTINGS_WRITE)
    e = get_endpoint(db, ctx, endpoint_id)
    if values.get("enabled") or "url" in values or "events" in values:
        plans.require_feature(db, ctx.organization_id, FEATURE)
    if "url" in values and values["url"] is not None:
        e.url = _valid_url(values["url"])
    if "events" in values and values["events"] is not None:
        e.events = _events(values["events"])
    if "description" in values:
        e.description = (values["description"] or "").strip()[:200] or None
    if values.get("enabled") is not None:
        if values["enabled"] and not e.enabled:
            e.failure_count, e.disabled_reason = 0, None
        e.enabled = bool(values["enabled"])
    _audit(db, ctx, "webhook_endpoint.updated", e, f"Updated webhook endpoint {e.url}")
    return e


def rotate_secret(db: Session, ctx, endpoint_id: str) -> WebhookEndpoint:
    ctx.require(Perm.SETTINGS_WRITE)
    e = get_endpoint(db, ctx, endpoint_id)
    e.secret_encrypted = encrypt_str(_secret())
    _audit(db, ctx, "webhook_endpoint.secret_rotated", e, f"New signing secret for {e.url}")
    return e


def delete_endpoint(db: Session, ctx, endpoint_id: str, internal: bool = False) -> None:
    if not internal:
        ctx.require(Perm.SETTINGS_WRITE)
    e = get_endpoint(db, ctx, endpoint_id)
    _audit(db, ctx, "webhook_endpoint.deleted", e, f"Deleted webhook endpoint {e.url}")
    db.delete(e)


def list_deliveries(db: Session, ctx, endpoint_id: str) -> list[WebhookDelivery]:
    ctx.require(Perm.SETTINGS_READ)
    e = get_endpoint(db, ctx, endpoint_id)
    return list(db.scalars(select(WebhookDelivery).where(WebhookDelivery.endpoint_id == e.id)
                           .order_by(WebhookDelivery.created_at.desc()).limit(DELIVERY_KEEP)))


# ------------------------------------------------------------------ signing and sending

def sign(secret: str, timestamp: int, body: bytes) -> str:
    mac = hmac.new(secret.encode(), f"{timestamp}.".encode() + body, hashlib.sha256).hexdigest()
    return f"t={timestamp},v1={mac}"


def verify(secret: str, header: str, body: bytes, tolerance: int = 300, now: int | None = None) -> bool:
    """Reference verification (what receivers should do); used by the tests and the docs."""
    try:
        parts = dict(p.split("=", 1) for p in header.split(","))
        ts = int(parts["t"])
    except (ValueError, KeyError):
        return False
    if abs((now or int(time.time())) - ts) > tolerance:
        return False
    expected = sign(secret, ts, body).split("v1=", 1)[1]
    return hmac.compare_digest(expected, parts.get("v1", ""))


def _post(url: str, body: bytes, headers: dict, timeout: float) -> tuple[int, str]:
    """POST and return (status, body text). Patched in tests: the suite never calls the network."""
    with httpx.Client(timeout=timeout, follow_redirects=False) as client:
        r = client.post(url, content=body, headers=headers)
        return r.status_code, r.text[:500]


def new_event_id() -> str:
    return "evt_" + uuid.uuid4().hex


def envelope(event_id: str, event_type: str, application_id: str, data: dict, *, created_at: str | None = None,
             test: bool = False) -> dict:
    return {"id": event_id, "type": event_type, "created_at": created_at or utcnow().isoformat(),
            "application_id": application_id, "test": test, "data": data}


def _disable(db: Session, e: WebhookEndpoint) -> None:
    from app.services.forms.service import members_with
    from app.services.notification_service import notify

    e.enabled = False
    e.disabled_reason = f"Turned off automatically after {e.failure_count} failed attempts in a row"
    log.warning("webhook_endpoint_disabled", endpoint_id=e.id, failures=e.failure_count)
    for uid in members_with(db, e.organization_id, e.application_id, Perm.SETTINGS_WRITE):
        notify(db, uid, type_="webhook_disabled", title="A webhook endpoint was turned off",
               body=f"{e.url[:200]} failed {e.failure_count} times in a row. Fix it, then turn it back on.",
               link=f"/apps/{e.application_id}/developers", level="warning", organization_id=e.organization_id,
               application_id=e.application_id)


def attempt(db: Session, delivery_id: str) -> WebhookDelivery | None:
    """Send one delivery now and record the outcome (and the next retry). Commits."""
    d = db.get(WebhookDelivery, delivery_id)
    e = db.get(WebhookEndpoint, d.endpoint_id) if d else None
    if d is None or e is None or d.status in ("succeeded", "failed"):
        return d
    now = utcnow()
    if not d.is_test and not e.enabled:
        d.status, d.next_attempt_at, d.error = "failed", None, "Not sent: the endpoint is turned off"
        db.commit()
        return d
    status, text, error = None, None, None
    started = time.perf_counter()
    try:
        body = json.dumps(d.payload, separators=(",", ":"), ensure_ascii=False, default=str).encode()
        headers = {"Content-Type": "application/json", "User-Agent": USER_AGENT,
                   SIGNATURE_HEADER: sign(secret_of(e), int(time.time()), body), "X-LeadOrbit-Event": d.event_type,
                   "X-LeadOrbit-Delivery": d.id, "X-LeadOrbit-Event-Id": d.event_id}
        check_url(e.url)
        status, text = _post(e.url, body, headers, settings.WEBHOOK_TIMEOUT_SECONDS)
    except UnsafeUrl as exc:
        error = str(exc)
    except httpx.TimeoutException:
        error = f"Timed out after {settings.WEBHOOK_TIMEOUT_SECONDS:g} seconds"
    except httpx.HTTPError as exc:
        error = f"Couldn't connect: {type(exc).__name__}"
    except Exception as exc:  # noqa: BLE001 - one broken endpoint must not stop the others
        log.exception("webhook_attempt_failed", delivery_id=d.id)
        error = f"Couldn't send: {type(exc).__name__}"
    d.duration_ms = int((time.perf_counter() - started) * 1000)
    d.attempts += 1
    d.last_attempt_at = now
    d.response_status, d.response_body, d.error = status, text, (error or None)
    if status is not None and 200 <= status < 300:
        d.status, d.next_attempt_at = "succeeded", None
        if not d.is_test:
            e.failure_count, e.last_success_at = 0, now
    else:
        if status is not None and not error:
            d.error = f"Your endpoint answered HTTP {status}"
        if not d.is_test and d.attempts < MAX_ATTEMPTS:
            d.status, d.next_attempt_at = "retrying", now + BACKOFF[d.attempts - 1]
        else:
            d.status, d.next_attempt_at = "failed", None
        if not d.is_test:
            e.failure_count = (e.failure_count or 0) + 1
            e.last_failure_at = now
            if e.enabled and e.failure_count >= settings.WEBHOOK_DISABLE_AFTER_FAILURES:
                _disable(db, e)
    db.commit()
    return d


def _trim(db: Session, endpoint_id: str) -> None:
    keep = select(WebhookDelivery.id).where(WebhookDelivery.endpoint_id == endpoint_id).order_by(
        WebhookDelivery.created_at.desc()).limit(DELIVERY_KEEP)
    ids = list(db.scalars(keep))
    if len(ids) >= DELIVERY_KEEP:
        db.execute(delete(WebhookDelivery).where(WebhookDelivery.endpoint_id == endpoint_id,
                                                 WebhookDelivery.id.not_in(ids),
                                                 WebhookDelivery.status.in_(("succeeded", "failed"))))


def create_deliveries(db: Session, events: list[dict]) -> list[str]:
    """One delivery per (event, subscribed enabled endpoint). Events of organizations without API access are
    dropped. Payloads are built once per event from the records as they are now."""
    from app.services.developers.events import build_data

    by_app: dict[str, list[WebhookEndpoint]] = {}
    allowed: dict[str, bool] = {}
    ids, touched = [], set()
    for ev in events:
        app_id = ev["application_id"]
        if app_id not in by_app:
            by_app[app_id] = list(db.scalars(select(WebhookEndpoint).where(
                WebhookEndpoint.application_id == app_id, WebhookEndpoint.enabled.is_(True))))
        targets = [e for e in by_app[app_id] if ev["type"] in (e.events or [])]
        if not targets:
            continue
        org_id = targets[0].organization_id
        if org_id not in allowed:
            allowed[org_id] = plans.has_feature(db, org_id, FEATURE)
        if not allowed[org_id]:
            continue
        data = build_data(db, ev)
        if data is None:  # the record is gone (e.g. rolled back or deleted since)
            continue
        payload = envelope(ev["id"], ev["type"], app_id, data, created_at=ev.get("created_at"))
        for e in targets:
            d = WebhookDelivery(organization_id=e.organization_id, application_id=app_id, endpoint_id=e.id,
                                event_id=ev["id"], event_type=ev["type"], payload=payload, status="pending",
                                attempts=0, next_attempt_at=utcnow(), is_test=False)
            db.add(d)
            db.flush()
            ids.append(d.id)
            touched.add(e.id)
    for endpoint_id in touched:
        _trim(db, endpoint_id)
    return ids


def deliver_events(events: list[dict]) -> int:
    """Background job: record deliveries for these events, then make the first attempt of each."""
    from app.core.database import SessionLocal

    with SessionLocal() as db:
        ids = create_deliveries(db, events)
        db.commit()
        for i in ids:
            attempt(db, i)
        return len(ids)


def retry_due(limit: int = 200) -> int:
    """Periodic job: retries whose time has come, plus first attempts stuck for 5 minutes (e.g. a worker restart).
    Each delivery is claimed (its next attempt pushed out) before sending, so overlapping runs never double-send."""
    from app.core.database import SessionLocal

    now = utcnow()
    sent = 0
    with SessionLocal() as db:
        rows = db.execute(select(WebhookDelivery.id, WebhookDelivery.next_attempt_at).where(
            WebhookDelivery.status.in_(("retrying", "pending")), WebhookDelivery.next_attempt_at <= now,
            or_(WebhookDelivery.status == "retrying", WebhookDelivery.created_at <= now - timedelta(minutes=5)))
            .order_by(WebhookDelivery.next_attempt_at).limit(limit)).all()
        for delivery_id, due in rows:
            claimed = db.execute(update(WebhookDelivery).where(
                WebhookDelivery.id == delivery_id, WebhookDelivery.next_attempt_at == due).values(
                next_attempt_at=now + timedelta(minutes=10))).rowcount
            db.commit()
            if claimed:
                attempt(db, delivery_id)
                sent += 1
    return sent


# ------------------------------------------------------------------ test events

def sample_data(event_type: str) -> dict:
    now = utcnow().isoformat()
    c = {"id": "00000000-0000-4000-8000-000000000001", "first_name": "Priya", "last_name": "Sharma",
         "full_name": "Priya Sharma", "email": "priya.sharma@example.com", "phone": "+919876543210",
         "company": "Sharma Traders", "company_id": None, "city": "Pune", "state": "Maharashtra", "country": "IN",
         "postal_code": "411001", "timezone": "Asia/Kolkata", "source": "Website", "status": "active",
         "lifecycle_stage": "lead", "owner_id": None, "lead_score": 0, "email_consent": True,
         "email_unsubscribed": False, "tags": ["test"], "attributes": {}, "created_at": now, "updated_at": now}
    deal = {"id": "00000000-0000-4000-8000-000000000002", "title": "Sharma Traders deal",
            "pipeline_id": "00000000-0000-4000-8000-000000000003", "stage_id": "00000000-0000-4000-8000-000000000004",
            "stage_name": "Qualified", "status": "open", "amount": "50000.00", "currency": "INR", "probability": 25,
            "expected_close_date": None, "contact_id": c["id"], "company_id": None, "owner_id": None,
            "source": "api", "lost_reason": None, "lost_note": None, "closed_at": None, "attributes": {},
            "created_at": now, "updated_at": now}
    if event_type.startswith("contact."):
        return {"contact": c}
    if event_type.startswith("deal."):
        out = {"deal": dict(deal), "contact": c}
        if event_type == "deal.stage_changed":
            out["previous_stage_id"] = "00000000-0000-4000-8000-000000000005"
        if event_type in ("deal.won", "deal.lost"):
            out["deal"].update(status=event_type.split(".")[1], closed_at=now,
                               lost_reason="Price too high" if event_type == "deal.lost" else None)
        return out
    if event_type == "form.submitted":
        return {"form": {"id": "00000000-0000-4000-8000-000000000006", "name": "Contact us"},
                "submission": {"id": "00000000-0000-4000-8000-000000000007", "values": {"name": "Priya Sharma",
                                                                                         "email": c["email"]},
                               "page_url": "https://www.example.com/contact", "utm": {}, "created_at": now},
                "contact": c}
    if event_type.startswith("booking."):
        b = {"id": "00000000-0000-4000-8000-000000000010", "status": "confirmed", "start_at": now, "end_at": now,
             "booking_page": {"id": "00000000-0000-4000-8000-000000000011", "name": "Book a demo"},
             "host": {"id": "00000000-0000-4000-8000-000000000012", "name": "Arjun Mehta",
                      "email": "arjun@example.com"},
             "name": "Priya Sharma", "email": c["email"], "phone": c["phone"], "answers": {},
             "visitor_timezone": "Asia/Kolkata", "contact_id": c["id"], "cancel_reason": None, "cancelled_by": None,
             "cancelled_at": None, "rescheduled_from_id": None, "rescheduled_to_id": None, "created_at": now}
        out = {"booking": b, "contact": c}
        if event_type == "booking.rescheduled":
            b["rescheduled_from_id"] = out["previous_booking_id"] = "00000000-0000-4000-8000-000000000013"
        if event_type == "booking.cancelled":
            b.update(status="cancelled", cancelled_by="visitor", cancelled_at=now, cancel_reason="Can't make it")
        return out
    if event_type == "payment.received":
        return {"payment": {"id": "00000000-0000-4000-8000-000000000014", "amount": 10000.0, "currency": "INR",
                            "note": "Advance", "status": "paid", "reference": "412345678901", "deal_id": deal["id"],
                            "booking_id": None, "quote_id": None, "paid_at": now, "created_at": now},
                "deal": deal, "contact": c}
    if event_type == "quote.accepted":
        return {"quote": {"id": "00000000-0000-4000-8000-000000000015", "number": "Q-2026-0001", "title": "Solar setup",
                          "status": "accepted", "currency": "INR", "subtotal": 50000.0, "tax_total": 9000.0,
                          "total": 59000.0, "accepted_by": "Priya Sharma", "accepted_at": now, "deal_id": deal["id"],
                          "created_at": now}, "deal": deal, "contact": c}
    return {"lead_source": {"id": "00000000-0000-4000-8000-000000000008", "name": "JustDial", "kind": "justdial"},
            "delivery_id": "00000000-0000-4000-8000-000000000009", "contact": c}


def send_test(db: Session, ctx, endpoint_id: str, event_type: str | None = None) -> WebhookDelivery:
    """Send a sample event to this endpoint now (even when it is turned off) and return the result."""
    ctx.require(Perm.SETTINGS_WRITE)
    plans.require_feature(db, ctx.organization_id, FEATURE)
    e = get_endpoint(db, ctx, endpoint_id)
    event_type = event_type or (e.events[0] if e.events else "contact.created")
    if event_type not in WEBHOOK_EVENTS:
        raise ValidationFailed(f"Unknown event: {event_type}", code="INVALID_EVENT")
    payload = envelope(new_event_id(), event_type, e.application_id, sample_data(event_type), test=True)
    d = WebhookDelivery(organization_id=e.organization_id, application_id=e.application_id, endpoint_id=e.id,
                        event_id=payload["id"], event_type=event_type, payload=payload, status="pending", attempts=0,
                        is_test=True)
    db.add(d)
    db.flush()
    _trim(db, e.id)
    db.commit()
    return attempt(db, d.id)
