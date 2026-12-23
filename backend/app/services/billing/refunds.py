"""Refunds of wallet top-ups back to the customer's payment method, started by a platform super admin.

* Only Cashfree payments can be refunded from here (Razorpay is off; Stripe is not offered). The refund goes
  through Cashfree's Refunds API (POST /pg/orders/{order_id}/refunds) for the order behind the payment.
* An admin refunds all or part of what the customer paid (inclusive of GST), with a reason. The matching wallet
  credit (the taxable share) is taken back from the wallet in the same transaction, so it cannot be spent while the
  refund is processed. The wallet guard: the refund is refused when the wallet's refundable credit is lower than
  what it takes back, unless the admin explicitly allows a negative balance. Welcome, trial and test credit are
  never refundable: they are always treated as still unused and excluded from the refundable credit.
* Cashfree reports a refund as SUCCESS, PENDING (and similar) or CANCELLED / REJECTED. Its refund webhook, the
  periodic reconcile job and the admin's "Check with Cashfree" bring a pending refund up to date (always by asking
  Cashfree's API, never from the webhook body alone). A refund that fails gives the wallet credit back.
* When a refund succeeds a credit note (GST-registered: against the tax invoice, own SCN series) or a refund receipt
  (not GST-registered: own SRF series) is issued in the same transaction and emailed after the commit.
"""
import uuid
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal
from html import escape

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import NotFound, ValidationFailed
from app.core.logging import get_logger
from app.models import Organization, User
from app.models.billing import Wallet, WalletTransaction
from app.models.payment import Invoice, Payment, PaymentRefund
from app.providers import payments as pp
from app.services import audit_service
from app.services.billing import invoices
from app.services.billing import payments as pay
from app.services.billing import wallet as wl
from app.utils.time import utcnow

log = get_logger(__name__)
CENT = Decimal("0.01")
# Welcome credit, simulation trial credit, test credit, referral rewards (services/referrals.py).
NON_REFUNDABLE_TYPES = ("trial_credit", "test_credit", "referral_credit")
REFUND_WINDOW = timedelta(days=180)  # Cashfree accepts refunds up to six months after the payment
REFUNDABLE_PROVIDERS = ("cashfree",)


def _money(x) -> Decimal:
    return Decimal(str(x or 0)).quantize(CENT, rounding=ROUND_HALF_UP)


# ------------------------------------------------------------------ amounts


def non_refundable_credit(db: Session, w: Wallet) -> Decimal:
    """Welcome, trial, test and referral credit ever added to the wallet. Always treated as still unused: it is
    never paid out, so a refund can only take back credit the customer paid for. Referral credit taken back
    (referrals.reverse_for_refund) no longer counts."""
    return wl.dec(db.scalar(select(func.coalesce(func.sum(WalletTransaction.amount), 0)).where(
        WalletTransaction.wallet_id == w.id, WalletTransaction.type.in_(NON_REFUNDABLE_TYPES),
        (WalletTransaction.amount > 0) | (WalletTransaction.type == "referral_credit"))))


def refundable_balance(db: Session, w: Wallet) -> Decimal:
    """Paid credit still unused: the available balance (less open holds) minus the non-refundable credit."""
    return max(Decimal(0), _money(wl.available(db, w) - non_refundable_credit(db, w)))


def _active(db: Session, payment_id: str) -> list[PaymentRefund]:
    return list(db.scalars(select(PaymentRefund).where(PaymentRefund.payment_id == payment_id,
                                                      PaymentRefund.status != "failed")))


def refunded_total(db: Session, p: Payment) -> Decimal:
    """Refunded or being refunded (pending and successful refunds)."""
    return _money(sum((Decimal(str(r.amount)) for r in _active(db, p.id)), Decimal(0)))


def remaining(db: Session, p: Payment) -> Decimal:
    return max(Decimal(0), _money(pay.gross(p)) - refunded_total(db, p))


def wallet_share(db: Session, p: Payment, amount: Decimal) -> Decimal:
    """The wallet credit taken back for refunding `amount` of the gross paid: its taxable share. The last refund
    takes back exactly what is left, so the parts always add up to the credit."""
    gross = _money(pay.gross(p))
    credit = _money(p.amount)
    if amount >= remaining(db, p):
        taken = _money(sum((Decimal(str(r.wallet_amount)) for r in _active(db, p.id)), Decimal(0)))
        return max(Decimal(0), credit - taken)
    return _money(amount * credit / gross) if gross else amount


# ------------------------------------------------------------------ output


def out(r: PaymentRefund, doc: Invoice | None = None) -> dict:
    return {"id": r.id, "payment_id": r.payment_id, "provider": r.provider, "provider_name": pay.name(r.provider),
            "amount": float(r.amount), "wallet_amount": float(r.wallet_amount), "currency": r.currency,
            "status": r.status, "provider_status": r.provider_status, "reason": r.reason,
            "failure_reason": r.failure_reason, "refund_reference": r.provider_refund_ref,
            "provider_refund_id": r.provider_refund_id, "allow_negative": bool(r.allow_negative),
            "arn": (r.meta or {}).get("refund_arn"),
            "document": {"id": doc.id, "number": doc.number, "doc_type": doc.doc_type,
                         "label": invoices.doc_label(doc)} if doc else None,
            "created_at": r.created_at.isoformat(), "processed_at": r.processed_at.isoformat() if r.processed_at
            else None}


def one(db: Session, r: PaymentRefund) -> dict:
    return out(r, db.get(Invoice, r.document_id) if r.document_id else None)


def for_payments(db: Session, payment_ids: list[str]) -> dict[str, list[dict]]:
    """Refunds of these payments (newest first), for billing history and the admin's lists."""
    if not payment_ids:
        return {}
    rows = list(db.scalars(select(PaymentRefund).where(PaymentRefund.payment_id.in_(payment_ids))
                           .order_by(PaymentRefund.created_at.desc())))
    doc_ids = {r.document_id for r in rows if r.document_id}
    docs = {d.id: d for d in db.scalars(select(Invoice).where(Invoice.id.in_(doc_ids)))} if doc_ids else {}
    result: dict[str, list[dict]] = {}
    for r in rows:
        result.setdefault(r.payment_id, []).append(out(r, docs.get(r.document_id or "")))
    return result


def refunded_of(items: list[dict]) -> float:
    return float(_money(sum((Decimal(str(x["amount"])) for x in items if x["status"] != "failed"), Decimal(0))))


def options(db: Session, p: Payment) -> dict:
    """What the admin's refund form needs: whether a refund is possible (or why not) and the limits."""
    why = _blocked(p)
    w = wl.get_wallet(db, p.organization_id) if p.organization_id else None
    return {"can_refund": why is None and remaining(db, p) > 0, "blocked_reason": why,
            "remaining": float(remaining(db, p)), "refunded": float(refunded_total(db, p)),
            "wallet_balance": float(_money(w.balance)) if w else None,
            "refundable_balance": float(refundable_balance(db, w)) if w else None,
            "non_refundable_credit": float(_money(non_refundable_credit(db, w))) if w else None,
            "credit_ratio": float(Decimal(str(p.amount)) / pay.gross(p)) if pay.gross(p) else 1.0,
            "window_ends": (p.paid_at + REFUND_WINDOW).isoformat() if p.paid_at else None}


def _blocked(p: Payment) -> str | None:
    if p.status != "paid":
        return "Only paid payments can be refunded"
    if p.provider not in REFUNDABLE_PROVIDERS:
        return f"{pay.name(p.provider)} payments can't be refunded from Lead Orbit. Refund them in the provider's dashboard."
    if not pay.ready(p.provider):
        return f"{pay.name(p.provider)} keys are not set on this server"
    if p.paid_at and p.paid_at < utcnow() - REFUND_WINDOW:
        return "Cashfree refunds are possible only up to six months after the payment"
    if not _order_id(p):
        return "The Cashfree order of this payment is not known yet. Check it with Cashfree first."
    if not p.organization_id:
        return "The organization of this payment was deleted"
    return None


def _order_id(p: Payment) -> str | None:
    """The Cashfree order to refund: orders checkout uses our payment id; a payment link has its own order."""
    m = p.meta or {}
    return m.get("provider_order_id") or (p.provider_ref if m.get("cf_mode") == "order" else None)


def _args() -> tuple:
    return (settings.CASHFREE_CLIENT_ID, settings.CASHFREE_CLIENT_SECRET, settings.CASHFREE_ENV,
            settings.CASHFREE_API_VERSION)


# ------------------------------------------------------------------ creating


def create(db: Session, admin: User, payment_id: str, amount: Decimal, reason: str,
           allow_negative: bool = False) -> PaymentRefund:
    """Refund `amount` (what goes back to the customer, inclusive of GST) of a paid Cashfree top-up."""
    p = db.get(Payment, payment_id)
    if p is None:
        raise NotFound("Payment not found")
    why = _blocked(p)
    if why:
        raise ValidationFailed(why, code="REFUND_NOT_POSSIBLE")
    reason = " ".join((reason or "").split())
    if len(reason) < 3:
        raise ValidationFailed("Give a reason for the refund", code="INVALID_REASON", details={"field": "reason"})
    amount = _money(amount)
    left = remaining(db, p)
    if amount <= 0 or amount > left:
        raise ValidationFailed(f"Refund between {p.currency} 0.01 and {p.currency} {left:,.2f} (what is left of this "
                               "payment)", code="INVALID_REFUND_AMOUNT", details={"max": float(left)})
    w = wl.get_wallet(db, p.organization_id, lock=True)  # held until the commit: no spending meanwhile
    take = wallet_share(db, p, amount)
    can = refundable_balance(db, w)
    if take > can and not allow_negative:
        raise ValidationFailed(
            f"The wallet has only {w.currency} {can:,.2f} of unused paid credit (welcome and trial credit is "
            f"non-refundable); this refund takes back {w.currency} {take:,.2f}. Refund less, or allow the balance "
            "to go negative.", code="WALLET_BALANCE_TOO_LOW",
            details={"refundable_balance": float(can), "wallet_amount": float(take)})
    r = PaymentRefund(organization_id=p.organization_id, payment_id=p.id, provider=p.provider,
                      provider_refund_ref=f"LOR{uuid.uuid4().hex}", amount=amount, wallet_amount=take,
                      currency=p.currency, status="pending", reason=reason[:200], allow_negative=bool(allow_negative),
                      created_by_id=admin.id, meta={})
    db.add(r)
    db.flush()
    try:
        cf = pp.cashfree_refund(settings.CASHFREE_CLIENT_ID, settings.CASHFREE_CLIENT_SECRET,
                                env=settings.CASHFREE_ENV, version=settings.CASHFREE_API_VERSION,
                                order_id=_order_id(p), refund_id=r.provider_refund_ref, amount=amount,
                                note=reason, idempotency_key=r.id)
    except pp.PaymentError as exc:
        if exc.status is not None:  # Cashfree answered: nothing was refunded
            r.status, r.provider_status, r.failure_reason = "failed", "REJECTED", str(exc)[:255]
            r.processed_at = utcnow()
            _audit(db, admin, r, p, f"Refund of {p.currency} {amount:,.2f} refused by Cashfree: {exc}")
            db.commit()
            raise ValidationFailed(f"Cashfree did not accept the refund: {exc}", code="REFUND_PROVIDER_ERROR",
                                   details={"refund_id": r.id}) from exc
        # No answer: the refund may or may not exist. Take the credit back now; checking with Cashfree later
        # either confirms it or gives the credit back.
        log.warning("refund_outcome_unknown", refund_id=r.id, error=str(exc))
        cf = {"refund_status": "PENDING", "status_description": str(exc)}
        r.meta = {"outcome_unknown": True}
    _debit(db, w, r, admin.id)
    _apply(db, r, cf)
    if r.status != "failed":
        from app.services import referrals

        referrals.reverse_for_refund(db, p, admin.id)  # a refunded top-up earns no referral credit
    _audit(db, admin, r, p, f"Refunded {p.currency} {amount:,.2f} via {pay.name(p.provider)} "
                            f"({r.status}): {reason}"[:255])
    return r


def _audit(db: Session, admin: User | None, r: PaymentRefund, p: Payment, summary: str) -> None:
    audit_service.record(db, "admin.payment_refunded", actor_user_id=admin.id if admin else None,
                         organization_id=p.organization_id, target_type="payment", target_id=p.id, summary=summary,
                         meta={"refund_id": r.id, "amount": float(r.amount), "wallet_amount": float(r.wallet_amount),
                               "currency": r.currency, "status": r.status, "allow_negative": bool(r.allow_negative)})


def _debit(db: Session, w: Wallet, r: PaymentRefund, actor_id: str | None) -> None:
    wl.post(db, w, "refund", -Decimal(str(r.wallet_amount)),
            description=f"Refund to your payment method via {pay.name(r.provider)}: {r.reason}"[:255],
            idempotency_key=f"refund:{r.id}", reference_type="payment_refund", reference_id=r.id,
            meta={"payment_id": r.payment_id, "refund_amount": float(r.amount)}, actor_id=actor_id)
    r.meta = {**(r.meta or {}), "wallet_debited": True}


# ------------------------------------------------------------------ status


def _apply(db: Session, r: PaymentRefund, cf: dict) -> str:
    """Bring a refund up to date from Cashfree's refund entity."""
    raw = str(cf.get("refund_status") or "").upper()
    if cf.get("cf_refund_id"):
        r.provider_refund_id = str(cf["cf_refund_id"])[:64]
    if cf.get("refund_arn"):
        r.meta = {**(r.meta or {}), "refund_arn": str(cf["refund_arn"])[:64]}
    if r.status != "pending":
        return r.status  # success and failure are final
    r.provider_status = raw[:30] or r.provider_status
    status = pp.REFUND_STATUSES.get(raw, "pending")
    if status == "success":
        _succeed(db, r)
    elif status == "failed":
        _fail(db, r, cf.get("status_description") or f"Cashfree reported the refund as {raw.lower()}")
    return r.status


def _succeed(db: Session, r: PaymentRefund) -> None:
    p = db.get(Payment, r.payment_id)
    r.status, r.processed_at, r.failure_reason = "success", utcnow(), None
    doc = invoices.issue_refund_document(db, p, pay.invoice_for(db, p), Decimal(str(r.amount)), r.reason)
    r.document_id = doc.id
    db.info.setdefault("issued_refund_docs", []).append(r.id)  # emailed by the caller after commit
    audit_service.record(db, "billing.refund_succeeded", organization_id=r.organization_id, target_type="payment",
                         target_id=r.payment_id, summary=f"Refund of {r.currency} {Decimal(str(r.amount)):,.2f} "
                                                         f"succeeded; {invoices.doc_label(doc)} {doc.number}",
                         meta={"refund_id": r.id, "document": doc.number})


def _fail(db: Session, r: PaymentRefund, reason: str) -> None:
    r.status, r.processed_at, r.failure_reason = "failed", utcnow(), str(reason)[:255]
    if (r.meta or {}).get("wallet_debited") and r.organization_id:
        w = wl.get_wallet(db, r.organization_id)
        wl.post(db, w, "refund", Decimal(str(r.wallet_amount)),
                description=f"Refund via {pay.name(r.provider)} did not go through: wallet credit restored"[:255],
                idempotency_key=f"refund-reversal:{r.id}", reference_type="payment_refund", reference_id=r.id,
                meta={"payment_id": r.payment_id})
    audit_service.record(db, "billing.refund_failed", organization_id=r.organization_id, target_type="payment",
                         target_id=r.payment_id, summary=f"Refund failed: {r.failure_reason}"[:255],
                         meta={"refund_id": r.id})


def sync(db: Session, r: PaymentRefund) -> str:
    """Ask Cashfree about a pending refund. Returns its status."""
    if r.status != "pending" or r.provider != "cashfree" or not pay.ready("cashfree"):
        return r.status
    p = db.get(Payment, r.payment_id)
    order_id = _order_id(p) if p else None
    if not order_id:
        return r.status
    try:
        cf = pp.cashfree_fetch_refund(*_args(), order_id, r.provider_refund_ref)
    except pp.PaymentError as exc:
        if exc.status == 404 and (r.meta or {}).get("outcome_unknown"):
            _fail(db, r, "Cashfree has no record of this refund")
        else:
            log.warning("refund_sync_failed", refund_id=r.id, error=str(exc))
        return r.status
    r.meta = {**(r.meta or {}), "synced_at": utcnow().isoformat()}
    return _apply(db, r, cf)


def on_webhook(db: Session, data: dict) -> str:
    """A Cashfree refund webhook (REFUND_STATUS_WEBHOOK): find our refund by its refund_id, then ask Cashfree."""
    rf = data.get("refund") if isinstance(data.get("refund"), dict) else {}
    ref = str(rf.get("refund_id") or "")
    r = db.scalar(select(PaymentRefund).where(PaymentRefund.provider == "cashfree",
                                              PaymentRefund.provider_refund_ref == ref)) if ref else None
    if r is None:
        return "unknown_refund"  # e.g. an automatic refund Cashfree made on its own
    return sync(db, r)


def reconcile_pending(db: Session, *, older_than: timedelta = timedelta(minutes=2), limit: int = 50) -> dict:
    counts: dict[str, int] = {}
    for r in list(db.scalars(select(PaymentRefund).where(PaymentRefund.status == "pending",
                                                         PaymentRefund.created_at <= utcnow() - older_than)
                             .order_by(PaymentRefund.created_at).limit(limit))):
        s = sync(db, r)
        counts[f"refund_{s}"] = counts.get(f"refund_{s}", 0) + 1
    return counts


def get(db: Session, refund_id: str) -> PaymentRefund:
    r = db.get(PaymentRefund, refund_id)
    if r is None:
        raise NotFound("Refund not found")
    return r


def resync(db: Session, admin: User, refund_id: str) -> dict:
    r = get(db, refund_id)
    before = r.status
    after = sync(db, r)
    audit_service.record(db, "admin.refund_synced", actor_user_id=admin.id, organization_id=r.organization_id,
                         target_type="payment", target_id=r.payment_id,
                         summary=f"Refund checked with {pay.name(r.provider)}: {before} → {after}")
    return {"before": before, "status": after}


# ------------------------------------------------------------------ email


def refund_email(db: Session, r: PaymentRefund, doc: Invoice):
    from app.services.mail_templates import (
        RenderedEmail,
        _text,
        amount_hero,
        details_table,
        note_box,
        p,
        render,
    )

    payment = db.get(Payment, r.payment_id)
    m = (payment.meta or {}) if payment else {}
    org = db.get(Organization, r.organization_id) if r.organization_id else None
    cur = r.currency
    amount, credit = invoices._money(r.amount, cur), invoices._money(r.wallet_amount, cur)
    label = invoices.doc_label(doc)
    url = f"{settings.FRONTEND_URL}/orgs/{r.organization_id}/billing?tab=invoices"
    when = invoices._local_time(r.processed_at or utcnow(), cur)
    details = [(f"{label} number", doc.number), ("Refunded on", when), ("Reason", r.reason),
               ("Original payment", invoices._money(pay.gross(payment), cur) if payment else ""),
               (f"{pay.name(r.provider)} payment ID", m.get("provider_payment_id") or ""),
               ("Bank reference (ARN)", (r.meta or {}).get("refund_arn") or ""),
               ("Wallet credit taken back", credit)]
    w = wl.get_wallet(db, r.organization_id) if r.organization_id else None
    if w is not None and w.currency == cur:
        details.append(("Wallet balance now", invoices._money(w.balance, cur)))
    name = ((doc.buyer or {}).get("legal_name") or (org.name if org else "")).strip()
    tax_note = ("The GST charged on this amount is reversed by the credit note, so you can adjust your input tax "
                "credit. " if doc.doc_type == "credit_note" else "")
    body = (p(f"Hello{(' ' + escape(name)) if name else ''}, we have refunded <strong>{escape(amount)}</strong> to the "
              f"payment method you used. Banks usually take 5 to 7 working days to show it.")
            + amount_hero("Amount refunded", amount, f"Refunded on {when}", badge="Refund processed")
            + details_table([(k, v) for k, v in details if v])
            + note_box(f"<strong>Your {escape(label.lower())} {escape(doc.number)} is attached as a PDF.</strong> "
                       + escape(tax_note) + "You can download it any time from Billing → Invoices.", "success"))
    plain = [f"We have refunded {amount} to the payment method you used. Banks usually take 5 to 7 working days.",
             "\n".join(f"{k}: {v}" for k, v in details if v),
             f"Your {label.lower()} {doc.number} is attached as a PDF. Download it any time: {url}"]
    return RenderedEmail(
        subject=f"Refund processed: {amount} · {label} {doc.number}",
        html=render(title="Refund processed", body_html=body, preheader=f"{amount} refunded. {label} {doc.number} "
                    "attached.", cta=("View billing and invoices", url), show_link=False,
                    footer=f"This was sent to your organization's billing email by {settings.APP_NAME}."),
        text=_text(*plain))


def send_refund_document(db: Session, refund_id: str) -> bool:
    """Email the credit note or refund receipt to the billing email and the person who paid. After the commit."""
    from app.providers.email.base import OutboundEmail
    from app.providers.email.factory import get_system_email_provider

    r = db.get(PaymentRefund, refund_id)
    doc = db.get(Invoice, r.document_id) if r and r.document_id else None
    if doc is None or doc.emailed_at is not None:
        return False
    to: list[tuple[str, str | None]] = []
    if (doc.buyer or {}).get("email"):
        to.append((doc.buyer["email"].strip(), (doc.buyer or {}).get("legal_name")))
    payment = db.get(Payment, r.payment_id)
    u = db.get(User, payment.created_by_id) if payment and payment.created_by_id else None
    if u and u.email and u.email.lower() not in {e.lower() for e, _ in to}:
        to.append((u.email, u.full_name))
    if not to:
        return False
    mail = refund_email(db, r, doc)
    pdf = invoices.render_pdf(doc)
    provider = get_system_email_provider()
    sent = False
    stamp = utcnow().strftime("%Y%m%d%H%M%S")
    for email, name in to:
        result = provider.send(OutboundEmail(
            to_email=email, to_name=name, subject=mail.subject, html=mail.html, text=mail.text,
            from_email=settings.SYSTEM_EMAIL_FROM_ADDRESS, from_name=settings.SYSTEM_EMAIL_FROM_NAME,
            reply_to=settings.SYSTEM_EMAIL_REPLY_TO, tags=("system:refund",),
            idempotency_key=f"refund:{doc.id}:{email.lower()}:{stamp}",
            attachments=((invoices.pdf_filename(doc), "application/pdf", pdf),)))
        sent = sent or result.accepted
    if sent:
        doc.emailed_at = utcnow()
    return sent
