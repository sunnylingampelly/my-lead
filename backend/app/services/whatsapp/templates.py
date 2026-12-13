"""WhatsApp message templates: written here, checked against Meta's rules, submitted to Meta for approval, and kept
in sync (status changes arrive by webhook; `sync` also pulls them).

Supported: MARKETING and UTILITY templates with an optional text header, a body with numbered variables ({{1}},
{{2}}...) and an example for each, an optional footer and up to three buttons (quick reply, website link, phone call).
Variables are filled per person when sending: a contact field (with a fallback) or fixed text."""
import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import Conflict, NotFound, ValidationFailed
from app.core.logging import get_logger
from app.core.permissions import Perm
from app.models import Contact
from app.models.whatsapp import WaTemplate
from app.providers.whatsapp import client as meta
from app.services import audit_service
from app.services.whatsapp import accounts
from app.utils.time import utcnow

log = get_logger(__name__)
NAME_RE = re.compile(r"^[a-z0-9_]{1,120}$")
VAR_RE = re.compile(r"\{\{\s*(\d+)\s*\}\}")
CATEGORIES = ("MARKETING", "UTILITY")
LANGUAGES = {"en": "English", "en_US": "English (US)", "en_GB": "English (UK)", "hi": "Hindi", "ta": "Tamil",
             "te": "Telugu", "kn": "Kannada", "ml": "Malayalam", "mr": "Marathi", "bn": "Bengali", "gu": "Gujarati",
             "pa_IN": "Punjabi", "ur": "Urdu", "ar": "Arabic"}
STATUS_FROM_META = {"APPROVED": "approved", "PENDING": "pending", "IN_APPEAL": "pending", "REJECTED": "rejected",
                    "PAUSED": "paused", "DISABLED": "disabled", "PENDING_DELETION": "disabled"}
# Contact fields a variable can take, with what the UI calls them.
FIELDS = {"first_name": "First name", "last_name": "Last name", "full_name": "Full name", "email": "Email",
          "phone": "Phone", "company": "Company", "city": "City"}


def template_out(t: WaTemplate) -> dict:
    c = t.components or {}
    return {"id": t.id, "name": t.name, "language": t.language, "language_label": LANGUAGES.get(t.language, t.language),
            "category": t.category, "status": t.status, "rejected_reason": t.rejected_reason,
            "header": c.get("header"), "body": c.get("body", ""), "footer": c.get("footer"),
            "buttons": c.get("buttons") or [], "examples": c.get("examples") or [], "variable_count": t.variable_count,
            "submitted_at": t.submitted_at, "updated_at": t.updated_at}


def _validate(data: dict) -> tuple[dict, int]:
    name = str(data.get("name") or "").strip().lower().replace(" ", "_")
    if not NAME_RE.fullmatch(name):
        raise ValidationFailed("Use lowercase letters, numbers and underscores for the name (e.g. diwali_offer).",
                               code="INVALID_NAME", details={"field": "name"})
    if data.get("language") not in LANGUAGES:
        raise ValidationFailed("Choose a language", code="INVALID_LANGUAGE", details={"field": "language"})
    if data.get("category") not in CATEGORIES:
        raise ValidationFailed("Choose Marketing or Utility", code="INVALID_CATEGORY", details={"field": "category"})
    body = str(data.get("body") or "").strip()
    if not body or len(body) > 1024:
        raise ValidationFailed("Write the message (up to 1,024 characters).", code="INVALID_BODY",
                               details={"field": "body"})
    nums = [int(n) for n in VAR_RE.findall(body)]
    count = max(nums) if nums else 0
    if sorted(set(nums)) != list(range(1, count + 1)):
        raise ValidationFailed("Number the variables in order: {{1}}, {{2}}, {{3}}...", code="INVALID_VARIABLES",
                               details={"field": "body"})
    if VAR_RE.match(body) or re.search(r"\{\{\s*\d+\s*\}\}\s*$", body):
        raise ValidationFailed("Meta doesn't allow the message to start or end with a variable.",
                               code="VARIABLE_AT_EDGE", details={"field": "body"})
    examples = [str(x).strip()[:200] for x in (data.get("examples") or [])][:count]
    if count and (len(examples) < count or not all(examples)):
        raise ValidationFailed("Give an example for each variable; Meta uses them to review the template.",
                               code="EXAMPLES_REQUIRED", details={"field": "examples"})
    header = data.get("header") or None
    if header:
        # A plain string from the API, or the stored {"type": "TEXT", "text": ...} when editing.
        text = str(header.get("text") if isinstance(header, dict) else header or "").strip()
        if not text or len(text) > 60 or "{{" in text:
            raise ValidationFailed("A header is plain text up to 60 characters.", code="INVALID_HEADER",
                                   details={"field": "header"})
        header = {"type": "TEXT", "text": text}
    footer = str(data.get("footer") or "").strip() or None
    if footer and (len(footer) > 60 or "{{" in footer):
        raise ValidationFailed("A footer is plain text up to 60 characters.", code="INVALID_FOOTER",
                               details={"field": "footer"})
    buttons = []
    for b in (data.get("buttons") or [])[:3]:
        b = b if isinstance(b, dict) else {}
        kind, text = b.get("type"), str(b.get("text") or "").strip()
        if kind not in ("QUICK_REPLY", "URL", "PHONE_NUMBER") or not 0 < len(text) <= 25:
            raise ValidationFailed("Each button needs a type and a label up to 25 characters.", code="INVALID_BUTTON",
                                   details={"field": "buttons"})
        btn = {"type": kind, "text": text}
        if kind == "URL":
            url = str(b.get("url") or "").strip()
            if not url.startswith("https://"):
                raise ValidationFailed("A link button needs an https:// address.", code="INVALID_BUTTON",
                                       details={"field": "buttons"})
            btn["url"] = url
        if kind == "PHONE_NUMBER":
            phone = str(b.get("phone") or "").strip()
            if not re.fullmatch(r"\+\d{7,15}", phone):
                raise ValidationFailed("A call button needs a number with its country code, e.g. +919876543210.",
                                       code="INVALID_BUTTON", details={"field": "buttons"})
            btn["phone"] = phone
        buttons.append(btn)
    return {"name": name, "language": data["language"], "category": data["category"],
            "components": {"header": header, "body": body, "footer": footer, "buttons": buttons,
                           "examples": examples}}, count


def meta_definition(t: WaTemplate) -> dict:
    """The template as Meta's API wants it."""
    c = t.components or {}
    comps: list[dict] = []
    if c.get("header"):
        comps.append({"type": "HEADER", "format": "TEXT", "text": c["header"]["text"]})
    body = {"type": "BODY", "text": c.get("body", "")}
    if t.variable_count:
        body["example"] = {"body_text": [list(c.get("examples") or [])]}
    comps.append(body)
    if c.get("footer"):
        comps.append({"type": "FOOTER", "text": c["footer"]})
    if c.get("buttons"):
        comps.append({"type": "BUTTONS", "buttons": [
            {"type": b["type"], "text": b["text"], **({"url": b["url"]} if b["type"] == "URL" else {}),
             **({"phone_number": b["phone"]} if b["type"] == "PHONE_NUMBER" else {})} for b in c["buttons"]]})
    return {"name": t.name, "language": t.language, "category": t.category, "components": comps}


def list_templates(db: Session, ctx, status: str | None = None) -> list[dict]:
    accounts.require_enabled()
    ctx.require(Perm.CHAT_READ)
    q = select(WaTemplate).where(WaTemplate.application_id == ctx.application_id)
    if status:
        q = q.where(WaTemplate.status == status)
    return [template_out(t) for t in db.scalars(q.order_by(WaTemplate.updated_at.desc()))]


def get(db: Session, ctx, template_id: str) -> WaTemplate:
    t = db.get(WaTemplate, template_id)
    if t is None or t.application_id != ctx.application_id:
        raise NotFound("Template not found")
    return t


def create(db: Session, ctx, data: dict, submit: bool = True) -> WaTemplate:
    """Save a template and (by default) submit it to Meta for review."""
    accounts.require_enabled()
    ctx.require(Perm.CAMPAIGNS_WRITE)
    clean, count = _validate(data)
    if db.scalar(select(WaTemplate.id).where(WaTemplate.application_id == ctx.application_id,
                                             WaTemplate.name == clean["name"],
                                             WaTemplate.language == clean["language"])):
        raise Conflict("You already have a template with this name and language.", code="TEMPLATE_EXISTS",
                       details={"field": "name"})
    t = WaTemplate(organization_id=ctx.organization_id, application_id=ctx.application_id, status="draft",
                   variable_count=count, created_by_id=ctx.user.id, **clean)
    db.add(t)
    db.flush()
    audit_service.record(db, "whatsapp.template_created", actor_user_id=ctx.user.id,
                         organization_id=ctx.organization_id, application_id=ctx.application_id,
                         target_type="wa_template", target_id=t.id, summary=f"WhatsApp template {t.name}")
    if submit:
        submit_template(db, ctx, t)
    return t


def update(db: Session, ctx, template_id: str, data: dict) -> WaTemplate:
    """Edit a draft or rejected template (Meta doesn't allow editing ones under review or approved here)."""
    accounts.require_enabled()
    ctx.require(Perm.CAMPAIGNS_WRITE)
    t = get(db, ctx, template_id)
    if t.status not in ("draft", "rejected"):
        raise Conflict("Only draft or rejected templates can be edited. Make a new one instead.",
                       code="TEMPLATE_LOCKED")
    clean, count = _validate({**template_out(t), "name": t.name, "language": t.language, **data})
    t.category, t.components, t.variable_count = clean["category"], clean["components"], count
    t.status, t.rejected_reason, t.meta_template_id = "draft", None, None
    return t


def submit_template(db: Session, ctx, t: WaTemplate) -> WaTemplate:
    a = accounts.connected(db, ctx)
    try:
        res = meta.for_account(a).submit_template(meta_definition(t))
    except meta.MetaError as exc:
        t.status, t.rejected_reason = "rejected", str(exc)[:500]
        return t
    t.meta_template_id = str(res.get("id") or "") or None
    t.status = STATUS_FROM_META.get(str(res.get("status") or "PENDING").upper(), "pending")
    t.category = meta_category(res.get("category")) or t.category  # Meta may reclassify utility as marketing
    t.rejected_reason = "Rejected by Meta (simulated)" if t.status == "rejected" and a.simulated else None
    t.submitted_at = utcnow()
    return t


def submit(db: Session, ctx, template_id: str) -> WaTemplate:
    accounts.require_enabled()
    ctx.require(Perm.CAMPAIGNS_WRITE)
    t = get(db, ctx, template_id)
    if t.status not in ("draft", "rejected"):
        raise Conflict("This template is already with Meta.", code="ALREADY_SUBMITTED")
    return submit_template(db, ctx, t)


def sync(db: Session, ctx) -> int:
    """Pull statuses from Meta (webhooks normally keep them current). Returns how many changed."""
    accounts.require_enabled()
    ctx.require(Perm.CAMPAIGNS_WRITE)
    a = accounts.connected(db, ctx)
    try:
        remote = meta.for_account(a).list_templates()
    except meta.MetaError as exc:
        raise ValidationFailed(f"Couldn't reach Meta: {exc}", code="META_ERROR") from exc
    by_key = {(r.get("name"), r.get("language")): r for r in remote}
    changed = 0
    for t in db.scalars(select(WaTemplate).where(WaTemplate.application_id == ctx.application_id)):
        r = by_key.get((t.name, t.language))
        if not r:
            continue
        new = STATUS_FROM_META.get(str(r.get("status") or "").upper(), t.status)
        cat = meta_category(r.get("category"))
        if cat and cat != t.category:
            t.category = cat
            changed += 1
        if new != t.status or (r.get("id") and r.get("id") != t.meta_template_id):
            t.status, t.meta_template_id = new, str(r.get("id") or t.meta_template_id)
            t.rejected_reason = r.get("rejected_reason") if new == "rejected" else None
            changed += 1
    return changed


def meta_category(value) -> str | None:
    """Meta's category for a template (it can move a UTILITY template to MARKETING). Opt-in rules and fees follow it."""
    v = str(value or "").upper()
    return v if v in ("MARKETING", "UTILITY", "AUTHENTICATION") else None


def apply_category(db: Session, meta_template_id: str | None, category, waba_id: str | None) -> int:
    """Meta's template_category_update webhook."""
    from app.models.whatsapp import WaAccount

    cat = meta_category(category)
    if not cat or not meta_template_id or not waba_id:
        return 0
    apps = select(WaAccount.application_id).where(WaAccount.waba_id == waba_id)
    n = 0
    for t in db.scalars(select(WaTemplate).where(WaTemplate.application_id.in_(apps),
                                                 WaTemplate.meta_template_id == meta_template_id)):
        t.category = cat
        n += 1
    return n


def apply_status(db: Session, meta_template_id: str | None, name: str | None, language: str | None, event: str,
                 reason: str | None, waba_id: str | None = None) -> int:
    """A status change from Meta's webhook (message_template_status_update), limited to the applications connected
    to that WhatsApp Business account (template names repeat across customers)."""
    from app.models.whatsapp import WaAccount

    new = STATUS_FROM_META.get(str(event or "").upper())
    if not new or not waba_id:
        return 0
    apps = select(WaAccount.application_id).where(WaAccount.waba_id == waba_id)
    q = select(WaTemplate).where(WaTemplate.application_id.in_(apps))
    q = q.where(WaTemplate.meta_template_id == meta_template_id) if meta_template_id else q.where(
        WaTemplate.name == name, WaTemplate.language == language)
    n = 0
    for t in db.scalars(q):
        t.status = new
        t.rejected_reason = (reason if reason and reason != "NONE" else None) if new == "rejected" else None
        n += 1
    return n


def delete(db: Session, ctx, template_id: str) -> None:
    accounts.require_enabled()
    ctx.require(Perm.CAMPAIGNS_WRITE)
    t = get(db, ctx, template_id)
    a = accounts.get(db, ctx.application_id)
    if a is not None and a.status == "connected" and t.meta_template_id:
        try:
            meta.for_account(a).delete_template(t.name)
        except meta.MetaError as exc:
            log.warning("whatsapp_template_delete_failed", error=str(exc)[:200])
    db.delete(t)


# ------------------------------------------------------------------ filling variables


def values_for(t: WaTemplate, variables: dict | None, contact: Contact | None) -> list[str]:
    """The value of each {{n}} for one person: a contact field (or its fallback) or fixed text."""
    out = []
    for i in range(1, t.variable_count + 1):
        spec = (variables or {}).get(str(i)) if isinstance(variables, dict) else None
        spec = spec if isinstance(spec, dict) else {}
        val = ""
        if spec.get("field") in FIELDS and contact is not None:  # only the listed contact fields, never others
            f = spec["field"]
            val = (contact.full_name if f == "full_name" else getattr(contact, f, None)) or ""
        elif spec.get("text"):
            val = spec["text"]
        out.append(str(val or spec.get("fallback") or "-").strip()[:200] or "-")
    return out


def render(t: WaTemplate, values: list[str]) -> str:
    """The message as the person will read it (for the inbox and previews)."""
    c = t.components or {}
    body = VAR_RE.sub(lambda m: values[int(m.group(1)) - 1] if int(m.group(1)) <= len(values) else m.group(0),
                      c.get("body", ""))
    parts = [f"*{c['header']['text']}*" if c.get("header") else None, body, f"_{c['footer']}_" if c.get("footer") else None]
    return "\n\n".join(p for p in parts if p)


def send_payload(t: WaTemplate, values: list[str]) -> dict:
    comps = [{"type": "body", "parameters": [{"type": "text", "text": v} for v in values]}] if values else []
    return {"type": "template", "template": {"name": t.name, "language": {"code": t.language}, "components": comps}}
