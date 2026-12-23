"""Wallet top-ups through hosted payment links: Razorpay (INR; AED and USD as international payments) and Cashfree
(INR). The customer picks one when both are set up. Stripe is coming soon and is never offered.

The wallet is credited only for a payment Razorpay itself confirms: a signed webhook, or the payment link fetched
from Razorpay's API with our secret key (when the customer comes back, every few minutes for pending payments, or
when an admin asks; Cashfree the same way). Never from the browser redirect alone, and only for the amount and currency
recorded at checkout. Each payment credits the wallet once, issues one GST tax invoice and emails it after the commit."""
import re
from datetime import timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import NotFound, ValidationFailed
from app.core.logging import get_logger
from app.core.permissions import Perm
from app.models import Organization
from app.models.payment import Invoice, Payment
from app.providers import payments as pp
from app.schemas.common import Page, PageParams
from app.services import audit_service, uae
from app.services.billing import invoices
from app.services.billing import wallet as wl
from app.utils.time import utcnow

log = get_logger(__name__)
LIMITS = {cur: (Decimal(str(settings.TOPUP_MIN[cur])), Decimal(str(settings.TOPUP_MAX[cur])))
          for cur in ("INR", "USD", "AED")}
COMING_SOON = ["stripe"]
SYNC_EVERY = timedelta(seconds=4)  # at most one Razorpay lookup per payment in this window (customer polling)


PROVIDER_NAMES = {"razorpay": "Razorpay", "cashfree": "Cashfree", "stripe": "Stripe"}
INDIAN_MOBILE = re.compile(r"^[6-9]\d{9}$")


def razorpay_ready() -> bool:
    return bool(settings.RAZORPAY_KEY_ID and settings.RAZORPAY_KEY_SECRET)


def cashfree_ready() -> bool:
    return bool(settings.CASHFREE_CLIENT_ID and settings.CASHFREE_CLIENT_SECRET)


def providers_for(currency: str) -> list[str]:
    """Razorpay for every wallet currency (AED and USD as international payments, settled in INR); Cashfree for INR."""
    out = []
    for provider in settings.PAYMENT_PROVIDERS:  # in the configured order (the first is the default)
        if provider == "cashfree" and currency == "INR" and cashfree_ready():
            out.append("cashfree")
        elif provider == "razorpay" and currency in LIMITS and razorpay_ready():
            out.append("razorpay")
    return out


def provider_for(currency: str) -> str | None:
    """The default choice (the first in PAYMENT_PROVIDERS that is set up)."""
    ps = providers_for(currency)
    return ps[0] if ps else None


def name(provider: str) -> str:
    return PROVIDER_NAMES.get(provider, provider.capitalize())


def availability(currency: str) -> dict:
    lo, hi = LIMITS[currency]
    ps = providers_for(currency) if settings.payments_live else []
    return {"provider": ps[0] if ps else None, "providers": ps, "coming_soon": COMING_SOON,
            "methods": ["upi", "card", "netbanking", "wallet"] if currency == "INR" else ["card"],
            "phone_required": ["cashfree"], "min": float(lo), "max": float(hi)}


def clean_phone(phone: str | None) -> str | None:
    """An Indian mobile as Cashfree wants it: 10 digits (a +91 / 0 prefix and spaces are dropped)."""
    digits = re.sub(r"\D", "", phone or "")
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    return digits if INDIAN_MOBILE.match(digits) else None


def create_checkout(db: Session, ctx, amount: Decimal, provider: str | None = None, phone: str | None = None) -> Payment:
    ctx.require(Perm.BILLING_MANAGE)
    w = wl.get_wallet(db, ctx.organization_id)
    if not settings.payments_live:
        raise ValidationFailed("Payments are turned off in simulation mode. Add test credit instead.",
                               code="SIMULATION_MODE")
    if w.currency == "AED":
        # UAE: sold to VAT-registered businesses only (reverse charge needs the buyer's TRN).
        p0 = invoices.get_profile_row(db, ctx.organization_id)
        if not (p0 and uae.valid_trn(p0.trn)):
            raise ValidationFailed(uae.TRN_REQUIRED, code="UAE_TRN_REQUIRED", details={"field": "trn"})
    offered = providers_for(w.currency)
    if provider in COMING_SOON:
        raise ValidationFailed(f"{name(provider)} is coming soon. Please pay with "
                               f"{' or '.join(name(x) for x in offered) or 'another method'}.", code="PROVIDER_COMING_SOON")
    if not offered:
        raise ValidationFailed(f"Online payment in {w.currency} is not set up on this platform yet. "
                               "Contact support to add credit.", code="PAYMENTS_NOT_CONFIGURED")
    if provider is None:
        provider = offered[0]
    elif provider not in offered:
        raise ValidationFailed(f"{name(provider)} is not available for {w.currency} payments",
                               code="PROVIDER_NOT_AVAILABLE")
    mobile = None
    if provider == "cashfree":
        mobile = clean_phone(phone)
        if mobile is None:
            raise ValidationFailed("Enter a 10-digit Indian mobile number for Cashfree", code="PHONE_REQUIRED",
                                   details={"field": "phone"})
    lo, hi = LIMITS[w.currency]
    if not lo <= amount <= hi:
        raise ValidationFailed(f"The minimum top-up is {w.currency} {lo:,.0f} (and the most per payment is "
                               f"{w.currency} {hi:,.0f})", code="INVALID_AMOUNT",
                               details={"min": float(lo), "max": float(hi)})
    org = db.get(Organization, ctx.organization_id)
    # Prices exclude GST: the customer pays amount + GST and the wallet is credited `amount`.
    tax, buyer = invoices.checkout_tax(db, org.id, w.currency, amount, ctx.user.email)
    p = Payment(organization_id=org.id, provider=provider, amount=amount, tax_amount=tax.tax, gross_amount=tax.total,
                currency=w.currency, status="pending", created_by_id=ctx.user.id,
                meta={"tax": tax.as_dict(), "buyer": buyer})
    db.add(p)
    db.flush()
    back = f"{settings.FRONTEND_URL}/orgs/{org.id}/billing?payment={p.id}"
    label = (f"Wallet credit {w.currency} {amount:,.2f} + GST {w.currency} {tax.tax:,.2f}" if tax.tax
             else f"Wallet credit {w.currency} {amount:,.2f}")
    try:
        if provider == "cashfree" and settings.CASHFREE_CHECKOUT == "orders":
            expires = (utcnow() + timedelta(hours=24)).strftime("%Y-%m-%dT%H:%M:%SZ")  # Cashfree wants exactly this shape
            session = pp.cashfree_order(
                settings.CASHFREE_CLIENT_ID, settings.CASHFREE_CLIENT_SECRET, env=settings.CASHFREE_ENV,
                version=settings.CASHFREE_API_VERSION, amount=tax.total, payment_id=p.id, customer_id=org.id,
                return_url=back, notify_url=_cashfree_notify_url(), email=ctx.user.email, phone=mobile,
                name=ctx.user.full_name, note=label, expires_at=expires, currency=w.currency)
            # Orders open through Cashfree's checkout script: our small page /public/pay/cashfree/<id> runs it.
            co = pp.Checkout(provider_ref=p.id, url=f"{_public_base()}/api/v1/public/pay/cashfree/{p.id}")
            p.meta = {**p.meta, "payer_contact": f"+91{mobile}", "cf_mode": "order", "cf_session": session}
        elif provider == "cashfree":
            expires = (utcnow() + timedelta(hours=24)).replace(microsecond=0).isoformat()
            co = pp.cashfree_link(settings.CASHFREE_CLIENT_ID, settings.CASHFREE_CLIENT_SECRET,
                                  env=settings.CASHFREE_ENV, version=settings.CASHFREE_API_VERSION, amount=tax.total,
                                  payment_id=p.id, org_name=org.name, return_url=back,
                                  notify_url=_cashfree_notify_url(),
                                  email=ctx.user.email, phone=mobile, name=ctx.user.full_name, description=label,
                                  expires_at=expires, currency=w.currency)
            p.meta = {**p.meta, "payer_contact": f"+91{mobile}"}
        else:
            co = pp.razorpay_link(settings.RAZORPAY_KEY_ID, settings.RAZORPAY_KEY_SECRET, amount=tax.total,
                                  payment_id=p.id, org_name=org.name, callback_url=back, email=ctx.user.email,
                                  description=label, currency=w.currency)
    except pp.PaymentError as exc:
        p.status, p.failure_reason = "failed", str(exc)[:255]
        db.commit()
        raise ValidationFailed(f"The payment page could not be opened: {exc}", code="PAYMENT_PROVIDER_ERROR") from exc
    p.provider_ref, p.checkout_url = co.provider_ref, co.url
    audit_service.record(db, "billing.checkout_created", actor_user_id=ctx.user.id, organization_id=org.id,
                         target_type="payment", target_id=p.id, meta={"amount": float(amount), "currency": w.currency,
                                                                       "tax": float(tax.tax), "provider": provider})
    return p


def _public_base() -> str:
    return (settings.BACKEND_PUBLIC_URL or settings.FRONTEND_URL).rstrip("/")


def _cashfree_notify_url() -> str | None:
    """Cashfree only calls https URLs (none in local development)."""
    base = _public_base()
    return f"{base}/api/v1/webhooks/payments/cashfree" if base.startswith("https://") else None


def cashfree_checkout_page(db: Session, payment_id: str) -> dict | None:
    """What the hosted-checkout page needs for a pending Cashfree order: the session id and the mode, else None."""
    p = db.get(Payment, payment_id)
    m = (p.meta or {}) if p else {}
    if p is None or p.provider != "cashfree" or m.get("cf_mode") != "order" or not m.get("cf_session"):
        return None
    return {"status": p.status, "session": m["cf_session"], "mode": settings.CASHFREE_ENV,
            "back": f"{settings.FRONTEND_URL}/orgs/{p.organization_id}/billing?payment={p.id}"}


def gross(p: Payment) -> Decimal:
    """What the customer pays: the credit plus GST (older payments carry no tax)."""
    return Decimal(str(p.gross_amount if p.gross_amount is not None else p.amount))


def _org_payment(db: Session, ctx, payment_id: str) -> Payment:
    p = db.scalar(select(Payment).where(Payment.id == payment_id, Payment.organization_id == ctx.organization_id))
    if p is None:
        raise NotFound("Payment not found")
    return p


def get_payment(db: Session, ctx, payment_id: str) -> dict:
    from app.services.billing import refunds

    ctx.require(Perm.BILLING_READ)
    p = _org_payment(db, ctx, payment_id)
    return out(p, refunds.for_payments(db, [p.id]).get(p.id, []))


def out(p: Payment, refund_rows: list[dict] | None = None) -> dict:
    """A payment as the customer sees it. With `refund_rows` (refunds.for_payments), its refunds too."""
    m = p.meta or {}
    o = {"id": p.id, "provider": p.provider, "amount": float(p.amount), "tax_amount": float(p.tax_amount or 0),
         "gross_amount": float(gross(p)), "currency": p.currency, "status": p.status,
         "paid_at": p.paid_at.isoformat() if p.paid_at else None, "failure_reason": p.failure_reason,
         "invoice_id": m.get("invoice_id"), "invoice_number": m.get("invoice_number"),
         "method_label": m.get("method_label"), "method_detail": m.get("method_detail"),
         "provider_payment_id": m.get("provider_payment_id"), "created_at": p.created_at.isoformat()}
    if refund_rows is not None:
        from app.services.billing import refunds

        o["refunds"] = [{k: v for k, v in r.items() if k not in ("allow_negative", "refund_reference")}
                        for r in refund_rows]
        o["refunded_amount"] = refunds.refunded_of(refund_rows)
    return o


def list_payments(db: Session, ctx, params: PageParams) -> Page:
    from app.services.billing import refunds

    ctx.require(Perm.BILLING_READ)
    q = select(Payment).where(Payment.organization_id == ctx.organization_id)
    total = db.scalar(select(func.count()).select_from(q.subquery())) or 0
    rows = list(db.scalars(q.order_by(Payment.created_at.desc()).offset(params.offset).limit(params.page_size)))
    refs = refunds.for_payments(db, [p.id for p in rows])
    return Page(items=[out(p, refs.get(p.id, [])) for p in rows], total=total, page=params.page,
                page_size=params.page_size)


def mark_paid(db: Session, payment_id: str | None, provider: str, provider_ref: str | None, paid_minor: int | None,
              currency: str | None, provider_payment_id: str | None, details: dict | None = None) -> str:
    """Credit the wallet once for a verified successful payment. Returns what happened."""
    p = db.get(Payment, payment_id) if payment_id else None
    if p is None and provider_ref:
        p = db.scalar(select(Payment).where(Payment.provider == provider, Payment.provider_ref == provider_ref))
    if p is None or p.provider != provider:
        return "unknown_payment"
    if provider_ref and p.provider_ref and provider_ref != p.provider_ref:
        return "reference_mismatch"
    if p.status == "paid":
        return "already_paid"
    if paid_minor is not None and paid_minor != pp.minor_units(gross(p)):
        p.status, p.failure_reason = "failed", "Paid amount did not match the checkout"
        log.warning("payment_amount_mismatch", payment_id=p.id)
        return "amount_mismatch"
    if currency and currency.upper() != p.currency:
        p.status, p.failure_reason = "failed", "Paid currency did not match the checkout"
        return "currency_mismatch"
    w = wl.get_wallet(db, p.organization_id)
    label = (details or {}).get("method_label")
    wl.post(db, w, "credit", Decimal(str(p.amount)),
            description=f"Wallet top-up via {name(provider)}{f' ({label})' if label else ''}",
            idempotency_key=f"payment:{p.id}", reference_type="payment", reference_id=p.id,
            meta={"provider_payment_id": provider_payment_id, "provider_ref": p.provider_ref}, actor_id=p.created_by_id)
    p.status, p.paid_at, p.failure_reason = "paid", utcnow(), None
    p.meta = {**(p.meta or {}), **(details or {}), "provider_payment_id": provider_payment_id}
    # The tax invoice is issued in this same transaction (its number is allocated under a row lock).
    inv = invoices.issue_for_payment(db, p)
    p.meta = {**p.meta, "invoice_id": inv.id, "invoice_number": inv.number}
    db.info.setdefault("issued_invoices", []).append(inv.id)  # emailed by the caller after commit
    audit_service.record(db, "billing.payment_received", actor_user_id=p.created_by_id,
                         organization_id=p.organization_id, target_type="payment", target_id=p.id,
                         meta={"amount": float(p.amount), "gross": float(gross(p)), "currency": p.currency,
                               "provider": provider, "invoice": inv.number})
    _referral_check(db, p)
    return "credited"


def _referral_check(db: Session, p: Payment) -> None:
    """A first top-up can qualify a referral (services/referrals.py). It never holds up a payment."""
    from app.services import referrals

    try:
        with db.begin_nested():
            referrals.on_payment(db, p)
    except Exception:  # noqa: BLE001
        log.exception("referral_payment_check_failed", payment_id=p.id)


def mark_failed(db: Session, provider: str, provider_ref: str | None, payment_id: str | None, reason: str) -> str:
    p = db.get(Payment, payment_id) if payment_id else None
    if p is None and provider_ref:
        p = db.scalar(select(Payment).where(Payment.provider == provider, Payment.provider_ref == provider_ref))
    if p is None or p.status == "paid":
        return "ignored"
    p.status, p.failure_reason = ("expired" if "expire" in reason else "failed"), reason[:255]
    return p.status


def send_issued_invoices(db: Session) -> None:
    """After the commit: email the invoices, credit notes and refund receipts issued in this session's transaction
    (in the background)."""
    from app.tasks.payments import send_invoice_email, send_refund_email
    from app.workers.dispatch import dispatch

    for invoice_id in db.info.pop("issued_invoices", []):
        dispatch(send_invoice_email, invoice_id)
    for refund_id in db.info.pop("issued_refund_docs", []):
        dispatch(send_refund_email, refund_id)


# ------------------------------------------------------------------ asking Razorpay

def ready(provider: str) -> bool:
    """Keys are set (used to check on existing payments even when the provider is no longer offered)."""
    return razorpay_ready() if provider == "razorpay" else cashfree_ready() if provider == "cashfree" else False


def sync(db: Session, p: Payment, *, force: bool = False) -> str:
    """Bring a payment up to date from its provider's API (Razorpay or Cashfree). Returns the payment's status."""
    syncable = p.provider in ("razorpay", "cashfree") and p.status in ("pending", "failed", "expired")
    if not syncable or not p.provider_ref or not ready(p.provider):
        return p.status
    m = p.meta or {}
    last = m.get("synced_at")
    now = utcnow()
    if not force and last and last > (now - SYNC_EVERY).isoformat():
        return p.status
    p.meta = {**m, "synced_at": now.isoformat()}
    try:
        return _sync_razorpay(db, p) if p.provider == "razorpay" else _sync_cashfree(db, p)
    except pp.PaymentError as exc:
        log.warning("payment_sync_failed", payment_id=p.id, provider=p.provider, error=str(exc))
        return p.status


def _sync_razorpay(db: Session, p: Payment) -> str:
    link = pp.razorpay_fetch_link(settings.RAZORPAY_KEY_ID, settings.RAZORPAY_KEY_SECRET, p.provider_ref)
    status = link.get("status")
    if status == "paid":
        paid = [x for x in (link.get("payments") or []) if x.get("status") in ("captured", "authorized")]
        pay_id = paid[-1].get("payment_id") if paid else None
        details: dict = {}
        if pay_id:
            try:
                details = pp.razorpay_method_details(
                    pp.razorpay_fetch_payment(settings.RAZORPAY_KEY_ID, settings.RAZORPAY_KEY_SECRET, pay_id))
            except pp.PaymentError:
                details = {"method": paid[-1].get("method")} if paid[-1].get("method") else {}
        if p.status != "pending":  # a late success after the link was marked failed/expired still counts
            p.status = "pending"
        mark_paid(db, p.id, "razorpay", link.get("id"), link.get("amount_paid"), link.get("currency"), pay_id, details)
    elif status in ("expired", "cancelled") and p.status == "pending":
        mark_failed(db, "razorpay", p.provider_ref, p.id, status)
    return p.status


def _sync_cashfree(db: Session, p: Payment) -> str:
    args = (settings.CASHFREE_CLIENT_ID, settings.CASHFREE_CLIENT_SECRET, settings.CASHFREE_ENV,
            settings.CASHFREE_API_VERSION)
    if (p.meta or {}).get("cf_mode") == "order":
        return _sync_cashfree_order(db, p, args)
    if (p.meta or {}).get("cf_mode") == "autopay":
        from app.services.billing import autopay

        return autopay.sync_charge(db, p)
    link = pp.cashfree_fetch_link(*args, p.provider_ref)
    status = (link.get("link_status") or "").upper()
    # Cashfree can report EXPIRED even after a successful payment, so look for the payment itself first.
    if status in ("PAID", "PARTIALLY_PAID", "EXPIRED"):
        pay = pp.cashfree_paid_payment(*args, p.provider_ref)
        if pay is not None:
            amt = pay.get("payment_amount", link.get("link_amount_paid"))
            if p.status != "pending":
                p.status = "pending"
            mark_paid(db, p.id, "cashfree", p.provider_ref,
                      pp.minor_units(Decimal(str(amt))) if amt is not None else None,
                      pay.get("payment_currency") or link.get("link_currency"), str(pay.get("cf_payment_id") or ""),
                      {**pp.cashfree_method_details(pay), "provider_order_id": pay.get("order_id")})
            return p.status
    if status in ("EXPIRED", "CANCELLED") and p.status == "pending":
        mark_failed(db, "cashfree", p.provider_ref, p.id, status.lower())
    return p.status


def _sync_cashfree_order(db: Session, p: Payment, args: tuple) -> str:
    order = pp.cashfree_fetch_order(*args, p.provider_ref)
    status = (order.get("order_status") or "").upper()
    # Look for the successful payment itself (a late success after expiry still counts).
    pay = pp.cashfree_order_paid_payment(*args, p.provider_ref) if status in ("PAID", "EXPIRED", "ACTIVE") else None
    if pay is not None:
        amt = pay.get("payment_amount", order.get("order_amount"))
        if p.status != "pending":
            p.status = "pending"
        mark_paid(db, p.id, "cashfree", p.provider_ref,
                  pp.minor_units(Decimal(str(amt))) if amt is not None else None,
                  pay.get("payment_currency") or order.get("order_currency"), str(pay.get("cf_payment_id") or ""),
                  {**pp.cashfree_method_details(pay), "provider_order_id": p.provider_ref})
        return p.status
    if status in ("EXPIRED", "TERMINATED") and p.status == "pending":
        mark_failed(db, "cashfree", p.provider_ref, p.id, status.lower())
    return p.status


def confirm(db: Session, ctx, payment_id: str, callback: dict | None = None) -> dict:
    """The customer is back from the payment page: ask the provider now instead of waiting for the webhook."""
    ctx.require(Perm.BILLING_READ)
    p = _org_payment(db, ctx, payment_id)
    cb = callback or {}
    if p.status == "pending" and cb.get("razorpay_signature") and settings.RAZORPAY_KEY_SECRET:
        ok = pp.verify_razorpay_callback(
            settings.RAZORPAY_KEY_SECRET, link_id=cb.get("razorpay_payment_link_id", ""),
            reference_id=cb.get("razorpay_payment_link_reference_id", ""),
            status=cb.get("razorpay_payment_link_status", ""), payment_id=cb.get("razorpay_payment_id", ""),
            signature=cb.get("razorpay_signature", ""))
        # Only a hint: the credit still waits for Razorpay's own answer below.
        p.meta = {**(p.meta or {}), "callback_verified": ok}
    if p.status == "pending":
        sync(db, p)
    return out(p)


def reconcile_pending(db: Session, *, older_than: timedelta = timedelta(minutes=2),
                      within: timedelta = timedelta(days=3), limit: int = 50) -> dict:
    """Pending payments whose webhook never came (customer closed the tab, webhook not set up...)."""
    now = utcnow()
    rows = list(db.scalars(select(Payment).where(
        Payment.provider.in_(("razorpay", "cashfree")), Payment.status == "pending",
        Payment.created_at <= now - older_than, Payment.created_at >= now - within)
        .order_by(Payment.created_at).limit(limit)))
    counts: dict[str, int] = {}
    for p in rows:
        s = sync(db, p, force=True)
        counts[s] = counts.get(s, 0) + 1
    return counts


def invoice_for(db: Session, p: Payment) -> Invoice | None:
    inv_id = (p.meta or {}).get("invoice_id")
    return db.get(Invoice, inv_id) if inv_id else None
