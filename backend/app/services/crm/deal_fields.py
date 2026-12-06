"""Custom fields on deals: per-application definitions (text, number, date, yes/no, select) whose values live in
crm_deals.attributes under the field's key. Values for defined keys are validated and normalised the same way as
contact custom fields; keys without a definition are kept as they are (API clients may store their own)."""
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import Conflict, NotFound, ValidationFailed
from app.core.permissions import Perm
from app.models import DealFieldDefinition
from app.schemas.audience import AttributeCreate, AttributeUpdate
from app.services.audience.normalize import coerce_attribute
from app.services.crm.common import audit
from app.utils.contact_normalize import InvalidValue

MAX_FIELDS = 50
# Deal columns a custom field must not shadow.
RESERVED_KEYS = frozenset({"id", "title", "amount", "currency", "probability", "expected_close_date", "status",
                           "stage", "stage_id", "pipeline", "pipeline_id", "owner", "owner_id", "contact",
                           "contact_id", "company", "company_id", "source", "created_at", "updated_at",
                           "closed_at", "lost_reason", "lost_note"})


def list_fields(db: Session, ctx) -> list[DealFieldDefinition]:
    ctx.require(Perm.CRM_READ)
    return list(db.scalars(select(DealFieldDefinition).where(
        DealFieldDefinition.application_id == ctx.application_id).order_by(
        DealFieldDefinition.position, DealFieldDefinition.created_at)))


def _field(db: Session, ctx, field_id: str) -> DealFieldDefinition:
    d = db.scalar(select(DealFieldDefinition).where(DealFieldDefinition.id == field_id,
                                                    DealFieldDefinition.application_id == ctx.application_id))
    if d is None:
        raise NotFound("Deal field not found")
    return d


def create_field(db: Session, ctx, data: AttributeCreate) -> DealFieldDefinition:
    ctx.require(Perm.CRM_MANAGE)
    if data.key in RESERVED_KEYS:
        raise ValidationFailed(f"'{data.key}' is a built-in deal field", code="RESERVED_KEY")
    if data.data_type == "select" and not data.options:
        raise ValidationFailed("Add at least one option for a select field")
    if db.scalar(select(DealFieldDefinition.id).where(DealFieldDefinition.application_id == ctx.application_id,
                                                      DealFieldDefinition.key == data.key)):
        raise Conflict("A deal field with this key already exists", code="DUPLICATE_KEY")
    count = db.scalar(select(func.count()).select_from(DealFieldDefinition).where(
        DealFieldDefinition.application_id == ctx.application_id)) or 0
    if count >= MAX_FIELDS:
        raise ValidationFailed(f"An application can have at most {MAX_FIELDS} deal fields", code="TOO_MANY_FIELDS")
    d = DealFieldDefinition(organization_id=ctx.organization_id, application_id=ctx.application_id, key=data.key,
                            label=data.label.strip(), data_type=data.data_type, options=data.options,
                            description=data.description, position=count)
    db.add(d)
    db.flush()
    audit(db, ctx, "crm_deal_field.created", "crm_deal_field", d.id, f"Added deal field {d.label}")
    return d


def update_field(db: Session, ctx, field_id: str, data: AttributeUpdate) -> DealFieldDefinition:
    ctx.require(Perm.CRM_MANAGE)
    d = _field(db, ctx, field_id)
    if data.label is not None:
        d.label = data.label.strip()
    if data.options is not None:
        if d.data_type != "select":
            raise ValidationFailed("Only select fields have options")
        opts = list(dict.fromkeys(o.strip() for o in data.options if o.strip()))
        if not opts:
            raise ValidationFailed("Add at least one option for a select field")
        d.options = opts
    if "description" in data.model_fields_set:
        d.description = data.description
    audit(db, ctx, "crm_deal_field.updated", "crm_deal_field", d.id, f"Updated deal field {d.label}")
    return d


def delete_field(db: Session, ctx, field_id: str) -> None:
    """Removes the definition only; values already stored on deals are kept (re-adding the key shows them)."""
    ctx.require(Perm.CRM_MANAGE)
    d = _field(db, ctx, field_id)
    audit(db, ctx, "crm_deal_field.deleted", "crm_deal_field", d.id, f"Deleted deal field {d.label}")
    db.delete(d)


def clean_values(db: Session, ctx, values: dict[str, Any] | None, current: dict | None = None) -> dict:
    """Merge `values` into `current`, validating keys that have a definition. A null or empty value removes the
    key."""
    out = dict(current or {})
    if not values:
        return out
    defs = {d.key: d for d in db.scalars(select(DealFieldDefinition).where(
        DealFieldDefinition.application_id == ctx.application_id))}
    country = getattr(ctx.application, "default_country", None)
    for k, v in values.items():
        k = str(k)[:60]
        defn = defs.get(k)
        if defn is not None:
            try:
                v = coerce_attribute(defn, v, country)
            except InvalidValue as exc:
                raise ValidationFailed(str(exc), code="INVALID_FIELD_VALUE", details={"field": k}) from exc
        if v is None or (isinstance(v, str) and not v.strip()):
            out.pop(k, None)
        else:
            out[k] = v
    return out
