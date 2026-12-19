"""Plan subscriptions, paid from the prepaid wallet.

* Organizations without a row are on Starter (free).
* Upgrading to Pro debits the full month from the wallet at once (ledger type "subscription",
  idempotency key sub:{org}:{period_start}) and starts a one-month period. It fails with
  INSUFFICIENT_BALANCE when the available balance cannot cover it.
* Switching to Starter is scheduled for the end of the paid period and can be undone until then.
* renew_due() runs periodically: at period end it charges the next month. If the wallet cannot cover
  it the subscription becomes past_due (owners and admins are notified) and the charge is retried on
  every run. After plans.GRACE_DAYS past due the organization moves to Starter.
* Custom plans (plans.CUSTOM: Starter plus chosen packs and features) are bought with set_custom():
  - from Starter (or past due) the full month is charged now and a new period starts;
  - a bigger Custom plan applies now and the price difference is charged for the rest of the period (prorated);
  - a smaller one is scheduled for the period end (scheduled_plan="custom", scheduled_items), so nothing paid
    for is lost; a mix that adds something but costs no more applies now at no charge;
  - from Pro it is a downgrade, scheduled for the end of the paid Pro period.
  Moving from Custom to Pro starts a Pro month now and credits the unused part of the Custom month.
* Agency plans (plans.AGENCY, priced by client workspaces, items {"clients": n}) are bought with set_agency():
  - from Starter (or past due) the full month is charged now;
  - from Pro or Custom it starts now, crediting the unused part of the current month;
  - more client workspaces apply now with the prorated difference charged; fewer are scheduled for the period end;
  - Agency to Pro or Starter (change_plan) and to Custom (set_custom) follow the same rules as from Custom.
* charge_recurring() is a generic monthly-fee helper (ledger type "recurring", idempotent on its key,
  returns False instead of raising when the balance is short). Nothing uses it today: phone numbers are
  managed by Lead Orbit and never rented to customers.
"""
import calendar
import uuid
from datetime import datetime, timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import ValidationFailed
from app.core.logging import get_logger
from app.core.permissions import Perm
from app.models.billing import Subscription, WalletTransaction
from app.services import audit_service
from app.services.billing import plans
from app.services.billing import wallet as wl
from app.utils.time import utcnow

log = get_logger(__name__)


def get(db: Session, organization_id: str, lock: bool = False) -> Subscription | None:
    q = select(Subscription).where(Subscription.organization_id == organization_id)
    if lock:
        # The locked read must also refresh a copy this session already holds, or a second request that waited
        # on the lock would still see the plan from before the first one (and charge the same change again).
        q = q.with_for_update().execution_options(populate_existing=True)
    return db.scalar(q)


def _get_or_create(db: Session, organization_id: str) -> Subscription:
    sub = get(db, organization_id, lock=True)
    if sub is not None:
        return sub
    sub = Subscription(organization_id=organization_id, plan=plans.STARTER, status="active",
                       cancel_at_period_end=False)
    sp = db.begin_nested()
    try:
        db.add(sub)
        sp.commit()
    except IntegrityError:
        sp.rollback()
        return get(db, organization_id, lock=True)
    return sub


def add_month(dt: datetime) -> datetime:
    """Same day next month, clamped to the month's last day (31 Jan -> 28/29 Feb)."""
    y, m = (dt.year + 1, 1) if dt.month == 12 else (dt.year, dt.month + 1)
    return dt.replace(year=y, month=m, day=min(dt.day, calendar.monthrange(y, m)[1]))


PAID = (plans.PRO, plans.CUSTOM, plans.AGENCY)
# Plans whose price depends on items stored in Subscription.custom_items / scheduled_items.
ITEM_PLANS = (plans.CUSTOM, plans.AGENCY)
CENT = Decimal("0.01")


def _key(organization_id: str, period_start: datetime, plan: str = plans.PRO) -> str:
    key = f"sub:{organization_id}:{period_start.replace(microsecond=0).isoformat()}"
    return key if plan == plans.PRO else f"{key}:{plan}"


def plan_price(plan: str, items: dict | None, currency: str) -> Decimal:
    """Monthly price of a plan: Starter, Pro, Custom with these items, or Agency with this many clients."""
    if plan == plans.CUSTOM:
        return wl.dec(plans.custom_price(items, currency))
    if plan == plans.AGENCY:
        return wl.dec(plans.agency_price(items, currency))
    return wl.dec(plans.plan_price(plan, currency))


def renewal(sub: Subscription | None) -> tuple[str, dict | None] | None:
    """The plan and items the next renewal charges for, or None when nothing renews."""
    if sub is None or sub.plan not in PAID or sub.current_period_end is None:
        return None
    if sub.scheduled_plan == plans.STARTER or sub.cancel_at_period_end:
        return None
    if sub.scheduled_plan in ITEM_PLANS:
        return sub.scheduled_plan, sub.scheduled_items
    if sub.scheduled_plan == plans.PRO:
        return plans.PRO, None
    return sub.plan, sub.custom_items if sub.plan in ITEM_PLANS else None


def renewal_price(sub: Subscription | None, currency: str) -> Decimal | None:
    nxt = renewal(sub)
    return plan_price(nxt[0], nxt[1], currency) if nxt else None


def _plan_name(plan: str) -> str:
    return {plans.CUSTOM: "Custom", plans.AGENCY: "Agency"}.get(plan) or plans.PLANS[plan]["name"]


def _charge_period(db: Session, sub: Subscription, period_start: datetime, plan: str = plans.PRO,
                   items: dict | None = None, actor_id: str | None = None, fresh: bool = False) -> bool:
    """Debit one month of `plan` starting at period_start and make it the subscription's plan.
    False if the available balance is too low (nothing changes).

    `fresh`: a person's plan change that starts a new month now. Its charge gets a key of its own: the shared
    per-period key would let a second change in the same second (Pro -> Agency -> Pro -> Agency) find the first
    one's charge, skip its own and get the plan free. Renewals and overdue months keep the shared key, which is
    what stops them being charged twice; repeated requests are stopped by the locked subscription row."""
    w = wl.get_wallet(db, sub.organization_id, lock=True)
    price = plan_price(plan, items, w.currency)
    key = _key(sub.organization_id, period_start, plan) + (f":{uuid.uuid4().hex}" if fresh else "")
    already = db.scalar(select(WalletTransaction.id).where(WalletTransaction.wallet_id == w.id,
                                                           WalletTransaction.idempotency_key == key))
    if not already:
        if wl.available(db, w) < price:
            return False
        end = add_month(period_start)
        meta = {"plan": plan, "period_start": period_start.isoformat(), "period_end": end.isoformat()}
        if plan in ITEM_PLANS:
            meta["items"] = items
        wl.post(db, w, "subscription", -price, idempotency_key=key, actor_id=actor_id,
                description=f"{_plan_name(plan)} plan, {period_start:%d %b %Y} to {end:%d %b %Y}",
                reference_type="subscription", reference_id=sub.id, meta=meta)
    sub.plan, sub.status, sub.past_due_since = plan, "active", None
    sub.custom_items = items if plan in ITEM_PLANS else None
    sub.current_period_start, sub.current_period_end = period_start, add_month(period_start)
    sub.scheduled_plan, sub.scheduled_items, sub.cancel_at_period_end = None, None, False
    return True


def _to_starter(sub: Subscription) -> None:
    sub.plan, sub.status = plans.STARTER, "active"
    sub.current_period_start = sub.current_period_end = None
    sub.scheduled_plan, sub.cancel_at_period_end, sub.past_due_since = None, False, None
    sub.custom_items = sub.scheduled_items = None


def _left(sub: Subscription, now: datetime) -> Decimal:
    """Share of the current paid period still to come (0..1)."""
    start, end = sub.current_period_start, sub.current_period_end
    if not start or not end or end <= start:
        return Decimal(0)
    share = Decimal((end - now).total_seconds()) / Decimal((end - start).total_seconds())
    return min(Decimal(1), max(Decimal(0), share))


def _insufficient(db: Session, organization_id: str, what: str, amount: Decimal) -> ValidationFailed:
    w = wl.get_wallet(db, organization_id)
    return ValidationFailed(f"{what} costs {w.currency} {amount:,.2f}, charged from your wallet now. "
                            f"{w.currency} {wl.available(db, w):,.2f} is available. Add credit first.",
                            code="INSUFFICIENT_BALANCE", details={"amount": float(amount)})


def _notify_admins(db: Session, organization_id: str, *, type_: str, level: str, title: str, body: str) -> None:
    from app.models import OrganizationMember
    from app.services.notification_service import notify

    for uid in db.scalars(select(OrganizationMember.user_id).where(
            OrganizationMember.organization_id == organization_id,
            OrganizationMember.role_key.in_(("owner", "admin")))):
        notify(db, uid, type_=type_, level=level, title=title, body=body,
               link=f"/orgs/{organization_id}/billing", organization_id=organization_id)


# ------------------------------------------------------------------ changes by people


def change_plan(db: Session, ctx, plan: str) -> dict:
    ctx.require(Perm.BILLING_MANAGE)
    if plan not in plans.PLANS:
        raise ValidationFailed("Choose Starter or Pro", code="INVALID_PLAN")
    org_id = ctx.organization_id
    sub = _get_or_create(db, org_id)
    before = {"plan": sub.plan, "status": sub.status, "scheduled_plan": sub.scheduled_plan}
    action = None
    if plan == plans.PRO:
        if sub.plan == plans.PRO and sub.status == "active":
            if sub.scheduled_plan or sub.cancel_at_period_end:  # "stay on Pro" undoes a scheduled downgrade
                sub.scheduled_plan, sub.cancel_at_period_end, sub.scheduled_items = None, False, None
                action = "billing.plan_change_cancelled"
        else:
            # Starter or Custom -> Pro starts a new month now; a past-due Pro pays the overdue month.
            now = utcnow().replace(microsecond=0)
            start = sub.current_period_end if sub.plan == plans.PRO and sub.current_period_end else now
            start = start.replace(microsecond=0)
            w = wl.get_wallet(db, org_id, lock=True)
            price = plan_price(plans.PRO, None, w.currency)
            credit = _unused_credit(sub, w.currency, now)  # the unused part of a Custom or Agency month
            if wl.available(db, w) + credit < price:
                raise _insufficient(db, org_id, "Pro" if not credit else
                                    f"Pro, less {w.currency} {credit:,.2f} unused {_plan_name(sub.plan)} plan time,",
                                    price - credit)
            _post_unused_credit(db, w, sub, credit, "Pro", ctx.user.id)
            if not _charge_period(db, sub, start, plans.PRO, actor_id=ctx.user.id, fresh=start == now):
                raise _insufficient(db, org_id, "Pro", price)
            action = "billing.plan_upgraded"
    else:  # Starter
        if sub.plan in PAID:
            if sub.status == "past_due":  # nothing paid for this period: switch now
                _to_starter(sub)
                action = "billing.plan_downgraded"
            elif sub.scheduled_plan != plans.STARTER:
                sub.scheduled_plan, sub.cancel_at_period_end, sub.scheduled_items = plans.STARTER, True, None
                action = "billing.plan_downgrade_scheduled"
    if action:
        audit_service.record(db, action, actor_user_id=ctx.user.id, organization_id=org_id,
                             target_type="subscription", target_id=sub.id,
                             summary=f"Plan change to {plans.PLANS[plan]['name']}",
                             meta={"before": before, "after": {"plan": sub.plan, "status": sub.status,
                                                               "scheduled_plan": sub.scheduled_plan}})
    db.flush()
    return overview(db, ctx)


def cancel_change(db: Session, ctx) -> dict:
    """Undo a scheduled downgrade."""
    ctx.require(Perm.BILLING_MANAGE)
    sub = get(db, ctx.organization_id, lock=True)
    if sub is not None and (sub.scheduled_plan or sub.cancel_at_period_end):
        scheduled = sub.scheduled_plan
        sub.scheduled_plan, sub.cancel_at_period_end, sub.scheduled_items = None, False, None
        audit_service.record(db, "billing.plan_change_cancelled", actor_user_id=ctx.user.id,
                             organization_id=ctx.organization_id, target_type="subscription", target_id=sub.id,
                             summary="Cancelled the scheduled plan change", meta={"scheduled_plan": scheduled})
        db.flush()
    return overview(db, ctx)


def _unused_credit(sub: Subscription, currency: str, now: datetime) -> Decimal:
    """The unused part of an active Custom or Agency month, credited when moving to a plan that starts now."""
    if sub.plan not in ITEM_PLANS or sub.status != "active":
        return Decimal(0)
    return (plan_price(sub.plan, sub.custom_items, currency) * _left(sub, now)).quantize(CENT)


def _post_unused_credit(db: Session, w, sub: Subscription, credit: Decimal, to: str, actor_id: str | None,
                        plan: str | None = None) -> None:
    if credit <= 0:
        return
    plan = plan or sub.plan
    wl.post(db, w, "subscription", credit, actor_id=actor_id,
            # One per change, like the fresh charge it pays toward (see _charge_period): periods started in the same
            # second must each get their own credit. A repeated request is stopped by the locked subscription row.
            idempotency_key=f"subcredit:{sub.organization_id}:{plan}:{sub.current_period_start:%Y%m%dT%H%M%S}:"
                            f"{uuid.uuid4().hex}",
            description=f"Unused {_plan_name(plan)} plan time, credited on moving to {to}",
            reference_type="subscription", reference_id=sub.id, meta={"plan": plan, "credit_for": "unused_period"})


# ------------------------------------------------------------------ Custom plan


def _over_limits(db: Session, organization_id: str, limits: dict) -> list[dict]:
    """Things already in use beyond a Custom plan's limits (nothing is removed; creating more is blocked)."""
    used = plans.usage(db, organization_id)
    out = []
    for key, cap in limits.items():
        if cap is None or key not in used or key.endswith(("_per_day", "_per_month")):
            continue
        if used[key] > cap:
            out.append({"key": key, "label": plans.LIMIT_LABELS.get(key, key), "used": used[key], "limit": cap})
    return out


def _custom_change(db: Session, sub: Subscription | None, items: dict, currency: str, now: datetime) -> dict:
    """What activating these Custom items would do now. No side effects."""
    price = wl.dec(plans.check_custom(items, currency))
    out = {"price": price, "charge_now": Decimal(0), "effective_at": now, "action": "start"}
    if sub is None or sub.plan == plans.STARTER or sub.status == "past_due":
        out["charge_now"] = price
        if sub is not None and sub.status == "past_due" and sub.current_period_end:
            out["effective_at"] = sub.current_period_end  # pays the overdue month, like a Pro renewal
        return out
    if sub.plan in (plans.PRO, plans.AGENCY):  # a smaller plan: from the end of the paid period
        return {**out, "action": "schedule", "effective_at": sub.current_period_end}
    current = plans.clean_custom(sub.custom_items)
    if items == current:
        return {**out, "action": "keep" if sub.scheduled_plan else "none"}
    old = plan_price(plans.CUSTOM, current, currency)
    smaller = (all(items["limits"].get(k, 0) <= n for k, n in current["limits"].items())
               and set(items["limits"]) <= set(current["limits"]) and set(items["features"]) <= set(current["features"]))
    if price > old:
        return {**out, "action": "upgrade", "charge_now": ((price - old) * _left(sub, now)).quantize(CENT)}
    if smaller:
        return {**out, "action": "schedule", "effective_at": sub.current_period_end}
    return {**out, "action": "apply"}  # adds something but costs no more than what is already paid for


def _custom_out(db: Session, organization_id: str, items: dict, change: dict, currency: str) -> dict:
    w = wl.get_wallet(db, organization_id)
    plan = plans.custom_plan(items)
    return {"action": change["action"], "price": float(change["price"]), "charge_now": float(change["charge_now"]),
            "effective_at": change["effective_at"].isoformat() if change["effective_at"] else None,
            "currency": currency, "available": float(wl.available(db, w)),
            "enough": wl.available(db, w) >= change["charge_now"], "limits": plan["limits"],
            "over_limits": _over_limits(db, organization_id, plan["limits"]),
            "pro_price": float(plan_price(plans.PRO, None, currency))}


def preview_custom(db: Session, ctx, items: dict) -> dict:
    """Price, what is charged now and when it takes effect, for the plan builder's review step."""
    ctx.require(Perm.BILLING_READ)
    items = plans.clean_custom(items)
    w = wl.get_wallet(db, ctx.organization_id)
    change = _custom_change(db, get(db, ctx.organization_id), items, w.currency, utcnow().replace(microsecond=0))
    return _custom_out(db, ctx.organization_id, items, change, w.currency)


def set_custom(db: Session, ctx, items: dict, expected_charge: Decimal | None = None) -> dict:
    """Activate or change the organization's Custom plan (see the module notes)."""
    ctx.require(Perm.BILLING_MANAGE)
    org_id = ctx.organization_id
    items = plans.clean_custom(items)
    sub = _get_or_create(db, org_id)
    w = wl.get_wallet(db, org_id, lock=True)
    now = utcnow().replace(microsecond=0)
    change = _custom_change(db, sub, items, w.currency, now)
    if expected_charge is not None and wl.dec(expected_charge) < change["charge_now"]:
        raise ValidationFailed("The price changed since you reviewed it. Review the Custom plan again.",
                               code="PRICE_CHANGED", details={"charge_now": float(change["charge_now"])})
    before = {"plan": sub.plan, "status": sub.status, "custom_items": sub.custom_items,
              "scheduled_plan": sub.scheduled_plan, "scheduled_items": sub.scheduled_items}
    action = change["action"]
    if action == "start":
        if not _charge_period(db, sub, change["effective_at"], plans.CUSTOM, items, actor_id=ctx.user.id,
                              fresh=change["effective_at"] == now):
            raise _insufficient(db, org_id, "This Custom plan", change["price"])
    elif action == "upgrade":
        if wl.available(db, w) < change["charge_now"]:
            raise _insufficient(db, org_id, "The upgrade for the rest of this period", change["charge_now"])
        if change["charge_now"] > 0:
            wl.post(db, w, "subscription", -change["charge_now"], actor_id=ctx.user.id,
                    idempotency_key=f"subchg:{org_id}:{uuid.uuid4().hex}",
                    description=f"Custom plan upgrade, {now:%d %b %Y} to {sub.current_period_end:%d %b %Y}",
                    reference_type="subscription", reference_id=sub.id,
                    meta={"plan": plans.CUSTOM, "items": items, "prorated": True,
                          "period_end": sub.current_period_end.isoformat()})
        sub.custom_items = items
        sub.scheduled_plan, sub.scheduled_items, sub.cancel_at_period_end = None, None, False
    elif action in ("apply", "keep"):
        sub.custom_items = items
        sub.scheduled_plan, sub.scheduled_items, sub.cancel_at_period_end = None, None, False
    elif action == "schedule":
        sub.scheduled_plan, sub.scheduled_items, sub.cancel_at_period_end = plans.CUSTOM, items, False
    if action != "none":
        audit_service.record(db, f"billing.custom_plan_{action}", actor_user_id=ctx.user.id, organization_id=org_id,
                             target_type="subscription", target_id=sub.id,
                             summary=f"Custom plan ({w.currency} {change['price']:,.2f} a month): {action}",
                             meta={"before": before, "items": items, "charged": float(change["charge_now"])})
    db.flush()
    return overview(db, ctx)


# ------------------------------------------------------------------ Agency plan


def _require_agency_enabled() -> None:
    if not settings.AGENCY_ENABLED:
        raise ValidationFailed("The Agency plan isn't available yet.", code="AGENCY_DISABLED")


def _agency_change(db: Session, sub: Subscription | None, items: dict, currency: str, now: datetime) -> dict:
    """What activating an Agency plan with these items would do now. No side effects."""
    price = plan_price(plans.AGENCY, items, currency)
    out = {"price": price, "charge_now": Decimal(0), "credit": Decimal(0), "effective_at": now, "action": "start"}
    if sub is None or sub.plan == plans.STARTER or sub.status == "past_due":
        out["charge_now"] = price
        if sub is not None and sub.status == "past_due" and sub.current_period_end:
            out["effective_at"] = sub.current_period_end
        return out
    if sub.plan in (plans.PRO, plans.CUSTOM):  # a bigger plan: a new Agency month now, less the unused time
        credit = _unused_credit(sub, currency, now) if sub.plan == plans.CUSTOM else (
            (plan_price(plans.PRO, None, currency) * _left(sub, now)).quantize(CENT))
        return {**out, "action": "switch", "credit": credit, "charge_now": max(Decimal(0), price - credit)}
    current = plans.clean_agency(sub.custom_items)
    if items == current:
        return {**out, "action": "keep" if sub.scheduled_plan else "none"}
    old = plan_price(plans.AGENCY, current, currency)
    if price > old:
        return {**out, "action": "upgrade", "charge_now": ((price - old) * _left(sub, now)).quantize(CENT)}
    return {**out, "action": "schedule", "effective_at": sub.current_period_end}


def _agency_out(db: Session, organization_id: str, items: dict, change: dict, currency: str) -> dict:
    w = wl.get_wallet(db, organization_id)
    plan = plans.agency_plan(items)
    avail = wl.available(db, w)
    return {"action": change["action"], "price": float(change["price"]), "charge_now": float(change["charge_now"]),
            "credit": float(change["credit"]),
            "effective_at": change["effective_at"].isoformat() if change["effective_at"] else None,
            "currency": currency, "available": float(avail), "enough": avail >= change["charge_now"],
            "clients": items["clients"], "limits": plan["limits"],
            "over_limits": _over_limits(db, organization_id, plan["limits"])}


def preview_agency(db: Session, ctx, items: dict) -> dict:
    """Price, what is charged now and when it takes effect, for the Agency plan's review step."""
    ctx.require(Perm.BILLING_READ)
    _require_agency_enabled()
    items = plans.clean_agency(items)
    w = wl.get_wallet(db, ctx.organization_id)
    change = _agency_change(db, get(db, ctx.organization_id), items, w.currency, utcnow().replace(microsecond=0))
    return _agency_out(db, ctx.organization_id, items, change, w.currency)


def set_agency(db: Session, ctx, items: dict, expected_charge: Decimal | None = None) -> dict:
    """Start or change the organization's Agency plan (see the module notes)."""
    ctx.require(Perm.BILLING_MANAGE)
    _require_agency_enabled()
    org_id = ctx.organization_id
    items = plans.clean_agency(items)
    sub = _get_or_create(db, org_id)
    w = wl.get_wallet(db, org_id, lock=True)
    now = utcnow().replace(microsecond=0)
    change = _agency_change(db, sub, items, w.currency, now)
    if expected_charge is not None and wl.dec(expected_charge) < change["charge_now"]:
        raise ValidationFailed("The price changed since you reviewed it. Review the Agency plan again.",
                               code="PRICE_CHANGED", details={"charge_now": float(change["charge_now"])})
    before = {"plan": sub.plan, "status": sub.status, "custom_items": sub.custom_items,
              "scheduled_plan": sub.scheduled_plan, "scheduled_items": sub.scheduled_items}
    action = change["action"]
    name = f"The Agency plan with {items['clients']} clients"
    if action == "start":
        if not _charge_period(db, sub, change["effective_at"], plans.AGENCY, items, actor_id=ctx.user.id,
                              fresh=change["effective_at"] == now):
            raise _insufficient(db, org_id, name, change["price"])
    elif action == "switch":
        credit = change["credit"]
        if wl.available(db, w) + credit < change["price"]:
            raise _insufficient(db, org_id, name if not credit else
                                f"{name}, less {w.currency} {credit:,.2f} unused {_plan_name(sub.plan)} plan time,",
                                change["charge_now"])
        _post_unused_credit(db, w, sub, credit, "Agency", ctx.user.id)
        if not _charge_period(db, sub, now, plans.AGENCY, items, actor_id=ctx.user.id, fresh=True):
            raise _insufficient(db, org_id, name, change["price"])
    elif action == "upgrade":
        if wl.available(db, w) < change["charge_now"]:
            raise _insufficient(db, org_id, "The extra client workspaces for the rest of this period",
                                change["charge_now"])
        if change["charge_now"] > 0:
            wl.post(db, w, "subscription", -change["charge_now"], actor_id=ctx.user.id,
                    idempotency_key=f"subchg:{org_id}:{uuid.uuid4().hex}",
                    description=f"Agency plan, {items['clients']} clients, {now:%d %b %Y} to "
                                f"{sub.current_period_end:%d %b %Y}",
                    reference_type="subscription", reference_id=sub.id,
                    meta={"plan": plans.AGENCY, "items": items, "prorated": True,
                          "period_end": sub.current_period_end.isoformat()})
        sub.custom_items = items
        sub.scheduled_plan, sub.scheduled_items, sub.cancel_at_period_end = None, None, False
    elif action == "keep":
        sub.scheduled_plan, sub.scheduled_items, sub.cancel_at_period_end = None, None, False
    elif action == "schedule":
        sub.scheduled_plan, sub.scheduled_items, sub.cancel_at_period_end = plans.AGENCY, items, False
    if action != "none":
        audit_service.record(db, f"billing.agency_plan_{action}", actor_user_id=ctx.user.id, organization_id=org_id,
                             target_type="subscription", target_id=sub.id,
                             summary=f"Agency plan, {items['clients']} clients ({w.currency} {change['price']:,.2f} "
                                     f"a month): {action}",
                             meta={"before": before, "items": items, "charged": float(change["charge_now"]),
                                   "credited": float(change["credit"])})
    db.flush()
    return overview(db, ctx)


# ------------------------------------------------------------------ periodic job


def renew_due(db: Session, now: datetime | None = None) -> dict:
    """Renew, downgrade or expire every paid (Pro or Custom) subscription whose period has ended.
    Safe to re-run."""
    now = now or utcnow()
    out = {"renewed": 0, "downgraded": 0, "past_due": 0, "expired": 0}
    ids = list(db.scalars(select(Subscription.id).where(Subscription.plan.in_(PAID),
                                                        Subscription.current_period_end <= now)))
    for sid in ids:
        sub = db.scalar(select(Subscription).where(Subscription.id == sid).with_for_update())
        if sub is None or sub.plan not in PAID or sub.current_period_end is None or sub.current_period_end > now:
            continue
        org_id = sub.organization_id
        if sub.scheduled_plan == plans.STARTER or sub.cancel_at_period_end:
            _to_starter(sub)
            out["downgraded"] += 1
            audit_service.record(db, "billing.plan_downgraded", organization_id=org_id,
                                 target_type="subscription", target_id=sub.id,
                                 summary="Scheduled switch to Starter took effect")
            continue
        plan, items = renewal(sub) or (sub.plan, sub.custom_items)
        if _charge_period(db, sub, sub.current_period_end, plan, items):
            out["renewed"] += 1
            continue
        w = wl.get_wallet(db, org_id)
        price = plan_price(plan, items, w.currency)
        name = _plan_name(plan)
        if sub.status != "past_due":
            sub.status, sub.past_due_since = "past_due", now
            out["past_due"] += 1
            _notify_admins(db, org_id, type_="plan_past_due", level="warning", title=f"{name} plan renewal failed",
                           body=f"Your wallet could not cover the {w.currency} {price:,.2f} {name} plan renewal. Add "
                                f"credit within {plans.GRACE_DAYS} days to keep your plan.")
            audit_service.record(db, "billing.plan_past_due", organization_id=org_id,
                                 target_type="subscription", target_id=sub.id, summary=f"{name} plan renewal failed")
        elif sub.past_due_since and sub.past_due_since + timedelta(days=plans.GRACE_DAYS) <= now:
            _to_starter(sub)
            out["expired"] += 1
            _notify_admins(db, org_id, type_="plan_expired", level="error", title="Moved to the Starter plan",
                           body=f"The {name} plan renewal stayed unpaid for {plans.GRACE_DAYS} days, so this organization "
                                "is now on Starter. Upgrade again any time.")
            audit_service.record(db, "billing.plan_expired", organization_id=org_id,
                                 target_type="subscription", target_id=sub.id,
                                 summary=f"Moved to Starter after {plans.GRACE_DAYS} days past due")
    db.flush()
    return out


def run_renewals() -> dict:
    from app.core.database import SessionLocal

    with SessionLocal() as db:
        out = renew_due(db)
        db.commit()
    return out


# ------------------------------------------------------------------ recurring fees


def charge_recurring(db: Session, organization_id: str, *, key: str, amount, currency: str, description: str,
                     application_id: str | None = None, reference_type: str | None = None,
                     reference_id: str | None = None) -> bool:
    """Debit a recurring fee once per `key`.

    True if charged now or already charged under this key; False if the available balance is too low
    (nothing is debited). `amount` is in `currency` and converted to the wallet currency."""
    w = wl.get_wallet(db, organization_id, lock=True)
    idem = f"recurring:{key}"
    if db.scalar(select(WalletTransaction.id).where(WalletTransaction.wallet_id == w.id,
                                                    WalletTransaction.idempotency_key == idem)):
        return True
    amt = wl.convert(amount, currency, w.currency)
    if amt <= 0:
        return True
    if wl.available(db, w) < amt:
        return False
    meta = {"original_amount": float(wl.dec(amount)), "original_currency": currency} if currency != w.currency else {}
    wl.post(db, w, "recurring", -amt, description=description, idempotency_key=idem, application_id=application_id,
            reference_type=reference_type, reference_id=reference_id, meta=meta)
    return True


# ------------------------------------------------------------------ views


def recurring_last_month(db: Session, organization_id: str) -> Decimal:
    """What recurring fees cost over the last 30 days, in the wallet currency."""
    w = wl.get_wallet(db, organization_id)
    total = db.scalar(select(func.coalesce(func.sum(WalletTransaction.amount), 0)).where(
        WalletTransaction.wallet_id == w.id, WalletTransaction.type == "recurring",
        WalletTransaction.created_at >= utcnow() - timedelta(days=30)))
    return -wl.dec(total)


def _plan_card(p: dict, currency: str) -> dict:
    return {"key": p["key"], "name": p["name"], "tagline": p["tagline"],
            "price": float(plans.plan_price(p["key"], currency)), "currency": currency,
            "usage_discount": float(p["usage_discount"]),
            "limits": dict(p["limits"]), "features": list(p["features"]),
            "includes": sorted(p.get("includes", ()))}


def brief(db: Session, organization_id: str) -> dict:
    """Small form for the billing summary / topbar badge."""
    p = plans.current_plan(db, organization_id)
    sub = get(db, organization_id)
    return {"key": p["key"], "name": p["name"], "status": p["status"],
            "scheduled_plan": sub.scheduled_plan if sub else None,
            "current_period_end": sub.current_period_end.isoformat() if sub and sub.current_period_end else None}


def overview(db: Session, ctx) -> dict:
    ctx.require(Perm.BILLING_READ)
    org_id = ctx.organization_id
    w = wl.get_wallet(db, org_id)
    p = plans.current_plan(db, org_id)
    sub = get(db, org_id)
    end = sub.current_period_end if sub else None
    fee = renewal_price(sub, w.currency) if not plans.is_platform(db, org_id) else None
    renews = fee is not None
    plan_fee = fee if renews else Decimal("0")
    custom_items = plans.clean_custom(sub.custom_items) if sub and sub.plan == plans.CUSTOM else None
    agency_items = plans.clean_agency(sub.custom_items) if sub and sub.plan == plans.AGENCY else None
    agency_scheduled = sub.scheduled_items if sub and sub.scheduled_plan == plans.AGENCY else None
    scheduled_items = sub.scheduled_items if sub and sub.scheduled_plan == plans.CUSTOM else None
    grace_ends = (sub.past_due_since + timedelta(days=plans.GRACE_DAYS)
                  if sub and sub.status == "past_due" and sub.past_due_since else None)
    iso = lambda d: d.isoformat() if d else None  # noqa: E731
    return {
        "plan": p["key"],
        "name": p["name"],
        "status": p["status"],
        "currency": w.currency,
        "current_period_start": iso(sub.current_period_start if sub else None),
        "current_period_end": iso(end),
        "scheduled_plan": sub.scheduled_plan if sub else None,
        "scheduled_change_at": iso(end) if sub and sub.scheduled_plan else None,
        "past_due_since": iso(sub.past_due_since if sub else None),
        "grace_ends_at": iso(grace_ends),
        "usage_discount": float(p["usage_discount"]),
        "limits": dict(p["limits"]),
        "usage": plans.usage(db, org_id),
        "catalogue": [_plan_card(x, w.currency) for x in plans.PLANS.values()],
        # No renewal date once a switch to Starter is scheduled: Pro simply ends at the period end.
        "next_charge": {"date": iso(end) if renews else None, "plan": float(plan_fee), "total": float(plan_fee)},
        "recurring": {"plan": float(plan_fee), "total": float(plan_fee)},
        "available": float(wl.available(db, w)),
        "can_manage": ctx.has(Perm.BILLING_MANAGE),
        "custom": {
            "catalogue": plans.custom_catalogue(w.currency),
            "items": custom_items,
            "price": float(plan_price(plans.CUSTOM, custom_items, w.currency)) if custom_items else None,
            "scheduled_items": scheduled_items,
            "scheduled_price": float(plan_price(plans.CUSTOM, scheduled_items, w.currency)) if scheduled_items else None,
        },
        "agency": {
            "enabled": settings.AGENCY_ENABLED,
            "catalogue": plans.agency_catalogue(w.currency),
            "items": agency_items,
            "price": float(plan_price(plans.AGENCY, agency_items, w.currency)) if agency_items else None,
            "scheduled_items": agency_scheduled,
            "scheduled_price": (float(plan_price(plans.AGENCY, agency_scheduled, w.currency))
                                if agency_scheduled else None),
        },
    }
