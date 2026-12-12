"""Help and support tickets: customers raise and follow their own (/support/tickets); platform staff answer them
(/admin/support-tickets). See services/support_tickets.py."""
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Query, Request, status
from fastapi.responses import Response
from pydantic import BaseModel, Field

from app.api.deps import DB, CurrentUser
from app.api.v1.admin import Admin
from app.core.config import settings
from app.core.errors import ValidationFailed
from app.core.rate_limit import hit_key
from app.services import support_tickets as support

router = APIRouter(prefix="/support", tags=["Help and support"])
admin_router = APIRouter(prefix="/admin/support-tickets", tags=["Platform admin"])


_FORM_OVERHEAD = 256 * 1024  # the text fields and multipart framing


async def _form(request: Request, rate_key: str, per_hour: int) -> tuple[dict[str, str], list[support.Upload]]:
    """Read a multipart form with the limits applied before and while reading: the rate limit first, then the
    declared and actual body size, then at most SUPPORT_MAX_FILES files (Starlette refuses more)."""
    hit_key(rate_key, per_hour, 3600)
    limit = settings.SUPPORT_MAX_FILES * settings.SUPPORT_UPLOAD_MAX_BYTES + _FORM_OVERHEAD
    mb = settings.SUPPORT_UPLOAD_MAX_BYTES // (1024 * 1024)
    too_big = ValidationFailed(f"Attachments can be up to {mb} MB each, {settings.SUPPORT_MAX_FILES} at most",
                               code="REQUEST_TOO_LARGE")
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > limit:
        raise too_big
    chunks, size = [], 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > limit:
            raise too_big
        chunks.append(chunk)
    request._body = b"".join(chunks)  # let Starlette parse the bytes already read (and size-checked)
    try:
        form = await request.form(max_files=settings.SUPPORT_MAX_FILES, max_fields=20)
    except Exception as exc:  # noqa: BLE001 - too many files or malformed multipart
        raise ValidationFailed(f"Attach up to {settings.SUPPORT_MAX_FILES} files, and try again",
                               code="TOO_MANY_FILES") from exc
    fields = {k: v for k, v in form.multi_items() if isinstance(v, str)}
    files = [support.Upload(filename=v.filename or "file", data=await v.read())
             for k, v in form.multi_items() if k == "files" and not isinstance(v, str)]
    return fields, files


def _download(a, data: bytes) -> Response:
    """Always a download. RFC 6266: an ASCII fallback name plus the real (UTF-8) one."""
    ascii_name = "".join(c if 32 <= ord(c) < 127 and c not in '"\\;' else "_" for c in a.filename) or "file"
    return Response(data, media_type=a.content_type, headers={
        "Content-Disposition": f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(a.filename, safe='')}",
        "X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store"})


# ------------------------------------------------------------------ customers


@router.get("/categories")
def categories(_: CurrentUser):
    return {"categories": [{"key": k, "label": v} for k, v in support.CATEGORIES.items()],
            "max_files": settings.SUPPORT_MAX_FILES, "max_file_mb": settings.SUPPORT_UPLOAD_MAX_BYTES // (1024 * 1024),
            "file_types": sorted(support.ALLOWED_TYPES)}


@router.get("/tickets")
def my_tickets(user: CurrentUser, db: DB):
    return support.list_mine(db, user)


@router.post("/tickets", status_code=status.HTTP_201_CREATED)
async def create_ticket(request: Request, user: CurrentUser, db: DB):
    """Multipart form: category, subject, description, priority, organization_id, application_id, page_url, and up
    to SUPPORT_MAX_FILES `files`."""
    f, files = await _form(request, f"support_ticket:{user.id}", 10)
    t, box = support.create(db, user, category=f.get("category", "")[:40], subject=f.get("subject", ""),
                            description=f.get("description", ""), priority=f.get("priority") or "normal",
                            organization_id=(f.get("organization_id") or "")[:36] or None,
                            application_id=(f.get("application_id") or "")[:36] or None,
                            page_url=f.get("page_url"), user_agent=request.headers.get("user-agent"), files=files)
    db.commit()
    support.send(box)
    return support.detail(db, t)


@router.get("/tickets/{ticket_id}")
def my_ticket(ticket_id: str, user: CurrentUser, db: DB):
    out = support.get_mine(db, user, ticket_id)
    db.commit()  # marks the staff reply as seen
    return out


@router.post("/tickets/{ticket_id}/messages")
async def reply(ticket_id: str, request: Request, user: CurrentUser, db: DB):
    f, files = await _form(request, f"support_reply:{user.id}", 60)
    t, box = support.reply_as_customer(db, user, ticket_id, f.get("body", ""), files)
    db.commit()
    support.send(box)
    return support.detail(db, t)


@router.post("/tickets/{ticket_id}/resolve")
def resolve(ticket_id: str, user: CurrentUser, db: DB):
    t = support.resolve_mine(db, user, ticket_id)
    db.commit()
    return support.detail(db, t)


@router.get("/attachments/{attachment_id}")
def download(attachment_id: str, user: CurrentUser, db: DB):
    return _download(*support.attachment(db, user, attachment_id))


# ------------------------------------------------------------------ platform staff


class TicketUpdate(BaseModel):
    status: str | None = Field(None, max_length=20)
    priority: str | None = Field(None, max_length=10)
    assigned_to_id: str | None = Field(None, max_length=36)
    unassign: bool = False


@admin_router.get("")
def admin_tickets(_: Admin, db: DB, status_: Annotated[str | None, Query(alias="status", max_length=20)] = None,
                  category: Annotated[str | None, Query(max_length=40)] = None,
                  q: Annotated[str | None, Query(max_length=120)] = None,
                  assigned_to_id: Annotated[str | None, Query(max_length=36)] = None,
                  limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0)):
    return support.admin_list(db, status=status_, category=category, q=q, assigned_to_id=assigned_to_id,
                              limit=limit, offset=offset)


class SavedReplyIn(BaseModel):
    title: str = Field(max_length=200)
    body: str = Field(max_length=support.MAX_BODY)


@admin_router.get("/saved-replies")
def saved_replies(_: Admin, db: DB):
    return support.list_saved_replies(db)


@admin_router.post("/saved-replies", status_code=status.HTTP_201_CREATED)
def add_saved_reply(body: SavedReplyIn, me: Admin, db: DB):
    r = support.save_reply(db, me, title=body.title, body=body.body)
    db.commit()
    return support.saved_reply_out(r)


@admin_router.put("/saved-replies/{reply_id}")
def edit_saved_reply(reply_id: str, body: SavedReplyIn, me: Admin, db: DB):
    r = support.save_reply(db, me, title=body.title, body=body.body, reply_id=reply_id)
    db.commit()
    return support.saved_reply_out(r)


@admin_router.delete("/saved-replies/{reply_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_saved_reply(reply_id: str, _: Admin, db: DB):
    support.delete_reply(db, reply_id)
    db.commit()


@admin_router.get("/{ticket_id}")
def admin_ticket(ticket_id: str, _: Admin, db: DB):
    out = support.admin_get(db, ticket_id)
    db.commit()  # marks it as seen by staff
    return out


@admin_router.post("/{ticket_id}/messages")
async def admin_reply(ticket_id: str, request: Request, me: Admin, db: DB):
    """Multipart form: body, internal ("true" for a staff-only note), status (after replying), and files."""
    f, files = await _form(request, f"support_staff_reply:{me.id}", 600)
    t, box = support.staff_reply(db, me, ticket_id, f.get("body", ""),
                                 internal=f.get("internal", "").lower() in ("true", "1", "on"),
                                 status=(f.get("status") or "")[:20] or None, files=files)
    db.commit()
    support.send(box)
    return support.detail(db, t, staff=True)


@admin_router.patch("/{ticket_id}")
def admin_update(ticket_id: str, body: TicketUpdate, me: Admin, db: DB):
    t = support.admin_update(db, me, ticket_id, status=body.status, priority=body.priority,
                             assigned_to_id=body.assigned_to_id, unassign=body.unassign)
    db.commit()
    return support.detail(db, t, staff=True)
