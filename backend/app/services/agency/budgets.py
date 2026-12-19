"""Monthly spending budgets per workspace (agencies give each client one).

* A budget is in the wallet currency and covers one calendar month (UTC). Spend is what the workspace's ledger
  entries cost this month (usage and recurring fees, less refunds), plus what is still held for its running
  campaigns (a hold less the part of it already charged, so a running campaign isn't counted twice).
* "warn": owners and admins are alerted at 80% and at 100%, once each a month. Nothing is blocked.
* "stop": the same alerts, and once the budget is used up the workspace can't start anything that costs money.
  wallet.available(db, w, application_id) returns no more than what is left of the budget, so every gate that
  checks the wallet for a workspace also respects its budget; require() raises a clear BUDGET_REACHED error for
  gates that explain themselves. Usage that has already happened (minutes of a call in progress) is still charged.
"""
from datetime import datetime
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import ValidationFailed
from app.models import Application, OrganizationMember
from app.models.billing import UsageSettlement, WalletHold, WalletTransaction
from app.utils.time import utcnow

SPEND_TYPES = ("usage", "recurring", "refund")
ALERT_AT = Decimal("0.8")


def month_start(now: datetime | None = None) -> datetime:
    return (now or utcnow()).replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def month_key(now: datetime | None = None) -> str:
    return f"{(now or utcnow()):%Y-%m}"


def _dec(x) -> Decimal:
    return Decimal(str(x or 0))


def spent(db: Session, application_id: str, now: datetime | None = None) -> Decimal:
    """What the workspace's ledger entries cost this month (a positive amount)."""
    total = db.scalar(select(func.coalesce(func.sum(WalletTransaction.amount), 0)).where(
        WalletTransaction.application_id == application_id, WalletTransaction.type.in_(SPEND_TYPES),
        WalletTransaction.created_at >= month_start(now)))
    return max(Decimal(0), -_dec(total))


def held_left(db: Session, application_ids: list[str]) -> dict[str, Decimal]:
    """Per workspace: what its open campaign holds may still cost. A hold reserves a campaign's whole estimate
    and is released only when the campaign ends, while its usage is charged as it runs; the part already charged
    (UsageSettlement, in the wallet currency like the hold) is in spent(), so only the rest counts here."""
    if not application_ids:
        return {}
    holds = db.execute(select(WalletHold.application_id, WalletHold.reference_type, WalletHold.reference_id,
                              WalletHold.amount).where(WalletHold.application_id.in_(application_ids),
                                                       WalletHold.status == "open")).all()
    if not holds:
        return {}
    charged = {(s.channel, s.campaign_id): _dec(s.charged) for s in db.scalars(select(UsageSettlement).where(
        UsageSettlement.campaign_id.in_({h.reference_id for h in holds})))}
    out: dict[str, Decimal] = {}
    for app_id, ref_type, ref_id, amount in holds:
        done = charged.get((ref_type.removesuffix("_campaign"), ref_id), Decimal(0))
        out[app_id] = out.get(app_id, Decimal(0)) + max(Decimal(0), _dec(amount) - done)
    return out


def held(db: Session, application_id: str) -> Decimal:
    return held_left(db, [application_id]).get(application_id, Decimal(0))


def _app(db: Session, organization_id: str, application_id: str | None) -> Application | None:
    if not application_id:
        return None
    app = db.get(Application, application_id)
    return app if app is not None and app.organization_id == organization_id else None


def cap(db: Session, organization_id: str, application_id: str | None) -> Decimal | None:
    """What the workspace may still spend this month under a "stop" budget, or None when nothing limits it."""
    app = _app(db, organization_id, application_id)
    if app is None or app.budget_monthly is None or app.budget_mode != "stop":
        return None
    from app.services.billing.plans import has_feature

    if not has_feature(db, organization_id, "agency"):
        return None  # off the Agency plan there is no Clients page to raise it from, so it no longer blocks
    return max(Decimal(0), _dec(app.budget_monthly) - spent(db, app.id) - held(db, app.id))


def require(db: Session, organization_id: str, application_id: str | None, amount=0) -> None:
    """Raise BUDGET_REACHED when a "stop" budget can't cover `amount` more (in the wallet currency)."""
    left = cap(db, organization_id, application_id)
    if left is None or left >= _dec(amount) and left > 0:
        return
    app = db.get(Application, application_id)
    raise ValidationFailed(
        f"{app.name} has used its monthly budget of {_dec(app.budget_monthly):,.2f}. An owner or admin can raise the "
        "budget on the Clients page to continue this month.", code="BUDGET_REACHED",
        details={"application_id": app.id, "budget": float(_dec(app.budget_monthly)), "left": float(left)})


def status(db: Session, app: Application, now: datetime | None = None) -> dict | None:
    """Budget, spend and what is left this month, for the Clients dashboard. None when there is no budget."""
    if app.budget_monthly is None:
        return None
    budget = _dec(app.budget_monthly)
    used = spent(db, app.id, now) + held(db, app.id)
    return {"budget": float(budget), "spent": float(used), "left": float(max(Decimal(0), budget - used)),
            "percent": float(min(Decimal(999), used / budget * 100)) if budget > 0 else 100.0,
            "mode": app.budget_mode, "reached": used >= budget}


def after_charge(db: Session, organization_id: str, application_id: str | None, currency: str) -> None:
    """Called after every spending ledger entry for a workspace: alert at 80% and 100%, once each a month."""
    app = _app(db, organization_id, application_id)
    if app is None or app.budget_monthly is None:
        return
    budget = _dec(app.budget_monthly)
    if budget <= 0:
        return
    used = spent(db, app.id)
    key = month_key()
    if used >= budget and app.budget_reached_month != key:
        app.budget_reached_month = app.budget_alert_month = key
        stops = app.budget_mode == "stop"
        _notify(db, app, level="error" if stops else "warning", type_="client_budget_reached",
                title=f"{app.name} reached its monthly budget",
                body=f"{currency} {used:,.2f} of {currency} {budget:,.2f} is used this month. "
                     + ("New spending for this workspace is paused until next month or until the budget is raised."
                        if stops else "Spending continues (the budget only warns)."))
    elif used >= budget * ALERT_AT and app.budget_alert_month != key and app.budget_reached_month != key:
        app.budget_alert_month = key
        _notify(db, app, level="warning", type_="client_budget_alert", title=f"{app.name} used 80% of its budget",
                body=f"{currency} {used:,.2f} of {currency} {budget:,.2f} is used this month.")


def _notify(db: Session, app: Application, *, level: str, type_: str, title: str, body: str) -> None:
    from app.services.notification_service import notify

    for uid in db.scalars(select(OrganizationMember.user_id).where(
            OrganizationMember.organization_id == app.organization_id,
            OrganizationMember.role_key.in_(("owner", "admin")))):
        notify(db, uid, type_=type_, level=level, title=title, body=body,
               link=f"/orgs/{app.organization_id}/clients", organization_id=app.organization_id)
