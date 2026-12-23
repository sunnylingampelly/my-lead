"""Moving a workspace between organizations (docs/AGENCY_MODEL.md 6.5, Phase 4).

- Hand over ("out"): an agency hands a client workspace to the client. The agency enters the client's email; the
  client opens the link signed in with that email and takes the workspace into a new organization of their own (or
  one they already own). The agency loses access.
- Join an agency ("in"): the owner of a business's organization invites an agency to run one of its workspaces. An
  owner or admin of an organization on the Agency plan accepts, and the workspace becomes one of its clients; the
  business's owner keeps a client login to it.

The move is one transaction. Every table with both `organization_id` and `application_id` moves, found from the model
metadata so a new module can't be forgotten (tests/test_agency_transfers.py fails if a table is left behind), except:
- STAY: the old organization's money and history (wallet transactions, the audit log, its support tickets).
- DROP: the old organization's own access and wiring (workspace members, API keys, client reports, notifications,
  half-finished mailbox connections, Slack channels of its Slack workspace).
A workspace with money held for a running campaign can't move until the campaign finishes.
"""
from datetime import timedelta
from html import escape

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import Conflict, Forbidden, NotFound, ValidationFailed
from app.core.logging import get_logger
from app.core.permissions import Perm, Role
from app.core.security import generate_token, hash_token
from app.models import Application, ApplicationMember, Organization, OrganizationMember, User
from app.models.agency import AppTemplate, ClientTransfer
from app.models.base import Base
from app.services import audit_service
from app.services.billing import plans
from app.utils.time import utcnow

log = get_logger(__name__)

TTL = timedelta(days=14)
STAY = frozenset({"wallet_transactions", "audit_logs", "support_tickets"})
DROP = frozenset({"application_members", "api_keys", "client_reports", "notifications", "outreach_oauth_states",
                  "ai_agent_slack_destinations"})


def scoped_tables() -> list:
    """Every table that belongs to one workspace of one organization."""
    import app.models  # noqa: F401  (every model registered)

    return [t for t in Base.metadata.sorted_tables
            if "organization_id" in t.columns and "application_id" in t.columns]


# ------------------------------------------------------------------ helpers


def _norm_email(email: str) -> str:
    from app.utils.contact_normalize import InvalidValue, normalize_email

    try:
        return normalize_email(email)
    except InvalidValue as exc:
        raise ValidationFailed("Enter a valid email address", code="INVALID_EMAIL") from exc


def _app(db: Session, organization_id: str, application_id: str) -> Application:
    app = db.scalar(select(Application).where(Application.id == application_id,
                                              Application.organization_id == organization_id,
                                              Application.deleted_at.is_(None)))
    if app is None:
        raise NotFound("Workspace not found")
    return app


def _out(t: ClientTransfer, app: Application | None = None, org: Organization | None = None) -> dict:
    return {"id": t.id, "direction": t.direction, "email": t.email, "status": t.status,
            "application_id": t.application_id, "application_name": app.name if app else None,
            "from_organization_id": t.from_organization_id, "from_organization_name": org.name if org else None,
            "expires_at": t.expires_at, "created_at": t.created_at, "completed_at": t.completed_at}


def _send(db: Session, t: ClientTransfer, token: str, app: Application, org: Organization, sender: User) -> None:
    from app.services import mail_templates as mt
    from app.services.notifications import enqueue_system_email

    url = f"{settings.FRONTEND_URL.rstrip('/')}/transfer/{token}"
    who = sender.full_name or sender.email
    if t.direction == "out":
        subject = f"{org.name} is handing {app.name} over to you"
        intro = (f"{escape(who)} at <strong>{escape(org.name)}</strong> is handing the workspace "
                 f"<strong>{escape(app.name)}</strong> over to you: every contact, deal, conversation, form and "
                 f"setting moves into an account of your own, and {escape(org.name)} no longer has access.")
        cta = "Take over the workspace"
    else:
        subject = f"{org.name} invites your agency to run {app.name}"
        intro = (f"{escape(who)} at <strong>{escape(org.name)}</strong> invites your agency to run their "
                 f"workspace <strong>{escape(app.name)}</strong>. It moves into your agency as a client, and "
                 f"{escape(org.name)} keeps a client login to it.")
        cta = "Review and accept"
    html = mt.render(title=subject, body_html=mt.p(intro) + mt.p(
        f"Sign in (or create an account) with this email address to accept. The link works for "
        f"{TTL.days} days."), preheader=subject, cta=(cta, url))
    text = mt._text(f"{who} at {org.name}: {subject}.", f"{cta}: {url}")
    enqueue_system_email(f"client_transfer_{t.direction}", t.email, None,
                         mt.RenderedEmail(subject=subject[:200], html=html, text=text))


def _start(db: Session, ctx, app: Application, email: str, direction: str) -> tuple[ClientTransfer, str]:
    email = _norm_email(email)
    open_ = db.scalars(select(ClientTransfer).where(ClientTransfer.application_id == app.id,
                                                    ClientTransfer.status == "pending"))
    for old in open_:
        old.status = "cancelled"
    token = generate_token()
    t = ClientTransfer(application_id=app.id, from_organization_id=ctx.organization_id, direction=direction,
                       email=email, status="pending", token_hash=hash_token(token), expires_at=utcnow() + TTL,
                       requested_by_id=ctx.user.id, moved={})
    db.add(t)
    db.flush()
    audit_service.record(db, f"agency.transfer_{direction}_started", actor_user_id=ctx.user.id,
                         organization_id=ctx.organization_id, application_id=app.id, target_type="client_transfer",
                         target_id=t.id, summary=(f"Started handing {app.name} over to its client" if direction == "out"
                                                  else f"Invited an agency to run {app.name}"))
    return t, token


# ------------------------------------------------------------------ start, list, cancel


def start_handover(db: Session, ctx, application_id: str, email: str) -> dict:
    """An agency hands a client workspace over to the client (only the agency starts one)."""
    ctx.require(Perm.AGENCY_MANAGE)
    plans.require_feature(db, ctx.organization_id, "agency")
    app = _app(db, ctx.organization_id, application_id)
    if app.kind != "client":
        raise ValidationFailed("Only a client workspace can be handed over", code="NOT_A_CLIENT")
    if app.client_status != "active":
        raise ValidationFailed("Resume or restore this client before handing it over", code="CLIENT_ON_HOLD")
    t, token = _start(db, ctx, app, email, "out")
    db.commit()
    _send(db, t, token, app, db.get(Organization, ctx.organization_id), ctx.user)
    return _out(t, app)


def start_join(db: Session, ctx, application_id: str, email: str) -> dict:
    """The owner of a business's organization invites an agency to run one of its workspaces."""
    if ctx.role != Role.OWNER or ctx.support:
        raise Forbidden("Only the organization's owner can hand a workspace to an agency", code="OWNER_ONLY")
    app = _app(db, ctx.organization_id, application_id)
    if app.kind == "client":
        raise ValidationFailed("This is already one of your agency's clients", code="ALREADY_CLIENT")
    t, token = _start(db, ctx, app, email, "in")
    db.commit()
    _send(db, t, token, app, db.get(Organization, ctx.organization_id), ctx.user)
    return _out(t, app)


def pending(db: Session, ctx, application_id: str) -> dict | None:
    app = _app(db, ctx.organization_id, application_id)
    t = db.scalar(select(ClientTransfer).where(ClientTransfer.application_id == app.id,
                                               ClientTransfer.from_organization_id == ctx.organization_id,
                                               ClientTransfer.status == "pending",
                                               ClientTransfer.expires_at > utcnow())
                  .order_by(ClientTransfer.created_at.desc()).limit(1))
    return _out(t, app) if t else None


def cancel(db: Session, ctx, application_id: str) -> None:
    app = _app(db, ctx.organization_id, application_id)
    t = db.scalar(select(ClientTransfer).where(ClientTransfer.application_id == app.id,
                                               ClientTransfer.from_organization_id == ctx.organization_id,
                                               ClientTransfer.status == "pending"))
    if t is None:
        raise NotFound("Nothing to cancel")
    if t.direction == "out":
        ctx.require(Perm.AGENCY_MANAGE)
    elif ctx.role != Role.OWNER or ctx.support:
        raise Forbidden("Only the organization's owner can do this", code="OWNER_ONLY")
    t.status = "cancelled"
    audit_service.record(db, "agency.transfer_cancelled", actor_user_id=ctx.user.id,
                         organization_id=ctx.organization_id, application_id=app.id, target_type="client_transfer",
                         target_id=t.id, summary=f"Cancelled moving {app.name}")
    db.commit()


# ------------------------------------------------------------------ the receiving side


def _by_token(db: Session, token: str, *, lock: bool = False) -> ClientTransfer:
    q = select(ClientTransfer).where(ClientTransfer.token_hash == hash_token(token or ""))
    t = db.scalar(q.with_for_update() if lock else q)
    if t is None or t.status != "pending" or t.expires_at <= utcnow():
        raise NotFound("This link has expired or was already used", code="TRANSFER_INVALID")
    return t


def _check_person(t: ClientTransfer, user: User) -> None:
    if (user.email or "").lower() != t.email:
        raise Forbidden(f"This link is for {t.email}. Sign in with that email address to accept it.",
                        code="TRANSFER_WRONG_ACCOUNT")
    if not user.email_verified:
        raise Forbidden("Verify your email address first", code="EMAIL_NOT_VERIFIED")


def _targets(db: Session, t: ClientTransfer, user: User) -> list[dict]:
    """Organizations the person can take the workspace into."""
    roles = (Role.OWNER.value,) if t.direction == "out" else (Role.OWNER.value, Role.ADMIN.value)
    rows = db.execute(select(Organization).join(OrganizationMember, OrganizationMember.organization_id == Organization.id)
                      .where(OrganizationMember.user_id == user.id, OrganizationMember.role_key.in_(roles),
                             Organization.id != t.from_organization_id)
                      .order_by(Organization.name)).scalars().all()
    if t.direction == "in":
        rows = [o for o in rows if plans.has_feature(db, o.id, "agency")]
    return [{"id": o.id, "name": o.name} for o in rows]


def preview(db: Session, user: User, token: str) -> dict:
    t = _by_token(db, token)
    _check_person(t, user)
    app = db.get(Application, t.application_id)
    org = db.get(Organization, t.from_organization_id)
    counts = {"contacts": _count(db, "contacts", app.id), "deals": _count(db, "crm_deals", app.id),
              "forms": _count(db, "lead_forms", app.id), "conversations": _count(db, "chat_conversations", app.id)}
    return {**_out(t, app, org), "counts": counts, "targets": _targets(db, t, user),
            "can_create_organization": t.direction == "out"}


def _count(db: Session, table: str, application_id: str) -> int:
    tbl = Base.metadata.tables[table]
    return db.scalar(select(func.count()).select_from(tbl).where(tbl.c.application_id == application_id)) or 0


def accept(db: Session, user: User, token: str, *, organization_id: str | None = None,
           new_organization_name: str | None = None, ip: str | None = None) -> dict:
    t = _by_token(db, token, lock=True)
    _check_person(t, user)
    app = db.scalar(select(Application).where(Application.id == t.application_id).with_for_update())
    if app is None or app.deleted_at is not None or app.organization_id != t.from_organization_id:
        raise NotFound("This workspace is no longer available", code="TRANSFER_INVALID")
    from app.models.billing import WalletHold

    if db.scalar(select(WalletHold.id).where(WalletHold.application_id == app.id, WalletHold.status == "open")
                 .limit(1)):
        raise Conflict("A campaign in this workspace is still sending. Try again when it has finished.",
                       code="TRANSFER_BUSY")

    if organization_id:
        if organization_id not in {o["id"] for o in _targets(db, t, user)}:
            raise Forbidden("You can't move the workspace into that organization", code="TRANSFER_TARGET")
        target = db.get(Organization, organization_id)
    elif t.direction == "out":
        from app.schemas.organization import OrganizationCreate
        from app.services import organization_service

        name = (new_organization_name or "").strip() or app.client_company or app.name
        target = organization_service.create_organization(db, user, OrganizationCreate(name=name[:120]), ip=ip)
    else:
        raise ValidationFailed("Choose the agency to add the workspace to", code="TRANSFER_TARGET")
    used = db.scalar(select(func.count(Application.id)).where(Application.organization_id == target.id,
                                                             Application.deleted_at.is_(None))) or 0
    plans.check_limit(db, target.id, "applications", used)

    source = db.get(Organization, t.from_organization_id)
    old_members = list(db.scalars(select(ApplicationMember.user_id).where(ApplicationMember.application_id == app.id)))
    moved = move(db, app, target.id)
    if t.direction == "out":
        _after_handover(db, app, source, target, user, old_members)
    else:
        _after_join(db, app, source, target, t)
    t.status, t.to_organization_id, t.accepted_by_id = "done", target.id, user.id
    t.completed_at, t.moved = utcnow(), moved
    for org_id, summary in ((source.id, f"{app.name} moved to {target.name}"),
                            (target.id, f"{app.name} moved here from {source.name}")):
        audit_service.record(db, f"agency.transfer_{t.direction}_done", actor_user_id=user.id, organization_id=org_id,
                             application_id=app.id, target_type="client_transfer", target_id=t.id, summary=summary,
                             ip_address=ip, meta={"rows": sum(moved.values()), "tables": len(moved)})
    db.commit()
    from app.core import host_org

    host_org.clear()
    log.info("client_transfer_done", transfer_id=t.id, direction=t.direction, rows=sum(moved.values()))
    return {"organization_id": target.id, "application_id": app.id}


# ------------------------------------------------------------------ the move


def move(db: Session, app: Application, to_organization_id: str) -> dict[str, int]:
    """Move one workspace and everything in it to another organization. Returns rows moved per table."""
    from app.models.ai_team import AiAgent

    old = app.organization_id
    moved: dict[str, int] = {}
    # The old organization's Slack workspace stays with it (its channels are in DROP).
    for agent in db.scalars(select(AiAgent).where(AiAgent.application_id == app.id)):
        dest = dict(agent.destinations or {})
        if dest.get("email_user_ids"):
            dest["email_user_ids"] = []  # people of the old organization
            agent.destinations = dest
    for table in scoped_tables():
        if table.name in STAY:
            continue
        where = (table.c.application_id == app.id) & (table.c.organization_id == old)
        if table.name in DROP:
            db.execute(delete(table).where(where))
            continue
        n = db.execute(update(table).where(where).values(organization_id=to_organization_id)).rowcount
        if n:
            moved[table.name] = n
    db.execute(update(AppTemplate).where(AppTemplate.source_application_id == app.id)
               .values(source_application_id=None))
    taken = set(db.scalars(select(Application.slug).where(Application.organization_id == to_organization_id)))
    slug, i = app.slug, 2
    while slug in taken:
        slug, i = f"{app.slug[:74]}-{i}", i + 1
    app.organization_id, app.slug = to_organization_id, slug
    db.flush()
    return moved


def _after_handover(db: Session, app: Application, source: Organization, target: Organization, user: User,
                    old_members: list[str]) -> None:
    """The workspace is the client's own now: no agency fields, and the client's other logins come along."""
    clients = set(db.scalars(select(OrganizationMember.user_id).where(
        OrganizationMember.organization_id == source.id, OrganizationMember.role_key == Role.CLIENT.value,
        OrganizationMember.user_id.in_(old_members or [""]))))
    app.kind, app.client_status = "own", "active"
    app.paused_at = app.paused_items = app.archived_at = None
    app.client_company = app.client_contact_email = None
    app.budget_monthly, app.budget_mode = None, "warn"
    app.budget_alert_month = app.budget_reached_month = None
    app.markup_pct = app.retainer_amount = None
    for uid in clients - {user.id}:
        if not db.scalar(select(OrganizationMember.id).where(OrganizationMember.organization_id == target.id,
                                                             OrganizationMember.user_id == uid)):
            db.add(OrganizationMember(organization_id=target.id, user_id=uid,
                                      role_key=Role.APPLICATION_MANAGER.value))
        db.add(ApplicationMember(organization_id=target.id, application_id=app.id, user_id=uid))
    # Client logins that had only this workspace leave the agency.
    for uid in clients:
        others = db.scalar(select(func.count(ApplicationMember.id)).where(
            ApplicationMember.organization_id == source.id, ApplicationMember.user_id == uid)) or 0
        if not others:
            db.execute(delete(OrganizationMember).where(OrganizationMember.organization_id == source.id,
                                                        OrganizationMember.user_id == uid))


def _after_join(db: Session, app: Application, source: Organization, target: Organization,
                t: ClientTransfer) -> None:
    """The workspace is one of the agency's clients; the business's owner keeps a client login to it."""
    app.kind, app.client_status = "client", "active"
    app.paused_at = app.paused_items = app.archived_at = None
    app.client_company = source.name
    owner = db.get(User, t.requested_by_id) if t.requested_by_id else None
    app.client_contact_email = owner.email.lower() if owner and owner.email else None
    if owner is None:
        return
    member = db.scalar(select(OrganizationMember).where(OrganizationMember.organization_id == target.id,
                                                        OrganizationMember.user_id == owner.id))
    if member is None:
        db.add(OrganizationMember(organization_id=target.id, user_id=owner.id, role_key=Role.CLIENT.value))
    if member is None or member.role_key not in (Role.OWNER.value, Role.ADMIN.value):
        db.add(ApplicationMember(organization_id=target.id, application_id=app.id, user_id=owner.id))
