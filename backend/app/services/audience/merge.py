"""Duplicate contacts: find them and merge them into one.

A merge keeps one contact (the primary) and folds one or more duplicates into it, in one transaction:

* every row in any table that points at a duplicate is re-pointed to the primary. The referencing columns
  are discovered from the SQLAlchemy metadata (foreign keys to contacts.id, plus plain `contact_id` columns
  kept without a foreign key, such as event logs), so tables added later are covered without changes here;
* when re-pointing would break a unique key (the primary is already in that list, has that tag, was already
  sent that campaign...), the duplicate's row is detached instead: deleted when the column is part of the
  row's identity (memberships), or set to NULL when the column is optional (the history row is kept);
* field values come from the contact chosen per field (default: the primary's value when it has one,
  otherwise the first duplicate that does); custom attributes and tags are combined;
* consent errs on the safe side: an opt-out or unsubscribe on any of the contacts carries over, and
  consent is only kept when the chosen address had it;
* the duplicates are deleted and the merge is written to the timeline and the audit log.
"""
from collections import defaultdict
from functools import lru_cache

from sqlalchemy import (
    Column,
    PrimaryKeyConstraint,
    Table,
    UniqueConstraint,
    delete,
    exists,
    false,
    func,
    select,
    update,
)
from sqlalchemy.orm import Session

from app.core.errors import NotFound, ValidationFailed
from app.core.permissions import Perm
from app.models import Base, Contact
from app.services import audit_service
from app.services.audience import consent as consent_svc
from app.services.audience.normalize import check_identity, identity_keys
from app.services.tenancy import AppContext
from app.services.visibility import require_all_records
from app.utils.contact_normalize import InvalidValue, format_phone

MAX_DUPLICATES = 10
MAX_GROUPS = 200

# Fields that can be chosen per merge. "email" and "phone" carry their derived columns with them.
FIELD_GROUPS: dict[str, tuple[str, ...]] = {
    "first_name": ("first_name",),
    "last_name": ("last_name",),
    "email": ("email", "email_hash"),
    "phone": ("phone", "phone_hash", "phone_country", "phone_type"),
    "company": ("company", "company_id"),
    "city": ("city",),
    "state": ("state",),
    "country": ("country",),
    "postal_code": ("postal_code",),
    "timezone": ("timezone",),
    "source": ("source",),
    "owner_id": ("owner_id",),
    "lifecycle_stage": ("lifecycle_stage",),
}
# Most restrictive first.
STATUS_RANK = {"blocked": 3, "unsubscribed": 2, "bounced": 1, "active": 0}


# ------------------------------------------------------------------ references to contacts

@lru_cache(maxsize=1)
def contact_references() -> tuple[tuple[Table, Column], ...]:
    """Every (table, column) that holds a contact id."""
    refs = []
    for table in Base.metadata.sorted_tables:
        if table.name == Contact.__tablename__:
            continue
        for col in table.columns:
            fk_to_contacts = any(fk.column.table.name == Contact.__tablename__ for fk in col.foreign_keys)
            soft = col.name == "contact_id" and not col.foreign_keys
            if fk_to_contacts or soft:
                refs.append((table, col))
    return tuple(refs)


def _unique_sets(table: Table, col: Column) -> list[list[str]]:
    sets = []
    for cons in table.constraints:
        if isinstance(cons, UniqueConstraint | PrimaryKeyConstraint) and col.name in cons.columns.keys():
            sets.append(list(cons.columns.keys()))
    for ix in table.indexes:
        if ix.unique and col.name in [c.name for c in ix.columns]:
            sets.append([c.name for c in ix.columns])
    return sets


def _repoint(db: Session, table: Table, col: Column, dup_id: str, primary_id: str) -> dict:
    """Move one table's rows from the duplicate to the primary. Returns counts."""
    pk = list(table.primary_key.columns)
    detached = 0
    for cols in _unique_sets(table, col):
        other = [c for c in cols if c != col.name]
        p = table.alias("p")
        clash = select(1).select_from(p).where(p.c[col.name] == primary_id,
                                                *[p.c[o] == table.c[o] for o in other])
        rows = db.execute(select(*pk).where(col == dup_id, exists(clash))).all()
        for row in rows:
            where = [c == v for c, v in zip(pk, row, strict=True)]
            if col.nullable and not col.primary_key:
                db.execute(update(table).where(*where).values({col.name: None}))
            else:
                db.execute(delete(table).where(*where))
            detached += 1
    moved = db.execute(update(table).where(col == dup_id).values({col.name: primary_id})).rowcount or 0
    return {"moved": moved, "detached": detached}


# ------------------------------------------------------------------ finding duplicates

def _norm_name(v: str | None) -> str:
    return " ".join((v or "").lower().split())


def find_duplicates(db: Session, ctx: AppContext, contact_id: str | None = None) -> dict:
    """Groups of contacts that look like the same person: same email (any case), same phone number,
    or the same full name at the same company. With contact_id, only the group of that contact."""
    ctx.require(Perm.AUDIENCE_READ)
    require_all_records(ctx, "find or merge duplicate contacts")
    app_id = ctx.application_id
    base = Contact.application_id == app_id
    target = None
    if contact_id:
        target = db.scalar(select(Contact).where(base, Contact.id == contact_id))
        if target is None:
            raise NotFound("Contact not found")

    pairs: list[tuple[str, list[str]]] = []  # (reason, ids)
    email_l = func.lower(func.trim(Contact.email))
    q = select(email_l, func.group_concat(Contact.id)).where(base, Contact.email.is_not(None), Contact.email != "")
    if target is not None:
        q = q.where(email_l == (target.email or "").strip().lower()) if target.email else q.where(false())
    for _, ids in db.execute(q.group_by(email_l).having(func.count() > 1).limit(2000)).all():
        pairs.append(("email", ids.split(",")))

    q = select(Contact.phone, func.group_concat(Contact.id)).where(base, Contact.phone.is_not(None),
                                                                   Contact.phone != "")
    if target is not None:
        q = q.where(Contact.phone == target.phone) if target.phone else q.where(false())
    for _, ids in db.execute(q.group_by(Contact.phone).having(func.count() > 1).limit(2000)).all():
        pairs.append(("phone", ids.split(",")))

    fn, ln, co = (func.lower(func.trim(Contact.first_name)), func.lower(func.trim(func.coalesce(Contact.last_name, ""))),
                  func.lower(func.trim(Contact.company)))
    q = select(fn, ln, co, func.group_concat(Contact.id)).where(
        base, Contact.first_name.is_not(None), Contact.first_name != "", Contact.company.is_not(None),
        Contact.company != "")
    if target is not None:
        if target.first_name and target.company:
            q = q.where(fn == _norm_name(target.first_name), ln == _norm_name(target.last_name),
                        co == _norm_name(target.company))
        else:
            q = q.where(false())
    for *_, ids in db.execute(q.group_by(fn, ln, co).having(func.count() > 1).limit(2000)).all():
        pairs.append(("name_company", ids.split(",")))

    # Union-find so a contact appears in one group whatever the number of reasons.
    parent: dict[str, str] = {}

    def find(x: str) -> str:
        while parent.setdefault(x, x) != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for _, ids in pairs:
        for other in ids[1:]:
            parent[find(other)] = find(ids[0])
    groups: dict[str, set[str]] = defaultdict(set)
    reasons: dict[str, set[str]] = defaultdict(set)
    for reason, ids in pairs:
        root = find(ids[0])
        groups[root].update(ids)
        reasons[root].add(reason)
    ordered = sorted(groups, key=lambda r: (-len(groups[r]), min(groups[r])))
    total = len(ordered)
    ordered = ordered[:MAX_GROUPS]
    all_ids = {i for r in ordered for i in groups[r]}
    contacts = {c.id: c for c in db.scalars(select(Contact).where(base, Contact.id.in_(all_ids)))} if all_ids else {}
    out = []
    for root in ordered:
        members = sorted((contacts[i] for i in groups[root] if i in contacts), key=lambda c: c.created_at)
        if len(members) < 2:
            continue
        out.append({"key": root, "reasons": sorted(reasons[root]),
                    "contacts": [_summary(c, ctx) for c in members]})
    return {"total_groups": total, "groups": out}


def _summary(c: Contact, ctx: AppContext) -> dict:
    return {"id": c.id, "full_name": c.full_name, "email": c.email, "phone": c.phone,
            "phone_display": format_phone(c.phone, ctx.application.default_country), "company": c.company,
            "status": c.status, "lifecycle_stage": c.lifecycle_stage, "lead_score": c.lead_score or 0,
            "source": c.source, "created_at": c.created_at, "last_activity_at": c.last_activity_at}


# ------------------------------------------------------------------ merging

def _empty(v) -> bool:
    return v is None or (isinstance(v, str) and not v.strip())


def merge_contacts(db: Session, ctx: AppContext, primary_id: str, duplicate_ids: list[str],
                   fields: dict[str, str] | None = None) -> dict:
    ctx.require(Perm.AUDIENCE_WRITE)
    require_all_records(ctx, "find or merge duplicate contacts")
    dup_ids = list(dict.fromkeys(i for i in duplicate_ids if i))
    if not dup_ids:
        raise ValidationFailed("Choose at least one contact to merge", code="MERGE_NOTHING")
    if primary_id in dup_ids:
        raise ValidationFailed("A contact can't be merged into itself", code="MERGE_SELF")
    if len(dup_ids) > MAX_DUPLICATES:
        raise ValidationFailed(f"Merge up to {MAX_DUPLICATES} contacts at a time", code="MERGE_TOO_MANY")
    found = {c.id: c for c in db.scalars(select(Contact).where(
        Contact.application_id == ctx.application_id, Contact.id.in_([primary_id, *dup_ids])))}
    if primary_id not in found or any(i not in found for i in dup_ids):
        raise NotFound("Contact not found")
    primary = found[primary_id]
    dups = [found[i] for i in dup_ids]
    everyone = [primary, *dups]
    by_id = {c.id: c for c in everyone}

    # ---- choose values
    fields = dict(fields or {})
    for key, source_id in fields.items():
        if key not in FIELD_GROUPS and not key.startswith("attributes."):
            raise ValidationFailed(f"Unknown field: {key}", code="MERGE_FIELD")
        if source_id not in by_id:
            raise ValidationFailed("Each field must come from one of the contacts being merged", code="MERGE_FIELD")

    def source_for(key: str, getter) -> Contact:
        if key in fields:
            return by_id[fields[key]]
        return next((c for c in everyone if not _empty(getter(c))), primary)

    values: dict = {}
    chosen: dict[str, str] = {}
    for key, cols in FIELD_GROUPS.items():
        src = source_for(key, lambda c, k=cols[0]: getattr(c, k))
        chosen[key] = src.id
        for col in cols:
            values[col] = getattr(src, col)
    attr_keys = list(dict.fromkeys(k for c in everyone for k in (c.attributes or {})))
    attributes = {}
    for k in attr_keys:
        src = source_for(f"attributes.{k}", lambda c, k=k: (c.attributes or {}).get(k))
        v = (src.attributes or {}).get(k)
        if not _empty(v):
            attributes[k] = v

    from app.services.audience.contacts import identity_rule

    rule = identity_rule(db, ctx)
    try:
        check_identity(rule, values["email"], values["phone"])
    except InvalidValue as exc:
        raise ValidationFailed(str(exc), code="IDENTIFIER_REQUIRED") from exc

    # ---- consent: opt-outs carry over from any contact; consent only from the chosen address
    email_src, phone_src = by_id[chosen["email"]], by_id[chosen["phone"]]

    def earliest(attr: str):
        ts = [getattr(c, attr) for c in everyone if getattr(c, attr) is not None]
        return min(ts) if ts else None

    values["email_unsubscribed_at"] = earliest("email_unsubscribed_at")
    values["sms_unsubscribed_at"] = earliest("sms_unsubscribed_at")
    values["voice_unsubscribed_at"] = earliest("voice_unsubscribed_at")
    values["whatsapp_unsubscribed_at"] = earliest("whatsapp_unsubscribed_at")
    values["email_consent"] = bool(email_src.email_consent and values["email"]) and \
        values["email_unsubscribed_at"] is None
    values["sms_consent"] = bool(phone_src.sms_consent and values["phone"]) and values["sms_unsubscribed_at"] is None
    values["voice_consent"] = bool(phone_src.voice_consent and values["phone"]) and \
        values["voice_unsubscribed_at"] is None
    values["whatsapp_consent"] = bool(phone_src.whatsapp_consent and values["phone"]) and \
        values["whatsapp_unsubscribed_at"] is None
    values["status"] = max((c.status or "active" for c in everyone), key=lambda s: STATUS_RANK.get(s, 0))
    values["dncr_registered"] = any(bool(c.dncr_registered) for c in everyone)
    # ---- CRM numbers and dates
    values["fit_score"] = max(c.fit_score or 0 for c in everyone)
    values["engagement_score"] = max(c.engagement_score or 0 for c in everyone)
    values["lead_score"] = max(c.lead_score or 0 for c in everyone)
    values["created_at"] = min(c.created_at for c in everyone)
    values["last_activity_at"] = max((c.last_activity_at for c in everyone if c.last_activity_at), default=None)
    values["first_response_at"] = earliest("first_response_at")
    for attr in ("created_via_import_id", "created_by_id", "sla_due_at", "sla_breached_at"):
        values[attr] = next((getattr(c, attr) for c in everyone if getattr(c, attr) is not None), None)
    values["email_key"], values["phone_key"] = identity_keys(rule, values["email"], values["phone"])
    values["attributes"] = attributes

    snapshot = [{"id": c.id, "name": c.full_name, "email": c.email, "phone": c.phone} for c in dups]

    # ---- re-point every reference, one duplicate at a time (duplicates can clash with each other too)
    db.flush()
    counts: dict[str, int] = defaultdict(int)
    detached: dict[str, int] = defaultdict(int)
    for d in dups:
        for table, col in contact_references():
            r = _repoint(db, table, col, d.id, primary.id)
            if r["moved"]:
                counts[table.name] += r["moved"]
            if r["detached"]:
                detached[table.name] += r["detached"]

    # ---- delete the duplicates, then give the primary its merged values (frees the unique email/phone keys)
    for d in dups:
        db.expunge(d)
    db.execute(delete(Contact).where(Contact.application_id == ctx.application_id, Contact.id.in_(dup_ids)))
    db.expire(primary)
    for attr, v in values.items():
        setattr(primary, attr, v)
    db.flush()

    names = ", ".join(s["name"] or s["email"] or s["phone"] or s["id"][:8] for s in snapshot)
    consent_svc.record_activity(db, ctx, primary.id, "merged", f"Merged with {names}"[:255],
                                {"merged": snapshot, "fields": chosen, "moved": dict(counts),
                                 "detached": dict(detached)}, ctx.user.id)
    audit_service.record(db, "contacts.merged", actor_user_id=ctx.user.id, organization_id=ctx.organization_id,
                         application_id=ctx.application_id, target_type="contact", target_id=primary.id,
                         summary=f"Merged {len(dups)} contact(s) into one",
                         meta={"merged_ids": dup_ids, "moved": dict(counts), "detached": dict(detached)})
    return {"id": primary.id, "merged": len(dups), "moved": dict(counts), "detached": dict(detached)}
