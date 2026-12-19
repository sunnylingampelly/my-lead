"""Client templates (docs/AGENCY_MODEL.md 6.2): save a workspace's setup, apply it to another workspace.

* **What is copied** is configuration only, table by table (SPEC, in dependency order): tags, contact and deal
  fields, lost reasons, pipelines and stages, scoring and assignment rules, CRM and quote settings, segments,
  chatbots with their typed knowledge and canned replies, lead forms, email templates and campaign drafts, booking
  pages, AI calling agents, workflows, AI Team agents, lead sources and shared saved views.
* **Never copied**: contacts, companies, deals, conversations, messages, files of contacts, connected accounts,
  senders, phone numbers, keys and tokens, and the source client's own details (business name, UPI ID, website,
  transfer number...). Columns that look like secrets are dropped whatever the table.
* **References** are rewritten. Each row keeps its source id in the payload; applying gives every row a new id and
  rewrites foreign keys and every id found inside JSON (workflow graphs, form logic, segment rules...). When the
  template is saved, an id inside JSON that points at something not copied (a sender, a calendar, another
  workspace) is removed, except ids of the organization's own people; so a template never points into another
  client's workspace.
* **Applying** runs in one transaction, checks the plan limits for everything it adds first, and leaves anything
  that could reach people switched off: forms and chatbots as drafts, workflows inactive (Activate runs the full
  checks), booking pages, lead sources and AI agents off. It returns what still needs doing, with links.
* Same-named tags, fields, lost reasons, canned replies and segments already in the workspace are reused, not
  duplicated. A pipeline with the same name and no deals is replaced in place (a new workspace's default one).
"""
import copy
import json
import re
import secrets
from collections.abc import Callable
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import JSON, Table, and_, delete, func, insert, select, update
from sqlalchemy.orm import Session

from app.core.errors import NotFound, ValidationFailed
from app.core.permissions import Perm
from app.models import Application, OrganizationMember
from app.models.agency import AppTemplate
from app.models.base import Base, JSONText, UTCDateTime, new_uuid
from app.services import audit_service
from app.services.billing import plans
from app.utils.time import utcnow

SCHEMA_VERSION = 1
MAX_BYTES = 2 * 1024 * 1024
UUID_RE = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b")
SECRET_COLUMN = re.compile(r"(token|secret|password|encrypted|api_key|verify_key|_hint$)")
OWNED_BY_TARGET = {"organization_id", "application_id"}


def _forms_id(db: Session) -> str:
    from app.services.forms.service import _new_public_id

    return _new_public_id(db)


def _booking_id(db: Session) -> str:
    from app.services.booking.service import _new_public_id

    return _new_public_id(db)


def _booking_slug(db: Session, row: dict) -> str:
    from app.services.booking.service import _free_slug, _slugify

    return _free_slug(db, _slugify(row.get("name") or "booking"))


def _source_key(db: Session) -> str:
    from app.services.lead_sources.service import _new_key

    return _new_key(db)


def _bot_key(db: Session) -> str:
    return secrets.token_urlsafe(18)[:24]


# Each entry: table, label (for the summary), optional row filter, columns to drop (default or None), constant
# values on apply, columns given the person applying, new unique values, the per-app unique column to merge on,
# whether the table has one row per application, and the plan limit it counts toward.
SPEC: list[dict[str, Any]] = [
    {"table": "tags", "label": "Tags", "merge_on": "name"},
    {"table": "contact_custom_attributes", "label": "Contact fields", "merge_on": "key", "limit": "contact_fields"},
    {"table": "crm_deal_fields", "label": "Deal fields", "merge_on": "key"},
    {"table": "crm_lost_reasons", "label": "Lost reasons", "merge_on": "name"},
    {"table": "crm_pipelines", "label": "Pipelines", "limit": "pipelines"},
    {"table": "crm_pipeline_stages", "label": "Pipeline stages"},
    {"table": "crm_scoring_rules", "label": "Lead scoring rules"},
    {"table": "crm_assignment_rules", "label": "Assignment rules", "set": {"next_index": 0, "assigned_count": 0}},
    {"table": "crm_settings", "label": "CRM settings", "singleton": True},
    {"table": "crm_quote_settings", "label": "Quote settings", "singleton": True, "set": {"next_number": 1},
     # The source client's own business and payment details stay with that client.
     "drop": {"business_name", "address", "gstin", "email", "phone", "upi_id", "payee_name"}},
    {"table": "segments", "label": "Segments", "merge_on": "name", "user": {"created_by_id"},
     "drop": {"last_count"}},
    {"table": "chat_bots", "label": "Chatbots", "limit": "chatbots", "user": {"created_by_id"},
     "regen": {"public_key": _bot_key}, "set": {"status": "draft", "routing_cursor": 0, "knowledge_chars": 0,
                                                 "allowed_domains": []}},
    {"table": "chat_knowledge_sources", "label": "Chatbot knowledge", "limit": "knowledge_sources",
     "user": {"created_by_id"}, "where": lambda t: t.c.kind != "url",  # a website is the source client's own
     "set": {"status": "ready", "error": None}},
    {"table": "chat_canned_responses", "label": "Canned replies", "merge_on": "shortcut"},
    {"table": "lead_forms", "label": "Lead forms", "limit": "lead_forms", "user": {"created_by_id"},
     "regen": {"public_id": _forms_id}, "set": {"status": "draft", "published": None, "published_version": None}},
    {"table": "email_templates", "label": "Email templates", "user": {"created_by_id"}},
    {"table": "email_campaigns", "label": "Email campaign drafts", "user": {"created_by_id"},
     "where": lambda t: t.c.status == "draft",
     "drop": {"sender_id", "from_email", "reply_to", "provider", "error"},
     "set": {"recipient_count": 0, "excluded": [], "links": []}},
    {"table": "booking_pages", "label": "Booking pages", "limit": "booking_pages", "user": {"created_by_id"},
     "regen": {"public_id": _booking_id, "slug": _booking_slug},
     "drop": {"location_value", "price"}, "set": {"enabled": False, "host_ids": [], "rr_cursor": 0}},
    {"table": "voice_agents", "label": "AI calling agents", "limit": "voice_agents", "user": {"created_by_id"},
     "drop": {"transfer_number"}, "set": {"status": "draft", "version": 1}},
    {"table": "workflows", "label": "Workflows", "limit": "workflows", "user": {"created_by_id"},
     "where": lambda t: t.c.status != "archived",
     "set": {"status": "draft", "published_graph": {}, "node_campaigns": {}, "has_unpublished_changes": True}},
    {"table": "ai_agents", "label": "AI Team agents", "user": {"owner_id"},
     "set": {"enabled": False, "last_status": None}},
    {"table": "lead_sources", "label": "Lead sources", "limit": "lead_sources", "user": {"created_by_id", "owner_id"},
     "regen": {"public_key": _source_key},
     "set": {"enabled": False, "received_count": 0, "error_count": 0, "pull_enabled": False, "pull_status": None,
             "pull_error": None, "pull_auth_failures": 0}},
    {"table": "saved_views", "label": "Shared saved views", "user": {"user_id"}, "where": lambda t: t.c.shared.is_(True)},
]
SPEC_BY_TABLE = {s["table"]: s for s in SPEC}

# What still needs doing after applying, by table: (label, link below /apps/{id}).
TODO = {
    "lead_forms": ("Review and publish the lead forms", "/forms"),
    "chat_bots": ("Add the chatbot to the client's website and turn it on", "/chat/bots"),
    "booking_pages": ("Choose hosts for the booking pages, connect a calendar and turn them on", "/bookings"),
    "voice_agents": ("Check the AI calling agents and give them a phone number", "/voice/agents"),
    "workflows": ("Activate the workflows (Activate runs every check first)", "/automation"),
    "email_campaigns": ("Verify a sender and finish the email campaign drafts", "/email/campaigns"),
    "lead_sources": ("Connect and turn on the lead sources", "/lead-sources"),
    "ai_agents": ("Turn on the AI Team agents you want", "/ai/agents"),
    "crm_quote_settings": ("Add the client's business details and UPI ID to quote settings", "/settings/quotes"),
}


def _table(name: str) -> Table:
    return Base.metadata.tables[name]


def _is_json(col) -> bool:
    return isinstance(col.type, JSON | JSONText)


def _plain(value: Any) -> Any:
    """A column value as JSON."""
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, bytes):
        return None
    return value


def _walk(value: Any, fn: Callable[[str], str | None]) -> Any:
    """Apply fn to every string in a JSON value. fn returns the new string, or None to remove it."""
    if isinstance(value, dict):
        return {k: _walk(v, fn) for k, v in value.items()}
    if isinstance(value, list):
        out = [_walk(v, fn) for v in value]
        return [v for v, old in zip(out, value, strict=True) if not (v is None and isinstance(old, str))]
    if isinstance(value, str):
        return fn(value)
    return value


def _require(db: Session, ctx) -> None:
    ctx.require(Perm.AGENCY_MANAGE)
    plans.require_feature(db, ctx.organization_id, "agency")


def _app(db: Session, ctx, application_id: str) -> Application:
    app = db.get(Application, application_id)
    if app is None or app.organization_id != ctx.organization_id or app.deleted_at is not None:
        raise NotFound("Workspace not found")
    return app


# ------------------------------------------------------------------ saving


def build_payload(db: Session, organization_id: str, application_id: str) -> dict:
    """Read a workspace's setup into a template payload (cleaned: see the module notes)."""
    rows_by_table: dict[str, list[dict]] = {}
    for spec in SPEC:
        t = _table(spec["table"])
        q = select(t).where(t.c.application_id == application_id)
        if "where" in spec:
            q = q.where(spec["where"](t))
        rows_by_table[spec["table"]] = [dict(r._mapping) for r in db.execute(q)]

    copied = {str(r["id"]) for rows in rows_by_table.values() for r in rows if "id" in r}
    people = set(db.scalars(select(OrganizationMember.user_id).where(
        OrganizationMember.organization_id == organization_id)))

    def keep_known(s: str) -> str | None:
        # An id that is neither copied nor one of the organization's people points at something this template
        # doesn't carry (a sender, a calendar, another workspace): drop it rather than carry it to a new client.
        if UUID_RE.fullmatch(s):
            return s if s in copied or s in people else None
        return UUID_RE.sub(lambda m: m.group(0) if m.group(0) in copied or m.group(0) in people else "", s)

    tables: dict[str, list[dict]] = {}
    for spec in SPEC:
        t = _table(spec["table"])
        drop = set(spec.get("drop", ())) | {c.name for c in t.c if SECRET_COLUMN.search(c.name)}
        out = []
        for row in rows_by_table[spec["table"]]:
            clean: dict[str, Any] = {}
            for col in t.c:
                name = col.name
                if name in OWNED_BY_TARGET or name in drop or isinstance(col.type, UTCDateTime):
                    continue
                value = row.get(name)
                if _is_json(col) and value is not None:
                    value = _walk(value, keep_known)
                clean[name] = _plain(value)
            out.append(clean)
        tables[spec["table"]] = out
    return {"schema_version": SCHEMA_VERSION, "tables": tables}


def _summary(payload: dict) -> dict:
    return {SPEC_BY_TABLE[k]["label"]: len(v) for k, v in payload["tables"].items() if v and k in SPEC_BY_TABLE}


def _out(t: AppTemplate) -> dict:
    return {"id": t.id, "name": t.name, "description": t.description, "summary": t.summary,
            "source_application_id": t.source_application_id, "size_bytes": t.size_bytes,
            "created_at": t.created_at.isoformat()}


def list_templates(db: Session, ctx) -> list[dict]:
    ctx.require(Perm.AGENCY_READ)
    rows = db.scalars(select(AppTemplate).where(AppTemplate.organization_id == ctx.organization_id)
                      .order_by(AppTemplate.created_at.desc()))
    return [_out(t) for t in rows]


def save_template(db: Session, ctx, application_id: str, name: str, description: str | None = None) -> dict:
    _require(db, ctx)
    app = _app(db, ctx, application_id)
    payload = build_payload(db, ctx.organization_id, app.id)
    size = len(json.dumps(payload, separators=(",", ":")))
    if size > MAX_BYTES:
        raise ValidationFailed("This workspace's setup is too large for a template (over 2 MB). Remove old drafts or "
                               "large email designs and try again.", code="TEMPLATE_TOO_LARGE")
    t = AppTemplate(organization_id=ctx.organization_id, name=name.strip()[:120],
                    description=(description or "").strip()[:500] or None, source_application_id=app.id,
                    schema_version=SCHEMA_VERSION, payload=payload, summary=_summary(payload), size_bytes=size,
                    created_by_id=ctx.user.id)
    db.add(t)
    db.flush()
    audit_service.record(db, "agency.template_saved", actor_user_id=ctx.user.id, organization_id=ctx.organization_id,
                         application_id=app.id, target_type="app_template", target_id=t.id,
                         summary=f"Saved template {t.name} from {app.name}", meta={"summary": t.summary})
    return _out(t)


def _get(db: Session, ctx, template_id: str) -> AppTemplate:
    t = db.get(AppTemplate, template_id)
    if t is None or t.organization_id != ctx.organization_id:
        raise NotFound("Template not found")
    return t


def rename_template(db: Session, ctx, template_id: str, name: str, description: str | None) -> dict:
    _require(db, ctx)
    t = _get(db, ctx, template_id)
    t.name, t.description = name.strip()[:120], (description or "").strip()[:500] or None
    return _out(t)


def delete_template(db: Session, ctx, template_id: str) -> None:
    _require(db, ctx)
    t = _get(db, ctx, template_id)
    audit_service.record(db, "agency.template_deleted", actor_user_id=ctx.user.id,
                         organization_id=ctx.organization_id, target_type="app_template", target_id=t.id,
                         summary=f"Deleted template {t.name}")
    db.delete(t)


# ------------------------------------------------------------------ applying


def _check_limits(db: Session, organization_id: str, application_id: str, tables: dict[str, list[dict]]) -> None:
    for spec in SPEC:
        key, adding = spec.get("limit"), len(tables.get(spec["table"]) or ())
        if not key or not adding:
            continue
        if key == "pipelines":  # counted per workspace
            t = _table("crm_pipelines")
            used = db.scalar(select(func.count()).select_from(t).where(t.c.application_id == application_id)) or 0
        else:
            used = plans.count_usage(db, organization_id, key)
        plans.check_limit(db, organization_id, key, used + adding - 1)


def apply_template(db: Session, ctx, template_id: str, application_id: str) -> dict:
    """Apply a saved template to a workspace of this organization. Returns what was added and what to do next."""
    _require(db, ctx)
    tpl = _get(db, ctx, template_id)
    app = _app(db, ctx, application_id)
    result = apply_payload(db, ctx, tpl.payload, app)
    audit_service.record(db, "agency.template_applied", actor_user_id=ctx.user.id,
                         organization_id=ctx.organization_id, application_id=app.id, target_type="app_template",
                         target_id=tpl.id, summary=f"Applied template {tpl.name} to {app.name}",
                         meta={"added": result["added"]})
    return {"template": tpl.name, **result}


def apply_payload(db: Session, ctx, payload: dict, app: Application) -> dict:
    if (payload or {}).get("schema_version") != SCHEMA_VERSION:
        raise ValidationFailed("This template was saved by an older version and can't be applied. Save it again.",
                               code="TEMPLATE_VERSION")
    # A copy: rows get working marks below, and the stored template must stay as it is.
    tables: dict[str, list[dict]] = {k: copy.deepcopy(v) for k, v in payload["tables"].items()
                                     if k in SPEC_BY_TABLE}
    org_id, app_id, now = ctx.organization_id, app.id, utcnow()
    _check_limits(db, org_id, app_id, tables)

    ids: dict[str, str] = {"__app__": app_id}  # source id -> new id
    tokens: dict[str, str] = {}   # source public key / slug -> new one (for links inside text)
    added: dict[str, int] = {}
    pipelines_replaced: set[str] = set()

    # 1. New ids for every row first, so references can point forward and backward.
    for spec in SPEC:
        t = _table(spec["table"])
        merge_on = spec.get("merge_on")
        existing = {}
        if merge_on:
            existing = dict(db.execute(select(t.c[merge_on], t.c.id).where(t.c.application_id == app_id)).all())
        for row in tables.get(spec["table"], ()):
            if "id" not in row:
                continue
            if merge_on and row.get(merge_on) in existing:
                ids[row["id"]] = existing[row[merge_on]]
                row["_merged"] = True
            elif spec["table"] == "crm_pipelines":
                ids[row["id"]] = _pipeline_target(db, app_id, row, pipelines_replaced)
            else:
                ids[row["id"]] = new_uuid()

    def remap(s: str) -> str | None:
        if UUID_RE.fullmatch(s):
            return ids.get(s, s)
        return UUID_RE.sub(lambda m: ids.get(m.group(0), m.group(0)), s)

    # 2. Insert table by table, in dependency order.
    for spec in SPEC:
        name = spec["table"]
        t = _table(name)
        rows = tables.get(name) or []
        n = 0
        for row in rows:
            if row.get("_merged"):
                continue
            values = _row_values(db, ctx, spec, t, row, ids, remap, now)
            if values is None:
                continue
            for col, gen in (spec.get("regen") or {}).items():
                old = row.get(col)
                values[col] = gen(db, row) if gen is _booking_slug else gen(db)
                if old:
                    tokens[str(old)] = values[col]
            if spec.get("singleton"):
                if db.scalar(select(t.c.application_id).where(t.c.application_id == app_id)) is not None:
                    values.pop("application_id", None)
                    db.execute(update(t).where(t.c.application_id == app_id).values(**values))
                else:
                    db.execute(insert(t).values(**values))
            elif name == "crm_pipelines" and values["id"] in pipelines_replaced:
                values.pop("is_default", None)
                db.execute(update(t).where(t.c.id == values["id"]).values(
                    **{k: v for k, v in values.items() if k not in ("id", "created_at")}))
            else:
                if name == "crm_pipelines" and values.get("is_default") and _has_default_pipeline(db, app_id):
                    values["is_default"] = False
                db.execute(insert(t).values(**values))
            n += 1
        if n:
            added[spec["label"]] = n
    db.flush()

    _replace_tokens(db, app_id, tokens)
    _after_apply(db, app_id, tables, ids)
    todo = [{"label": label, "link": f"/apps/{app_id}{path}"} for table, (label, path) in TODO.items()
            if any(not r.get("_merged") for r in tables.get(table) or ())]
    return {"application_id": app_id, "added": added, "todo": todo}


def _row_values(db: Session, ctx, spec: dict, t: Table, row: dict, ids: dict[str, str],
                remap: Callable[[str], str | None], now: datetime) -> dict | None:
    values: dict[str, Any] = {}
    for col in t.c:
        name = col.name
        if name == "organization_id":
            values[name] = ctx.organization_id
            continue
        if name == "application_id":
            values[name] = ids["__app__"]
            continue
        if isinstance(col.type, UTCDateTime):
            if not col.nullable:
                values[name] = now
            continue
        if name not in row:
            continue
        value = row[name]
        if name == "id":
            values[name] = ids[value]
            continue
        if name in spec.get("user", ()):
            values[name] = ctx.user.id
            continue
        fk_tables = {fk.column.table.name for fk in col.foreign_keys}
        if fk_tables & set(SPEC_BY_TABLE):
            new = ids.get(value) if value else None
            if new is None and not col.nullable:
                return None  # its parent wasn't copied
            values[name] = new
            continue
        if _is_json(col) and value is not None:
            value = _walk(value, remap)
        values[name] = value
    values.update(spec.get("set") or {})
    return values


def _has_default_pipeline(db: Session, application_id: str) -> bool:
    t = _table("crm_pipelines")
    return db.scalar(select(t.c.id).where(t.c.application_id == application_id, t.c.is_default.is_(True))
                     .limit(1)) is not None


def _pipeline_target(db: Session, application_id: str, row: dict, replaced: set[str]) -> str:
    """The id a template pipeline gets: an existing same-named pipeline with no deals is reused (its stages are
    replaced by the template's); otherwise a new pipeline, renamed if the name is taken."""
    t, stages, deals = _table("crm_pipelines"), _table("crm_pipeline_stages"), _table("crm_deals")
    same = db.scalar(select(t.c.id).where(t.c.application_id == application_id, t.c.name == row.get("name")))
    if same is not None:
        if db.scalar(select(deals.c.id).where(deals.c.pipeline_id == same).limit(1)) is None:
            db.execute(delete(stages).where(stages.c.pipeline_id == same))
            replaced.add(same)
            return same
        row["name"] = f"{row.get('name')} (template)"[:120]
    return new_uuid()


def _replace_tokens(db: Session, application_id: str, tokens: dict[str, str]) -> None:
    """Point links inside copied text (e.g. an email linking to a copied form) at the new public ids."""
    tokens = {k: v for k, v in tokens.items() if len(k) >= 8}
    if not tokens:
        return
    pattern = re.compile("|".join(re.escape(k) for k in sorted(tokens, key=len, reverse=True)))
    for table, cols in (("email_templates", ("html", "text", "design")), ("email_campaigns", ("html", "text", "design")),
                        ("workflows", ("graph",)), ("chat_bots", ("instructions", "welcome_message"))):
        t = _table(table)
        for row in db.execute(select(t.c.id, *[t.c[c] for c in cols]).where(t.c.application_id == application_id)):
            changes = {}
            for c in cols:
                v = row._mapping[c]
                if v is None:
                    continue
                if isinstance(v, str):
                    new = pattern.sub(lambda m: tokens[m.group(0)], v)
                else:
                    new = _walk(v, lambda s: pattern.sub(lambda m: tokens[m.group(0)], s))
                if new != v:
                    changes[c] = new
            if changes:
                db.execute(update(t).where(t.c.id == row.id).values(**changes))


def _after_apply(db: Session, application_id: str, tables: dict[str, list[dict]], ids: dict[str, str]) -> None:
    """Rebuild what is derived from copied rows: chatbot knowledge search chunks and totals."""
    from app.models.chat import ChatBot, ChatKnowledgeSource
    from app.services.chat import knowledge

    source_ids = [ids[r["id"]] for r in tables.get("chat_knowledge_sources") or () if r.get("id") in ids]
    for s in db.scalars(select(ChatKnowledgeSource).where(ChatKnowledgeSource.id.in_(source_ids))) if source_ids else ():
        knowledge.rechunk(db, s)
    bot_ids = [ids[r["id"]] for r in tables.get("chat_bots") or () if r.get("id") in ids]
    for bot in db.scalars(select(ChatBot).where(and_(ChatBot.id.in_(bot_ids)))) if bot_ids else ():
        knowledge.refresh_totals(db, bot)
    db.flush()
