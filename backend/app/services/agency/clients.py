"""Client workspaces for agencies (docs/AGENCY_MODEL.md, Phase 1).

A client is an application with kind="client" in the agency's organization. The Clients dashboard shows every client
the person can open (owners and admins: all; account managers: the ones they are members of) with this month's
figures, budget and problems. Figures come from a few grouped queries, not one query per client.
"""
from datetime import datetime, timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import NotFound, ValidationFailed
from app.core.permissions import Perm, Role
from app.models import Application, ApplicationMember, Contact, Invitation, OrganizationMember
from app.models.billing import WalletTransaction
from app.models.booking import Booking
from app.models.chat import ChatConversation
from app.models.crm import Deal
from app.models.voice import VoiceCall
from app.services import audit_service
from app.services.agency import budgets, lifecycle
from app.services.billing import plans
from app.services.billing import wallet as wl
from app.utils.time import utcnow

BUDGET_MAX = Decimal("100000000")


def _visible_apps(db: Session, ctx) -> list[Application]:
    q = select(Application).where(Application.organization_id == ctx.organization_id,
                                  Application.deleted_at.is_(None))
    if not ctx.is_org_wide:
        q = q.where(Application.id.in_(select(ApplicationMember.application_id).where(
            ApplicationMember.organization_id == ctx.organization_id, ApplicationMember.user_id == ctx.user.id)))
    return list(db.scalars(q.order_by(Application.name)))


def _grouped(db: Session, query) -> dict:
    return {row[0]: row[1:] if len(row) > 2 else row[1] for row in db.execute(query).all()}


def dashboard(db: Session, ctx, now: datetime | None = None) -> dict:
    """Every client (and the agency's own workspaces) with this month's figures, budget and problems."""
    ctx.require(Perm.AGENCY_READ)
    now = now or utcnow()
    apps = _visible_apps(db, ctx)
    ids = [a.id for a in apps]
    w = wl.get_wallet(db, ctx.organization_id)
    out = {"currency": w.currency, "plan": plans.current_plan(db, ctx.organization_id)["key"],
           "can_manage": ctx.has(Perm.AGENCY_MANAGE), "clients": [], "own": [], "archived": [],
           "voice_enabled": bool(settings.VOICE_ENABLED),  # AI calls are "coming soon" while off
           "limits": {"applications": plans.limit(db, ctx.organization_id, "applications"),
                      "client_logins": plans.limit(db, ctx.organization_id, "client_logins")},
           "usage": {"applications": plans.count_usage(db, ctx.organization_id, "applications"),
                     "client_logins": plans.count_usage(db, ctx.organization_id, "client_logins")}}
    if not ids:
        out["totals"] = _totals([])
        return out
    d7, d30, month = now - timedelta(days=7), now - timedelta(days=30), budgets.month_start(now)
    in_apps = lambda col: col.in_(ids)  # noqa: E731

    leads_7 = _grouped(db, select(Contact.application_id, func.count(Contact.id)).where(
        in_apps(Contact.application_id), Contact.created_at >= d7).group_by(Contact.application_id))
    leads_30 = _grouped(db, select(Contact.application_id, func.count(Contact.id)).where(
        in_apps(Contact.application_id), Contact.created_at >= d30).group_by(Contact.application_id))
    last_lead = _grouped(db, select(Contact.application_id, func.max(Contact.created_at)).where(
        in_apps(Contact.application_id)).group_by(Contact.application_id))
    waiting = _grouped(db, select(ChatConversation.application_id, func.count(ChatConversation.id)).where(
        in_apps(ChatConversation.application_id), ChatConversation.status == "waiting")
        .group_by(ChatConversation.application_id))
    bookings = _grouped(db, select(Booking.application_id, func.count(Booking.id)).where(
        in_apps(Booking.application_id), Booking.created_at >= d30, Booking.status != "cancelled")
        .group_by(Booking.application_id))
    calls = _grouped(db, select(VoiceCall.application_id, func.count(VoiceCall.id)).where(
        in_apps(VoiceCall.application_id), VoiceCall.created_at >= d30).group_by(VoiceCall.application_id))
    won = _grouped(db, select(Deal.application_id, func.count(Deal.id), func.coalesce(func.sum(Deal.amount), 0),
                              func.max(Deal.currency), func.count(func.distinct(Deal.currency))).where(
        in_apps(Deal.application_id), Deal.status == "won", Deal.closed_at >= d30).group_by(Deal.application_id))
    spend = _grouped(db, select(WalletTransaction.application_id, func.coalesce(func.sum(WalletTransaction.amount), 0))
                     .where(in_apps(WalletTransaction.application_id),
                            WalletTransaction.type.in_(budgets.SPEND_TYPES), WalletTransaction.created_at >= month)
                     .group_by(WalletTransaction.application_id))
    holds = budgets.held_left(db, ids)
    logins = _grouped(db, select(ApplicationMember.application_id, func.count(ApplicationMember.id))
                      .join(OrganizationMember, (OrganizationMember.user_id == ApplicationMember.user_id)
                            & (OrganizationMember.organization_id == ApplicationMember.organization_id))
                      .where(in_apps(ApplicationMember.application_id), OrganizationMember.role_key == Role.CLIENT.value)
                      .group_by(ApplicationMember.application_id))
    invited: dict[str, int] = {}  # pending Client invitations per workspace (application_ids is JSON)
    for app_ids in db.scalars(select(Invitation.application_ids).where(
            Invitation.organization_id == ctx.organization_id, Invitation.role_key == Role.CLIENT.value,
            Invitation.status == "pending", Invitation.expires_at > now)):
        for app_id in set(app_ids or []) & set(ids):
            invited[app_id] = invited.get(app_id, 0) + 1

    for a in apps:
        spent = max(Decimal(0), -Decimal(str(spend.get(a.id, 0)))) + Decimal(str(holds.get(a.id, 0)))
        won_row = won.get(a.id)
        row = {
            "id": a.id, "name": a.name, "color": a.color, "kind": a.kind, "client_company": a.client_company,
            "client_contact_email": a.client_contact_email, "created_at": a.created_at.isoformat(),
            "leads_7d": leads_7.get(a.id, 0), "leads_30d": leads_30.get(a.id, 0),
            "last_lead_at": last_lead[a.id].isoformat() if last_lead.get(a.id) else None,
            "waiting_conversations": waiting.get(a.id, 0), "bookings_30d": bookings.get(a.id, 0),
            "calls_30d": calls.get(a.id, 0),
            "deals_won_30d": int(won_row[0]) if won_row else 0,
            # A value only when the deals share one currency (amounts in different currencies don't add up).
            "won_value_30d": float(won_row[1]) if won_row and won_row[3] == 1 else 0.0,
            "won_currency": won_row[2] if won_row and won_row[3] == 1 else None,
            "spend_month": float(spent), "client_logins": logins.get(a.id, 0),
            "invitations_pending": invited.get(a.id, 0),
            "budget": _budget(a, spent),
            "markup_pct": float(a.markup_pct) if a.markup_pct is not None else None,
            "retainer_amount": float(a.retainer_amount) if a.retainer_amount is not None else None,
        }
        row.update({k: v for k, v in lifecycle.state(a).items() if k != "id"})
        row["flags"] = _flags(a, row, now)
        out["archived" if a.client_status == "archived" else "clients" if a.kind == "client" else "own"].append(row)
    out["totals"] = _totals(out["clients"])
    return out


def _budget(a: Application, spent: Decimal) -> dict | None:
    if a.budget_monthly is None:
        return None
    budget = Decimal(str(a.budget_monthly))
    return {"budget": float(budget), "mode": a.budget_mode, "spent": float(spent),
            "left": float(max(Decimal(0), budget - spent)),
            "percent": float(min(Decimal(999), spent / budget * 100)) if budget > 0 else 100.0,
            "reached": spent >= budget}


def _flags(a: Application, row: dict, now: datetime) -> list[dict]:
    flags = []
    if a.client_status == "archived":
        return flags
    if a.client_status == "paused":
        flags.append({"key": "paused", "level": "info",
                      "label": "Paused: nothing is sent; forms and chat still collect leads"})
        return flags
    b = row["budget"]
    if b and b["reached"]:
        flags.append({"key": "budget_reached", "level": "error" if b["mode"] == "stop" else "warning",
                      "label": "Budget used up" + (": spending paused" if b["mode"] == "stop" else "")})
    elif b and b["percent"] >= 80:
        flags.append({"key": "budget_80", "level": "warning", "label": f"{round(b['percent'])}% of budget used"})
    if row["leads_7d"] == 0 and a.created_at and a.created_at <= now - timedelta(days=7):
        flags.append({"key": "no_leads", "level": "warning", "label": "No new leads in 7 days"})
    if row["waiting_conversations"] >= 5:
        flags.append({"key": "waiting", "level": "info",
                      "label": f"{row['waiting_conversations']} conversations waiting for a reply"})
    if a.kind == "client" and row["client_logins"] == 0:
        flags.append({"key": "no_login", "level": "info", "label": "Invitation not accepted yet"
                      if row["invitations_pending"] else "Client hasn't been invited"})
    return flags


def _totals(rows: list[dict]) -> dict:
    keys = ("leads_7d", "leads_30d", "waiting_conversations", "bookings_30d", "calls_30d", "deals_won_30d")
    out = {k: sum(r[k] for r in rows) for k in keys}
    out["spend_month"] = round(sum(r["spend_month"] for r in rows), 2)
    out["clients"] = len(rows)
    out["needs_attention"] = sum(1 for r in rows if any(f["level"] in ("error", "warning") for f in r["flags"]))
    return out


# ------------------------------------------------------------------ adding and changing clients


def _clean_budget(amount, mode: str | None) -> tuple[Decimal | None, str]:
    if mode not in (None, "warn", "stop"):
        raise ValidationFailed("Choose whether the budget only warns or stops spending", code="INVALID_BUDGET")
    if amount is None:
        return None, mode or "warn"
    value = Decimal(str(amount)).quantize(Decimal("0.01"))
    if value < 0 or value > BUDGET_MAX:
        raise ValidationFailed("Enter a monthly budget of 0 or more", code="INVALID_BUDGET")
    return value, mode or "warn"


def create_client(db: Session, ctx, data: dict) -> Application:
    """A new client workspace, optionally with a budget and an invitation for the client."""
    from app.schemas.application import ApplicationCreate
    from app.services import application_service

    ctx.require(Perm.AGENCY_MANAGE)
    plans.require_feature(db, ctx.organization_id, "agency")
    budget, mode = _clean_budget(data.get("budget_monthly"), data.get("budget_mode"))
    app = application_service.create_application(db, ctx, ApplicationCreate(
        organization_id=ctx.organization_id, name=data["name"], color=data.get("color") or "indigo",
        timezone=data.get("timezone") or "UTC", default_country=data.get("default_country"),
        description=data.get("description")))
    app.kind = "client"
    app.client_company = (data.get("client_company") or "").strip() or None
    app.client_contact_email = (data.get("client_contact_email") or "").strip().lower() or None
    app.budget_monthly, app.budget_mode = budget, mode
    db.flush()
    audit_service.record(db, "agency.client_created", actor_user_id=ctx.user.id, organization_id=ctx.organization_id,
                         application_id=app.id, target_type="application", target_id=app.id,
                         summary=f"Added client {app.name}",
                         meta={"budget": float(budget) if budget is not None else None, "mode": mode})
    return app


def _num(x) -> float | None:
    return float(x) if x is not None else None


def update_client(db: Session, ctx, application_id: str, data: dict) -> Application:
    """Change a workspace's client details, kind or budget. Only the fields given change."""
    ctx.require(Perm.AGENCY_MANAGE)
    plans.require_feature(db, ctx.organization_id, "agency")
    app = db.scalar(select(Application).where(Application.id == application_id,
                                              Application.organization_id == ctx.organization_id,
                                              Application.deleted_at.is_(None)))
    if app is None:
        raise NotFound("Workspace not found")
    before = {"kind": app.kind, "client_company": app.client_company,
              "client_contact_email_set": bool(app.client_contact_email),  # no personal data in the audit log
              "budget_monthly": float(app.budget_monthly) if app.budget_monthly is not None else None,
              "budget_mode": app.budget_mode, "markup_pct": _num(app.markup_pct),
              "retainer_amount": _num(app.retainer_amount)}
    if "kind" in data and data["kind"] is not None:
        if data["kind"] not in ("client", "own"):
            raise ValidationFailed("Choose client or own workspace", code="INVALID_KIND")
        app.kind = data["kind"]
    if "client_company" in data:
        app.client_company = (data["client_company"] or "").strip() or None
    if "client_contact_email" in data:
        app.client_contact_email = (data["client_contact_email"] or "").strip().lower() or None
    if "budget_monthly" in data or "budget_mode" in data:
        amount = data["budget_monthly"] if "budget_monthly" in data else app.budget_monthly
        budget, mode = _clean_budget(amount, data.get("budget_mode") or app.budget_mode)
        if budget != (Decimal(str(app.budget_monthly)) if app.budget_monthly is not None else None):
            # A new budget starts its alerts afresh this month.
            app.budget_alert_month = app.budget_reached_month = None
        app.budget_monthly, app.budget_mode = budget, mode
    # Rebilling (rebilling.py): the markup on usage and the monthly retainer the agency charges this client.
    if "markup_pct" in data:
        app.markup_pct = data["markup_pct"]
    if "retainer_amount" in data:
        app.retainer_amount = data["retainer_amount"]
    after = {"kind": app.kind, "client_company": app.client_company,
             "client_contact_email_set": bool(app.client_contact_email),  # no personal data in the audit log
             "budget_monthly": float(app.budget_monthly) if app.budget_monthly is not None else None,
             "budget_mode": app.budget_mode, "markup_pct": _num(app.markup_pct),
             "retainer_amount": _num(app.retainer_amount)}
    if after != before:
        audit_service.record(db, "agency.client_updated", actor_user_id=ctx.user.id,
                             organization_id=ctx.organization_id, application_id=app.id, target_type="application",
                             target_id=app.id, summary=f"Changed client details of {app.name}",
                             meta={"before": before, "after": after})
    db.flush()
    return app


def statement(db: Session, ctx, month: str) -> dict:
    """What each workspace cost in a month ("YYYY-MM"), by channel: for billing clients on."""
    ctx.require(Perm.AGENCY_READ)
    try:
        start = datetime.strptime(month, "%Y-%m")
    except ValueError as exc:
        raise ValidationFailed("Choose a month as YYYY-MM", code="INVALID_MONTH") from exc
    end = (start.replace(day=28) + timedelta(days=4)).replace(day=1)
    apps = {a.id: a for a in _visible_apps(db, ctx)}
    w = wl.get_wallet(db, ctx.organization_id)
    rows: dict[str, dict] = {}
    q = (select(WalletTransaction.application_id, WalletTransaction.type, WalletTransaction.channel,
                func.coalesce(func.sum(WalletTransaction.amount), 0))
         .where(WalletTransaction.organization_id == ctx.organization_id,
                WalletTransaction.application_id.in_(list(apps) or [""]),
                WalletTransaction.type.in_(budgets.SPEND_TYPES),
                WalletTransaction.created_at >= start, WalletTransaction.created_at < end)
         .group_by(WalletTransaction.application_id, WalletTransaction.type, WalletTransaction.channel))
    for app_id, type_, channel, total in db.execute(q).all():
        a = apps[app_id]
        r = rows.setdefault(app_id, {"id": app_id, "name": a.name, "kind": a.kind, "client_company": a.client_company,
                                     "by_channel": {}, "total": 0.0})
        key = channel or ("fees" if type_ == "recurring" else "other")
        cost = float(-Decimal(str(total)))
        r["by_channel"][key] = round(r["by_channel"].get(key, 0.0) + cost, 2)
        r["total"] = round(r["total"] + cost, 2)
    return {"month": month, "currency": w.currency,
            "rows": sorted(rows.values(), key=lambda r: (r["kind"] != "client", -r["total"])),
            "total": round(sum(r["total"] for r in rows.values()), 2)}


# ------------------------------------------------------------------ industry setup packs for new clients


def setup_packs() -> list[dict]:
    """The built-in industry setup packs, offered beside saved templates when adding a client."""
    from app.services.onboarding.packs import INDUSTRIES, PACKS

    return [{"key": k, "label": INDUSTRIES[k]} for k in PACKS if k in INDUSTRIES]


def apply_setup_pack(db: Session, ctx, app: Application, industry: str) -> dict:
    """Apply a built-in industry pack (every item) to a new client workspace, as its owner would from onboarding."""
    from app.services.onboarding import service as onboarding
    from app.services.onboarding.packs import ITEMS
    from app.services.tenancy import resolve_app_context

    app_ctx = resolve_app_context(db, ctx.user, app.id)
    out = onboarding.apply(db, app_ctx, industry, list(ITEMS))
    added = {r["label"]: max(1, len(r["created"] or ())) for r in out["results"]
             if r["status"] in ("created", "updated", "partial")}
    return {"application_id": app.id, "added": added, "todo": [], "pack": out["industry"]}
