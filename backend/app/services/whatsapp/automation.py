"""The automation step "Send WhatsApp" (node type send_whatsapp, Pro): one approved template to the workflow's contact.

Node data: {"template_id": ..., "variables": {"1": {"field": "first_name", "fallback": "there"} | {"text": "..."}}}.
The send goes through messaging.send_template, so the same rules apply as a 1:1 send: approved template, no STOP,
an opt-in for marketing templates, and the wallet fee."""
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.models import Contact
from app.models.whatsapp import WaTemplate

FEATURE = "whatsapp_campaigns"


def issue(db: Session, ctx, d: dict) -> str | None:
    """Why this step can't run as set up, or None."""
    from app.core.config import settings
    from app.services.billing import plans
    from app.services.whatsapp import accounts

    if not settings.WHATSAPP_ENABLED:
        return "WhatsApp isn't available yet"
    if not plans.has_feature(db, ctx.organization_id, FEATURE):
        return "WhatsApp steps are part of Pro"
    if accounts.get(db, ctx.application_id) is None:
        return "Connect your WhatsApp number first"
    t = db.get(WaTemplate, d.get("template_id")) if d.get("template_id") else None
    if t is None or t.application_id != ctx.application_id:
        return "Choose a WhatsApp template"
    if t.status != "approved":
        return f"The template “{t.name}” isn't approved by Meta yet"
    return None


def preview(db: Session, d: dict) -> str:
    t = db.get(WaTemplate, d.get("template_id")) if d.get("template_id") else None
    return f"Would send the WhatsApp template “{t.name}”" if t else "Would send a WhatsApp template (none chosen)"


def label(db: Session, d: dict) -> str:
    t = db.get(WaTemplate, d.get("template_id")) if d.get("template_id") else None
    return f"Send WhatsApp: {t.name}" if t else "Send WhatsApp"


def engaged(db: Session, contact_id: str, template_id: str | None, since, event: str | None) -> bool:
    """For "Did they ...?" branches after a Send WhatsApp step: was the latest such message since `since` delivered,
    read, or answered (any message from them after it)?"""
    from sqlalchemy import select

    from app.models.whatsapp import WaMessage

    if not template_id or since is None:
        return False
    m = db.scalar(select(WaMessage).where(WaMessage.contact_id == contact_id, WaMessage.direction == "out",
                                          WaMessage.template_id == template_id, WaMessage.created_at >= since)
                  .order_by(WaMessage.created_at.desc()).limit(1))
    if m is None or m.status == "failed":
        return False
    if event == "delivered":
        return m.status in ("delivered", "read")
    if event == "read":
        return m.status == "read"
    if event == "replied":
        q = select(WaMessage.id).where(WaMessage.direction == "in", WaMessage.created_at >= m.created_at)
        q = q.where(WaMessage.conversation_id == m.conversation_id) if m.conversation_id else \
            q.where(WaMessage.contact_id == contact_id)
        return db.scalar(q.limit(1)) is not None
    return False


def run(db: Session, w, node: dict, contact: Contact, run_id: str | None = None) -> tuple[str, str]:
    """(outcome, detail). outcome: done | skipped | failed."""
    from app.services.crm.common import system_ctx
    from app.services.whatsapp import messaging

    d = node.get("data") or {}
    ctx = system_ctx(db, w.organization_id, w.application_id)
    problem = issue(db, ctx, d)
    if problem:
        return "failed", problem
    try:
        # One send per workflow run and step: a step retried after a crash never messages them twice.
        key = f"wf:{run_id}:{node.get('id')}" if run_id else None
        m = messaging.send_template(db, ctx, contact_id=contact.id, template_id=d["template_id"],
                                    variables=d.get("variables") or {}, idempotency_key=key)
    except AppError as exc:
        code = getattr(exc, "code", "")
        outcome = "skipped" if code in ("OPTED_OUT", "NO_WHATSAPP_OPT_IN", "NO_PHONE") else "failed"
        return outcome, exc.message
    if m.status == "failed":
        return "failed", f"WhatsApp didn't accept it: {m.error_message or 'unknown error'}"
    return "done", "WhatsApp message sent"
