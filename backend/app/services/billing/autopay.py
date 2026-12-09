"""UPI AutoPay: a Cashfree on-demand UPI mandate that tops up an INR wallet without the customer paying by hand.

* Set up: the customer approves a mandate (up to a maximum per debit, at most settings.AUTOPAY_MAX_INR) in their
  UPI app through Cashfree's checkout. The ₹1 authorisation is refunded by Cashfree.
* Auto-renew: AUTOPAY_RENEW_DAYS_BEFORE days before a Pro renewal the wallet cannot cover (or while it is past
  due), the shortfall is debited so the usual wallet renewal goes through. At most two tries per renewal.
* Auto-recharge: when the available balance falls below the level the customer chose, their chosen amount is
  debited. One debit at a time, and a failed debit waits a day before the next try.

Every debit is an ordinary Payment (provider "cashfree", meta.cf_mode "autopay") with GST on top; the wallet is
credited only when Cashfree's API reports the payment as SUCCESS (never from a webhook body alone), and a tax
invoice is issued as for any top-up. UPI rules: Cashfree sends the pre-debit notification and the debit happens at
least 24 hours later, so each debit is scheduled for the next day. The customer can cancel any time here or in
their UPI app.
"""
import math
from datetime import timedelta
from decimal import ROUND_DOWN, Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import Conflict, NotFound, ValidationFailed
from app.core.logging import get_logger
from app.core.permissions import Perm
from app.models import Organization
from app.models.billing import Subscription
from app.models.payment import Payment, PaymentMandate
from app.providers import payments as pp
from app.services import audit_service
from app.services.billing import invoices, payments, plans
from app.services.billing import wallet as wl
from app.utils.time import utcnow

log = get_logger(__name__)
IST = ZoneInfo("Asia/Kolkata")
LIVE = ("pending", "active", "on_hold")
STATUS_MAP = {"INITIALIZED": "pending", "BANK_APPROVAL_PENDING": "pending", "ACTIVE": "active",
              "ON_HOLD": "on_hold", "CUSTOMER_PAUSED": "on_hold", "LINK_EXPIRED": "expired", "EXPIRED": "expired",
              "COMPLETED": "expired", "CARD_EXPIRED": "expired", "CANCELLED": "cancelled",
              "CUSTOMER_CANCELLED": "cancelled"}
RETRY_AFTER = timedelta(hours=24)
RENEWAL_TRIES = 2


def _args() -> tuple:
    return (settings.CASHFREE_CLIENT_ID, settings.CASHFREE_CLIENT_SECRET, settings.CASHFREE_ENV,
            settings.CASHFREE_API_VERSION)


def unavailable_reason(currency: str) -> str | None:
    if currency != "INR":
        return "UPI AutoPay is available for INR wallets."
    if not settings.payments_live:
        return "Payments are turned off in simulation mode."
    if not payments.cashfree_ready() or not settings.AUTOPAY_ENABLED:
        return "UPI AutoPay is not set up on this platform yet."
    return None


def gst_factor() -> Decimal:
    """1 + the GST rate when the platform charges GST, else 1 (an unregistered supplier charges none)."""
    from app.services.billing import gst

    return 1 + Decimal(str(settings.GST_RATE)) / 100 if gst.registered() else Decimal("1")


def min_topup() -> Decimal:
    return Decimal(str(settings.TOPUP_MIN["INR"]))


def max_limit() -> Decimal:
    return Decimal(str(settings.AUTOPAY_MAX_INR))


def live_mandate(db: Session, organization_id: str, lock: bool = False) -> PaymentMandate | None:
    q = (select(PaymentMandate).where(PaymentMandate.organization_id == organization_id,
                                      PaymentMandate.status.in_(LIVE))
         .order_by(PaymentMandate.created_at.desc()).limit(1))
    return db.scalar(q.with_for_update() if lock else q)


def _pending_charge(db: Session, organization_id: str) -> Payment | None:
    rows = db.scalars(select(Payment).where(Payment.organization_id == organization_id, Payment.provider == "cashfree",
                                            Payment.status == "pending").order_by(Payment.created_at.desc()))
    return next((p for p in rows if (p.meta or {}).get("cf_mode") == "autopay"), None)


def _charge_out(p: Payment | None) -> dict | None:
    if p is None:
        return None
    m = p.meta or {}
    return {"payment_id": p.id, "amount": float(p.amount), "gross": float(payments.gross(p)), "status": p.status,
            "purpose": m.get("purpose"), "scheduled_for": m.get("scheduled_for"), "created_at": p.created_at.isoformat()}


def out(m: PaymentMandate) -> dict:
    return {"id": m.id, "status": m.status, "currency": m.currency, "max_amount": float(m.max_amount),
            "auto_renew": m.auto_renew, "auto_recharge": m.auto_recharge,
            "recharge_below": float(m.recharge_below) if m.recharge_below is not None else None,
            "recharge_amount": float(m.recharge_amount) if m.recharge_amount is not None else None,
            "upi_handle": (m.meta or {}).get("upi_handle"), "activated_at": m.activated_at.isoformat()
            if m.activated_at else None, "last_charge_at": m.last_charge_at.isoformat() if m.last_charge_at else None,
            "created_at": m.created_at.isoformat()}


def overview(db: Session, ctx) -> dict:
    ctx.require(Perm.BILLING_READ)
    w = wl.get_wallet(db, ctx.organization_id)
    m = live_mandate(db, ctx.organization_id)
    if m is not None and m.status == "pending":
        sync_mandate(db, m)
    last = db.scalars(select(Payment).where(Payment.organization_id == ctx.organization_id,
                                            Payment.provider == "cashfree").order_by(Payment.created_at.desc())
                      .limit(20))
    recent = [p for p in last if (p.meta or {}).get("cf_mode") == "autopay"][:5]
    pro = wl.dec(plans.plan_price(plans.PRO, "INR"))
    return {"available": unavailable_reason(w.currency) is None, "reason": unavailable_reason(w.currency),
            "currency": w.currency, "max_limit": float(max_limit()), "min_topup": float(min_topup()),
            "pro_renewal_gross": float((pro * gst_factor()).quantize(Decimal("1"))),
            "gst": gst_factor() > 1,
            "mandate": out(m) if m and m.status in LIVE else None,
            "pending_charge": _charge_out(_pending_charge(db, ctx.organization_id)),
            "recent_charges": [_charge_out(p) for p in recent]}


def _check_settings(max_amount: Decimal, auto_recharge: bool, below: Decimal | None, amount: Decimal | None) -> None:
    if not min_topup() <= max_amount <= max_limit():
        raise ValidationFailed(f"Choose a limit between ₹{min_topup():,.0f} and ₹{max_limit():,.0f} per debit.",
                               code="INVALID_AMOUNT", details={"field": "max_amount"})
    if auto_recharge:
        if below is None or below < 0:
            raise ValidationFailed("Enter the balance that starts a recharge.", code="INVALID_AMOUNT",
                                   details={"field": "recharge_below"})
        if amount is None or amount < min_topup():
            raise ValidationFailed(f"The recharge amount must be at least ₹{min_topup():,.0f}.", code="INVALID_AMOUNT",
                                   details={"field": "recharge_amount"})
        if amount * gst_factor() > max_amount:
            raise ValidationFailed("The recharge amount (with any GST) must fit within your limit per debit.",
                                   code="INVALID_AMOUNT", details={"field": "recharge_amount"})


def setup(db: Session, ctx, *, phone: str | None, max_amount: Decimal, auto_renew: bool, auto_recharge: bool,
          recharge_below: Decimal | None, recharge_amount: Decimal | None) -> dict:
    """Start a mandate. Returns the session the browser opens with Cashfree's subscriptionsCheckout."""
    ctx.require(Perm.BILLING_MANAGE)
    w = wl.get_wallet(db, ctx.organization_id)
    reason = unavailable_reason(w.currency)
    if reason:
        raise ValidationFailed(reason, code="AUTOPAY_UNAVAILABLE")
    if not (auto_renew or auto_recharge):
        raise ValidationFailed("Turn on auto-renew, auto-recharge or both.", code="NOTHING_TO_DO")
    _check_settings(max_amount, auto_recharge, recharge_below, recharge_amount)
    mobile = payments.clean_phone(phone)
    if mobile is None:
        raise ValidationFailed("Enter the 10-digit mobile number linked to your UPI app", code="PHONE_REQUIRED",
                               details={"field": "phone"})
    invoices.checkout_tax(db, ctx.organization_id, "INR", min_topup(), ctx.user.email)  # billing details needed
    current = live_mandate(db, ctx.organization_id, lock=True)
    if current is not None and current.status != "pending":
        raise Conflict("UPI AutoPay is already set up. Cancel it first to set up a new one.", code="AUTOPAY_EXISTS")
    if current is not None:  # an approval that was never finished: replaced
        current.status, current.cancelled_at = "cancelled", utcnow()
    org = db.get(Organization, ctx.organization_id)
    m = PaymentMandate(organization_id=org.id, provider="cashfree", subscription_ref="", status="pending",
                       currency="INR", max_amount=max_amount, auto_renew=auto_renew, auto_recharge=auto_recharge,
                       recharge_below=recharge_below if auto_recharge else None,
                       recharge_amount=recharge_amount if auto_recharge else None, created_by_id=ctx.user.id,
                       meta={"payer_contact": f"+91{mobile}"})
    db.add(m)
    db.flush()
    m.subscription_ref = m.id
    back = f"{settings.FRONTEND_URL}/orgs/{org.id}/billing?autopay={m.id}"
    expires = (utcnow() + timedelta(days=365 * 5)).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        res = pp.cashfree_create_mandate(
            settings.CASHFREE_CLIENT_ID, settings.CASHFREE_CLIENT_SECRET, env=settings.CASHFREE_ENV,
            version=settings.CASHFREE_API_VERSION, subscription_id=m.subscription_ref, max_amount=max_amount,
            email=ctx.user.email, phone=mobile, name=ctx.user.full_name, return_url=back, expires_at=expires,
            plan_name=f"Lead Orbit wallet {org.name}")
    except pp.PaymentError as exc:
        m.status, m.meta = "failed", {**m.meta, "error": str(exc)[:255]}
        db.commit()
        if "profile is inactive" in str(exc).lower():
            # Cashfree hasn't activated Subscriptions (UPI AutoPay) on the platform's account yet.
            from app.services.ops import alerts

            alerts.alert("cashfree_autopay_inactive", "Cashfree UPI AutoPay is not active",
                         "Cashfree answered \"Profile is inactive\" when starting UPI AutoPay: ask Cashfree to "
                         "activate Subscriptions (UPI AutoPay) on the live account, or set AUTOPAY_ENABLED=false.")
            raise ValidationFailed("UPI AutoPay isn't available yet. Please top up your wallet with UPI or a card for "
                                   "now; we've been told.", code="AUTOPAY_UNAVAILABLE") from exc
        raise ValidationFailed(f"UPI AutoPay could not be started: {exc}", code="PAYMENT_PROVIDER_ERROR") from exc
    m.provider_id = str(res.get("cf_subscription_id") or "") or None
    m.meta = {**m.meta, "cf_session": res["subscription_session_id"]}
    audit_service.record(db, "billing.autopay_started", actor_user_id=ctx.user.id, organization_id=org.id,
                         target_type="payment_mandate", target_id=m.id,
                         meta={"max_amount": float(max_amount), "auto_renew": auto_renew,
                               "auto_recharge": auto_recharge})
    return {"mandate": out(m), "session_id": res["subscription_session_id"], "mode": settings.CASHFREE_ENV,
            "checkout_url": f"{payments._public_base()}/api/v1/public/pay/cashfree-autopay/{m.id}"}


def checkout_page(db: Session, mandate_id: str) -> dict | None:
    """What the approval page needs for a pending mandate, else None."""
    m = db.get(PaymentMandate, mandate_id)
    if m is None or not (m.meta or {}).get("cf_session"):
        return None
    return {"status": m.status, "session": m.meta["cf_session"], "mode": settings.CASHFREE_ENV,
            "back": f"{settings.FRONTEND_URL}/orgs/{m.organization_id}/billing?autopay={m.id}"}


def update(db: Session, ctx, *, auto_renew: bool, auto_recharge: bool, recharge_below: Decimal | None,
           recharge_amount: Decimal | None) -> dict:
    ctx.require(Perm.BILLING_MANAGE)
    m = live_mandate(db, ctx.organization_id, lock=True)
    if m is None:
        raise NotFound("UPI AutoPay is not set up")
    _check_settings(Decimal(str(m.max_amount)), auto_recharge, recharge_below, recharge_amount)
    m.auto_renew, m.auto_recharge = auto_renew, auto_recharge
    m.recharge_below = recharge_below if auto_recharge else None
    m.recharge_amount = recharge_amount if auto_recharge else None
    audit_service.record(db, "billing.autopay_updated", actor_user_id=ctx.user.id, organization_id=m.organization_id,
                         target_type="payment_mandate", target_id=m.id,
                         meta={"auto_renew": auto_renew, "auto_recharge": auto_recharge})
    return out(m)


def cancel(db: Session, ctx) -> None:
    ctx.require(Perm.BILLING_MANAGE)
    m = live_mandate(db, ctx.organization_id, lock=True)
    if m is None:
        raise NotFound("UPI AutoPay is not set up")
    if m.status != "pending" or m.provider_id:
        try:
            pp.cashfree_cancel_mandate(*_args(), m.subscription_ref)
        except pp.PaymentError as exc:
            if exc.status is None:  # unknown outcome: keep it, let the customer try again
                raise ValidationFailed(f"Cashfree could not be reached: {exc}", code="PAYMENT_PROVIDER_ERROR") from exc
            log.warning("autopay_cancel_refused", mandate_id=m.id, error=str(exc))
    m.status, m.cancelled_at = "cancelled", utcnow()
    audit_service.record(db, "billing.autopay_cancelled", actor_user_id=ctx.user.id,
                         organization_id=m.organization_id, target_type="payment_mandate", target_id=m.id)


def confirm(db: Session, ctx, mandate_id: str) -> dict:
    """Back from Cashfree's checkout: ask Cashfree now."""
    ctx.require(Perm.BILLING_READ)
    m = db.get(PaymentMandate, mandate_id)
    if m is None or m.organization_id != ctx.organization_id:
        raise NotFound("Mandate not found")
    sync_mandate(db, m)
    return out(m)


def sync_mandate(db: Session, m: PaymentMandate) -> str:
    if m.status in ("cancelled", "failed", "expired") or not payments.cashfree_ready():
        return m.status
    try:
        s = pp.cashfree_fetch_mandate(*_args(), m.subscription_ref)
    except pp.PaymentError as exc:
        log.warning("autopay_sync_failed", mandate_id=m.id, error=str(exc))
        return m.status
    raw = str(s.get("subscription_status") or "").upper()
    new = STATUS_MAP.get(raw, m.status)
    auth = s.get("authorization_details") or {}
    if new == "pending" and str(auth.get("authorization_status") or "").upper() == "FAILED":
        new = "failed"
    if new != m.status:
        if new == "active" and m.activated_at is None:
            m.activated_at = utcnow()
            subs_notify(db, m.organization_id, "autopay_active", "success", "UPI AutoPay is on",
                        f"Lead Orbit can now top up your wallet by UPI, up to ₹{float(m.max_amount):,.0f} per debit.")
        if new in ("cancelled", "expired", "failed") and m.status in ("active", "on_hold"):
            m.cancelled_at = utcnow()
            subs_notify(db, m.organization_id, "autopay_stopped", "warning", "UPI AutoPay stopped",
                        "Your UPI AutoPay mandate was cancelled or expired. Add credit by hand, or set it up again.")
        m.status = new
    handle = auth.get("payment_method") if isinstance(auth.get("payment_method"), str) else None
    if handle and "@" in handle:
        m.meta = {**(m.meta or {}), "upi_handle": handle}
    m.meta = {**(m.meta or {}), "cf_status": raw}
    return m.status


def subs_notify(db: Session, organization_id: str, type_: str, level: str, title: str, body: str) -> None:
    from app.services.billing.subscriptions import _notify_admins

    _notify_admins(db, organization_id, type_=type_, level=level, title=title, body=body)


# ------------------------------------------------------------------ debits

def _fit(db: Session, organization_id: str, credit: Decimal, limit: Decimal, email: str | None):
    """The wallet credit and GST for a debit of at most `limit` (GST included)."""
    credit = Decimal(math.ceil(credit))
    tax, buyer = invoices.checkout_tax(db, organization_id, "INR", credit, email)
    if tax.total > limit:
        credit = (credit * limit / tax.total).quantize(Decimal("1"), rounding=ROUND_DOWN)
        tax, buyer = invoices.checkout_tax(db, organization_id, "INR", credit, email)
        while tax.total > limit and credit > 1:
            credit -= 1
            tax, buyer = invoices.checkout_tax(db, organization_id, "INR", credit, email)
    return credit, tax, buyer


def charge(db: Session, m: PaymentMandate, credit: Decimal, purpose: str, now=None, extra: dict | None = None
           ) -> Payment | None:
    """Raise one debit on the mandate for `credit` (wallet credit; GST is added). Scheduled for tomorrow (UPI
    pre-debit notice). Returns the pending Payment, or None when Cashfree refused it."""
    now = now or utcnow()
    from app.models import User

    user = db.get(User, m.created_by_id) if m.created_by_id else None
    credit, tax, buyer = _fit(db, m.organization_id, credit, Decimal(str(m.max_amount)), user.email if user else None)
    if credit < min_topup():
        return None
    when = (now.astimezone(IST) + timedelta(days=1)).date().isoformat()
    p = Payment(organization_id=m.organization_id, provider="cashfree", amount=credit, tax_amount=tax.tax,
                gross_amount=tax.total, currency="INR", status="pending", created_by_id=m.created_by_id,
                meta={"tax": tax.as_dict(), "buyer": buyer, "cf_mode": "autopay", "mandate_id": m.id,
                      "purpose": purpose, "scheduled_for": when, "payer_contact": (m.meta or {}).get("payer_contact"),
                      **(extra or {})})
    db.add(p)
    db.flush()
    p.provider_ref = p.id
    m.last_charge_at = now
    label = "Pro renewal" if purpose == "renewal" else "Wallet recharge"
    try:
        res = pp.cashfree_charge_mandate(
            settings.CASHFREE_CLIENT_ID, settings.CASHFREE_CLIENT_SECRET, env=settings.CASHFREE_ENV,
            version=settings.CASHFREE_API_VERSION, subscription_id=m.subscription_ref, payment_id=p.id,
            amount=tax.total, schedule_date=f"{when}T10:00:00+05:30", remarks=f"Lead Orbit {label.lower()}")
    except pp.PaymentError as exc:
        p.status, p.failure_reason = "failed", str(exc)[:255]
        log.warning("autopay_charge_refused", mandate_id=m.id, error=str(exc))
        if exc.status is not None:
            sync_mandate(db, m)  # a refused debit often means the mandate was revoked
        return None
    p.meta = {**p.meta, "cf_payment_id": res.get("cf_payment_id")}
    split = f" (₹{credit:,.2f} credit + GST)" if tax.tax else ""
    subs_notify(db, m.organization_id, "autopay_scheduled", "info", f"UPI AutoPay: {label.lower()} on {when}",
                f"₹{tax.total:,.2f}{split} will be debited by UPI AutoPay on {when}. "
                "Your UPI app notifies you before the debit.")
    audit_service.record(db, "billing.autopay_charge_raised", organization_id=m.organization_id,
                         target_type="payment", target_id=p.id,
                         meta={"amount": float(credit), "gross": float(tax.total), "purpose": purpose,
                               "scheduled_for": when})
    return p


def sync_charge(db: Session, p: Payment) -> str:
    """payments.sync for an AutoPay debit: Cashfree's list of the mandate's payments is the source of truth."""
    m = db.get(PaymentMandate, (p.meta or {}).get("mandate_id") or "")
    if m is None:
        return p.status
    rows = pp.cashfree_mandate_payments(*_args(), m.subscription_ref)
    row = next((r for r in rows if str(r.get("payment_id")) == p.id), None)
    if row is None:
        return p.status
    status = str(row.get("payment_status") or "").upper()
    if status == "SUCCESS":
        amt = row.get("payment_amount")
        if p.status != "pending":
            p.status = "pending"
        payments.mark_paid(db, p.id, "cashfree", p.provider_ref,
                           pp.minor_units(Decimal(str(amt))) if amt is not None else None, "INR",
                           str(row.get("cf_payment_id") or ""),
                           {"method": "upi_autopay", "method_label": "UPI AutoPay",
                            "provider_order_id": row.get("cf_order_id")})
    elif status in ("FAILED", "CANCELLED") and p.status == "pending":
        reason = ((row.get("failure_details") or {}).get("failure_reason") or status.lower())
        payments.mark_failed(db, "cashfree", p.provider_ref, p.id, f"AutoPay debit {status.lower()}: {reason}")
        subs_notify(db, p.organization_id, "autopay_failed", "warning", "UPI AutoPay debit failed",
                    f"The UPI AutoPay debit of ₹{payments.gross(p):,.2f} did not go through ({reason}). "
                    "Add credit by hand if your balance is low.")
        sync_mandate(db, m)
    return p.status


def _renewal_need(db: Session, m: PaymentMandate, now) -> tuple[Decimal, str] | None:
    sub = db.scalar(select(Subscription).where(Subscription.organization_id == m.organization_id))
    if sub is None or sub.plan != plans.PRO or sub.current_period_end is None:
        return None
    if sub.scheduled_plan == plans.STARTER or sub.cancel_at_period_end:
        return None
    if sub.current_period_end > now + timedelta(days=settings.AUTOPAY_RENEW_DAYS_BEFORE):
        return None
    w = wl.get_wallet(db, m.organization_id)
    price = wl.dec(plans.plan_price(plans.PRO, "INR"))
    short = price - wl.available(db, w)
    if short <= 0:
        return None
    return max(short, min_topup()), sub.current_period_end.isoformat()


def run(db: Session, now=None) -> dict:
    """Periodic: raise the debits that are due. Safe to re-run (one pending debit per organization)."""
    now = now or utcnow()
    out_ = {"renewal": 0, "recharge": 0, "skipped": 0}
    if not settings.payments_live or not payments.cashfree_ready():
        return out_
    ids = list(db.scalars(select(PaymentMandate.id).where(PaymentMandate.status == "active")))
    for mid in ids:
        m = db.scalar(select(PaymentMandate).where(PaymentMandate.id == mid).with_for_update())
        if m is None or m.status != "active" or _pending_charge(db, m.organization_id) is not None:
            continue
        recent = db.scalars(select(Payment).where(Payment.organization_id == m.organization_id,
                                                  Payment.provider == "cashfree",
                                                  Payment.created_at >= now - RETRY_AFTER))
        if any((p.meta or {}).get("cf_mode") == "autopay" and p.status in ("failed", "expired") for p in recent):
            out_["skipped"] += 1
            continue
        try:
            done = False
            if m.auto_renew:
                need = _renewal_need(db, m, now)
                if need is not None:
                    credit, period = need
                    tries = sum(1 for p in db.scalars(select(Payment).where(
                        Payment.organization_id == m.organization_id, Payment.provider == "cashfree"))
                        if (p.meta or {}).get("renewal_for") == period)
                    if tries < RENEWAL_TRIES:
                        if charge(db, m, credit, "renewal", now, {"renewal_for": period}) is not None:
                            out_["renewal"] += 1
                        done = True
            if not done and m.auto_recharge and m.recharge_below is not None and m.recharge_amount:
                w = wl.get_wallet(db, m.organization_id)
                if wl.available(db, w) < Decimal(str(m.recharge_below)):
                    if charge(db, m, Decimal(str(m.recharge_amount)), "recharge", now) is not None:
                        out_["recharge"] += 1
            db.commit()
        except ValidationFailed as exc:  # e.g. billing details removed: try again later
            db.rollback()
            log.warning("autopay_skipped", mandate_id=mid, error=str(exc))
            out_["skipped"] += 1
    return out_


def on_webhook(db: Session, data: dict) -> str:
    """A subscription webhook only says what changed; Cashfree's API is asked for the facts."""
    details = data.get("subscription_details") if isinstance(data.get("subscription_details"), dict) else {}
    ref = data.get("subscription_id") or details.get("subscription_id")
    m = db.scalar(select(PaymentMandate).where(PaymentMandate.provider == "cashfree",
                                               PaymentMandate.subscription_ref == str(ref))) if ref else None
    if m is None:
        return "unknown_payment"
    sync_mandate(db, m)
    pid = data.get("payment_id")
    p = db.get(Payment, str(pid)) if pid else None
    if p is not None and p.organization_id == m.organization_id and (p.meta or {}).get("cf_mode") == "autopay":
        before = p.status
        after = sync_charge(db, p)
        if after == "paid":
            return "already_paid" if before == "paid" else "credited"
        return after if after in ("failed", "expired") else "pending"
    return "success"


def run_autopay() -> dict:
    from app.core.database import SessionLocal

    with SessionLocal() as db:
        out_ = run(db)
        db.commit()
        payments.send_issued_invoices(db)
        return out_

