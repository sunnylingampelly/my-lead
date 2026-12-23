"""Pausing, archiving and restoring an agency's client workspace (docs/AGENCY_MODEL.md 6.1).

* **Pause**: sending email, WhatsApp and AI call campaigns, active outreach sequences and active workflows are
  paused with their own pause action, and `paused_items` remembers which, so Resume restarts only those (anything
  paused by hand before stays paused). While paused, nobody can launch anything in the workspace
  (tenancy.LAUNCH_PERMS) and scheduled campaigns wait past their time, going out on Resume. Forms, chat, booking
  pages and lead sources keep collecting leads, and the team can still reply.
* **Archive**: pauses first, then the workspace is read only (tenancy.ARCHIVED_KEEP: everything can be seen and
  exported), its forms, chat and booking pages stop taking new leads, client reports stop, it no longer counts
  toward the plan's workspaces, and it is deleted ARCHIVE_DAYS after archiving unless restored (owners and admins
  are reminded WARN_DAYS before).
* **Restore**: archived back to active when the plan has room, restarting what pausing stopped.
"""
from collections.abc import Callable
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import AppError, Conflict, NotFound
from app.core.logging import get_logger
from app.core.permissions import Perm
from app.models import Application
from app.models.agency import ClientTransfer
from app.models.automation import Workflow
from app.models.email import EmailCampaign
from app.models.outreach import OutreachSequence
from app.models.voice import VoiceCampaign
from app.models.whatsapp import WaCampaign
from app.services import audit_service
from app.services.billing import plans
from app.utils.time import utcnow

log = get_logger(__name__)

ARCHIVE_DAYS = 90
WARN_DAYS = 7
ON_HOLD = ("paused", "archived")


def _pausers() -> dict[str, tuple[type, tuple[str, ...], Callable, Callable]]:
    """Per kind: the model, the statuses that are running, and its own pause and resume actions."""
    from app.services.automation import workflows
    from app.services.email import campaigns as email
    from app.services.outreach import service as outreach
    from app.services.voice import campaigns as voice
    from app.services.whatsapp import campaigns as whatsapp

    return {
        "email": (EmailCampaign, ("queued", "sending"), email.pause, email.resume),
        "whatsapp": (WaCampaign, ("queued", "sending"), whatsapp.pause, whatsapp.resume),
        "voice": (VoiceCampaign, ("queued", "sending"), voice.pause, voice.resume),
        "outreach": (OutreachSequence, ("active",), lambda db, c, i: outreach.set_status(db, c, i, "paused"),
                     lambda db, c, i: outreach.set_status(db, c, i, "active")),
        "workflows": (Workflow, ("active",), workflows.pause, workflows.resume),
    }


def on_hold_ids():
    """Workspaces whose scheduled campaigns must wait: a subquery for the campaign dispatchers."""
    return select(Application.id).where(Application.client_status.in_(ON_HOLD))


def taking_leads(app: Application | None) -> bool:
    """False for an archived client: its forms, chat and booking pages are closed."""
    return app is not None and app.client_status != "archived"


def _client(db: Session, ctx, application_id: str) -> Application:
    ctx.require(Perm.AGENCY_MANAGE)
    app = db.scalar(select(Application).where(Application.id == application_id,
                                              Application.organization_id == ctx.organization_id,
                                              Application.deleted_at.is_(None)).with_for_update())
    if app is None or app.kind != "client":
        raise NotFound("Client not found")
    return app


def _app_ctx(db: Session, ctx, app: Application):
    from app.services.tenancy import resolve_app_context

    return resolve_app_context(db, ctx.user, app.id)


def _audit(db: Session, ctx, action: str, app: Application, summary: str, meta: dict | None = None) -> None:
    audit_service.record(db, f"agency.client_{action}", actor_user_id=ctx.user.id, organization_id=ctx.organization_id,
                         application_id=app.id, target_type="application", target_id=app.id, summary=summary,
                         meta=meta or {})


def _stop_all(db: Session, ctx, app: Application) -> dict[str, list[str]]:
    """Pause everything running in the workspace; returns what was paused, by kind."""
    app_ctx = _app_ctx(db, ctx, app)
    stopped: dict[str, list[str]] = {}
    for kind, (model, running, pause, _resume) in _pausers().items():
        ids = list(db.scalars(select(model.id).where(model.application_id == app.id, model.status.in_(running))))
        for item_id in ids:
            try:
                pause(db, app_ctx, item_id)
            except AppError as exc:  # finished meanwhile, or its channel is switched off: nothing to stop
                log.info("client_pause_skipped", kind=kind, id=item_id, code=getattr(exc, "code", None))
                continue
            stopped.setdefault(kind, []).append(item_id)
    db.flush()
    return stopped


def _restart(db: Session, ctx, app: Application) -> tuple[dict[str, int], list[dict]]:
    """Resume what pausing stopped (still paused, still there). Returns counts and what couldn't restart."""
    app_ctx = _app_ctx(db, ctx, app)
    items = app.paused_items or {}
    app.paused_items = None
    db.commit()  # the workspace is running again before the resume actions (some commit and queue work)
    resumed: dict[str, int] = {}
    failed: list[dict] = []
    for kind, (model, _running, _pause, resume) in _pausers().items():
        for item_id in items.get(kind) or []:
            row = db.get(model, item_id)
            if row is None or row.application_id != app.id or row.status != "paused":
                continue
            try:
                resume(db, app_ctx, item_id)
                db.commit()
            except AppError as exc:
                db.rollback()
                failed.append({"kind": kind, "id": item_id, "name": getattr(row, "name", None), "reason": str(exc)})
                continue
            resumed[kind] = resumed.get(kind, 0) + 1
    return resumed, failed


def _merge(a: dict | None, b: dict) -> dict:
    out = {k: list(v) for k, v in (a or {}).items()}
    for k, v in b.items():
        out[k] = list(dict.fromkeys([*out.get(k, []), *v]))
    return out


def _no_pending_handover(db: Session, app: Application) -> None:
    if db.scalar(select(ClientTransfer.id).where(ClientTransfer.application_id == app.id,
                                                 ClientTransfer.status == "pending").limit(1)):
        raise Conflict("Cancel the pending hand-over of this client first", code="HANDOVER_PENDING")


def pause(db: Session, ctx, application_id: str) -> dict:
    app = _client(db, ctx, application_id)
    if app.client_status != "active":
        raise Conflict("Only an active client can be paused", code="NOT_ACTIVE")
    stopped = _stop_all(db, ctx, app)
    app.client_status, app.paused_at, app.paused_items = "paused", utcnow(), stopped
    _audit(db, ctx, "paused", app, f"Paused client {app.name}", {k: len(v) for k, v in stopped.items()})
    db.commit()
    return state(app) | {"paused": {k: len(v) for k, v in stopped.items()}}


def resume(db: Session, ctx, application_id: str) -> dict:
    app = _client(db, ctx, application_id)
    if app.client_status != "paused":
        raise Conflict("Only a paused client can be resumed", code="NOT_PAUSED")
    app.client_status, app.paused_at = "active", None
    _audit(db, ctx, "resumed", app, f"Resumed client {app.name}")
    resumed, failed = _restart(db, ctx, app)
    return state(app) | {"resumed": resumed, "not_resumed": failed}


def archive(db: Session, ctx, application_id: str) -> dict:
    app = _client(db, ctx, application_id)
    if app.client_status == "archived":
        raise Conflict("This client is already archived", code="ALREADY_ARCHIVED")
    _no_pending_handover(db, app)
    if app.client_status == "active":
        app.paused_items = _merge(app.paused_items, _stop_all(db, ctx, app))
        app.paused_at = utcnow()
    app.client_status, app.archived_at = "archived", utcnow()
    _audit(db, ctx, "archived", app, f"Archived client {app.name}")
    db.commit()
    return state(app)


def restore(db: Session, ctx, application_id: str) -> dict:
    app = _client(db, ctx, application_id)
    if app.client_status != "archived":
        raise Conflict("Only an archived client can be restored", code="NOT_ARCHIVED")
    # Archived clients don't count toward the plan's workspaces, so there must be room for it again.
    plans.check_limit(db, ctx.organization_id, "applications",
                      plans.count_usage(db, ctx.organization_id, "applications"))
    app.client_status, app.archived_at, app.paused_at = "active", None, None
    _audit(db, ctx, "restored", app, f"Restored client {app.name}")
    resumed, failed = _restart(db, ctx, app)
    return state(app) | {"resumed": resumed, "not_resumed": failed}


def deletes_on(app: Application) -> datetime | None:
    return app.archived_at + timedelta(days=ARCHIVE_DAYS) if app.archived_at else None


def state(app: Application) -> dict:
    d = deletes_on(app)
    return {"id": app.id, "client_status": app.client_status,
            "paused_at": app.paused_at.isoformat() if app.paused_at else None,
            "archived_at": app.archived_at.isoformat() if app.archived_at else None,
            "deletes_on": d.isoformat() if d else None}


def purge_archived(db: Session, now: datetime | None = None) -> dict:
    """Daily: delete clients archived ARCHIVE_DAYS ago, and remind owners and admins WARN_DAYS before."""
    from app.services.agency.budgets import _notify
    from app.services.application_service import soft_delete

    now = now or utcnow()
    due = list(db.scalars(select(Application).where(
        Application.client_status == "archived", Application.deleted_at.is_(None),
        Application.archived_at <= now - timedelta(days=ARCHIVE_DAYS))))
    for app in due:
        soft_delete(db, app, actor_user_id=None,
                    summary=f"Deleted archived client {app.name} ({ARCHIVE_DAYS} days after archiving)")
    # The reminder goes once: the daily run whose day falls WARN_DAYS before the deletion.
    lo = now - timedelta(days=ARCHIVE_DAYS - WARN_DAYS)
    warn = list(db.scalars(select(Application).where(
        Application.client_status == "archived", Application.deleted_at.is_(None),
        Application.archived_at <= lo, Application.archived_at > lo - timedelta(days=1))))
    for app in warn:
        _notify(db, app, level="warning", type_="client_archive_deleting",
                title=f"{app.name} will be deleted in {WARN_DAYS} days",
                body=f"This archived client is deleted with all its data on {deletes_on(app):%d %b %Y}. Restore "
                     "it on the Clients page to keep it, or export what you need first.")
    db.commit()
    return {"deleted": len(due), "warned": len(warn)}
