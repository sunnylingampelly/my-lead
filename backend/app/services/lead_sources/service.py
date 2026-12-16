"""Lead sources: CRUD, plan limit, setup meta, the delivery log and "send a test lead"."""
import secrets

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.crypto import encrypt_str
from app.core.errors import NotFound, RateLimited, ValidationFailed
from app.core.permissions import Perm
from app.models import Contact, ContactAttributeDefinition, Tag
from app.models.lead_sources import LEAD_SOURCE_KINDS, LeadSource, LeadSourceDelivery
from app.schemas.lead_sources import (
    MAPPING_TARGETS,
    DeliveryOut,
    LeadSourceCreate,
    LeadSourceOut,
    LeadSourceUpdate,
    PullOut,
    PullRunOut,
    PullSettingsIn,
)
from app.services import audit_service
from app.services.billing import plans
from app.services.crm.common import contact_name, team
from app.services.forms.service import members_with
from app.services.lead_sources import indiamart, intake
from app.utils.time import as_utc, utcnow


def _count_sources(db: Session, organization_id: str) -> int:
    return db.scalar(select(func.count(LeadSource.id)).where(LeadSource.organization_id == organization_id)) or 0


plans.register_usage_counter("lead_sources", _count_sources)

KIND_NAMES = {"generic": "Website or other", "facebook": "Facebook & Instagram lead ads",
              "google_ads": "Google Ads lead form", "justdial": "JustDial",
              "indiamart": "IndiaMART", "99acres": "99acres", "magicbricks": "MagicBricks", "housing": "Housing.com",
              "zapier": "Zapier or Make"}


def webhook_url(public_key: str) -> str:
    return f"{settings.BACKEND_PUBLIC_URL.rstrip('/')}{settings.API_V1_PREFIX}/public/leads/{public_key}"


def _new_key(db: Session) -> str:
    while True:
        k = secrets.token_urlsafe(24)  # 32 characters, 192 bits
        if db.scalar(select(LeadSource.id).where(LeadSource.public_key == k)) is None:
            return k


def _audit(db: Session, ctx, action: str, s: LeadSource, summary: str, meta: dict | None = None) -> None:
    audit_service.record(db, action, actor_user_id=ctx.user.id if ctx.user else None,
                         organization_id=ctx.organization_id, application_id=ctx.application_id,
                         target_type="lead_source", target_id=s.id, summary=summary[:255], meta=meta or {})


def get_source(db: Session, ctx, source_id: str) -> LeadSource:
    s = db.get(LeadSource, source_id) if source_id else None
    if s is None or s.application_id != ctx.application_id:
        raise NotFound("Lead source not found")
    return s


def to_out(ctx, s: LeadSource) -> LeadSourceOut:
    secret = ctx.has(Perm.LEAD_SOURCES_WRITE)
    return LeadSourceOut(id=s.id, name=s.name, kind=s.kind, enabled=s.enabled,
                         url=webhook_url(s.public_key) if secret else None,
                         verify_key=s.verify_key if secret else None, field_mapping=s.field_mapping or {},
                         tag_ids=list(s.tag_ids or []), owner_id=s.owner_id,
                         notify_user_ids=list(s.notify_user_ids or []), last_received_at=s.last_received_at,
                         received_count=s.received_count or 0, error_count=s.error_count or 0,
                         created_at=s.created_at, updated_at=s.updated_at, pull=pull_out(ctx, s),
                         facebook=_facebook_out(s))


def _facebook_out(s: LeadSource) -> dict | None:
    if s.kind != "facebook":
        return None
    from sqlalchemy.orm import object_session

    from app.services.lead_sources import facebook

    db = object_session(s)
    return facebook.page_out(db, s) if db is not None else None


def pull_out(ctx, s: LeadSource) -> PullOut | None:
    if s.kind != "indiamart":
        return None
    has_key = bool(s.pull_key_encrypted)
    return PullOut(has_key=has_key,
                   key_hint=f"••••{s.pull_key_hint}" if has_key and s.pull_key_hint and ctx.has(Perm.LEAD_SOURCES_WRITE)
                   else None,
                   enabled=bool(s.pull_enabled), status=s.pull_status, error=s.pull_error,
                   last_pulled_at=s.last_pulled_at, pulled_until=s.pull_cursor,
                   next_pull_at=s.next_pull_at if s.pull_enabled else None,
                   interval_minutes=indiamart.interval_minutes())


def list_sources(db: Session, ctx) -> list[LeadSourceOut]:
    ctx.require(Perm.LEAD_SOURCES_READ)
    rows = db.scalars(select(LeadSource).where(LeadSource.application_id == ctx.application_id)
                      .order_by(LeadSource.created_at.desc()))
    return [to_out(ctx, s) for s in rows]


def meta(db: Session, ctx) -> dict:
    """What the setup screens need: kinds, mapping targets, custom fields, tags, team and plan usage."""
    ctx.require(Perm.LEAD_SOURCES_READ)
    app_id = ctx.application_id
    return {
        "kinds": [{"key": k, "name": KIND_NAMES[k]} for k in LEAD_SOURCE_KINDS],
        "targets": list(MAPPING_TARGETS),
        "custom_fields": [{"key": d.key, "label": d.label} for d in db.scalars(
            select(ContactAttributeDefinition).where(ContactAttributeDefinition.application_id == app_id)
            .order_by(ContactAttributeDefinition.label))],
        "tags": [{"id": i, "name": n} for i, n in db.execute(select(Tag.id, Tag.name).where(
            Tag.application_id == app_id).order_by(Tag.name))],
        "owners": [{"id": u.id, "full_name": u.full_name, "email": u.email}
                   for u in sorted(team(db, ctx.organization_id, app_id).values(),
                                   key=lambda u: (u.full_name or u.email).lower())],
        "team": [{"id": u.id, "full_name": u.full_name, "email": u.email}
                 for u in sorted(members_with(db, ctx.organization_id, app_id, Perm.LEAD_SOURCES_READ).values(),
                                 key=lambda u: (u.full_name or u.email).lower())],
        "usage": {"used": _count_sources(db, ctx.organization_id),
                  "limit": plans.limit(db, ctx.organization_id, "lead_sources")},
    }


def create_source(db: Session, ctx, body: LeadSourceCreate) -> LeadSource:
    ctx.require(Perm.LEAD_SOURCES_WRITE)
    if body.kind == "facebook":
        from app.services.lead_sources import facebook

        facebook.require_enabled()
    plans.check_limit(db, ctx.organization_id, "lead_sources", _count_sources(db, ctx.organization_id))
    s = LeadSource(organization_id=ctx.organization_id, application_id=ctx.application_id, name=body.name.strip(),
                   kind=body.kind, public_key=_new_key(db),
                   verify_key=secrets.token_urlsafe(18) if body.kind == "google_ads" else None,
                   field_mapping={}, tag_ids=[], notify_user_ids=[], enabled=True, received_count=0, error_count=0,
                   created_by_id=ctx.user.id if ctx.user else None)
    db.add(s)
    db.flush()
    _audit(db, ctx, "lead_source.created", s, f"Created lead source {s.name}", {"kind": s.kind})
    return s


def update_source(db: Session, ctx, source_id: str, body: LeadSourceUpdate) -> LeadSource:
    ctx.require(Perm.LEAD_SOURCES_WRITE)
    s = get_source(db, ctx, source_id)
    app_id = ctx.application_id
    if body.name is not None:
        s.name = body.name
    if body.enabled is not None and body.enabled != s.enabled:
        s.enabled = body.enabled
        _audit(db, ctx, "lead_source.enabled" if body.enabled else "lead_source.disabled", s,
               f"{'Turned on' if body.enabled else 'Turned off'} lead source {s.name}")
    if body.field_mapping is not None:
        keys = set(db.scalars(select(ContactAttributeDefinition.key).where(
            ContactAttributeDefinition.application_id == app_id)))
        bad = [t for t in body.field_mapping.values() if t.startswith("attr:") and t[5:] not in keys]
        if bad:
            raise ValidationFailed("A mapping points at a custom field that doesn't exist", code="INVALID_REFERENCE")
        s.field_mapping = body.field_mapping
    if body.tag_ids is not None:
        ids = list(dict.fromkeys(body.tag_ids))
        if ids and len(set(db.scalars(select(Tag.id).where(Tag.application_id == app_id, Tag.id.in_(ids))))) != len(ids):
            raise ValidationFailed("One of the chosen tags no longer exists", code="INVALID_REFERENCE")
        s.tag_ids = ids
    if body.clear_owner:
        s.owner_id = None
    elif body.owner_id is not None:
        if body.owner_id not in team(db, ctx.organization_id, app_id):
            raise ValidationFailed("That person can't own CRM records in this application", code="INVALID_OWNER")
        s.owner_id = body.owner_id
    if body.notify_user_ids is not None:
        ids = list(dict.fromkeys(body.notify_user_ids))
        members = members_with(db, ctx.organization_id, app_id, Perm.LEAD_SOURCES_READ)
        if any(u not in members for u in ids):
            raise ValidationFailed("Someone chosen for notifications doesn't have access", code="INVALID_REFERENCE")
        s.notify_user_ids = ids
    if body.verify_key is not None:
        key = body.verify_key.strip()
        if s.kind == "google_ads" and len(key) < 8:
            raise ValidationFailed("Use a Google Ads key of at least 8 characters", code="INVALID_KEY")
        s.verify_key = key or None
    s.updated_at = utcnow()
    return s


def rotate_url(db: Session, ctx, source_id: str) -> LeadSource:
    ctx.require(Perm.LEAD_SOURCES_WRITE)
    s = get_source(db, ctx, source_id)
    s.public_key = _new_key(db)
    s.updated_at = utcnow()
    _audit(db, ctx, "lead_source.url_rotated", s, f"Changed the webhook URL of lead source {s.name}")
    return s


# ------------------------------------------------------------------ IndiaMART pull (CRM key)

def _indiamart(db: Session, ctx, source_id: str) -> LeadSource:
    ctx.require(Perm.LEAD_SOURCES_WRITE)
    s = get_source(db, ctx, source_id)
    if s.kind != "indiamart":
        raise ValidationFailed("Only IndiaMART lead sources can pull leads", code="NOT_INDIAMART")
    return s


def save_pull_settings(db: Session, ctx, source_id: str, body: PullSettingsIn) -> LeadSource:
    """Save (or remove) the CRM key and turn automatic pulling on or off. The key is encrypted at rest and never
    returned; a new key clears earlier errors and is pulled at the next tick."""
    s = _indiamart(db, ctx, source_id)
    if body.clear_key:
        s.pull_key_encrypted = s.pull_key_hint = None
        s.pull_enabled = False
        s.pull_status = s.pull_error = s.next_pull_at = None
        s.pull_auth_failures = 0
        _audit(db, ctx, "lead_source.pull_key_removed", s, f"Removed the IndiaMART CRM key of {s.name}")
    elif body.key:
        s.pull_key_encrypted = encrypt_str(body.key)
        s.pull_key_hint = body.key[-4:]
        s.pull_status = s.pull_error = s.next_pull_at = None
        s.pull_auth_failures = 0
        _audit(db, ctx, "lead_source.pull_key_saved", s, f"Saved an IndiaMART CRM key for {s.name}")
    if body.enabled is not None and not body.clear_key:
        if body.enabled and not s.pull_key_encrypted:
            raise ValidationFailed("Save your IndiaMART CRM key first", code="PULL_KEY_MISSING")
        if body.enabled != s.pull_enabled or (body.enabled and s.pull_status == "paused"):
            s.pull_enabled = body.enabled
            s.next_pull_at = None
            if body.enabled and s.pull_status == "paused":  # turned back on by hand: try the key again
                s.pull_status = s.pull_error = None
                s.pull_auth_failures = 0
            _audit(db, ctx, "lead_source.pull_enabled" if body.enabled else "lead_source.pull_disabled", s,
                   f"{'Turned on' if body.enabled else 'Turned off'} IndiaMART pulling for {s.name}")
    s.updated_at = utcnow()
    return s


def pull_now(db: Session, ctx, source_id: str, backfill: bool = False) -> PullRunOut:
    """Pull from IndiaMART right away ("Pull now"), or the last 7 days (backfill). Commits."""
    s = _indiamart(db, ctx, source_id)
    if not s.pull_key_encrypted:
        raise ValidationFailed("Save your IndiaMART CRM key first", code="PULL_KEY_MISSING")
    if not s.enabled:
        raise ValidationFailed("This lead source is turned off. Turn it on to pull leads.", code="SOURCE_DISABLED")
    r = indiamart.pull_source(db, s, backfill=backfill)
    if r.status == "skipped":
        last = s.last_pulled_at
        wait = indiamart.MIN_INTERVAL_MINUTES
        if last is not None:
            left = indiamart.MIN_INTERVAL_MINUTES * 60 - (utcnow() - as_utc(last)).total_seconds()
            wait = max(1, -(-int(left) // 60))
        raise RateLimited(f"IndiaMART allows one pull every {indiamart.MIN_INTERVAL_MINUTES} minutes. "
                          f"Try again in {wait} minute{'s' if wait != 1 else ''}.", code="PULL_TOO_SOON")
    _audit(db, ctx, "lead_source.pulled", s,
           f"{'Fetched the last 7 days' if backfill else 'Pulled leads'} from IndiaMART for {s.name}")
    db.commit()
    db.refresh(s)
    return PullRunOut(status=r.status, message=r.message, created=r.created, updated=r.updated,
                      duplicates=r.duplicates, failed=r.failed, source=to_out(ctx, s))


def delete_source(db: Session, ctx, source_id: str) -> None:
    ctx.require(Perm.LEAD_SOURCES_WRITE)
    s = get_source(db, ctx, source_id)
    _audit(db, ctx, "lead_source.deleted", s, f"Deleted lead source {s.name}")
    db.delete(s)


def deliveries(db: Session, ctx, source_id: str, status: str | None = None) -> list[DeliveryOut]:
    ctx.require(Perm.LEAD_SOURCES_READ)
    s = get_source(db, ctx, source_id)
    q = select(LeadSourceDelivery).where(LeadSourceDelivery.source_id == s.id)
    if status in ("ok", "error", "rejected"):
        q = q.where(LeadSourceDelivery.status == status)
    rows = list(db.scalars(q.order_by(LeadSourceDelivery.created_at.desc(), LeadSourceDelivery.id.desc())
                           .limit(100)))
    ids = {r.contact_id for r in rows if r.contact_id}
    contacts = {c.id: c for c in db.scalars(select(Contact).where(Contact.id.in_(ids)))} if ids else {}
    return [delivery_out(r, contacts.get(r.contact_id)) for r in rows]


def delivery_out(d: LeadSourceDelivery, c: Contact | None) -> DeliveryOut:
    return DeliveryOut(id=d.id, status=d.status, message=d.message, outcome=d.outcome, is_test=d.is_test,
                       payload=d.payload, contact_id=c.id if c else None, contact_name=contact_name(c) if c else None,
                       created_at=d.created_at)


# ------------------------------------------------------------------ test leads

def sample_payload(s: LeadSource) -> dict:
    """A realistic lead in the shape the source's sender uses."""
    name, email, msg = "Test Lead", "test.lead@example.com", "This is a test lead sent from Lead Orbit."
    if s.kind == "google_ads":
        return {"lead_id": "TEST-LEAD", "api_version": "1.0", "form_id": 1, "campaign_id": 1,
                "google_key": s.verify_key or "", "is_test": True,
                "user_column_data": [{"column_id": "FULL_NAME", "string_value": name},
                                     {"column_id": "EMAIL", "string_value": email},
                                     {"column_id": "PHONE_NUMBER", "string_value": "+919876543210"},
                                     {"column_id": "CITY", "string_value": "Mumbai"}]}
    if s.kind == "facebook":
        return {"full_name": name, "email": email, "phone_number": "+919876543210", "city": "Pune",
                "what_are_you_looking_for?": "A 2BHK flat", "lead_platform": "Facebook", "ad_campaign": "Test campaign",
                "meta_lead_id": "TEST-LEAD"}
    if s.kind == "indiamart":
        return {"CODE": 200, "STATUS": "SUCCESS", "RESPONSE": {
            "UNIQUE_QUERY_ID": "TEST-LEAD", "SENDER_NAME": name, "SENDER_MOBILE": "+91-9876543210",
            "SENDER_EMAIL": email, "SENDER_COMPANY": "Test Traders", "SENDER_CITY": "Pune",
            "SENDER_STATE": "Maharashtra", "QUERY_PRODUCT_NAME": "Sample product", "QUERY_MESSAGE": msg}}
    if s.kind == "justdial":
        return {"leadid": "TEST-LEAD", "name": name, "mobile": "9876543210", "email": email, "city": "Mumbai",
                "area": "Andheri West", "category": "Sample category"}
    if s.kind in ("99acres", "magicbricks", "housing"):
        return {"name": name, "email": email, "mobile": "9876543210", "city": "Bengaluru",
                "project": "Sample Heights", "message": msg}
    return {"name": name, "email": email, "phone": "+91 98765 43210", "city": "Mumbai", "message": msg,
            "utm_source": "lead-orbit-test"}


def send_test(db: Session, ctx, source_id: str, payload: dict | None) -> DeliveryOut:
    """Run a lead through the source exactly as if it had been posted (it creates or updates a contact),
    without the key check, the rate limit or the on/off switch."""
    ctx.require(Perm.LEAD_SOURCES_WRITE)
    s = get_source(db, ctx, source_id)
    body = payload or sample_payload(s)
    res = intake.receive(db, s, [body], ip=None, is_test=True)[0]
    _audit(db, ctx, "lead_source.test_sent", s, f"Sent a test lead to {s.name}")
    db.flush()
    return delivery_out(res.delivery, res.contact)
