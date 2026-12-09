"""Personal data breach register (DPDP Rules 2025, rule 7).

On becoming aware of a breach, a Data Fiduciary must, without delay, tell each affected Data Principal and give the
Data Protection Board a first description; within 72 hours it must send the Board a detailed report (facts, reasons,
mitigation, findings about who caused it, remedial steps, and the report on telling the people affected). The Board
can extend the 72 hours on a written request.

Lead Orbit can't file anything with the Board. This register keeps the dates, works out the deadline, reminds the
privacy team (24 hours before and when it passes) and drafts both texts from what was recorded.
"""
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import NotFound, ValidationFailed
from app.core.permissions import Perm
from app.models import Application, Organization, User
from app.models.privacy import PrivacyBreach, PrivacySettings
from app.services import audit_service
from app.utils.time import utcnow

REPORT_HOURS = 72
CATEGORIES = {
    "contact": "Names and contact details",
    "email": "Email addresses",
    "phone": "Phone numbers",
    "financial": "Payment or bank details",
    "identity": "ID documents (Aadhaar, PAN, passport)",
    "credentials": "Passwords or login details",
    "health": "Health information",
    "children": "Children's data",
    "messages": "Messages, call recordings or notes",
    "other": "Other",
}
STEPS = {
    "contained": ("contained_at", "Breach contained"),
    "principals_notified": ("principals_notified_at", "People affected told"),
    "board_notified": ("board_notified_at", "Data Protection Board told (first intimation)"),
    "board_report": ("board_report_at", "Detailed report sent to the Board (72 hours)"),
    "closed": ("closed_at", "Closed"),
}
FIELDS = ("title", "description", "detected_at", "occurred_at", "data_categories", "people_affected", "consequences",
          "measures")


def deadline(b: PrivacyBreach) -> datetime:
    return b.detected_at + timedelta(hours=REPORT_HOURS)


def _admins(db: Session, b: PrivacyBreach) -> list[str]:
    from app.services.forms.service import members_with

    return members_with(db, b.organization_id, b.application_id, Perm.PRIVACY_MANAGE)


def _notify(db: Session, b: PrivacyBreach, title: str, body: str, level: str = "error") -> None:
    from app.services.notification_service import notify

    link = f"/apps/{b.application_id}/settings?tab=privacy&breach={b.id}"
    for uid in _admins(db, b):
        notify(db, uid, type_="privacy_breach", title=title, body=body, link=link, level=level,
               organization_id=b.organization_id, application_id=b.application_id)


def _get(db: Session, ctx, breach_id: str) -> PrivacyBreach:
    b = db.scalar(select(PrivacyBreach).where(PrivacyBreach.id == breach_id,
                                              PrivacyBreach.application_id == ctx.application_id))
    if b is None:
        raise NotFound("Breach not found")
    return b


def _clean(data: dict) -> dict:
    out = {}
    for k, v in data.items():
        if k not in FIELDS:
            continue
        if isinstance(v, str):
            v = v.strip() or None
        if k == "data_categories":
            v = [c for c in dict.fromkeys(v or []) if c in CATEGORIES]
        out[k] = v
    if "title" in out and not out["title"]:
        raise ValidationFailed("Give the breach a short title", code="TITLE_REQUIRED")
    now = utcnow()
    for k in ("detected_at", "occurred_at"):
        if out.get(k) and out[k] > now + timedelta(minutes=5):
            raise ValidationFailed("Dates can't be in the future", code="FUTURE_DATE")
    return out


def create(db: Session, ctx, data: dict) -> dict:
    ctx.require(Perm.PRIVACY_MANAGE)
    vals = _clean(data)
    if not vals.get("title"):
        raise ValidationFailed("Give the breach a short title", code="TITLE_REQUIRED")
    now = utcnow()
    b = PrivacyBreach(organization_id=ctx.organization_id, application_id=ctx.application_id, status="open",
                      reminders={}, created_by_id=ctx.user.id, created_at=now, updated_at=now,
                      **{**vals, "detected_at": vals.get("detected_at") or now,
                         "data_categories": vals.get("data_categories") or []})
    if b.occurred_at and b.occurred_at > b.detected_at:
        raise ValidationFailed("It can't have happened after you found out", code="INVALID_DATES")
    db.add(b)
    db.flush()
    audit_service.record(db, "privacy_breach.created", actor_user_id=ctx.user.id, organization_id=ctx.organization_id,
                         application_id=ctx.application_id, target_type="privacy_breach", target_id=b.id,
                         summary=f"Recorded a personal data breach: {b.title}"[:255])
    _notify(db, b, f"Personal data breach recorded: {b.title}"[:200],
            f"Tell the people affected and the Data Protection Board without delay. The detailed report is due by "
            f"{deadline(b):%d %b %Y, %H:%M} UTC (72 hours).")
    return out(db, b)


def update(db: Session, ctx, breach_id: str, data: dict) -> dict:
    ctx.require(Perm.PRIVACY_MANAGE)
    b = _get(db, ctx, breach_id)
    vals = _clean(data)
    for k, v in vals.items():
        if k == "detected_at" and v is None:
            continue
        setattr(b, k, v if k != "data_categories" else (v or []))
    if b.occurred_at and b.occurred_at > b.detected_at:
        raise ValidationFailed("It can't have happened after you found out", code="INVALID_DATES")
    b.updated_at = utcnow()
    audit_service.record(db, "privacy_breach.updated", actor_user_id=ctx.user.id, organization_id=ctx.organization_id,
                         application_id=ctx.application_id, target_type="privacy_breach", target_id=b.id,
                         summary="Updated a personal data breach record", meta={"fields": sorted(vals)})
    return out(db, b)


def set_step(db: Session, ctx, breach_id: str, step: str, done: bool) -> dict:
    ctx.require(Perm.PRIVACY_MANAGE)
    if step not in STEPS:
        raise ValidationFailed("Unknown step", code="INVALID_STEP")
    b = _get(db, ctx, breach_id)
    col, label = STEPS[step]
    if step == "closed" and done and not b.board_report_at:
        raise ValidationFailed("Send the detailed report to the Board before closing", code="REPORT_FIRST")
    setattr(b, col, (getattr(b, col) or utcnow()) if done else None)
    b.status = "closed" if b.closed_at else "reported" if b.board_report_at else "open"
    b.updated_at = utcnow()
    audit_service.record(db, "privacy_breach.step", actor_user_id=ctx.user.id, organization_id=ctx.organization_id,
                         application_id=ctx.application_id, target_type="privacy_breach", target_id=b.id,
                         summary=f"{label}: {'done' if done else 'undone'}"[:255], meta={"step": step, "done": done})
    return out(db, b)


def list_breaches(db: Session, ctx) -> dict:
    ctx.require(Perm.PRIVACY_MANAGE)
    rows = list(db.scalars(select(PrivacyBreach).where(PrivacyBreach.application_id == ctx.application_id)
                           .order_by((PrivacyBreach.status == "closed").asc(), PrivacyBreach.detected_at.desc())
                           .limit(200)))
    return {"items": [out(db, b, texts=False) for b in rows], "categories": CATEGORIES,
            "report_hours": REPORT_HOURS}


def detail(db: Session, ctx, breach_id: str) -> dict:
    ctx.require(Perm.PRIVACY_MANAGE)
    return out(db, _get(db, ctx, breach_id))


def out(db: Session, b: PrivacyBreach, texts: bool = True) -> dict:
    now = utcnow()
    due = deadline(b)
    o = {"id": b.id, "title": b.title, "description": b.description, "detected_at": b.detected_at,
         "occurred_at": b.occurred_at, "data_categories": b.data_categories or [],
         "people_affected": b.people_affected, "consequences": b.consequences, "measures": b.measures,
         "status": b.status, "deadline": due,
         "hours_left": None if b.board_report_at else round((due - now).total_seconds() / 3600, 1),
         "overdue": not b.board_report_at and now > due,
         "steps": [{"key": k, "label": label, "done_at": getattr(b, col)} for k, (col, label) in STEPS.items()],
         "created_by_name": db.scalar(select(User.full_name).where(User.id == b.created_by_id))
         if b.created_by_id else None,
         "created_at": b.created_at, "updated_at": b.updated_at}
    if texts:
        business, contact = _business(db, b)
        o["board_report"] = board_report(b, business, contact)
        o["people_notice"] = people_notice(b, business, contact)
    return o


def _business(db: Session, b: PrivacyBreach) -> tuple[str, str | None]:
    app = db.get(Application, b.application_id)
    org = db.get(Organization, b.organization_id)
    s = db.get(PrivacySettings, b.application_id)
    name = (app.settings.business_name if app and app.settings and app.settings.business_name else None) or \
        (org.name if org else app.name if app else "Our business")
    contact = (f"{s.contact_name + ', ' if s.contact_name else ''}{s.contact_email}" if s and s.contact_email
               else None)
    return name, contact


def _when(d: datetime | None) -> str:
    return f"{d:%d %b %Y, %H:%M} UTC" if d else "not known yet"


def _cats(b: PrivacyBreach) -> str:
    return ", ".join(CATEGORIES.get(c, c) for c in (b.data_categories or [])) or "to be confirmed"


def board_report(b: PrivacyBreach, business: str, contact: str | None) -> str:
    """Draft for the Data Protection Board, following rule 7(2). Review and complete before sending."""
    return "\n".join([
        f"Personal data breach report: {business}",
        "",
        f"1. Nature and description: {b.description or '[describe what happened]'}",
        f"2. When it happened: {_when(b.occurred_at)}. When we became aware: {_when(b.detected_at)}.",
        f"3. Personal data involved: {_cats(b)}.",
        f"4. Number of people affected: {b.people_affected if b.people_affected is not None else 'being assessed'}.",
        f"5. Likely consequences for them: {b.consequences or '[likely impact]'}",
        f"6. Measures taken to contain it and reduce the risk: {b.measures or '[measures]'}",
        f"   Contained on: {_when(b.contained_at)}.",
        "7. Findings about the person or cause responsible: [findings]",
        "8. Steps to stop it happening again: [remedial measures]",
        f"9. People affected told on: {_when(b.principals_notified_at)}.",
        f"10. First intimation to the Board on: {_when(b.board_notified_at)}.",
        "",
        f"Contact: {contact or '[name and email of the person who answers privacy questions]'}",
    ])


def people_notice(b: PrivacyBreach, business: str, contact: str | None) -> str:
    """Draft notice for each person affected, following rule 7(1)."""
    return "\n".join([
        f"Subject: Important: a security incident at {business} involving your details",
        "",
        "Hello,",
        "",
        f"We're writing to tell you about a security incident at {business} that involved your personal data.",
        "",
        f"What happened: {b.description or '[describe what happened, in plain words]'}",
        f"When: {_when(b.occurred_at)} (we found out on {_when(b.detected_at)}).",
        f"Which of your details: {_cats(b)}.",
        f"What it could mean for you: {b.consequences or '[likely consequences]'}",
        f"What we have done: {b.measures or '[what you did to contain it and reduce the risk]'}",
        "What you can do: [for example, watch for suspicious calls or emails, change your password, contact your "
        "bank]",
        "",
        f"Questions: {contact or '[contact name and email]'}",
    ])


def remind(db: Session, now: datetime | None = None) -> int:
    """Alert the privacy team 24 hours before the 72-hour report is due and when it passes. Idempotent."""
    now = now or utcnow()
    sent = 0
    for b in db.scalars(select(PrivacyBreach).where(PrivacyBreach.status == "open",
                                                    PrivacyBreach.board_report_at.is_(None)).limit(1000)):
        due = deadline(b)
        done = dict(b.reminders or {})
        key = "overdue" if now > due else "24h" if now > due - timedelta(hours=24) else None
        if key is None or done.get(key):
            continue
        if key == "overdue":
            _notify(db, b, f"Breach report overdue: {b.title}"[:200],
                    f"The 72-hour report to the Data Protection Board was due {due:%d %b %Y, %H:%M} UTC. Send it now "
                    "and record it, or note the extension the Board gave.")
        else:
            _notify(db, b, f"Breach report due in under 24 hours: {b.title}"[:200],
                    f"The detailed report to the Data Protection Board is due by {due:%d %b %Y, %H:%M} UTC.",
                    level="warning")
        done[key] = now.isoformat(timespec="seconds")
        b.reminders = done
        sent += 1
    return sent


def overdue_count(db: Session, application_id: str) -> int:
    return db.scalar(select(func.count()).select_from(PrivacyBreach).where(
        PrivacyBreach.application_id == application_id, PrivacyBreach.status == "open",
        PrivacyBreach.board_report_at.is_(None),
        PrivacyBreach.detected_at < utcnow() - timedelta(hours=REPORT_HOURS))) or 0
