"""WhatsApp broadcasts: one approved template to an audience (Pro). draft -> scheduled/queued -> sending <-> paused ->
completed | cancelled | failed.

Same guarantees as SMS campaigns (services/sms/engine.py):
* Recipients are materialised once into wa_messages, unique per (campaign, contact).
* A message is claimed (queued -> sending) before Meta is called. One left in "sending" by a dead worker is marked
  failed, never sent again: at-most-once, so nobody gets the same WhatsApp twice.
* Opt-in, STOP and the template's approval are checked again at send time.
* Meta's temporary errors (rate limits, outages) retry with backoff; other errors are final.
* The wallet holds the estimated fee at launch; settle_usage charges what was sent and releases the hold at the end.
  Each message also lands in its person's WhatsApp conversation, so replies continue in the inbox."""
import threading
import time
from datetime import timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import case, func, not_, select, update
from sqlalchemy.orm import Session

from app.core.database import SessionLocal
from app.core.errors import Conflict, NotFound, ValidationFailed
from app.core.logging import get_logger
from app.core.permissions import Perm
from app.models import Application, Contact, User
from app.models.base import new_uuid
from app.models.whatsapp import WaAccount, WaCampaign, WaMessage, WaTemplate
from app.providers.whatsapp import client as meta
from app.services import audit_service
from app.services.audience.import_processor import TaskContext
from app.services.audience.query import base_query, count, eligibility_condition
from app.services.email.campaigns import audience_condition
from app.services.notification_service import notify
from app.services.whatsapp import accounts, messaging, templates
from app.utils.time import utcnow

log = get_logger(__name__)
FEATURE = "whatsapp_campaigns"
BATCH = 100
MAX_ATTEMPTS = 5
STALE_SENDING = timedelta(minutes=10)
LIVE_RATE_PER_SECOND = 20
ACTIVE = ("queued", "sending", "paused")
FINAL = ("completed", "cancelled", "failed")

_running: set[str] = set()
_running_lock = threading.Lock()


# ------------------------------------------------------------------ helpers


def _require(db: Session, ctx, perm) -> None:
    from app.services.billing import plans

    accounts.require_enabled()
    ctx.require(perm)
    plans.require_feature(db, ctx.organization_id, FEATURE)


def _get(db: Session, ctx, campaign_id: str, lock: bool = False) -> WaCampaign:
    q = select(WaCampaign).where(WaCampaign.id == campaign_id, WaCampaign.application_id == ctx.application_id,
                                 WaCampaign.hidden.is_(False))
    if lock:
        q = q.with_for_update()
    c = db.scalar(q)
    if c is None:
        raise NotFound("Campaign not found")
    return c


def stats_for(db: Session, ids: list[str]) -> dict[str, dict]:
    if not ids:
        return {}
    m = WaMessage
    s = lambda cond: func.sum(case((cond, 1), else_=0))  # noqa: E731
    rows = db.execute(select(
        m.campaign_id, func.count(), s(m.status.in_(("queued", "sending"))), s(m.status.in_(("sent", "delivered",
                                                                                             "read"))),
        s(m.status.in_(("delivered", "read"))), s(m.status == "read"), s(m.status == "failed"),
        s(m.status == "skipped"), func.coalesce(func.sum(m.fee), 0),
    ).where(m.campaign_id.in_(ids)).group_by(m.campaign_id)).all()
    return {r[0]: {"recipients": r[1], "queued": int(r[2] or 0), "sent": int(r[3] or 0),
                   "delivered": int(r[4] or 0), "read": int(r[5] or 0), "failed": int(r[6] or 0),
                   "skipped": int(r[7] or 0), "fee": round(float(r[8] or 0), 4)} for r in rows}


EMPTY_STATS = {"recipients": 0, "queued": 0, "sent": 0, "delivered": 0, "read": 0, "failed": 0, "skipped": 0,
               "fee": 0.0}


def campaign_out(db: Session, c: WaCampaign, stats: dict | None = None, t: WaTemplate | None = None) -> dict:
    t = t if t is not None else (db.get(WaTemplate, c.template_id) if c.template_id else None)
    return {"id": c.id, "name": c.name, "status": c.status, "template_id": c.template_id,
            "template": {"id": t.id, "name": t.name, "language": t.language, "category": t.category,
                         "status": t.status} if t else None,
            "variables": c.variables or {}, "audience": c.audience or {}, "scheduled_at": c.scheduled_at,
            "recipient_count": c.recipient_count, "excluded": c.excluded or {}, "currency": c.currency,
            "launched_at": c.launched_at, "completed_at": c.completed_at, "error": c.error,
            "created_at": c.created_at, "stats": stats if stats is not None else
            stats_for(db, [c.id]).get(c.id, dict(EMPTY_STATS))}


def _audit(db: Session, ctx, action: str, c: WaCampaign, meta_: dict | None = None) -> None:
    audit_service.record(db, f"whatsapp_campaign.{action}", actor_user_id=ctx.user.id,
                         organization_id=ctx.organization_id, application_id=ctx.application_id,
                         target_type="whatsapp_campaign", target_id=c.id, summary=c.name, meta=meta_)


# ------------------------------------------------------------------ audience, cost, readiness


def estimate(db: Session, ctx, audience: dict) -> dict:
    base = base_query(ctx).where(audience_condition(db, ctx, audience or {}))
    matched = count(db, base)
    steps = [("no_phone", Contact.phone.is_(None)),
             ("landline", Contact.phone_type == "landline"),
             ("opted_out", Contact.whatsapp_unsubscribed_at.is_not(None)),
             ("blocked", Contact.status == "blocked"),
             ("no_opt_in", Contact.whatsapp_consent.is_not(True))]
    excluded, prior = {}, []
    for key, cond in steps:
        excluded[key] = count(db, base.where(cond, *[not_(p) for p in prior]))
        prior.append(cond)
    return {"matched": matched, "eligible": count(db, base.where(eligibility_condition("whatsapp"))),
            "excluded": excluded}


def cost(db: Session, organization_id: str, recipients: int, category: str | None) -> dict:
    fee, cur = messaging.fee_for(db, organization_id, category)
    return {"per_message": float(fee), "total": float(fee * recipients), "currency": cur,
            "note": "Meta also bills you directly for each delivered template message."}


def readiness(db: Session, ctx, c: WaCampaign) -> dict:
    from app.services.billing import wallet as wl

    a = accounts.get(db, ctx.application_id)
    t = db.get(WaTemplate, c.template_id) if c.template_id else None
    est = estimate(db, ctx, c.audience or {})
    money = cost(db, ctx.organization_id, est["eligible"], t.category if t else None)
    checks = [
        {"key": "account", "label": "WhatsApp number connected", "ok": a is not None and a.status == "connected",
         "detail": None if a else "Connect your WhatsApp Business number first."},
        {"key": "template", "label": "Template approved by Meta", "ok": t is not None and t.status == "approved",
         "detail": None if t and t.status == "approved" else
         ("Choose a template." if t is None else f"“{t.name}” is {t.status}; only approved templates can be sent.")},
        {"key": "audience", "label": "People who opted in to WhatsApp", "ok": est["eligible"] > 0,
         "detail": None if est["eligible"] else "Nobody in this audience has opted in to WhatsApp messages."},
    ]
    w = wl.wallet_check(db, ctx.organization_id, money["total"], money["currency"], ctx.application_id)
    checks.append({"key": "wallet", "label": w.label, "ok": w.ok, "detail": w.detail})
    return {"checks": checks, "ready": all(x["ok"] for x in checks), "estimate": est, "cost": money}


def _require_ready(db: Session, ctx, c: WaCampaign) -> None:
    r = readiness(db, ctx, c)
    failing = [x for x in r["checks"] if not x["ok"]]
    if failing:
        raise ValidationFailed("; ".join(f"{x['label']}: {x['detail'] or 'not ready'}" for x in failing),
                               code="NOT_READY")


# ------------------------------------------------------------------ CRUD


def list_campaigns(db: Session, ctx, status: str | None = None, limit: int = 50, offset: int = 0) -> dict:
    accounts.require_enabled()
    ctx.require(Perm.WHATSAPP_READ)
    q = select(WaCampaign).where(WaCampaign.application_id == ctx.application_id, WaCampaign.hidden.is_(False))
    if status:
        q = q.where(WaCampaign.status == status)
    total = db.scalar(select(func.count()).select_from(q.subquery())) or 0
    rows = list(db.scalars(q.order_by(WaCampaign.created_at.desc()).limit(max(1, min(limit, 200)))
                           .offset(max(0, offset))))
    stats = stats_for(db, [r.id for r in rows])
    tpls = {t.id: t for t in db.scalars(select(WaTemplate).where(WaTemplate.id.in_(
        [r.template_id for r in rows if r.template_id])))}
    return {"items": [campaign_out(db, r, stats.get(r.id, dict(EMPTY_STATS)), tpls.get(r.template_id))
                      for r in rows], "total": total}


def _apply(db: Session, ctx, c: WaCampaign, data: dict) -> None:
    if "name" in data and data["name"] is not None:
        name = str(data["name"]).strip()
        if not name:
            raise ValidationFailed("Give the campaign a name", code="NAME_REQUIRED")
        c.name = name[:160]
    if "template_id" in data:
        if data["template_id"]:
            templates.get(db, ctx, data["template_id"])  # same application, exists
        c.template_id = data["template_id"] or None
    if "variables" in data and data["variables"] is not None:
        if not isinstance(data["variables"], dict):
            raise ValidationFailed("Variables must be an object", code="INVALID_VARIABLES")
        c.variables = data["variables"]
    if "audience" in data and data["audience"] is not None:
        audience_condition(db, ctx, data["audience"])  # validates lists/segments/contacts
        c.audience = data["audience"]


def create(db: Session, ctx, data: dict) -> WaCampaign:
    _require(db, ctx, Perm.WHATSAPP_WRITE)
    c = WaCampaign(organization_id=ctx.organization_id, application_id=ctx.application_id, name="Untitled",
                   variables={}, audience={}, status="draft", created_by_id=ctx.user.id)
    _apply(db, ctx, c, data)
    db.add(c)
    db.flush()
    _audit(db, ctx, "created", c)
    return c


def get(db: Session, ctx, campaign_id: str) -> dict:
    accounts.require_enabled()
    ctx.require(Perm.WHATSAPP_READ)
    c = _get(db, ctx, campaign_id)
    return {**campaign_out(db, c), "readiness": readiness(db, ctx, c) if c.status in ("draft", "scheduled")
            else None}


def update_campaign(db: Session, ctx, campaign_id: str, data: dict) -> WaCampaign:
    _require(db, ctx, Perm.WHATSAPP_WRITE)
    c = _get(db, ctx, campaign_id, lock=True)
    if c.status != "draft":
        raise Conflict("Only draft campaigns can be edited", code="NOT_EDITABLE")
    _apply(db, ctx, c, data)
    return c


def delete(db: Session, ctx, campaign_id: str) -> None:
    accounts.require_enabled()
    ctx.require(Perm.WHATSAPP_WRITE)
    c = _get(db, ctx, campaign_id, lock=True)
    if c.status in ACTIVE:
        raise Conflict("Cancel the campaign before deleting it", code="CAMPAIGN_ACTIVE")
    _audit(db, ctx, "deleted", c)
    db.delete(c)


def _dispatch(task_name: str, campaign_id: str) -> None:
    from app.tasks import whatsapp as wa_tasks
    from app.workers.dispatch import dispatch

    dispatch(getattr(wa_tasks, task_name), campaign_id)


def send_now(db: Session, ctx, campaign_id: str) -> WaCampaign:
    _require(db, ctx, Perm.WHATSAPP_LAUNCH)
    c = _get(db, ctx, campaign_id, lock=True)
    if c.status not in ("draft", "scheduled"):
        raise Conflict("This campaign has already been sent or is sending", code="ALREADY_LAUNCHED")
    _require_ready(db, ctx, c)
    c.status, c.scheduled_at = "queued", None
    _audit(db, ctx, "launched", c)
    db.commit()
    _dispatch("launch_whatsapp_campaign", c.id)
    db.refresh(c)
    return c


def schedule(db: Session, ctx, campaign_id: str, scheduled_at, timezone: str) -> WaCampaign:
    _require(db, ctx, Perm.WHATSAPP_LAUNCH)
    c = _get(db, ctx, campaign_id, lock=True)
    if c.status not in ("draft", "scheduled"):
        raise Conflict("Only draft campaigns can be scheduled")
    try:
        tz = ZoneInfo(timezone)
    except Exception as exc:  # noqa: BLE001
        raise ValidationFailed("Unknown timezone") from exc
    when = scheduled_at if scheduled_at.tzinfo else scheduled_at.replace(tzinfo=tz)
    now = utcnow()
    if when < now + timedelta(minutes=2):
        raise ValidationFailed("Schedule at least a few minutes in the future", code="SCHEDULE_IN_PAST")
    if when > now + timedelta(days=365):
        raise ValidationFailed("Campaigns can be scheduled up to one year ahead")
    _require_ready(db, ctx, c)
    c.status, c.scheduled_at = "scheduled", when
    _audit(db, ctx, "scheduled", c, {"scheduled_at": when.isoformat()})
    return c


def unschedule(db: Session, ctx, campaign_id: str) -> WaCampaign:
    accounts.require_enabled()
    ctx.require(Perm.WHATSAPP_LAUNCH)
    c = _get(db, ctx, campaign_id, lock=True)
    if c.status != "scheduled":
        raise Conflict("This campaign is not scheduled")
    c.status, c.scheduled_at = "draft", None
    return c


def pause(db: Session, ctx, campaign_id: str) -> WaCampaign:
    accounts.require_enabled()
    ctx.require(Perm.WHATSAPP_LAUNCH)
    c = _get(db, ctx, campaign_id, lock=True)
    if c.status not in ("queued", "sending"):
        raise Conflict("Only sending campaigns can be paused")
    c.status = "paused"
    _audit(db, ctx, "paused", c)
    return c


def resume(db: Session, ctx, campaign_id: str) -> WaCampaign:
    _require(db, ctx, Perm.WHATSAPP_LAUNCH)
    c = _get(db, ctx, campaign_id, lock=True)
    if c.status != "paused":
        raise Conflict("Only paused campaigns can be resumed")
    c.status = "sending" if c.launched_at else "queued"
    _audit(db, ctx, "resumed", c)
    db.commit()
    _dispatch("continue_whatsapp_campaign" if c.launched_at else "launch_whatsapp_campaign", c.id)
    db.refresh(c)
    return c


def cancel(db: Session, ctx, campaign_id: str) -> WaCampaign:
    accounts.require_enabled()
    ctx.require(Perm.WHATSAPP_LAUNCH)
    c = _get(db, ctx, campaign_id, lock=True)
    if c.status not in ACTIVE:
        raise Conflict("Only queued, sending or paused campaigns can be cancelled")
    c.status, c.completed_at = "cancelled", utcnow()
    db.execute(update(WaMessage).where(WaMessage.campaign_id == c.id, WaMessage.status == "queued")
               .values(status="skipped", error_code="cancelled", error_message="Campaign was cancelled", fee=0))
    _audit(db, ctx, "cancelled", c)
    return c


def recipients(db: Session, ctx, campaign_id: str, status: str | None = None, limit: int = 100,
               offset: int = 0) -> dict:
    accounts.require_enabled()
    ctx.require(Perm.WHATSAPP_READ)
    c = _get(db, ctx, campaign_id)
    q = select(WaMessage, Contact).outerjoin(Contact, Contact.id == WaMessage.contact_id).where(
        WaMessage.campaign_id == c.id)
    if status:
        q = q.where(WaMessage.status.in_(("sent", "delivered", "read")) if status == "sent" else
                    WaMessage.status == status)
    total = db.scalar(select(func.count()).select_from(q.subquery())) or 0
    rows = db.execute(q.order_by(WaMessage.created_at, WaMessage.id).limit(max(1, min(limit, 500)))
                      .offset(max(0, offset))).all()
    return {"total": total, "items": [
        {"id": m.id, "contact_id": m.contact_id, "name": (ct.full_name if ct else None) or f"+{m.to_wa_id}",
         "phone": f"+{m.to_wa_id}" if m.to_wa_id else None, "status": m.status, "error": m.error_message,
         "sent_at": m.sent_at, "delivered_at": m.delivered_at, "read_at": m.read_at, "fee": float(m.fee or 0)}
        for m, ct in rows]}


# ------------------------------------------------------------------ engine (Celery)


def _task_ctx(db: Session, c: WaCampaign) -> TaskContext:
    return TaskContext(c.organization_id, c.application_id, db.get(Application, c.application_id),
                       db.get(User, c.created_by_id) if c.created_by_id else None)


def _fail(db: Session, c: WaCampaign, reason: str) -> str:
    c.status, c.error, c.completed_at = "failed", reason[:500], utcnow()
    if c.created_by_id:
        notify(db, c.created_by_id, type_="campaign_failed", level="error",
               title=f"WhatsApp campaign failed: {c.name}", body=c.error,
               link=f"/apps/{c.application_id}/whatsapp/campaigns/{c.id}", organization_id=c.organization_id,
               application_id=c.application_id)
    db.commit()
    return "failed"


def launch(campaign_id: str) -> str:
    """queued -> hold the fee, materialise recipients -> sending -> send."""
    from app.services.billing import wallet as wl

    with SessionLocal() as db:
        c = db.scalar(select(WaCampaign).where(WaCampaign.id == campaign_id).with_for_update())
        if c is None or c.status not in ("queued", "sending"):
            return c.status if c else "missing"
        if c.status == "queued":
            ctx = _task_ctx(db, c)
            a = accounts.get(db, c.application_id)
            t = db.get(WaTemplate, c.template_id) if c.template_id else None
            if a is None or a.status != "connected":
                return _fail(db, c, "The WhatsApp number was disconnected.")
            if t is None or t.status != "approved":
                return _fail(db, c, "The template is no longer approved by Meta.")
            fee, cur = messaging.fee_for(db, c.organization_id, t.category)
            existing = set(db.scalars(select(WaMessage.contact_id).where(WaMessage.campaign_id == c.id)))
            stmt = (base_query(ctx).where(audience_condition(db, ctx, c.audience or {}),
                                          eligibility_condition("whatsapp"))
                    .with_only_columns(Contact.id, Contact.phone).order_by(Contact.id))
            pending = [(cid, phone) for cid, phone in db.execute(stmt) if cid not in existing]
            problem = wl.hold_or_fail(db, c, "whatsapp", fee * len(pending), cur)
            if problem:
                return _fail(db, c, problem)
            now, rows = utcnow(), []
            for cid, phone in pending:
                wa_id = messaging.wa_id_for(phone)
                if not wa_id:
                    continue
                rows.append({"id": new_uuid(), "organization_id": c.organization_id,
                             "application_id": c.application_id, "campaign_id": c.id, "contact_id": cid,
                             "to_wa_id": wa_id, "direction": "out", "kind": "template", "template_id": t.id,
                             "category": t.category.lower(), "status": "queued", "attempts": 0, "fee": 0,
                             "created_at": now})
                if len(rows) >= 1000:
                    db.execute(WaMessage.__table__.insert(), rows)
                    rows = []
            if rows:
                db.execute(WaMessage.__table__.insert(), rows)
            est = estimate(db, ctx, c.audience or {})
            c.recipient_count = db.scalar(select(func.count()).where(WaMessage.campaign_id == c.id)) or 0
            c.excluded, c.currency = est["excluded"], cur
            c.status, c.launched_at = "sending", utcnow()
            db.commit()
            log.info("whatsapp_campaign_launched", campaign_id=c.id, recipients=c.recipient_count)
    return send(campaign_id)


def _skip(m: WaMessage, code: str, reason: str) -> None:
    m.status, m.error_code, m.error_message, m.fee = "skipped", code, reason, Decimal(0)


def send(campaign_id: str, max_wait_seconds: float = 0) -> str:
    """Send due messages until done, paused or cancelled. Returns the status, or 'retry:<seconds>' when only
    backed-off messages remain."""
    with _running_lock:
        if campaign_id in _running:
            return "already_running"
        _running.add(campaign_id)
    db = SessionLocal()
    try:
        c = db.get(WaCampaign, campaign_id)
        if c is None or c.status != "sending":
            return c.status if c else "missing"
        db.execute(update(WaMessage).where(
            WaMessage.campaign_id == c.id, WaMessage.status == "sending",
            WaMessage.claimed_at < utcnow() - STALE_SENDING,
        ).values(status="failed", error_code="interrupted", failed_at=utcnow(), fee=0,
                 error_message="Sending was interrupted; not retried to avoid a duplicate message"))
        db.commit()
        while True:
            db.refresh(c)
            if c.status != "sending":
                return c.status
            a = accounts.get(db, c.application_id)
            t = db.get(WaTemplate, c.template_id) if c.template_id else None
            if a is None or a.status != "connected":
                return _fail(db, c, "The WhatsApp number was disconnected while sending.")
            if t is None or t.status != "approved":
                return _fail(db, c, "Meta paused or disabled the template while sending.")
            now = utcnow()
            due = ((WaMessage.next_attempt_at.is_(None)) | (WaMessage.next_attempt_at <= now))
            ids = list(db.scalars(select(WaMessage.id).where(WaMessage.campaign_id == c.id,
                                                             WaMessage.status == "queued", due)
                                  .order_by(WaMessage.created_at, WaMessage.id).limit(BATCH)))
            if not ids:
                nxt = db.scalar(select(WaMessage.next_attempt_at).where(
                    WaMessage.campaign_id == c.id, WaMessage.status == "queued")
                    .order_by(WaMessage.next_attempt_at).limit(1))
                if nxt is None:
                    return _finish(db, c)
                wait = max(1.0, (nxt - utcnow()).total_seconds())
                if wait <= max_wait_seconds:
                    time.sleep(wait)
                    continue
                return f"retry:{int(wait)}"
            db.execute(update(WaMessage).where(WaMessage.id.in_(ids), WaMessage.status == "queued")
                       .values(status="sending", claimed_at=utcnow()))
            db.commit()
            batch = list(db.scalars(select(WaMessage).where(WaMessage.id.in_(ids), WaMessage.status == "sending")))
            started = time.monotonic()
            client = meta.for_account(a)
            _send_batch(db, c, a, t, batch, client)
            db.commit()
            if not getattr(client, "simulated", False):
                min_duration = len(batch) / LIVE_RATE_PER_SECOND
                elapsed = time.monotonic() - started
                if elapsed < min_duration:
                    time.sleep(min_duration - elapsed)
    finally:
        db.close()
        with _running_lock:
            _running.discard(campaign_id)


def _send_batch(db: Session, c: WaCampaign, a: WaAccount, t: WaTemplate, batch: list[WaMessage], client) -> None:
    contacts = {x.id: x for x in db.scalars(select(Contact).where(
        Contact.id.in_([m.contact_id for m in batch if m.contact_id])))}
    fee, _ = messaging.fee_for(db, c.organization_id, t.category)
    # A photo, video or PDF header is uploaded once for the batch (and reused for 25 days), not once per person.
    header, header_error = None, None
    try:
        header = templates.header_media(db, t, a, client)
    except meta.MetaError as exc:
        header_error = exc
    for m in batch:
        contact = contacts.get(m.contact_id)
        if contact is None:
            _skip(m, "ineligible", "Contact was deleted")
            continue
        if contact.whatsapp_unsubscribed_at is not None or not contact.whatsapp_consent:
            _skip(m, "ineligible", "They withdrew their WhatsApp opt-in")
            continue
        if contact.status == "blocked":
            _skip(m, "ineligible", "Contact is blocked")
            continue
        if messaging.wa_id_for(contact.phone) != m.to_wa_id:
            _skip(m, "ineligible", "Contact's phone number changed")
            continue
        values = templates.values_for(t, c.variables or {}, contact)
        m.body, m.template_vars = templates.render(t, values), values
        m.media = templates.message_media(header)
        m.attempts += 1
        try:
            if header_error is not None:
                raise header_error  # handled below: retried later when temporary, otherwise failed
            res = client.send(m.to_wa_id or "", templates.send_payload(t, values, header))
        except Exception as exc:  # noqa: BLE001 - never loop on an unexpected error
            transient = bool(getattr(exc, "transient", False))
            res = meta.SendResult(False, error_code=getattr(exc, "code", None) or "internal_error",
                                  error_message=str(exc)[:500], transient=transient)
            if not transient:
                log.exception("whatsapp_send_error", message_id=m.id)
        if res.accepted:
            conv = messaging._ensure_conversation(db, a, contact)
            m.conversation_id = conv.id
            m.status, m.provider_message_id, m.sent_at, m.fee = "sent", res.provider_message_id, utcnow(), fee
            m.error_code = m.error_message = None
            m.next_attempt_at = None
            messaging._touch(conv, f"You: {m.body}")
            continue
        if res.transient and m.attempts < MAX_ATTEMPTS:
            m.status = "queued"
            m.next_attempt_at = utcnow() + timedelta(seconds=min(30 * 2 ** (m.attempts - 1), 1800))
            m.error_code, m.error_message = res.error_code, res.error_message
            continue
        m.status, m.failed_at, m.fee = "failed", utcnow(), Decimal(0)
        m.error_code, m.error_message = res.error_code, (res.error_message or "Failed")[:500]


def _finish(db: Session, c: WaCampaign) -> str:
    c.status, c.completed_at = "completed", utcnow()
    st = stats_for(db, [c.id]).get(c.id)
    if c.created_by_id and st is not None:
        problems = st["failed"]
        notify(db, c.created_by_id, type_="campaign_sent", level="warning" if problems else "success",
               title=f"WhatsApp campaign sent: {c.name}",
               body=f"{st['sent']:,} messages sent" + (f", {problems:,} failed" if problems else ""),
               link=f"/apps/{c.application_id}/whatsapp/campaigns/{c.id}",
               organization_id=c.organization_id, application_id=c.application_id)
    db.commit()
    log.info("whatsapp_campaign_completed", campaign_id=c.id)
    return "completed"


def dispatch_due() -> int:
    """Queue due scheduled campaigns and wake sending campaigns whose retries are due."""
    from app.tasks.whatsapp import continue_whatsapp_campaign, launch_whatsapp_campaign
    from app.workers.dispatch import dispatch

    now = utcnow()
    with SessionLocal() as db:
        from app.services.agency.lifecycle import on_hold_ids

        # A paused or archived agency client's campaigns wait past their time (services/agency/lifecycle.py).
        due = list(db.scalars(select(WaCampaign).where(WaCampaign.status == "scheduled",
                                                       WaCampaign.scheduled_at <= now,
                                                       WaCampaign.application_id.not_in(on_hold_ids()))
                              .with_for_update()))
        for c in due:
            c.status = "queued"
        db.commit()
        launch_ids = [c.id for c in due]
        messaging.sweep_stale(db)  # 1:1 / automation sends a crash left in "sending"
        db.commit()
        wake_ids = list(db.scalars(select(WaMessage.campaign_id).distinct().join(
            WaCampaign, WaCampaign.id == WaMessage.campaign_id).where(
            WaCampaign.status == "sending", WaMessage.status == "queued",
            (WaMessage.next_attempt_at.is_(None)) | (WaMessage.next_attempt_at <= now))))
    for i in launch_ids:
        dispatch(launch_whatsapp_campaign, i)
    with _running_lock:
        wake_ids = [i for i in wake_ids if i not in _running]
    for i in wake_ids:
        dispatch(continue_whatsapp_campaign, i)
    meta.prune_outbox()  # test numbers' local outbox: a week of files at most
    return len(launch_ids) + len(wake_ids)
