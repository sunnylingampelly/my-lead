"""Data-principal requests (DPDP Act 2023 sections 11 to 14): access, correction, erasure, grievance, nomination and
consent withdrawal. Created from the public Manage my data page or by staff; handled in Settings > Privacy with a due
date and an audit trail (privacy_request_events + the organization audit log)."""
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import Conflict, NotFound, ValidationFailed
from app.core.permissions import Perm
from app.models import Contact, User
from app.models.privacy import PrivacyRequest, PrivacyRequestEvent
from app.services import audit_service
from app.services.dpdp import settings as psettings
from app.utils.time import utcnow

KINDS = {
    "access": "Access to data",
    "correction": "Correction",
    "erasure": "Erasure",
    "grievance": "Grievance",
    "nomination": "Nomination",
    "withdrawal": "Consent withdrawal",
}
STATUSES = ("open", "in_progress", "completed", "rejected")
OPEN = ("open", "in_progress")


def _event(db: Session, r: PrivacyRequest, action: str, note: str | None, actor_type: str,
           actor_user_id: str | None = None) -> None:
    db.flush()
    seq = (db.scalar(select(func.max(PrivacyRequestEvent.seq)).where(PrivacyRequestEvent.request_id == r.id)) or 0) + 1
    db.add(PrivacyRequestEvent(request_id=r.id, seq=seq, action=action, note=(note or "")[:1000] or None,
                               actor_type=actor_type, actor_user_id=actor_user_id, created_at=utcnow()))
    db.flush()


def create(db: Session, *, organization_id: str, application_id: str, contact: Contact | None, kind: str,
           message: str | None, source: str = "portal", status: str = "open", actor_user_id: str | None = None,
           subject_label: str | None = None) -> PrivacyRequest:
    if kind not in KINDS:
        raise ValidationFailed("Unknown request type", code="INVALID_KIND")
    now = utcnow()
    r = PrivacyRequest(organization_id=organization_id, application_id=application_id,
                       contact_id=contact.id if contact else None, subject_label=subject_label, kind=kind,
                       status=status, source=source, message=(message or "").strip()[:5000] or None,
                       due_at=psettings.due_at(db, organization_id, application_id), created_at=now, updated_at=now)
    if status in ("completed", "rejected"):
        r.resolved_at = now
    db.add(r)
    db.flush()
    _event(db, r, "created", None, "contact" if source == "portal" else "staff" if actor_user_id else "system",
           actor_user_id)
    if status == "completed":
        _event(db, r, "completed", "Done automatically", "system")
    if status == "open":
        _alert_admins(db, r)
    return r


def _alert_admins(db: Session, r: PrivacyRequest) -> None:
    """In-app notification (and email/push via email_alerts, category "privacy") to everyone who handles requests."""
    from app.services.forms.service import members_with
    from app.services.notification_service import notify

    link = f"/apps/{r.application_id}/settings?tab=privacy&request={r.id}"
    for uid in members_with(db, r.organization_id, r.application_id, Perm.PRIVACY_MANAGE):
        notify(db, uid, type_="privacy_request", title=f"New privacy request: {KINDS[r.kind]}",
               body=f"Due by {r.due_at:%d %b %Y}. Reply within the deadline set in your privacy settings.",
               link=link, level="warning", organization_id=r.organization_id, application_id=r.application_id)


REMINDERS = (("reminder_14d", timedelta(days=14)), ("reminder_3d", timedelta(days=3)))


def remind(db: Session, now: datetime | None = None) -> int:
    """Tell the privacy team 14 days and 3 days before an open request is due, and once when it becomes overdue.
    Each reminder is an event on the request, so it is sent once and shows in its trail."""
    from app.services.forms.service import members_with
    from app.services.notification_service import notify

    now = now or utcnow()
    sent = 0
    for r in db.scalars(select(PrivacyRequest).where(PrivacyRequest.status.in_(OPEN),
                                                     PrivacyRequest.due_at < now + REMINDERS[0][1]).limit(2000)):
        done = set(db.scalars(select(PrivacyRequestEvent.action).where(
            PrivacyRequestEvent.request_id == r.id, PrivacyRequestEvent.action.in_(
                ("reminder_14d", "reminder_3d", "overdue")))))
        if r.due_at < now:
            key, title = "overdue", f"Privacy request overdue: {KINDS[r.kind]}"
            body = f"It was due {r.due_at:%d %b %Y}. Answer it now; the DPDP Rules allow at most 90 days."
        else:
            key = next((k for k, before in reversed(REMINDERS) if r.due_at < now + before), None)
            days = max(0, (r.due_at - now).days)
            title = f"Privacy request due in {days} day{'s' if days != 1 else ''}: {KINDS[r.kind]}"
            body = f"Due by {r.due_at:%d %b %Y}."
        # A later reminder makes the earlier ones moot (a request logged 10 days before its due date gets only 3d).
        if key is None or key in done or (key == "reminder_14d" and "reminder_3d" in done):
            continue
        link = f"/apps/{r.application_id}/settings?tab=privacy&request={r.id}"
        for uid in members_with(db, r.organization_id, r.application_id, Perm.PRIVACY_MANAGE):
            notify(db, uid, type_="privacy_request_due", title=title, body=body, link=link,
                   level="error" if key == "overdue" else "warning", organization_id=r.organization_id,
                   application_id=r.application_id)
        _event(db, r, key, None, "system")
        sent += 1
    return sent


def _get(db: Session, ctx, request_id: str) -> PrivacyRequest:
    r = db.scalar(select(PrivacyRequest).where(PrivacyRequest.id == request_id,
                                               PrivacyRequest.application_id == ctx.application_id))
    if r is None:
        raise NotFound("Request not found")
    return r


def _out(r: PrivacyRequest, names: dict, events: list | None = None) -> dict:
    now = utcnow()
    o = {"id": r.id, "kind": r.kind, "kind_label": KINDS.get(r.kind, r.kind), "status": r.status, "source": r.source,
         "contact_id": r.contact_id, "subject_label": r.subject_label, "message": r.message,
         "resolution_note": r.resolution_note, "due_at": r.due_at, "resolved_at": r.resolved_at,
         "overdue": r.status in OPEN and r.due_at < now,
         "days_left": (r.due_at - now).days if r.status in OPEN and r.due_at >= now else None,
         "handled_by_name": names.get(r.handled_by_id),
         "created_at": r.created_at, "updated_at": r.updated_at}
    if events is not None:
        o["events"] = [{"id": e.id, "action": e.action, "note": e.note, "actor_type": e.actor_type,
                        "actor_name": names.get(e.actor_user_id), "created_at": e.created_at} for e in events]
    return o


def _names(db: Session, ids: set) -> dict:
    ids = {i for i in ids if i}
    return dict(db.execute(select(User.id, User.full_name).where(User.id.in_(ids))).all()) if ids else {}


def list_requests(db: Session, ctx, status: str | None, page: int, page_size: int) -> dict:
    ctx.require(Perm.PRIVACY_MANAGE)
    q = select(PrivacyRequest).where(PrivacyRequest.application_id == ctx.application_id)
    if status == "open":
        q = q.where(PrivacyRequest.status.in_(OPEN))
    elif status:
        q = q.where(PrivacyRequest.status == status)
    total = db.scalar(select(func.count()).select_from(q.subquery())) or 0
    rows = list(db.scalars(q.order_by(PrivacyRequest.status.in_(OPEN).desc(), PrivacyRequest.due_at,
                                      PrivacyRequest.created_at.desc())
                           .offset((page - 1) * page_size).limit(page_size)))
    names = _names(db, {r.handled_by_id for r in rows})
    return {"items": [_out(r, names) for r in rows], "total": total, "page": page, "page_size": page_size}


def detail(db: Session, ctx, request_id: str) -> dict:
    ctx.require(Perm.PRIVACY_MANAGE)
    r = _get(db, ctx, request_id)
    events = list(db.scalars(select(PrivacyRequestEvent).where(PrivacyRequestEvent.request_id == r.id)
                             .order_by(PrivacyRequestEvent.seq)))
    return _out(r, _names(db, {r.handled_by_id} | {e.actor_user_id for e in events}), events)


def _audit(db: Session, ctx, r: PrivacyRequest, action: str, summary: str, ip: str | None = None) -> None:
    audit_service.record(db, f"privacy_request.{action}", actor_user_id=ctx.user.id,
                         organization_id=ctx.organization_id, application_id=ctx.application_id,
                         target_type="privacy_request", target_id=r.id, summary=summary,
                         meta={"kind": r.kind, "status": r.status}, ip_address=ip)


def update_status(db: Session, ctx, request_id: str, status: str, note: str | None, ip: str | None) -> dict:
    ctx.require(Perm.PRIVACY_MANAGE)
    if status not in STATUSES:
        raise ValidationFailed("Unknown status", code="INVALID_STATUS")
    r = _get(db, ctx, request_id)
    if status in ("completed", "rejected") and not (note or "").strip():
        raise ValidationFailed("Add a note saying what was done (or why the request was declined)",
                               code="NOTE_REQUIRED")
    if r.status != status:
        r.status = status
        r.resolved_at = utcnow() if status in ("completed", "rejected") else None
        if note:
            r.resolution_note = note.strip()[:5000]
    r.handled_by_id = ctx.user.id
    r.updated_at = utcnow()
    _event(db, r, f"status:{status}", note, "staff", ctx.user.id)
    _audit(db, ctx, r, "status_changed", f"Privacy request ({KINDS[r.kind]}) marked {status.replace('_', ' ')}", ip)
    return detail(db, ctx, r.id)


def add_note(db: Session, ctx, request_id: str, note: str) -> dict:
    ctx.require(Perm.PRIVACY_MANAGE)
    r = _get(db, ctx, request_id)
    if not (note or "").strip():
        raise ValidationFailed("Write a note", code="NOTE_REQUIRED")
    r.updated_at = utcnow()
    _event(db, r, "note", note.strip(), "staff", ctx.user.id)
    return detail(db, ctx, r.id)


def fulfil_erasure(db: Session, ctx, request_id: str, confirm: str, ip: str | None) -> dict:
    """Erase the requester's contact (see app.services.privacy) and close the request. The request keeps its kind,
    dates and trail; its message and address are removed with the rest of the person's data."""
    from app.services import privacy

    ctx.require(Perm.PRIVACY_MANAGE)
    r = _get(db, ctx, request_id)
    if r.kind not in ("erasure", "withdrawal"):
        raise Conflict("Only erasure requests can be fulfilled by erasing the contact", code="NOT_ERASURE")
    if r.status not in OPEN:
        raise Conflict("This request is already closed", code="REQUEST_CLOSED")
    contact_id = r.contact_id
    result = {"details": {}}
    if contact_id:
        result = privacy.erase_contact(db, ctx, contact_id, confirm, ip)
    elif (confirm or "").strip() != privacy.ERASE_CONFIRMATION:
        raise ValidationFailed(f'Type "{privacy.ERASE_CONFIRMATION}" to confirm', code="CONFIRMATION_REQUIRED")
    db.refresh(r)
    r.status, r.resolved_at, r.handled_by_id, r.updated_at = "completed", utcnow(), ctx.user.id, utcnow()
    r.message, r.subject_label, r.contact_id = None, None, None
    r.resolution_note = "Personal data erased. The consent history is kept without identifying the person."
    _event(db, r, "erased", f"{sum(result.get('details', {}).values())} records erased or anonymised", "staff",
           ctx.user.id)
    _audit(db, ctx, r, "fulfilled", "Fulfilled an erasure request", ip)
    return detail(db, ctx, r.id)
