"""Resend to non-openers: a finished campaign with `resend.enabled` is sent again, `after_hours` after it finished,
to the people it reached who didn't open it (and didn't bounce, unsubscribe or complain), optionally with a new
subject. The resend is an ordinary campaign named "<name> (resend to non-openers)" that shows in the campaign list
with its own report; it goes out as the person who made the original, through the same checks and wallet holds.
`run_due` runs every few minutes from the scheduler."""
from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.core.logging import get_logger
from app.models import Contact, User
from app.models.email import EmailCampaign
from app.services.tenancy import resolve_app_context
from app.utils.time import utcnow

log = get_logger(__name__)


def _finish(c: EmailCampaign, **extra) -> None:
    c.resend = {**(c.resend or {}), "done_at": utcnow().isoformat(), **extra}


def run_due(db: Session, now=None) -> int:
    from app.services.email import campaigns

    now = now or utcnow()
    started = 0
    rows = db.scalars(select(EmailCampaign).where(EmailCampaign.status == "completed",
                                                  EmailCampaign.resend.is_not(None),
                                                  EmailCampaign.completed_at.is_not(None)).limit(200))
    for c in rows:
        cfg = c.resend or {}
        if not cfg.get("enabled") or cfg.get("done_at"):
            continue
        if c.completed_at + timedelta(hours=int(cfg.get("after_hours") or 48)) > now:
            continue
        user = db.get(User, c.created_by_id) if c.created_by_id else None
        if user is None or not user.is_active:
            _finish(c, error="The person who made this campaign no longer has access")
            continue
        try:
            ctx = resolve_app_context(db, user, c.application_id)
            child = campaigns.duplicate_campaign(db, ctx, c.id)
            child.name = f"{c.name} (resend to non-openers)"[:160]
            child.subject = (cfg.get("subject") or "").strip() or c.subject
            child.audience = {"all": False, "list_ids": [], "segment_ids": [], "contact_ids": [],
                              "non_openers_of": c.id}
            child.ab_test = None
            child.resend = None
            db.flush()
            who = db.scalar(select(func.count()).select_from(Contact).where(
                Contact.application_id == c.application_id, campaigns.audience_condition(db, ctx, child.audience)))
            if not who:
                db.delete(child)
                _finish(c, skipped="Everyone it reached opened it")
                continue
            _finish(c, child_id=child.id)
            db.commit()
            campaigns.send_now(db, ctx, child.id)
            started += 1
        except AppError as exc:
            db.rollback()
            c = db.get(EmailCampaign, c.id)
            _finish(c, error=str(exc)[:300])
            log.warning("email_resend_failed", campaign_id=c.id, error=str(exc)[:200])
        db.commit()
    return started
