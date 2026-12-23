"""The Model Context Protocol server behind POST /mcp: a small, stateless JSON-RPC handler (Streamable HTTP with
plain JSON responses, no sessions or server-sent events) and the tools Claude can use.

The tools read the workspace (contacts, deals, tasks, pipelines, forms, bookings, quotes and their payments) and
make safe CRM edits (save a contact, tag it, add notes and tasks, create and move deals). Every change is in the
audit log as made "via" the connected app. There is deliberately no tool that sends anything
(email, WhatsApp, calls, campaigns), deletes records or spends wallet money directly: Claude proposes, the person
confirms in Claude, and the change goes through the same service the app uses, so permissions, sales-rep
visibility, automations and webhooks behave exactly as in the app. That means a change can start one of the
workspace's own automations (which may send), so write tools are marked open-world. Write tools are listed only for
connections allowed to make changes.
"""
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from fastapi.encoders import jsonable_encoder
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import AppError
from app.core.logging import get_logger
from app.core.permissions import Perm
from app.models import Tag
from app.schemas.audience import ContactFilters
from app.schemas.common import PageParams
from app.schemas.crm import NoteCreate, TaskUpdate
from app.schemas.developers import (
    PublicContactUpdate,
    PublicContactUpsert,
    PublicDealCreate,
    PublicDealUpdate,
    PublicTaskCreate,
)
from app.services import audit_service, visibility
from app.services.audience import contacts as contacts_svc
from app.services.crm import deals as deals_svc
from app.services.crm import quotes as quotes_svc
from app.services.crm import work
from app.services.crm.common import team
from app.services.developers import public_crm, public_more, serializers

log = get_logger(__name__)

PROTOCOL_VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
SERVER_INFO = {"name": "lead-orbit", "title": "Lead Orbit", "version": "1.1.0"}
INSTRUCTIONS = (
    "Lead Orbit is a sales CRM. Use these tools to look up contacts, deals, tasks, pipelines, form submissions, "
    "bookings, and quotes with their payment status in the connected workspace, and (when the connection allows "
    "changes) to save contacts, add notes, tags and tasks, and create or move deals. Call get_workspace first to "
    "learn the pipelines, stage ids, lost reasons and team members. Search before creating, so you update the "
    "existing contact instead of making a duplicate. Ids are opaque strings: never invent one. These tools never "
    "send messages or spend money."
)
MAX_PAGE_SIZE = 50


def server_info() -> dict:
    """Who we are, with the current Lead Orbit icon and website (MCP 2025-11-25 `icons` and `websiteUrl`), so
    clients show this logo rather than guessing one from the domain. Older clients ignore the extra fields."""
    site = settings.FRONTEND_URL.rstrip("/")
    return {**SERVER_INFO, "websiteUrl": site, "icons": [
        {"src": f"{site}/icons/icon-192.png", "mimeType": "image/png", "sizes": ["192x192"]},
        {"src": f"{site}/icons/icon-512.png", "mimeType": "image/png", "sizes": ["512x512"]},
    ]}


@dataclass(frozen=True)
class Tool:
    name: str
    title: str
    description: str
    schema: dict
    run: Callable[[Session, Any, dict], Any]
    write: bool = False
    destructive: bool = False

    def describe(self) -> dict:
        return {"name": self.name, "title": self.title, "description": self.description, "inputSchema": self.schema,
                "annotations": {"title": self.title, "readOnlyHint": not self.write,
                                "destructiveHint": self.destructive, "idempotentHint": not self.write,
                                # A change can start the workspace's own automations (emails, messages).
                                "openWorldHint": self.write}}


class ToolInputError(Exception):
    pass


# ------------------------------------------------------------------ schema helpers

def _obj(props: dict, required: tuple = ()) -> dict:
    out = {"type": "object", "properties": props, "additionalProperties": False}
    if required:
        out["required"] = list(required)
    return out


_ID = {"type": "string", "maxLength": 36}
_PAGE = {"page": {"type": "integer", "minimum": 1, "default": 1},
         "page_size": {"type": "integer", "minimum": 1, "maximum": MAX_PAGE_SIZE, "default": 20}}
_CONTACT_FIELDS = {
    "first_name": {"type": "string", "maxLength": 100},
    "last_name": {"type": "string", "maxLength": 100},
    "email": {"type": "string", "maxLength": 320},
    "phone": {"type": "string", "maxLength": 40, "description": "With country code, e.g. +919876543210"},
    "company": {"type": "string", "maxLength": 200},
    "city": {"type": "string", "maxLength": 100},
    "state": {"type": "string", "maxLength": 100},
    "country": {"type": "string", "maxLength": 60, "description": "Two-letter code, e.g. IN or US"},
    "source": {"type": "string", "maxLength": 60, "description": "Where the lead came from"},
    "lifecycle_stage": {"type": "string", "enum": ["subscriber", "lead", "mql", "sql", "opportunity", "customer",
                                                   "other"]},
    "owner_id": {**_ID, "description": "A team member id from get_workspace"},
    "tags": {"type": "array", "items": {"type": "string", "maxLength": 60}, "maxItems": 50},
}
_CONTACT_KEYS = set(_CONTACT_FIELDS)
_DATE_TIME = {"type": "string", "format": "date-time"}
# Details about minors and their guardians stay in Lead Orbit.
_PRIVATE_CONTACT_FIELDS = {"is_minor", "guardian_email", "guardian_consent_at", "guardian_requested_at"}


def _page(args: dict) -> PageParams:
    try:
        return PageParams(page=int(args.get("page") or 1), page_size=min(int(args.get("page_size") or 20),
                                                                          MAX_PAGE_SIZE))
    except (TypeError, ValueError) as exc:
        raise ToolInputError("page and page_size must be numbers") from exc


def _str(args: dict, key: str, required: bool = False) -> str | None:
    v = args.get(key)
    if v is None or v == "":
        if required:
            raise ToolInputError(f"{key} is required")
        return None
    if not isinstance(v, str):
        raise ToolInputError(f"{key} must be a string")
    if len(v) > 500:
        raise ToolInputError(f"{key} is too long")
    return v.strip()


def _when(args: dict, key: str) -> datetime | None:
    v = _str(args, key)
    if v is None:
        return None
    try:
        return datetime.fromisoformat(v.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ToolInputError(f"{key} must be an ISO 8601 date-time") from exc


def _only(args: dict, keys: set) -> dict:
    extra = set(args) - keys
    if extra:
        raise ToolInputError(f"Unknown field(s): {', '.join(sorted(extra))}")
    return args


def _listing(page) -> dict:
    return {"items": page.items, "total": page.total, "page": page.page, "page_size": page.page_size,
            "has_more": page.page * page.page_size < page.total}


def _contact_out(db: Session, c) -> dict:
    db.flush()
    db.refresh(c)  # tags are a view-only relationship: reload after changes
    return serializers.contact(c)


# ------------------------------------------------------------------ read tools

def get_workspace(db: Session, ctx, args: dict) -> dict:
    out = {"workspace": {"id": ctx.application_id, "name": ctx.application.name,
                         "organization": ctx.organization.name},
           "you": {"id": ctx.user.id, "name": ctx.user.full_name or ctx.user.email, "role": ctx.role.value,
                   "sees_only_own_records": visibility.own_records_only(ctx)},
           "access": sorted(getattr(ctx, "scopes", ()) or ())}
    if ctx.has(Perm.CRM_READ):
        out["pipelines"] = [serializers.pipeline(db, p) for p in public_crm.list_pipelines(db, ctx) if not p.archived]
        out["lost_reasons"] = [{"id": r.id, "name": r.name} for r in public_crm.list_lost_reasons(db, ctx)]
        out["team"] = [{"id": u.id, "name": u.full_name or u.email}
                       for u in team(db, ctx.organization_id, ctx.application_id).values()]
    return out


def search_contacts(db: Session, ctx, args: dict) -> dict:
    tag_id = None
    if tag := _str(args, "tag"):
        tag_id = db.scalar(select(Tag.id).where(Tag.application_id == ctx.application_id, Tag.name == tag))
        if tag_id is None:
            return {"items": [], "total": 0, "page": 1, "page_size": 0, "has_more": False,
                    "note": f"No tag named {tag!r} in this workspace"}
    try:
        filters = ContactFilters(search=_str(args, "query"), status=_str(args, "status"), tag_id=tag_id,
                                 owner_id="me" if args.get("mine_only") else None,
                                 lifecycle_stage=_str(args, "lifecycle_stage"))
    except ValidationError as exc:
        raise ToolInputError(_pydantic_message(exc)) from exc
    return _listing(contacts_svc.list_contacts(db, ctx, filters, _page(args), "-created_at"))


def get_contact(db: Session, ctx, args: dict) -> dict:
    cid = _str(args, "contact_id", required=True)
    contact = contacts_svc.detail(db, ctx, cid).model_dump(exclude=_PRIVATE_CONTACT_FIELDS)
    out = {"contact": contact}
    if ctx.has(Perm.CRM_READ):
        out["deals"] = deals_svc.list_deals(db, ctx, PageParams(page=1, page_size=20), contact_id=cid).items
        out["open_tasks"] = work.list_tasks(db, ctx, PageParams(page=1, page_size=20), contact_id=cid).items
        out["recent_notes"] = work.list_notes(db, ctx, contact_id=cid)[:10]
    return out


def list_deals(db: Session, ctx, args: dict) -> dict:
    return _listing(deals_svc.list_deals(
        db, ctx, _page(args), _str(args, "sort") or "-created_at", pipeline_id=_str(args, "pipeline_id"),
        stage_id=_str(args, "stage_id"), status=_str(args, "status"), contact_id=_str(args, "contact_id"),
        owner_id="me" if args.get("mine_only") else None, search=_str(args, "query")))


def get_deal(db: Session, ctx, args: dict) -> dict:
    did = _str(args, "deal_id", required=True)
    return {"deal": deals_svc.get_deal(db, ctx, did),
            "open_tasks": work.list_tasks(db, ctx, PageParams(page=1, page_size=20), deal_id=did).items,
            "recent_notes": work.list_notes(db, ctx, deal_id=did)[:10]}


def list_tasks(db: Session, ctx, args: dict) -> dict:
    status = _str(args, "status") or "open"
    return _listing(work.list_tasks(db, ctx, _page(args), assignee_id="me" if args.get("mine_only") else None,
                                    status=None if status == "all" else status, due=_str(args, "due"),
                                    contact_id=_str(args, "contact_id"), deal_id=_str(args, "deal_id")))


def pipeline_summary(db: Session, ctx, args: dict) -> dict:
    b = deals_svc.board(db, ctx, _str(args, "pipeline_id"), per_stage=0)
    return {"pipeline": b["pipeline"]["name"] if isinstance(b["pipeline"], dict) else None,
            "stages": [{"stage": col["stage"]["name"], "stage_id": col["stage"]["id"], "kind": col["stage"]["kind"],
                        "deals": col["count"], "amount": col["total"], "weighted_amount": col["weighted_total"]}
                       for col in b["columns"]],
            "open_total": b["open_total"], "weighted_open_total": b["weighted_total"],
            "note": "Won and lost stages count the last 30 days."}


def list_forms(db: Session, ctx, args: dict) -> dict:
    return {"forms": [public_more.form_out(f) for f in public_more.list_forms(db, ctx)]}


def list_form_submissions(db: Session, ctx, args: dict) -> dict:
    visibility.require_all_records(ctx, "read every form submission")
    p = _page(args)
    form, rows, total = public_more.list_submissions(db, ctx, _str(args, "form_id", required=True), page=p.page,
                                                     page_size=p.page_size, since=_when(args, "since"))
    return {"form": {"id": form.id, "name": form.name}, "items": [public_more.submission_out(form, s) for s in rows],
            "total": total, "page": p.page, "page_size": p.page_size, "has_more": p.page * p.page_size < total}


def list_bookings(db: Session, ctx, args: dict) -> dict:
    p = _page(args)
    rows, total = public_more.list_bookings(db, ctx, page=p.page, page_size=p.page_size, updated_since=None,
                                            status=_str(args, "status"), page_id=None,
                                            start_from=_when(args, "start_from"), start_to=_when(args, "start_to"))
    return {"items": [serializers.booking(db, b) for b in rows], "total": total, "page": p.page,
            "page_size": p.page_size, "has_more": p.page * p.page_size < total}


_QUOTE_STATUSES = ("draft", "sent", "expired", "accepted", "declined")
_QUOTE_LINKS = {"public_url", "url"}  # the buyer's own quote and payment pages: shared from the app, not by Claude


def list_quotes(db: Session, ctx, args: dict) -> dict:
    _only(args, {"status", "payment", "deal_id", "contact_id", "query", "page", "page_size"})
    if (args.get("status") or "draft") not in _QUOTE_STATUSES:
        raise ToolInputError(f"status must be one of: {', '.join(_QUOTE_STATUSES)}")
    if (args.get("payment") or "paid") not in ("paid", "unpaid"):
        raise ToolInputError("payment must be paid or unpaid")
    return _listing(quotes_svc.list_quotes(
        db, ctx, _page(args), status=_str(args, "status"), payment=_str(args, "payment"),
        deal_id=_str(args, "deal_id"), contact_id=_str(args, "contact_id"), search=_str(args, "query")))


def get_quote(db: Session, ctx, args: dict) -> dict:
    _only(args, {"quote_id"})
    qid = _str(args, "quote_id", required=True)
    quote = {k: v for k, v in quotes_svc.get_quote(db, ctx, qid).items() if k not in _QUOTE_LINKS}
    payments = [{k: v for k, v in p.items() if k not in _QUOTE_LINKS} for p in quotes_svc.payments_for_quote(db, ctx, qid)]
    return {"quote": quote, "payments": payments}


# ------------------------------------------------------------------ write tools

def _model(cls, data: dict):
    try:
        return cls.model_validate(data)
    except ValidationError as exc:
        raise ToolInputError(_pydantic_message(exc)) from exc


def save_contact(db: Session, ctx, args: dict) -> dict:
    _only(args, _CONTACT_KEYS)
    if not (args.get("email") or args.get("phone")):
        raise ToolInputError("Give an email or a phone number, so an existing contact is updated, not duplicated")
    c, created = public_crm.upsert_contact(db, ctx, _model(PublicContactUpsert, args))
    return {"created": created, "contact": _contact_out(db, c)}


def update_contact(db: Session, ctx, args: dict) -> dict:
    _only(args, _CONTACT_KEYS | {"contact_id"})
    cid = _str(args, "contact_id", required=True)
    fields = {k: v for k, v in args.items() if k != "contact_id"}
    if not fields:
        raise ToolInputError("Nothing to update")
    c = public_crm.update_contact(db, ctx, cid, _model(PublicContactUpdate, fields))
    return {"contact": _contact_out(db, c)}


def add_tags(db: Session, ctx, args: dict) -> dict:
    _only(args, {"contact_id", "tags"})
    tags = args.get("tags")
    if not isinstance(tags, list) or not tags or not all(isinstance(t, str) and t.strip() for t in tags):
        raise ToolInputError("tags must be a list of tag names")
    c = public_crm.get_contact(db, ctx, _str(args, "contact_id", required=True))
    public_crm.add_tags(db, ctx, c, [t.strip()[:60] for t in tags[:50]])
    return {"contact": _contact_out(db, c)}


def add_note(db: Session, ctx, args: dict) -> dict:
    _only(args, {"contact_id", "deal_id", "body", "pinned"})
    cid, did = _str(args, "contact_id"), _str(args, "deal_id")
    if bool(cid) == bool(did):
        raise ToolInputError("Give either contact_id or deal_id")
    if cid:
        public_crm.get_contact(db, ctx, cid)  # 404 for a contact this person can't see
    n = work.create_note(db, ctx, _model(NoteCreate, {"body": args.get("body"), "pinned": bool(args.get("pinned")),
                                                      "contact_id": cid, "deal_id": did}))
    return {"note": serializers.note(n)}


def create_task(db: Session, ctx, args: dict) -> dict:
    return {"task": serializers.task(public_crm.create_task(db, ctx, _model(PublicTaskCreate, args)))}


def complete_task(db: Session, ctx, args: dict) -> dict:
    _only(args, {"task_id"})
    t = work.update_task(db, ctx, _str(args, "task_id", required=True), TaskUpdate(status="done"))
    return {"task": serializers.task(t)}


def create_deal(db: Session, ctx, args: dict) -> dict:
    d = public_crm.create_deal(db, ctx, _model(PublicDealCreate, args))
    db.flush()
    return {"deal": serializers.deal(db, d)}


def update_deal(db: Session, ctx, args: dict) -> dict:
    did = _str(args, "deal_id", required=True)
    d = public_crm.update_deal(db, ctx, did, _model(PublicDealUpdate, {k: v for k, v in args.items()
                                                                        if k != "deal_id"}))
    db.flush()
    db.refresh(d)
    return {"deal": serializers.deal(db, d)}


# ------------------------------------------------------------------ the tool list

_DEAL_FIELDS = {
    "title": {"type": "string", "maxLength": 200},
    "amount": {"type": "number", "minimum": 0},
    "currency": {"type": "string", "enum": ["INR", "USD"]},
    "expected_close_date": {"type": "string", "format": "date", "description": "YYYY-MM-DD"},
    "probability": {"type": "integer", "minimum": 0, "maximum": 100},
    "contact_id": _ID,
    "owner_id": {**_ID, "description": "A team member id from get_workspace"},
    "source": {"type": "string", "maxLength": 60},
}

TOOLS: tuple[Tool, ...] = (
    Tool("get_workspace", "Workspace overview",
         "The connected workspace, who you are signed in as, its sales pipelines with their stage ids, lost reasons, "
         "and team members (ids for assigning owners and tasks). Call this first.",
         _obj({}), get_workspace),
    Tool("search_contacts", "Search contacts",
         "Find contacts (leads and customers) by name, email, phone or company, optionally by tag, status or "
         "lifecycle stage. Newest first.",
         _obj({"query": {"type": "string", "maxLength": 200, "description": "Name, email, phone or company"},
               "tag": {"type": "string", "maxLength": 60, "description": "Exact tag name"},
               "status": {"type": "string", "enum": ["active", "unsubscribed", "bounced", "blocked"]},
               "lifecycle_stage": _CONTACT_FIELDS["lifecycle_stage"],
               "mine_only": {"type": "boolean", "description": "Only contacts you own"}, **_PAGE}),
         search_contacts),
    Tool("get_contact", "Get a contact",
         "Everything about one contact: details, consent and channel eligibility, tags and lists, their deals, open "
         "tasks and recent notes.", _obj({"contact_id": _ID}, ("contact_id",)), get_contact),
    Tool("list_deals", "List deals",
         "Deals, filtered by pipeline, stage, status, contact or title text.",
         _obj({"query": {"type": "string", "maxLength": 200, "description": "Text in the deal title"},
               "pipeline_id": _ID, "stage_id": _ID, "contact_id": _ID,
               "status": {"type": "string", "enum": ["open", "won", "lost"]},
               "mine_only": {"type": "boolean", "description": "Only deals you own"},
               "sort": {"type": "string", "enum": ["-created_at", "created_at", "-amount", "amount", "close_date",
                                                   "-close_date", "-last_activity"]}, **_PAGE}),
         list_deals),
    Tool("get_deal", "Get a deal",
         "One deal with its stage history, linked contacts, open tasks and recent notes.",
         _obj({"deal_id": _ID}, ("deal_id",)), get_deal),
    Tool("list_tasks", "List tasks",
         "Follow-up tasks (calls, emails, meetings, to-dos). Open tasks by default, overdue first.",
         _obj({"status": {"type": "string", "enum": ["open", "done", "all"], "default": "open"},
               "due": {"type": "string", "enum": ["overdue", "today", "upcoming", "none"]},
               "mine_only": {"type": "boolean", "description": "Only tasks assigned to you"},
               "contact_id": _ID, "deal_id": _ID, **_PAGE}), list_tasks),
    Tool("pipeline_summary", "Pipeline summary",
         "Deal count, amount and weighted amount per stage of a pipeline (the default pipeline when omitted).",
         _obj({"pipeline_id": _ID}), pipeline_summary),
    Tool("list_forms", "List lead forms", "The workspace's lead capture forms and their fields.",
         _obj({}), list_forms),
    Tool("list_form_submissions", "Form submissions",
         "Submissions to one lead form, newest last, with the answers by question.",
         _obj({"form_id": _ID, "since": {**_DATE_TIME, "description": "Only submissions at or after this time"},
               **_PAGE}, ("form_id",)), list_form_submissions),
    Tool("list_bookings", "List bookings",
         "Meetings booked through the workspace's booking pages.",
         _obj({"status": {"type": "string", "enum": ["pending", "confirmed", "rescheduled", "cancelled", "completed",
                                                    "no_show"]},
               "start_from": _DATE_TIME, "start_to": _DATE_TIME, **_PAGE}), list_bookings),
    Tool("list_quotes", "List quotes",
         "Quotes (quotations) with their status and payment: draft, sent, expired, accepted or declined, and paid or "
         "unpaid. Newest first. Amounts are in the quote's currency.",
         _obj({"status": {"type": "string", "enum": list(_QUOTE_STATUSES)},
               "payment": {"type": "string", "enum": ["paid", "unpaid"],
                           "description": "paid, or unpaid: accepted but not paid yet"},
               "deal_id": _ID, "contact_id": _ID,
               "query": {"type": "string", "maxLength": 200, "description": "Text in the quote number or title"},
               **_PAGE}), list_quotes),
    Tool("get_quote", "Get a quote",
         "One quote in full: line items, discounts, taxes (GST), total, buyer, validity, when it was sent, viewed, "
         "accepted or declined, and its payment requests with their status.",
         _obj({"quote_id": _ID}, ("quote_id",)), get_quote),
    Tool("save_contact", "Save a contact",
         "Create a contact, or update the existing one with the same email or phone (no duplicates). Tags are added, "
         "never removed. Does not record marketing consent.",
         _obj(_CONTACT_FIELDS), save_contact, write=True),
    Tool("update_contact", "Update a contact",
         "Change fields of an existing contact. Only the fields you send change; tags are added.",
         _obj({"contact_id": _ID, **_CONTACT_FIELDS}, ("contact_id",)),
         update_contact, write=True, destructive=True),
    Tool("add_tags", "Tag a contact", "Add tags to a contact (new tag names are created).",
         _obj({"contact_id": _ID, "tags": _CONTACT_FIELDS["tags"]}, ("contact_id", "tags")), add_tags, write=True),
    Tool("add_note", "Add a note", "Add a note to a contact or a deal (give exactly one of them).",
         _obj({"contact_id": _ID, "deal_id": _ID, "body": {"type": "string", "minLength": 1, "maxLength": 20000},
               "pinned": {"type": "boolean"}}, ("body",)), add_note, write=True),
    Tool("create_task", "Create a task",
         "Create a follow-up task, optionally on a contact or deal and assigned to a team member.",
         _obj({"title": {"type": "string", "minLength": 1, "maxLength": 200},
               "type": {"type": "string", "enum": ["call", "email", "meeting", "follow_up", "todo"]},
               "priority": {"type": "string", "enum": ["low", "normal", "high"]},
               "due_at": _DATE_TIME, "notes": {"type": "string", "maxLength": 5000},
               "assignee_id": {**_ID, "description": "A team member id from get_workspace"},
               "contact_id": _ID, "deal_id": _ID}, ("title",)), create_task, write=True),
    Tool("complete_task", "Complete a task", "Mark a task as done.", _obj({"task_id": _ID}, ("task_id",)),
         complete_task, write=True),
    Tool("create_deal", "Create a deal",
         "Create a deal in a pipeline. Without pipeline_id and stage_id it goes to the first stage of the default "
         "pipeline.",
         _obj({**_DEAL_FIELDS, "title": {"type": "string", "minLength": 1, "maxLength": 200},
               "pipeline_id": _ID, "stage_id": _ID}, ("title",)), create_deal, write=True),
    Tool("update_deal", "Update or move a deal",
         "Change a deal's fields and/or move it to another stage. Moving to a Won or Lost stage closes the deal; "
         "a Lost stage needs lost_reason_id (from get_workspace).",
         _obj({"deal_id": _ID, **_DEAL_FIELDS, "stage_id": _ID, "lost_reason_id": _ID,
               "lost_note": {"type": "string", "maxLength": 500}}, ("deal_id",)),
         update_deal, write=True, destructive=True),
)
_BY_NAME = {t.name: t for t in TOOLS}


def can_write(ctx) -> bool:
    return "write" in (getattr(ctx, "scopes", None) or ())


def available(ctx) -> list[Tool]:
    return [t for t in TOOLS if not t.write or can_write(ctx)]


# ------------------------------------------------------------------ JSON-RPC

def _pydantic_message(exc: ValidationError) -> str:
    parts = []
    for e in exc.errors()[:5]:
        where = ".".join(str(x) for x in e.get("loc", ()) if x != "__root__")
        parts.append(f"{where}: {e.get('msg')}" if where else str(e.get("msg")))
    return "; ".join(parts) or "Invalid input"


def _error(rid, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": rid, "error": {"code": code, "message": message}}


def _result(rid, result: dict) -> dict:
    return {"jsonrpc": "2.0", "id": rid, "result": result}


def _tool_result(data: Any, is_error: bool = False) -> dict:
    import json

    if is_error:
        return {"content": [{"type": "text", "text": str(data)}], "isError": True}
    payload = jsonable_encoder(data)
    return {"content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False, default=str)}],
            "structuredContent": payload, "isError": False}


def _changed_record(args: dict, data: Any) -> tuple[str | None, str | None]:
    """The record a write tool changed, for the audit log: from the result, else from the arguments."""
    if isinstance(data, dict):
        for kind in ("deal", "contact", "task", "note"):
            obj = data.get(kind)
            if isinstance(obj, dict) and obj.get("id"):
                return kind, str(obj["id"])
    for kind in ("deal", "contact", "task"):
        if args.get(f"{kind}_id"):
            return kind, str(args[f"{kind}_id"])[:36]
    return None, None


def _audit_change(db: Session, ctx, tool: Tool, args: dict, data: Any) -> None:
    """Every change made through the connector is in the audit log as "via Claude" (or via the API key), so the team
    can tell it apart from changes made in the app. Field values are not copied into the log."""
    via = getattr(ctx, "client_name", None) or getattr(ctx.user, "full_name", None) or "an API key"
    kind, rid = _changed_record(args, data)
    audit_service.record(db, "connector.change", actor_user_id=getattr(ctx.user, "id", None),
                         organization_id=ctx.organization_id, application_id=ctx.application_id,
                         target_type=kind, target_id=rid, summary=f"{tool.title} via {via}"[:255],
                         meta={"tool": tool.name, "via": via, "grant_id": getattr(ctx, "grant_id", None),
                               "api_key_id": getattr(ctx, "api_key_id", None), "fields": sorted(args)[:30]})


def call_tool(db: Session, ctx, name: str, args: dict) -> dict:
    tool = _BY_NAME.get(name)
    if tool is None or (tool.write and not can_write(ctx)):
        msg = (f"{name} needs a connection that allows changes. Reconnect Lead Orbit in Claude with \"Allow "
               "changes\" turned on.") if tool is not None else f"Unknown tool: {name}"
        return _tool_result(msg, is_error=True)
    try:
        data = tool.run(db, ctx, args)
        if tool.write:
            _audit_change(db, ctx, tool, args, data)
        # Reads commit too: a new workspace's first read creates its default pipeline, whose ids Claude then uses.
        db.commit()
        return _tool_result(data)
    except ToolInputError as exc:
        db.rollback()
        return _tool_result(str(exc), is_error=True)
    except AppError as exc:
        db.rollback()
        return _tool_result(exc.message, is_error=True)
    except ValidationError as exc:
        db.rollback()
        return _tool_result(_pydantic_message(exc), is_error=True)


def handle(db: Session, ctx, msg: Any) -> dict | None:
    """One JSON-RPC message. Returns the response, or None for a notification (or a response from the client)."""
    if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0":
        return _error(msg.get("id") if isinstance(msg, dict) else None, -32600, "Invalid JSON-RPC request")
    method, rid = msg.get("method"), msg.get("id")
    if not isinstance(method, str):
        return None if "result" in msg or "error" in msg else _error(rid, -32600, "Missing method")
    if "id" not in msg:  # notifications (initialized, cancelled, ...) need no answer
        return None
    params = msg.get("params") or {}
    if not isinstance(params, dict):
        return _error(rid, -32602, "params must be an object")
    if method == "initialize":
        asked = params.get("protocolVersion")
        return _result(rid, {"protocolVersion": asked if asked in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[1],
                             "capabilities": {"tools": {"listChanged": False}},
                             "serverInfo": server_info(), "instructions": INSTRUCTIONS})
    if method == "ping":
        return _result(rid, {})
    if method == "tools/list":
        return _result(rid, {"tools": [t.describe() for t in available(ctx)]})
    if method == "tools/call":
        name, args = params.get("name"), params.get("arguments") or {}
        if not isinstance(name, str) or not isinstance(args, dict):
            return _error(rid, -32602, "tools/call needs a tool name and an arguments object")
        return _result(rid, call_tool(db, ctx, name, args))
    if method in ("resources/list", "resources/templates/list"):
        return _result(rid, {"resources" if method == "resources/list" else "resourceTemplates": []})
    if method == "prompts/list":
        return _result(rid, {"prompts": []})
    return _error(rid, -32601, f"Method not found: {method}")
