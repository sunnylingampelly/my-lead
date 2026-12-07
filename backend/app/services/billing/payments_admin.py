"""The platform admin's view of money coming in: every wallet top-up across organizations, totals per currency,
one payment's full story (customer, Razorpay ids, invoice, wallet credit, refunds, webhooks) and the few actions
(ask Razorpay again, resend the invoice email, refund a Cashfree payment: services/billing/refunds.py). Card
numbers never exist here; only what Razorpay reports."""
import csv
import io
from datetime import UTC, date, datetime, time, timedelta

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.errors import NotFound, ValidationFailed
from app.models import Organization, User
from app.models.billing import WalletTransaction
from app.models.email import WebhookEvent
from app.models.payment import Invoice, Payment
from app.schemas.common import Page, PageParams
from app.services import audit_service
from app.services.billing import invoices, refunds
from app.services.billing import payments as pay
from app.utils.time import utcnow

STATUSES = ("pending", "paid", "failed", "expired")


def _day(s: str | None, end: bool = False) -> datetime | None:
    if not s:
        return None
    try:
        d = date.fromisoformat(s)
    except ValueError as exc:
        raise ValidationFailed("Dates look like 2026-12-31", code="INVALID_DATE") from exc
    return datetime.combine(d + timedelta(days=1) if end else d, time.min, tzinfo=UTC)


def _query(status: str | None, currency: str | None, search: str | None, date_from: str | None,
           date_to: str | None, provider: str | None = None):
    q = select(Payment, Organization.name, User.email, User.full_name) \
        .join(Organization, Organization.id == Payment.organization_id, isouter=True) \
        .join(User, User.id == Payment.created_by_id, isouter=True)
    if status:
        if status not in STATUSES:
            raise ValidationFailed("Unknown status", code="INVALID_STATUS")
        q = q.where(Payment.status == status)
    if currency:
        q = q.where(Payment.currency == currency.upper()[:3])
    if provider:
        q = q.where(Payment.provider == provider.lower()[:20])
    if search and search.strip():
        term = f"%{search.strip()[:100]}%"
        q = q.where(or_(Organization.name.ilike(term), User.email.ilike(term), Payment.id == search.strip(),
                        Payment.provider_ref == search.strip(),
                        func.json_unquote(func.json_extract(Payment.meta, "$.provider_payment_id")) == search.strip(),
                        func.json_unquote(func.json_extract(Payment.meta, "$.invoice_number")).ilike(term)))
    if (start := _day(date_from)) is not None:
        q = q.where(Payment.created_at >= start)
    if (end := _day(date_to, end=True)) is not None:
        q = q.where(Payment.created_at < end)
    return q


def _row(p: Payment, org_name: str | None, email: str | None, name: str | None,
         refund_rows: list[dict] | None = None) -> dict:
    m = p.meta or {}
    fee = m.get("provider_fee_minor")
    return {**pay.out(p), "organization_id": p.organization_id, "organization": org_name or "(deleted)",
            "paid_by": {"name": name, "email": email or m.get("payer_email")},
            "provider_name": pay.name(p.provider), "provider_ref": p.provider_ref,
            "razorpay_fee": round(fee / 100, 2) if fee is not None else None,
            "international": bool(m.get("international")),
            "refunded_amount": refunds.refunded_of(refund_rows or [])}


def _rows(db: Session, rows) -> list[dict]:
    refs = refunds.for_payments(db, [r[0].id for r in rows])
    return [_row(*r, refund_rows=refs.get(r[0].id, [])) for r in rows]


def list_payments(db: Session, params: PageParams, *, status: str | None = None, currency: str | None = None,
                  search: str | None = None, date_from: str | None = None, date_to: str | None = None,
                  provider: str | None = None) -> Page:
    q = _query(status, currency, search, date_from, date_to, provider)
    total = db.scalar(select(func.count()).select_from(q.subquery())) or 0
    rows = db.execute(q.order_by(Payment.created_at.desc()).offset(params.offset).limit(params.page_size)).all()
    return Page(items=_rows(db, rows), total=total, page=params.page, page_size=params.page_size)


def summary(db: Session, days: int = 30) -> dict:
    """Totals per currency (never added across currencies), counts by status and a daily series of collections."""
    now = utcnow()
    since = now - timedelta(days=days)
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    gross_col = func.coalesce(Payment.gross_amount, Payment.amount)

    def money(where) -> dict[str, dict]:
        rows = db.execute(select(Payment.currency, func.count(), func.coalesce(func.sum(gross_col), 0),
                                 func.coalesce(func.sum(Payment.amount), 0), func.coalesce(func.sum(Payment.tax_amount), 0))
                          .where(Payment.status == "paid", *where).group_by(Payment.currency)).all()
        return {c: {"count": n, "collected": float(g), "credited": float(a), "tax": float(t)} for c, n, g, a, t in rows}

    counts = dict(db.execute(select(Payment.status, func.count()).where(Payment.created_at >= since)
                             .group_by(Payment.status)).all())
    day = func.date(Payment.paid_at)
    daily = db.execute(select(day, Payment.currency, func.sum(gross_col))
                       .where(Payment.status == "paid", Payment.paid_at >= since)
                       .group_by(day, Payment.currency)).all()
    series: dict[str, dict[str, float]] = {}
    for d, cur, total in daily:
        series.setdefault(cur, {})[str(d)] = float(total or 0)
    dates = [(since + timedelta(days=i + 1)).date().isoformat() for i in range(days)]
    paying = db.scalar(select(func.count(func.distinct(Payment.organization_id))).where(Payment.status == "paid")) or 0
    attempted = sum(counts.values())
    return {
        "days": days,
        "all_time": money([]),
        "this_month": money([Payment.paid_at >= month_start]),
        "period": money([Payment.paid_at >= since]),
        "counts": {s: int(counts.get(s, 0)) for s in STATUSES},
        "success_rate": round(100 * counts.get("paid", 0) / attempted, 1) if attempted else None,
        "paying_organizations": int(paying),
        "daily": {cur: [{"date": d, "amount": round(v.get(d, 0), 2)} for d in dates] for cur, v in series.items()},
    }


def _get(db: Session, payment_id: str) -> Payment:
    p = db.get(Payment, payment_id)
    if p is None:
        raise NotFound("Payment not found")
    return p


def detail(db: Session, payment_id: str) -> dict:
    p = _get(db, payment_id)
    org = db.get(Organization, p.organization_id) if p.organization_id else None
    u = db.get(User, p.created_by_id) if p.created_by_id else None
    m = p.meta or {}
    inv = pay.invoice_for(db, p)
    credit = db.scalar(select(WalletTransaction).where(WalletTransaction.reference_type == "payment",
                                                       WalletTransaction.reference_id == p.id))
    # Webhooks about this payment link (payloads carry the link id; looked at around the payment's time only).
    hooks = []
    if p.provider_ref:
        lo, hi = p.created_at - timedelta(hours=1), p.created_at + timedelta(days=4)
        for w in db.scalars(select(WebhookEvent).where(WebhookEvent.provider == p.provider,
                                                       WebhookEvent.channel == "payments",
                                                       WebhookEvent.received_at >= lo, WebhookEvent.received_at <= hi)
                            .order_by(WebhookEvent.received_at).limit(500)):
            if p.provider_ref in str(w.payload):
                hooks.append({"id": w.id, "event_type": w.event_type, "status": w.status, "error": w.error,
                              "received_at": w.received_at.isoformat()})
    tax = m.get("tax") or {}
    refund_rows = refunds.for_payments(db, [p.id]).get(p.id, [])
    return {
        **_row(p, org.name if org else None, u.email if u else None, u.full_name if u else None, refund_rows),
        "refunds": refund_rows,
        "refund": refunds.options(db, p),
        "checkout_url": p.checkout_url,
        "buyer": m.get("buyer"),
        "tax": {"treatment": tax.get("treatment"), "rate": tax.get("rate"), "cgst": tax.get("cgst"),
                "sgst": tax.get("sgst"), "igst": tax.get("igst"), "place_of_supply": tax.get("place_of_supply")},
        "payer_contact": m.get("payer_contact"),
        "callback_verified": m.get("callback_verified"),
        "synced_at": m.get("synced_at"),
        "invoice": invoices.invoice_out(inv) if inv else None,
        "wallet_credit": {"id": credit.id, "amount": float(credit.amount), "balance_after": float(credit.balance_after),
                          "created_at": credit.created_at.isoformat()} if credit else None,
        "webhooks": hooks,
    }


def resync(db: Session, admin: User, payment_id: str) -> dict:
    p = _get(db, payment_id)
    if not pay.ready(p.provider):
        raise ValidationFailed(f"{pay.name(p.provider)} keys are not set on this server", code="PAYMENTS_NOT_CONFIGURED")
    before = p.status
    after = pay.sync(db, p, force=True)
    audit_service.record(db, "admin.payment_synced", actor_user_id=admin.id, organization_id=p.organization_id,
                         target_type="payment", target_id=p.id,
                         summary=f"Checked with {pay.name(p.provider)}: {before} → {after}")
    return {"before": before, "status": after, "provider": pay.name(p.provider)}


def resend_invoice(db: Session, admin: User, payment_id: str) -> Invoice:
    p = _get(db, payment_id)
    inv = pay.invoice_for(db, p)
    if inv is None:
        raise ValidationFailed("This payment has no invoice (it is not paid)", code="NO_INVOICE")
    inv.emailed_at = None  # send_invoice sends only once per invoice
    audit_service.record(db, "admin.invoice_resent", actor_user_id=admin.id, organization_id=p.organization_id,
                         target_type="invoice", target_id=inv.id, summary=f"Invoice {inv.number} emailed again")
    return inv


def invoice(db: Session, invoice_id: str) -> Invoice:
    i = db.get(Invoice, invoice_id)
    if i is None:
        raise NotFound("Invoice not found")
    return i


CSV_COLUMNS = ["created_at", "paid_at", "status", "provider", "organization", "paid_by", "currency", "credit", "gst",
               "total_paid", "method", "provider_payment_id", "provider_link_id", "invoice_number", "razorpay_fee",
               "failure_reason", "payment_id", "refunded"]


def export_csv(db: Session, **filters) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(CSV_COLUMNS)
    q = _query(**filters).order_by(Payment.created_at.desc()).limit(50_000)
    for x in _rows(db, db.execute(q).all()):
        w.writerow([x["created_at"], x["paid_at"] or "", x["status"], x["provider_name"], x["organization"],
                    x["paid_by"]["email"] or "",
                    x["currency"], f"{x['amount']:.2f}", f"{x['tax_amount']:.2f}", f"{x['gross_amount']:.2f}",
                    " ".join(v for v in (x["method_label"], x["method_detail"]) if v),
                    x["provider_payment_id"] or "", x["provider_ref"] or "", x["invoice_number"] or "",
                    "" if x["razorpay_fee"] is None else f"{x['razorpay_fee']:.2f}", x["failure_reason"] or "", x["id"],
                    f"{x['refunded_amount']:.2f}"])
    return buf.getvalue()
