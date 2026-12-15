"""Inbound lead webhooks: turn whatever a portal, ad platform or website posts into a CRM contact.

Accepts JSON (an object, an array of objects, or a wrapper such as IndiaMART's {"RESPONSE": {...}}),
form-encoded and multipart bodies, and query parameters (for portals that can only call a GET URL).
Google Ads lead form webhooks ({google_key, user_column_data: [{column_id, string_value}]}) are read natively
and their key is verified. Field names are matched case-insensitively; the source's field mapping wins, then
common names (name, mobile, email, city, ...) are mapped automatically, and anything left over goes to a matching
custom field or to a note on the contact.

What a lead does downstream is what a form submission does: contact upsert with the CRM's identity rule
(dedupe on email/phone), tags, lifecycle, owner (the source's default owner, else assignment rules), first-response
SLA, a CRM event that starts automations ("lead_received"), lead scoring and team notifications.

Every input here comes from the internet and is treated as hostile."""
import hmac
import json
import re
import time
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qsl

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import AppError, Forbidden, NotFound, RateLimited
from app.core.logging import get_logger
from app.core.permissions import Perm
from app.models import Contact, CrmNote
from app.models.lead_sources import DELIVERY_KEEP, LeadSource, LeadSourceDelivery, LeadSourceExternalId
from app.schemas.lead_sources import norm_key
from app.services.audience import consent as consent_svc
from app.services.audience.contacts import _find_conflict, add_tags, apply_normalized, attr_defs, identity_rule
from app.services.audience.normalize import check_identity, coerce_attribute, identity_keys, normalize_contact
from app.services.billing import plans
from app.services.crm.common import record_event, system_ctx, team
from app.services.forms.security import ip_hash
from app.services.notification_service import notify
from app.services.regions import normalize_country
from app.utils.contact_normalize import InvalidValue, normalize_email, parse_phone
from app.utils.time import utcnow

log = get_logger(__name__)

MAX_BYTES = 64 * 1024  # a lead is a few hundred bytes; anything this big is not a lead
MAX_LEADS = 20  # leads in one JSON array
MAX_FIELDS = 200
MAX_VALUE = 2000
MAX_STORED_PAYLOAD = 16 * 1024
UTM_KEYS = ("utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content")
# Tunable (tests lower them). Windows are in seconds.
LIMITS = {
    "ip": (120, 60),  # per IP per source
    "source": (600, 60),  # per source, all callers
}


class PayloadTooLarge(AppError):
    status_code = 413
    code = "PAYLOAD_TOO_LARGE"


class LeadError(Exception):
    """A lead that could not become a contact: logged as an error delivery, answered with 422."""


# ------------------------------------------------------------------ automatic field names

_AUTO: dict[str, tuple[str, ...]] = {
    "full_name": ("name", "full_name", "fullname", "contact_name", "customer_name", "lead_name", "sender_name",
                  "your_name", "client_name", "buyer_name", "person_name", "user_name", "username"),
    "first_name": ("first_name", "firstname", "fname", "given_name"),
    "last_name": ("last_name", "lastname", "lname", "surname", "family_name"),
    "email": ("email", "email_address", "emailaddress", "email_id", "emailid", "e_mail", "mail", "sender_email",
              "work_email", "buyer_email", "customer_email", "contact_email", "user_email"),
    "phone": ("phone", "mobile", "mobile_number", "mobilenumber", "mobile_no", "mobileno", "phone_number",
              "phonenumber", "phone_no", "phoneno", "contact_number", "contact_no", "contactno", "cell", "cell_phone",
              "telephone", "tel", "whatsapp", "whatsapp_number", "whatsapp_no", "sender_mobile", "buyer_mobile",
              "customer_mobile", "customer_phone", "work_phone", "mob", "mobile_phone"),
    "company": ("company", "company_name", "companyname", "organisation", "organization", "organisation_name",
                "organization_name", "business", "business_name", "sender_company", "firm", "firm_name"),
    "city": ("city", "sender_city", "buyer_city", "town", "city_name"),
    "state": ("state", "region", "province", "sender_state", "state_name"),
    "country": ("country", "country_name", "sender_country", "sender_country_iso", "country_iso"),
    "postal_code": ("postal_code", "postcode", "zip", "zip_code", "zipcode", "pincode", "pin_code",
                    "sender_pincode"),
    "message": ("message", "msg", "comments", "comment", "query", "query_message", "enquiry", "enquiry_message",
                "inquiry", "inquiry_message", "requirement", "requirements", "description", "remarks", "notes",
                "note", "details", "your_message"),
}
AUTO_MAP = {alias: target for target, aliases in _AUTO.items() for alias in aliases}
# Envelope fields that carry no information about the lead.
DROP_KEYS = {"google_key", "api_version", "is_test", "code", "status", "key", "secret", "token", "signature",
             "meta_lead_id", "meta_form_id"}
CONTACT_TARGETS = ("first_name", "last_name", "full_name", "email", "phone", "company", "city", "state", "country",
                   "postal_code")
LABELS = {"full_name": "Name", "first_name": "First name", "last_name": "Last name", "email": "Email",
          "phone": "Phone", "company": "Company", "city": "City", "state": "State", "country": "Country",
          "postal_code": "Postal code"}


# ------------------------------------------------------------------ lookup and limits

def public_source(db: Session, key: str) -> LeadSource:
    from app.models import Application, Organization

    s = db.scalar(select(LeadSource).where(LeadSource.public_key == (key or "")[:48])) if key else None
    app = db.get(Application, s.application_id) if s else None
    org = db.get(Organization, s.organization_id) if s else None
    if s is None or app is None or app.deleted_at is not None or org is None or org.status == "suspended":
        raise NotFound("This lead source doesn't exist. Check the URL in Lead Orbit.")
    return s


def over_limit(kind: str, key: str) -> bool:
    if not settings.RATE_LIMIT_ENABLED:
        return False
    from app.core.rate_limit import _get_backend

    limit, window = LIMITS[kind]
    bucket = int(time.time() // window)
    return _get_backend().hit(f"rl:leadsrc:{kind}:{key}:{bucket}", window) > limit


def check_rate(source: LeadSource, ip: str) -> None:
    if over_limit("ip", f"{ip}:{source.id}") or over_limit("source", source.id):
        raise RateLimited("Too many leads in a short time. Please slow down and retry.")


# ------------------------------------------------------------------ parsing

def parse_payloads(body: bytes, content_type: str | None, query: list[tuple[str, str]],
                   form_items: list[tuple[str, str]] | None = None) -> list[dict]:
    """The leads in a request. Query parameters are merged into every lead (the body wins)."""
    ct = (content_type or "").split(";", 1)[0].strip().lower()
    q = _pairs_to_dict(query)
    q.pop("key", None)
    text = body.decode("utf-8", errors="replace").strip() if body else ""
    leads: list[dict] = []
    if form_items is not None:
        leads = [_pairs_to_dict(form_items)]
    elif text:
        data: Any = None
        if ct.endswith("json") or text[:1] in "{[":
            try:
                data = json.loads(text)
            except ValueError:
                if ct.endswith("json"):
                    raise LeadError("The body is not valid JSON") from None
        if data is None:
            data = _pairs_to_dict(parse_qsl(text, keep_blank_values=False, max_num_fields=MAX_FIELDS))
            if not data:
                raise LeadError("Couldn't read the body: send JSON or form fields (name=...&phone=...)")
        if isinstance(data, list):
            leads = [d for d in data[:MAX_LEADS] if isinstance(d, dict)]
            if not leads:
                raise LeadError("The JSON array has no lead objects")
        elif isinstance(data, dict):
            leads = [data]
        else:
            raise LeadError("Send a JSON object with the lead's fields")
    if not leads:
        leads = [{}]
    out = [{**q, **lead} for lead in leads]
    if not any(_has_values(lead) for lead in out):
        raise LeadError("No lead fields were sent")
    return out


def _has_values(d: dict) -> bool:
    return any(v not in (None, "", [], {}) for k, v in d.items() if norm_key(k) not in DROP_KEYS)


def _pairs_to_dict(pairs) -> dict:
    out: dict[str, Any] = {}
    for k, v in list(pairs)[:MAX_FIELDS]:
        k = str(k)[:100]
        if k in out and out[k] not in (None, ""):
            out[k] = f"{out[k]}, {v}"  # checkbox-style repeated fields
        else:
            out[k] = v
    return out


def is_google(payload: dict) -> bool:
    return isinstance(payload.get("user_column_data"), list)


def google_fields(payload: dict) -> dict[str, Any]:
    """Google Ads lead form webhook -> flat fields. Column ids (FULL_NAME, PHONE_NUMBER, ...) or, for custom
    questions, the question's id/name become the field names."""
    out: dict[str, Any] = {}
    for col in payload.get("user_column_data", [])[:MAX_FIELDS]:
        if not isinstance(col, dict):
            continue
        cid = norm_key(col.get("column_id") or col.get("column_name") or "")
        val = col.get("string_value")
        if cid and val not in (None, ""):
            out[GOOGLE_COLUMNS.get(cid, cid)] = val
    for k in ("lead_id", "campaign_id", "adgroup_id", "creative_id", "form_id", "gcl_id"):
        if payload.get(k) not in (None, ""):
            out[f"google_{k}"] = payload[k]
    return out


GOOGLE_COLUMNS = {"phone_number": "phone", "work_phone": "phone", "region": "state", "company_name": "company",
                  "work_email": "email", "postal_code": "postal_code", "street_address": "street_address",
                  "job_title": "job_title", "full_name": "full_name", "first_name": "first_name",
                  "last_name": "last_name", "email": "email", "city": "city", "country": "country"}


def flatten(d: dict, prefix: str = "", depth: int = 0) -> dict[str, Any]:
    """Nested objects become dotted keys ("lead.name"); lists of plain values are joined."""
    out: dict[str, Any] = {}
    for k, v in d.items():
        key = norm_key(k)
        if not key:
            continue
        key = f"{prefix}.{key}" if prefix else key
        if isinstance(v, dict):
            if depth < 3:
                out.update(flatten(v, key, depth + 1))
        elif isinstance(v, list):
            if all(isinstance(x, (str, int, float, bool)) or x is None for x in v):
                joined = ", ".join(_text(x) for x in v if x not in (None, ""))
                if joined:
                    out[key] = joined
            elif depth < 3 and len(v) == 1 and isinstance(v[0], dict):
                out.update(flatten(v[0], key, depth + 1))
        elif v not in (None, ""):
            out[key] = v
        if len(out) >= MAX_FIELDS:
            break
    return out


def _text(v: Any) -> str:
    if isinstance(v, bool):
        return "Yes" if v else "No"
    if isinstance(v, float) and v.is_integer():
        v = int(v)  # 9876543210.0 from a spreadsheet-like sender
    return str(v).strip()[:MAX_VALUE]


# ------------------------------------------------------------------ mapping

@dataclass
class Lead:
    raw: dict = field(default_factory=lambda: {"attributes": {}})
    tags: list[str] = field(default_factory=list)
    messages: list[str] = field(default_factory=list)
    notes: list[tuple[str, str]] = field(default_factory=list)  # (label, value)
    utm: dict[str, str] = field(default_factory=dict)


def _target(key: str, mapping: dict[str, str]) -> str | None:
    last = key.rsplit(".", 1)[-1]
    return mapping.get(key) or mapping.get(last) or AUTO_MAP.get(key) or AUTO_MAP.get(last)


def _label(key: str) -> str:
    return key.rsplit(".", 1)[-1].replace("_", " ").strip().capitalize()[:80] or key


def map_lead(fields: dict[str, Any], mapping: dict[str, str], defs: dict, default_country: str | None) -> Lead:
    lead = Lead()
    defs_ci = {k.lower(): k for k in defs}
    for key, value in fields.items():
        val = _text(value)
        last = key.rsplit(".", 1)[-1]
        if not val or last in DROP_KEYS:
            continue
        target = _target(key, mapping)
        if target == "ignore":
            continue
        if last in UTM_KEYS and target is None:
            lead.utm[last] = val[:200]
            if last in defs_ci:
                lead.raw["attributes"][defs_ci[last]] = val
            continue
        if target is None and last in defs_ci:
            target = f"attr:{defs_ci[last]}"
        if target == "tag":
            lead.tags += [t.strip()[:60] for t in re.split(r"[;,|]", val) if t.strip()]
        elif target == "message":
            lead.messages.append(val)
        elif target and target.startswith("attr:"):
            akey = target[5:]
            if akey not in defs:
                lead.notes.append((_label(key), val))
                continue
            try:
                coerce_attribute(defs[akey], val, default_country)
                lead.raw["attributes"][akey] = val
            except InvalidValue:
                lead.notes.append((defs[akey].label or _label(key), val))
        elif target in CONTACT_TARGETS:
            if lead.raw.get(target):
                lead.notes.append((_label(key), val))  # an alternate number, a second email...
            else:
                lead.raw[target] = val
        else:  # "note" or nothing matched
            lead.notes.append((_label(key), val))
    _clean_identifiers(lead, default_country)
    return lead


def clean_phone(value: str, default_country: str | None) -> str | None:
    """E.164 for the first valid number in the value, or None. Indian numbers are written in every shape
    (98765 43210, 098765-43210, +91-9876543210, 919876543210, "9876543210 / 9123456780")."""
    for piece in re.split(r"[,;/|]|\bor\b", value)[:4]:
        piece = re.sub(r"(?i)\b(ext|extn|x)\.?\s*\d+$", "", piece).strip()
        if sum(c.isdigit() for c in piece) < 7:
            continue
        try:
            p = parse_phone(piece, default_country)
        except InvalidValue:
            continue
        if p is not None:
            return p.e164
    return None


def _clean_identifiers(lead: Lead, default_country: str | None) -> None:
    """Invalid values must not lose the lead: they move to the note instead."""
    raw = lead.raw
    if raw.get("phone"):
        e164 = clean_phone(raw["phone"], default_country)
        if e164:
            raw["phone"] = e164
        else:
            lead.notes.append(("Phone (not recognised)", raw.pop("phone")))
    if raw.get("email"):
        try:
            raw["email"] = normalize_email(raw["email"][:320])
        except InvalidValue:
            lead.notes.append(("Email (not valid)", raw.pop("email")))
    if raw.get("country"):
        code = normalize_country(raw["country"])
        if code:
            raw["country"] = code
        else:
            lead.notes.append(("Country", raw.pop("country")))
    for k in ("first_name", "last_name", "city", "state"):
        if raw.get(k) and len(raw[k]) > 100:
            raw[k] = raw[k][:100]
    if raw.get("full_name") and not (raw.get("first_name") or raw.get("last_name")):
        raw["full_name"] = raw["full_name"][:200]


# ------------------------------------------------------------------ receiving

@dataclass
class Result:
    # None only for a pulled lead that was already received (pulls don't log duplicates).
    delivery: LeadSourceDelivery | None
    contact: Contact | None = None
    duplicate: bool = False


def external_id(source: LeadSource, payload: dict) -> str | None:
    """The portal's own id for the lead: IndiaMART's UNIQUE_QUERY_ID (top level, or inside the push API's
    RESPONSE wrapper), or Meta's lead id for Facebook & Instagram lead ads. Other kinds have none: their leads are
    deduplicated on email/phone only."""
    if source.kind == "facebook" and isinstance(payload, dict):
        return _text(payload.get("meta_lead_id"))[:64] or None
    if source.kind != "indiamart" or not isinstance(payload, dict):
        return None
    inner = payload.get("RESPONSE")
    for d in ((inner if isinstance(inner, dict) else None), payload):
        for k, v in (d or {}).items():
            if norm_key(k) == "unique_query_id" and v not in (None, ""):
                return _text(v)[:64] or None
    return None


def claim_external_id(db: Session, source: LeadSource, ext: str, via: str) -> bool:
    """Record the portal's lead id; False when this source already has it. The unique constraint makes it safe
    against a push and a pull of the same enquiry arriving at the same moment."""
    try:
        with db.begin_nested():
            db.add(LeadSourceExternalId(organization_id=source.organization_id,
                                        application_id=source.application_id, source_id=source.id,
                                        external_id=ext, via=via, created_at=utcnow()))
            db.flush()
        return True
    except IntegrityError:
        return False


def _stored(payload: Any) -> Any:
    try:
        s = json.dumps(payload, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        return {"_unreadable": True}
    if len(s) <= MAX_STORED_PAYLOAD:
        return json.loads(s)
    return {"_truncated": s[:MAX_STORED_PAYLOAD]}


def _redact(payload: Any) -> Any:
    """Never keep the Google key in the log."""
    if isinstance(payload, dict) and "google_key" in payload:
        return {**payload, "google_key": "••••"}
    return payload


def log_delivery(db: Session, source: LeadSource, status: str, message: str | None, payload: Any, *,
                 ip: str | None = None, is_test: bool = False, contact: Contact | None = None,
                 outcome: str | None = None) -> LeadSourceDelivery:
    d = LeadSourceDelivery(organization_id=source.organization_id, application_id=source.application_id,
                           source_id=source.id, status=status, message=(message or "")[:500] or None,
                           outcome=outcome, is_test=is_test, payload=_stored(_redact(payload)),
                           contact_id=contact.id if contact else None, ip_hash=ip_hash(ip) if ip else None,
                           created_at=utcnow())
    db.add(d)
    source.last_received_at = d.created_at
    if outcome == "duplicate":
        pass
    elif status == "ok":
        source.received_count = (source.received_count or 0) + 1
    else:
        source.error_count = (source.error_count or 0) + 1
    return d


def trim_log(db: Session, source_id: str) -> None:
    db.flush()
    old = list(db.scalars(select(LeadSourceDelivery.id).where(LeadSourceDelivery.source_id == source_id)
                          .order_by(LeadSourceDelivery.created_at.desc(), LeadSourceDelivery.id.desc())
                          .offset(DELIVERY_KEEP).limit(1000)))
    if old:
        db.execute(delete(LeadSourceDelivery).where(LeadSourceDelivery.id.in_(old)))


def check_access(db: Session, source: LeadSource, payloads: list[dict], ip: str | None) -> None:
    """Disabled sources and Google payloads with the wrong key are refused (and logged, to help setup)."""
    if not source.enabled:
        log_delivery(db, source, "rejected", "The lead source is turned off", payloads[0], ip=ip)
        trim_log(db, source.id)
        raise Forbidden("This lead source is turned off in Lead Orbit", code="SOURCE_DISABLED")
    for p in payloads:
        google = is_google(p)
        if source.kind == "google_ads" or (google and source.verify_key):
            got = str(p.get("google_key") or "")
            if not source.verify_key or not hmac.compare_digest(got.encode(), source.verify_key.encode()):
                log_delivery(db, source, "rejected", "Wrong or missing Google Ads key (google_key)", p, ip=ip)
                trim_log(db, source.id)
                raise Forbidden("The key doesn't match this lead source", code="INVALID_KEY")


def receive(db: Session, source: LeadSource, payloads: list[dict], *, ip: str | None,
            is_test: bool = False, via: str = "push") -> list[Result]:
    """Process each lead in its own savepoint: one bad lead never loses the others or the log entry.
    A lead whose portal id (IndiaMART's UNIQUE_QUERY_ID) this source already has is not processed again: a
    pushed duplicate is logged as such, a pulled one (overlapping pull windows) is skipped silently."""
    ctx = system_ctx(db, source.organization_id, source.application_id)
    defs = attr_defs(db, ctx)
    country = (ctx.application.default_country if ctx.application else None) or "IN"
    results = []
    for p in payloads:
        test = is_test or p.get("is_test") is True  # Google Ads "Send test data"
        ext = None if test else external_id(source, p)
        if ext and not claim_external_id(db, source, ext, via):
            if via == "pull":
                results.append(Result(None, duplicate=True))
            else:
                results.append(Result(log_delivery(db, source, "ok", f"Already received (enquiry {ext}): not added "
                                                   "again", p, ip=ip, outcome="duplicate"), duplicate=True))
            continue
        try:
            with db.begin_nested():
                c, created, lead = _apply(db, ctx, source, p, defs, country)
                d = log_delivery(db, source, "ok", "New contact created" if created else "Existing contact updated",
                                 p, ip=ip, is_test=test, contact=c, outcome="created" if created else "updated")
                db.flush()
                _after(db, ctx, source, c, lead, d, test)
            results.append(Result(d, c))
        except LeadError as exc:
            results.append(Result(log_delivery(db, source, "error", str(exc), p, ip=ip, is_test=test)))
        except Exception:  # noqa: BLE001 - a bug must not drop the lead silently: it stays in the log
            log.exception("lead_source_receive_failed", source_id=source.id)
            results.append(Result(log_delivery(db, source, "error", "Lead Orbit couldn't process this lead. "
                                               "Our team has been alerted.", p, ip=ip, is_test=test)))
    trim_log(db, source.id)
    return results


def _apply(db: Session, ctx, source: LeadSource, payload: dict, defs: dict,
           country: str) -> tuple[Contact, bool, Lead]:
    fields = google_fields(payload) if is_google(payload) else flatten(payload)
    lead = map_lead(fields, source.field_mapping or {}, defs, country)
    raw = dict(lead.raw)
    raw["source"] = source.name[:60]
    try:
        n = normalize_contact(raw, default_country=country, attr_defs=defs, strict_attributes=False)
    except InvalidValue as exc:
        raise LeadError(str(exc)[:300]) from exc
    rule = identity_rule(db, ctx)
    phone = n.phone.e164 if n.phone else None
    try:
        check_identity(rule, n.email, phone)
    except InvalidValue as exc:
        need = {"email": "an email address", "phone": "a phone number"}.get(rule, "an email address or phone number")
        raise LeadError(f"The lead has no {need}, so it can't become a contact. "
                        "Check the field mapping.") from exc
    email_key, phone_key = identity_keys(rule, n.email, phone)
    c = _find_conflict(db, ctx, email_key, phone_key)
    created = False
    if c is not None:
        n.provided.discard("source")  # the first source that brought the contact keeps the credit
        for attr, key in (("email", email_key), ("phone", phone_key)):
            if key and _find_conflict(db, ctx, key if attr == "email" else None, key if attr == "phone" else None,
                                      exclude_id=c.id):
                n.provided.discard(attr)  # never take an identifier another contact already uses
        if c.email and n.email and n.email != c.email:
            n.provided.discard("email")
        apply_normalized(c, n, rule, only_provided=True, keep_existing=True)
    else:
        cap = plans.limit(db, ctx.organization_id, "contacts")
        if cap is not None and plans.count_usage(db, ctx.organization_id, "contacts") >= cap:
            raise LeadError(f"Your plan's contact limit ({cap:,}) is reached. Upgrade to Pro to keep receiving leads.")
        c = Contact(organization_id=ctx.organization_id, application_id=ctx.application_id, source=source.name[:60],
                    attributes={})
        apply_normalized(c, n, rule, only_provided=False)
        c.source = source.name[:60]
        try:
            with db.begin_nested():
                db.add(c)
                db.flush()
            created = True
        except IntegrityError:
            c = _find_conflict(db, ctx, email_key, phone_key)
            if c is None:
                raise LeadError("Couldn't save the contact. Please retry.") from None
    return c, created, lead


def _note_body(source: LeadSource, lead: Lead, is_test: bool) -> str | None:
    parts = []
    if lead.messages:
        parts.append("\n\n".join(lead.messages))
    rows = [f"{k}: {v}" for k, v in lead.notes[:60]]
    rows += [f"{k}: {v}" for k, v in lead.utm.items()]
    if rows:
        parts.append("\n".join(rows))
    if not parts:
        return None
    head = f"Lead from {source.name}" + (" (test)" if is_test else "")
    return f"{head}\n\n" + "\n\n".join(parts)


def _after(db: Session, ctx, source: LeadSource, c: Contact, lead: Lead, d: LeadSourceDelivery,
           is_test: bool) -> None:
    from app.services.crm import leads as crm_leads
    from app.services.crm.companies import relink_contact
    from app.services.forms.submit import _rescore, _tag_ids

    created = d.outcome == "created"
    c.last_activity_at = c.inquiry_at = utcnow()  # inquiry_at: TRAI 7-day follow-up window
    if created:
        consent_svc.record_activity(db, ctx, c.id, "created", f"Contact created from lead source {source.name}"[:255],
                                    {"source": source.name, "lead_source_id": source.id})
        relink_contact(db, c, company_changed=bool(c.company), email_changed=bool(c.email))
    consent_svc.record_activity(db, ctx, c.id, "lead_received", f"Lead received from {source.name}"[:255],
                                {"lead_source_id": source.id, "kind": source.kind, "delivery_id": d.id,
                                 "utm": lead.utm, "is_test": is_test})
    body = _note_body(source, lead, is_test)
    if body:
        db.add(CrmNote(organization_id=c.organization_id, application_id=c.application_id, body=body[:20000],
                       contact_id=c.id, mentions=[]))
    add_tags(db, ctx, [c.id], _tag_ids(db, ctx, lead.tags[:20], list(source.tag_ids or [])))
    if c.lifecycle_stage in (None, "", "subscriber", "other"):
        c.lifecycle_stage = "lead"
    if source.owner_id and c.owner_id is None and source.owner_id in team(db, c.organization_id, c.application_id):
        c.owner_id = source.owner_id
        db.flush()
        crm_leads._assigned(db, c)  # notifies the owner and starts "owner assigned" automations
    crm_leads.assign_contact_now(db, c)  # assignment rules (if still unowned) and the first-response SLA
    record_event(db, c.organization_id, c.application_id, "lead_received", contact_id=c.id,
                 data={"lead_source_id": source.id, "kind": source.kind, "delivery_id": d.id})
    _rescore(db, c)
    _notify_team(db, source, c, created)


def _notify_team(db: Session, source: LeadSource, c: Contact, created: bool) -> None:
    ids = [u for u in (source.notify_user_ids or []) if u != c.owner_id]  # the owner was told already
    if not ids:
        return
    from app.services.forms.service import members_with

    members = members_with(db, source.organization_id, source.application_id, Perm.LEAD_SOURCES_READ)
    who = c.full_name or c.email or c.phone or "a contact"
    for uid in ids:
        if uid in members:
            notify(db, uid, type_="lead_received", title=f"New lead from {source.name}: {who}"[:160],
                   body=None if created else "An existing contact sent a new enquiry.",
                   link=f"/apps/{c.application_id}/audience/contacts/{c.id}", level="success",
                   organization_id=c.organization_id, application_id=c.application_id)
