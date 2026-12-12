"""Help and support tickets.

Customers raise a ticket from the app (Help > Contact support) with a category, a subject, a description and up to
SUPPORT_MAX_FILES attachments. Platform staff answer it in the admin console (Support tickets).

* Every new ticket and every customer reply is emailed to SUPPORT_TICKETS_EMAIL (support@leadorbit.si), with the
  customer as Reply-To, so the team can also answer from their mailbox. The customer gets a confirmation with the
  ticket number (LO-1001), and an email plus an in-app notification when staff reply.
* Staff can add internal notes the customer never sees, change the status (open, in progress, waiting on the
  customer, resolved, closed), the priority and who it's assigned to.
* Customers see only their own tickets. Attachments are served only to the ticket's owner and to platform staff,
  always as downloads (never rendered inline).
* Emails go out after the database commit: each function returns an `Outbox` the route sends with `send()`."""
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from html import escape

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import Forbidden, NotFound, ValidationFailed
from app.core.logging import get_logger
from app.models import Application, Organization, OrganizationMember, User
from app.models.support_tickets import SupportAttachment, SupportMessage, SupportSavedReply, SupportTicket
from app.services import audit_service
from app.services import mail_templates as mt
from app.utils.time import utcnow

log = get_logger(__name__)

CATEGORIES: dict[str, str] = {
    "account": "Account and sign-in",
    "billing": "Billing, wallet and plans",
    "forms": "Lead forms and lead sources",
    "crm": "CRM, deals and quotes",
    "email": "Email campaigns",
    "outreach": "Cold outreach and prospects",
    "chat": "Website chat and chatbots",
    "voice": "AI calls and phone numbers",
    "bookings": "Bookings and Lead Orbit Meet",
    "automation": "Automation and AI Team",
    "integrations": "Integrations and API",
    "bug": "Something isn't working (bug)",
    "feature": "Feature request",
    "other": "Something else",
}
PRIORITIES = ("low", "normal", "high", "urgent")
STATUSES: dict[str, str] = {"open": "Open", "in_progress": "In progress", "waiting": "Waiting on you",
                            "resolved": "Resolved", "closed": "Closed"}
STAFF_STATUS_LABEL = {**STATUSES, "waiting": "Waiting on customer"}
OPEN_STATUSES = ("open", "in_progress", "waiting")
# Screenshots, documents, logs and short screen recordings. Always downloaded, never shown inline.
ALLOWED_TYPES: dict[str, str] = {
    "png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "gif": "image/gif", "webp": "image/webp",
    "pdf": "application/pdf", "txt": "text/plain", "log": "text/plain", "csv": "text/csv",
    "json": "application/json", "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "mp4": "video/mp4",
    "webm": "video/webm", "mov": "video/quicktime",
}
MAX_BODY = 10_000


@dataclass
class Upload:
    filename: str
    data: bytes


@dataclass
class Outbox:
    emails: list[tuple[str, str, str | None, mt.RenderedEmail, str | None]] = field(default_factory=list)


def ref(t: SupportTicket) -> str:
    return f"LO-{t.number}"


def send(outbox: Outbox) -> None:
    """Send the emails a change produced. Call after the commit."""
    from app.services.notifications import enqueue_system_email

    for kind, to, name, email, reply_to in outbox.emails:
        enqueue_system_email(kind, to, name, email, reply_to=reply_to)


# ------------------------------------------------------------------ helpers


def _clean_files(files: list[Upload]) -> list[tuple[str, str, bytes]]:
    files = [f for f in files if f.data or f.filename]
    if len(files) > settings.SUPPORT_MAX_FILES:
        raise ValidationFailed(f"Attach up to {settings.SUPPORT_MAX_FILES} files", code="TOO_MANY_FILES")
    out = []
    mb = settings.SUPPORT_UPLOAD_MAX_BYTES // (1024 * 1024)
    for f in files:
        name = (f.filename or "file").replace("\\", "/").rsplit("/", 1)[-1]
        name = "".join(c for c in name if c.isprintable()).strip()[:150] or "file"
        ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
        if ext not in ALLOWED_TYPES:
            raise ValidationFailed(f"“{name}” can't be attached. Use images, PDF, text, CSV, Word, Excel or a short "
                                   "video.", code="FILE_TYPE_NOT_ALLOWED", details={"filename": name})
        if not f.data:
            raise ValidationFailed(f"“{name}” is empty", code="EMPTY_FILE", details={"filename": name})
        if len(f.data) > settings.SUPPORT_UPLOAD_MAX_BYTES:
            raise ValidationFailed(f"“{name}” is larger than {mb} MB", code="FILE_TOO_LARGE",
                                   details={"filename": name})
        out.append((name, ALLOWED_TYPES[ext], f.data))
    return out


def _store(db: Session, t: SupportTicket, msg: SupportMessage, files: list[tuple[str, str, bytes]]) -> None:
    from app.integrations.storage import get_storage

    for name, ctype, data in files:
        ext = name.rsplit(".", 1)[-1].lower()
        key = get_storage().put(f"support/{t.id}/{uuid.uuid4().hex}.{ext}", data, ctype)
        db.add(SupportAttachment(ticket_id=t.id, message_id=msg.id, filename=name, content_type=ctype,
                                 size=len(data), storage_key=key, created_at=utcnow()))


def _text(body: str) -> str:
    body = (body or "").strip()
    if not body:
        raise ValidationFailed("Write a message", code="EMPTY_MESSAGE", details={"field": "body"})
    return body[:MAX_BODY]


def _minutes(start: datetime | None, end: datetime | None) -> int | None:
    return max(0, int((end - start).total_seconds() // 60)) if start and end else None


def _html_text(body: str) -> str:
    return escape(body).replace("\n", "<br>")


def _ticket_url(t: SupportTicket) -> str:
    return f"{settings.FRONTEND_URL.rstrip('/')}/support/{t.id}"


def _admin_url(t: SupportTicket) -> str:
    return f"{settings.FRONTEND_URL.rstrip('/')}/admin?tab=tickets&ticket={t.id}"


def _names(db: Session, t: SupportTicket) -> tuple[str, str]:
    org = db.get(Organization, t.organization_id) if t.organization_id else None
    app = db.get(Application, t.application_id) if t.application_id else None
    return (org.name if org else "—"), (app.name if app else "—")


# ------------------------------------------------------------------ emails


def _to_support(db: Session, t: SupportTicket, body: str, files: list[str], *, new: bool) -> tuple:
    org, app = _names(db, t)
    title = f"{'New ticket' if new else 'Customer replied'}: {ref(t)}"
    rows = [("Ticket", f"{ref(t)} · {t.subject}"), ("Category", CATEGORIES.get(t.category, t.category)),
            ("Priority", t.priority.capitalize()), ("From", f"{t.requester_name or ''} <{t.requester_email}>".strip()),
            ("Organization", org), ("Application", app)]
    if new and t.page_url:
        rows.append(("Page", t.page_url))
    attach = ('<div style="height:14px"></div>' + mt.p(f"<strong>Attachments:</strong> {escape(', '.join(files))}")
              if files else "")
    html = mt.render(title=title, preheader=f"{t.subject[:80]}",
                     body_html=mt.details_table(rows) + mt.note_box(_html_text(body)) + attach,
                     cta=("Open in the admin console", _admin_url(t)), show_link=False)
    text = (f"{title}\n\n" + "\n".join(f"{k}: {v}" for k, v in rows) + f"\n\n{body}\n\n"
            + (f"Attachments: {', '.join(files)}\n\n" if files else "") + f"Open: {_admin_url(t)}")
    email = mt.RenderedEmail(subject=f"[{ref(t)}] {t.subject}"[:200], html=html, text=text)
    return ("support_ticket_staff", settings.SUPPORT_TICKETS_EMAIL, "Lead Orbit support", email, t.requester_email)


def _confirmation(t: SupportTicket) -> tuple:
    first = (t.requester_name or "").strip().split(" ")[0] or "there"
    body = (mt.p(f"Hi {escape(first)},")
            + mt.p("Thanks for getting in touch. We've received your request and our team will reply as soon as "
                   "possible, usually within one working day. You'll get an email when we do.")
            + mt.details_table([("Ticket", ref(t)), ("Subject", t.subject),
                                ("Category", CATEGORIES.get(t.category, t.category))]))
    html = mt.render(title="We've got your request", preheader=f"Ticket {ref(t)}: {t.subject[:80]}",
                     body_html=body, cta=("View your ticket", _ticket_url(t)))
    text = (f"Hi {first},\n\nThanks for getting in touch. We've received your request ({ref(t)}: {t.subject}) and "
            f"will reply as soon as possible.\n\nView it: {_ticket_url(t)}")
    email = mt.RenderedEmail(subject=f"We've received your request [{ref(t)}]", html=html, text=text)
    return ("support_ticket_received", t.requester_email, t.requester_name, email, settings.SUPPORT_TICKETS_EMAIL)


def _reply_to_customer(t: SupportTicket, body: str, to_email: str) -> tuple:
    first = (t.requester_name or "").strip().split(" ")[0] or "there"
    html = mt.render(title=f"New reply on {ref(t)}", preheader=body[:100],
                     body_html=mt.p(f"Hi {escape(first)}, our support team replied to “{escape(t.subject)}”:")
                     + mt.note_box(_html_text(body)),
                     cta=("View and reply", _ticket_url(t)))
    text = f"Hi {first}, our support team replied to “{t.subject}”:\n\n{body}\n\nView and reply: {_ticket_url(t)}"
    email = mt.RenderedEmail(subject=f"Re: {t.subject} [{ref(t)}]"[:200], html=html, text=text)
    return ("support_ticket_reply", to_email, t.requester_name, email, settings.SUPPORT_TICKETS_EMAIL)


# ------------------------------------------------------------------ output


def _attachments(db: Session, ticket_id: str) -> dict[str | None, list[dict]]:
    out: dict[str | None, list[dict]] = {}
    for a in db.scalars(select(SupportAttachment).where(SupportAttachment.ticket_id == ticket_id)
                        .order_by(SupportAttachment.created_at)):
        out.setdefault(a.message_id, []).append({"id": a.id, "filename": a.filename, "size": a.size,
                                                 "content_type": a.content_type,
                                                 "available": a.storage_key is not None})
    return out


def brief(t: SupportTicket, *, staff: bool = False) -> dict:
    return {"id": t.id, "ref": ref(t), "number": t.number, "category": t.category,
            "category_label": CATEGORIES.get(t.category, t.category), "subject": t.subject, "status": t.status,
            "status_label": (STAFF_STATUS_LABEL if staff else STATUSES).get(t.status, t.status),
            "priority": t.priority, "created_at": t.created_at, "last_activity_at": t.last_activity_at,
            "unread": t.staff_unread if staff else t.customer_unread}


def detail(db: Session, t: SupportTicket, *, staff: bool = False) -> dict:
    files = _attachments(db, t.id)
    q = select(SupportMessage).where(SupportMessage.ticket_id == t.id).order_by(SupportMessage.created_at)
    if not staff:
        q = q.where(SupportMessage.internal.is_(False))
    msgs = []
    for m in db.scalars(q):
        author = db.get(User, m.author_id) if m.author_id else None
        if m.author_role == "staff":
            name = (author.full_name or author.email) if (staff and author) else "Lead Orbit support"
        else:
            name = (author.full_name if author else None) or t.requester_name or t.requester_email
        msgs.append({"id": m.id, "author_role": m.author_role, "author_name": name, "body": m.body,
                     "internal": m.internal, "created_at": m.created_at, "attachments": files.get(m.id, [])})
    out = {**brief(t, staff=staff), "messages": msgs, "resolved_at": t.resolved_at}
    if staff:
        org = db.get(Organization, t.organization_id) if t.organization_id else None
        app = db.get(Application, t.application_id) if t.application_id else None
        who = db.get(User, t.assigned_to_id) if t.assigned_to_id else None
        out.update({"organization": {"id": org.id, "name": org.name} if org else None,
                    "application": {"id": app.id, "name": app.name} if app else None,
                    "requester": {"id": t.user_id, "name": t.requester_name, "email": t.requester_email},
                    "assigned_to": {"id": who.id, "name": who.full_name or who.email} if who else None,
                    "page_url": t.page_url, "user_agent": t.user_agent,
                    "first_response_minutes": _minutes(t.created_at, t.first_response_at)})
    return out


# ------------------------------------------------------------------ customers


def _own(db: Session, user: User, ticket_id: str) -> SupportTicket:
    t = db.get(SupportTicket, ticket_id)
    if t is None or t.user_id != user.id:
        raise NotFound("Ticket not found")
    return t


def _next_number(db: Session) -> int:
    return int(db.scalar(select(func.max(SupportTicket.number))) or 1000) + 1


def create(db: Session, user: User, *, category: str, subject: str, description: str, priority: str = "normal",
           organization_id: str | None = None, application_id: str | None = None, page_url: str | None = None,
           user_agent: str | None = None, files: list[Upload] | None = None) -> tuple[SupportTicket, Outbox]:
    if not user.email_verified:
        # Replies and the confirmation go to this address: it must really be theirs.
        raise Forbidden("Verify your email address first, then send your request", code="EMAIL_NOT_VERIFIED")
    if category not in CATEGORIES:
        raise ValidationFailed("Choose a category", code="INVALID_CATEGORY", details={"field": "category"})
    if priority not in PRIORITIES:
        raise ValidationFailed("Choose how urgent this is", code="INVALID_PRIORITY", details={"field": "priority"})
    subject = " ".join((subject or "").split())[:200]  # one line: it goes into email subjects
    if len(subject) < 3:
        raise ValidationFailed("Add a short subject", code="SUBJECT_REQUIRED", details={"field": "subject"})
    body = _text(description)
    clean = _clean_files(files or [])
    # Only an organization (and application) the person belongs to is recorded with the ticket.
    if organization_id and db.scalar(select(OrganizationMember.id).where(
            OrganizationMember.organization_id == organization_id, OrganizationMember.user_id == user.id)) is None:
        organization_id = application_id = None
    if application_id:
        app = db.get(Application, application_id)
        if app is None or app.organization_id != organization_id:
            application_id = None
    now = utcnow()
    t = SupportTicket(organization_id=organization_id, application_id=application_id, user_id=user.id,
                      requester_name=user.full_name, requester_email=user.email, category=category, subject=subject,
                      priority=priority, status="open", page_url=(page_url or "")[:500] or None,
                      user_agent=(user_agent or "")[:300] or None, last_activity_at=now, staff_unread=True,
                      customer_unread=False, created_at=now, updated_at=now)
    for _ in range(5):  # two tickets at the same moment may pick the same number: try the next one
        t.number = _next_number(db)
        try:
            with db.begin_nested():
                db.add(t)
                db.flush()
            break
        except IntegrityError:
            continue  # the savepoint rolled back and released the ticket: pick the next number
    else:
        raise ValidationFailed("Please try again in a moment", code="TRY_AGAIN")
    msg = SupportMessage(ticket_id=t.id, author_id=user.id, author_role="customer", body=body, created_at=now)
    db.add(msg)
    db.flush()
    _store(db, t, msg, clean)
    audit_service.record(db, "support.ticket_created", actor_user_id=user.id, organization_id=organization_id,
                         target_type="support_ticket", target_id=t.id, summary=f"Raised {ref(t)}",
                         meta={"category": category})
    box = Outbox([_to_support(db, t, body, [c[0] for c in clean], new=True), _confirmation(t)])
    return t, box


def list_mine(db: Session, user: User) -> list[dict]:
    q = (select(SupportTicket).where(SupportTicket.user_id == user.id)
         .order_by(SupportTicket.last_activity_at.desc()).limit(200))
    return [brief(t) for t in db.scalars(q)]


def get_mine(db: Session, user: User, ticket_id: str) -> dict:
    t = _own(db, user, ticket_id)
    if t.customer_unread:
        t.customer_unread = False
    return detail(db, t)


def reply_as_customer(db: Session, user: User, ticket_id: str, body: str,
                      files: list[Upload] | None = None) -> tuple[SupportTicket, Outbox]:
    t = _own(db, user, ticket_id)
    text, clean = _text(body), _clean_files(files or [])
    now = utcnow()
    msg = SupportMessage(ticket_id=t.id, author_id=user.id, author_role="customer", body=text, created_at=now)
    db.add(msg)
    db.flush()
    _store(db, t, msg, clean)
    if t.status != "in_progress":
        t.status = "open"  # a reply reopens a resolved or closed ticket, and answers "waiting on you"
    t.resolved_at, t.last_activity_at, t.staff_unread = None, now, True
    return t, Outbox([_to_support(db, t, text, [c[0] for c in clean], new=False)])


def resolve_mine(db: Session, user: User, ticket_id: str) -> SupportTicket:
    t = _own(db, user, ticket_id)
    if t.status in OPEN_STATUSES:
        t.status, t.resolved_at, t.last_activity_at = "resolved", utcnow(), utcnow()
        db.add(SupportMessage(ticket_id=t.id, author_id=user.id, author_role="customer", internal=True,
                              body="The customer marked this ticket as resolved.", created_at=utcnow()))
    return t


# ------------------------------------------------------------------ platform staff


def is_staff(user: User) -> bool:
    return user.platform_role in ("super_admin", "support")


def admin_list(db: Session, *, status: str | None = None, category: str | None = None, q: str | None = None,
               assigned_to_id: str | None = None, limit: int = 50, offset: int = 0) -> dict:
    base = select(SupportTicket)
    if status == "active":
        base = base.where(SupportTicket.status.in_(OPEN_STATUSES))
    elif status:
        base = base.where(SupportTicket.status == status)
    if category:
        base = base.where(SupportTicket.category == category)
    if assigned_to_id:
        base = base.where(SupportTicket.assigned_to_id == assigned_to_id)
    if q and q.strip():
        term = q.strip()
        num = term.upper().removeprefix("LO-")
        like = f"%{term}%"
        conds = [SupportTicket.subject.ilike(like), SupportTicket.requester_email.ilike(like),
                 SupportTicket.requester_name.ilike(like)]
        if num.isdigit():
            conds.append(SupportTicket.number == int(num))
        base = base.where(or_(*conds))
    total = db.scalar(select(func.count()).select_from(base.subquery())) or 0
    rows = db.scalars(base.order_by(SupportTicket.staff_unread.desc(), SupportTicket.last_activity_at.desc())
                      .limit(max(1, min(limit, 200))).offset(max(0, offset)))
    items = []
    for t in rows:
        org = db.get(Organization, t.organization_id) if t.organization_id else None
        who = db.get(User, t.assigned_to_id) if t.assigned_to_id else None
        items.append({**brief(t, staff=True), "requester": {"name": t.requester_name, "email": t.requester_email},
                      "organization": org.name if org else None,
                      "assigned_to": (who.full_name or who.email) if who else None})
    counts = dict(db.execute(select(SupportTicket.status, func.count()).group_by(SupportTicket.status)).all())
    since = utcnow() - timedelta(days=30)
    answered = sorted(_minutes(c, f) for c, f in db.execute(
        select(SupportTicket.created_at, SupportTicket.first_response_at).where(
            SupportTicket.created_at >= since, SupportTicket.first_response_at.is_not(None))))
    return {"items": items, "total": total, "counts": {k: int(counts.get(k, 0)) for k in STATUSES},
            "unread": int(db.scalar(select(func.count()).where(SupportTicket.staff_unread.is_(True))) or 0),
            # Last 30 days: the typical (median) time to the first staff reply, and how many were answered.
            "first_response": {"median_minutes": answered[len(answered) // 2] if answered else None,
                               "answered": len(answered)}}


def admin_get(db: Session, ticket_id: str) -> dict:
    t = db.get(SupportTicket, ticket_id)
    if t is None:
        raise NotFound("Ticket not found")
    if t.staff_unread:
        t.staff_unread = False
    return detail(db, t, staff=True)


def staff_reply(db: Session, staff: User, ticket_id: str, body: str, *, internal: bool = False,
                status: str | None = None, files: list[Upload] | None = None) -> tuple[SupportTicket, Outbox]:
    t = db.get(SupportTicket, ticket_id)
    if t is None:
        raise NotFound("Ticket not found")
    text, clean = _text(body), _clean_files(files or [])
    if status is not None and status not in STATUSES:
        raise ValidationFailed("Unknown status", code="INVALID_STATUS")
    now = utcnow()
    msg = SupportMessage(ticket_id=t.id, author_id=staff.id, author_role="staff", body=text, internal=internal,
                         created_at=now)
    db.add(msg)
    db.flush()
    _store(db, t, msg, clean)
    box = Outbox()
    if not internal:
        _set_status(t, status or "waiting")
        t.customer_unread, t.last_activity_at = True, now
        if t.first_response_at is None:
            t.first_response_at = now
        if t.assigned_to_id is None:
            t.assigned_to_id = staff.id
        person = db.get(User, t.user_id) if t.user_id else None  # their address now, if they changed it
        box.emails.append(_reply_to_customer(t, text, person.email if person else t.requester_email))
        if t.user_id:
            from app.services.notification_service import notify

            notify(db, t.user_id, type_="support_reply", title=f"Support replied: {t.subject}"[:160],
                   body=text[:300], link=f"/support/{t.id}", level="info", organization_id=t.organization_id)
    elif status:
        _set_status(t, status)
    audit_service.record(db, "support.ticket_replied", actor_user_id=staff.id, organization_id=t.organization_id,
                         target_type="support_ticket", target_id=t.id,
                         summary=f"{'Note on' if internal else 'Replied to'} {ref(t)}")
    return t, box


def _set_status(t: SupportTicket, status: str) -> None:
    t.status = status
    t.resolved_at = utcnow() if status in ("resolved", "closed") else None


def admin_update(db: Session, staff: User, ticket_id: str, *, status: str | None = None,
                 priority: str | None = None, assigned_to_id: str | None = None,
                 unassign: bool = False) -> SupportTicket:
    t = db.get(SupportTicket, ticket_id)
    if t is None:
        raise NotFound("Ticket not found")
    changes = {}
    if status is not None:
        if status not in STATUSES:
            raise ValidationFailed("Unknown status", code="INVALID_STATUS")
        _set_status(t, status)
        changes["status"] = status
    if priority is not None:
        if priority not in PRIORITIES:
            raise ValidationFailed("Unknown priority", code="INVALID_PRIORITY")
        t.priority = changes["priority"] = priority
    if unassign:
        t.assigned_to_id = changes["assigned_to_id"] = None
    elif assigned_to_id is not None:
        who = db.get(User, assigned_to_id)
        if who is None or not is_staff(who):
            raise ValidationFailed("Assign the ticket to a member of the platform staff", code="NOT_STAFF")
        t.assigned_to_id = changes["assigned_to_id"] = who.id
    audit_service.record(db, "support.ticket_updated", actor_user_id=staff.id, organization_id=t.organization_id,
                         target_type="support_ticket", target_id=t.id, summary=f"Updated {ref(t)}", meta=changes)
    return t


# ------------------------------------------------------------------ attachments


def attachment(db: Session, user: User, attachment_id: str) -> tuple[SupportAttachment, bytes]:
    """The file, for the ticket's owner (not on internal notes) or platform staff."""
    from app.integrations.storage import get_storage

    a = db.get(SupportAttachment, attachment_id)
    t = db.get(SupportTicket, a.ticket_id) if a else None
    if a is None or t is None:
        raise NotFound("File not found")
    if not is_staff(user):
        msg = db.get(SupportMessage, a.message_id) if a.message_id else None
        if t.user_id != user.id or (msg is not None and msg.internal):
            raise NotFound("File not found")
    if not a.storage_key:
        raise Forbidden("This file is no longer available", code="FILE_GONE")
    return a, get_storage().get(a.storage_key)



# ------------------------------------------------------------------ saved replies (staff)


def saved_reply_out(r: SupportSavedReply) -> dict:
    return {"id": r.id, "title": r.title, "body": r.body}


def list_saved_replies(db: Session) -> list[dict]:
    return [saved_reply_out(r) for r in db.scalars(select(SupportSavedReply).order_by(func.lower(SupportSavedReply.title)))]


def save_reply(db: Session, staff: User, *, title: str, body: str, reply_id: str | None = None) -> SupportSavedReply:
    title = " ".join((title or "").split())[:80]
    if not title:
        raise ValidationFailed("Give the reply a title", code="TITLE_REQUIRED", details={"field": "title"})
    text = _text(body)
    if reply_id:
        r = db.get(SupportSavedReply, reply_id)
        if r is None:
            raise NotFound("Saved reply not found")
        r.title, r.body = title, text
    else:
        if (db.scalar(select(func.count()).select_from(SupportSavedReply)) or 0) >= 200:
            raise ValidationFailed("You can keep up to 200 saved replies", code="TOO_MANY_REPLIES")
        r = SupportSavedReply(title=title, body=text, created_by_id=staff.id)
        db.add(r)
    db.flush()
    return r


def delete_reply(db: Session, reply_id: str) -> None:
    r = db.get(SupportSavedReply, reply_id)
    if r is None:
        raise NotFound("Saved reply not found")
    db.delete(r)


# ------------------------------------------------------------------ retention


def purge_closed(db: Session, now: datetime | None = None) -> int:
    """Delete resolved and closed tickets (messages, files) idle for SUPPORT_TICKET_RETENTION_DAYS. 0 = keep."""
    from app.integrations.storage import get_storage

    days = settings.SUPPORT_TICKET_RETENTION_DAYS
    if days <= 0:
        return 0
    cutoff = (now or utcnow()) - timedelta(days=days)
    old = list(db.scalars(select(SupportTicket).where(SupportTicket.status.in_(("resolved", "closed")),
                                                      SupportTicket.last_activity_at < cutoff).limit(500)))
    for t in old:
        for a in db.scalars(select(SupportAttachment).where(SupportAttachment.ticket_id == t.id)):
            if a.storage_key:
                try:
                    get_storage().delete(a.storage_key)
                except Exception:  # noqa: BLE001 - an orphaned file is harmless; the row is gone
                    log.warning("support_file_delete_failed", ticket_id=t.id)
        db.delete(t)
    db.flush()
    return len(old)
