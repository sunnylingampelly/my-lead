"""Process verified payment webhooks stored in webhook_events."""
from sqlalchemy.exc import OperationalError

from app.core.database import SessionLocal
from app.models.email import WebhookEvent
from app.utils.time import utcnow
from app.workers.celery_app import celery_app


@celery_app.task(name="app.tasks.payments.process_payment_webhook", autoretry_for=(OperationalError,),
                 retry_backoff=True, max_retries=5)
def process_payment_webhook(webhook_event_id: str) -> str:
    from app.services.billing import payments

    with SessionLocal() as db:
        w = db.get(WebhookEvent, webhook_event_id)
        if w is None or w.status in ("processed", "ignored"):
            return w.status if w else "missing"
        p, result = w.payload, "ignored"
        if w.provider == "stripe":
            obj = ((p.get("data") or {}).get("object")) or {}
            meta = obj.get("metadata") or {}
            if w.event_type in ("checkout.session.completed", "checkout.session.async_payment_succeeded") \
                    and obj.get("payment_status") == "paid":
                result = payments.mark_paid(db, meta.get("payment_id") or obj.get("client_reference_id"), "stripe",
                                            obj.get("id"), obj.get("amount_total"), obj.get("currency"),
                                            obj.get("payment_intent"))
            elif w.event_type in ("checkout.session.expired", "checkout.session.async_payment_failed"):
                result = payments.mark_failed(db, "stripe", obj.get("id"), meta.get("payment_id"),
                                              w.event_type.rsplit(".", 1)[-1])
        elif w.provider == "razorpay":
            payload = p.get("payload") or {}
            link = (payload.get("payment_link") or {}).get("entity") or {}
            pay = (payload.get("payment") or {}).get("entity") or {}
            notes = link.get("notes") or {}
            if w.event_type == "payment_link.paid":
                from app.providers.payments import razorpay_method_details

                result = payments.mark_paid(db, notes.get("payment_id") if isinstance(notes, dict) else None, "razorpay",
                                            link.get("id"), link.get("amount_paid") or pay.get("amount"),
                                            link.get("currency") or pay.get("currency"), pay.get("id"),
                                            razorpay_method_details(pay) if pay else None)
            elif w.event_type in ("payment_link.expired", "payment_link.cancelled"):
                result = payments.mark_failed(db, "razorpay", link.get("id"), None, w.event_type.rsplit(".", 1)[-1])
        elif w.provider == "cashfree" and "REFUND" in (w.event_type or "").upper():
            # A refund changed: Cashfree's API is asked for its status (refunds.on_webhook).
            from app.services.billing import refunds

            result = refunds.on_webhook(db, p.get("data") or {})
        elif w.provider == "cashfree" and (w.event_type or "").upper().startswith("SUBSCRIPTION"):
            # UPI AutoPay: the mandate and its debit are fetched from Cashfree's API (autopay.on_webhook).
            from app.services.billing import autopay

            result = autopay.on_webhook(db, p.get("data") or {})
        elif w.provider == "cashfree":
            # The webhook only says which link changed; Cashfree's API is then asked what actually happened.
            data = p.get("data") or {}
            order = data.get("order") or {}
            tags = order.get("order_tags") or {}
            link_id = (data.get("link_id") or (data.get("link_notes") or {}).get("payment_id")
                       or (tags.get("link_id") if isinstance(tags, dict) else None)
                       or (tags.get("payment_id") if isinstance(tags, dict) else None) or order.get("order_id"))
            from app.models.payment import Payment

            pay = db.get(Payment, link_id) if link_id else None
            if pay is None and link_id:
                from sqlalchemy import select

                pay = db.scalar(select(Payment).where(Payment.provider == "cashfree", Payment.provider_ref == link_id))
            if pay is not None and pay.provider == "cashfree":
                before = pay.status
                after = payments.sync(db, pay, force=True)
                if after == "paid":
                    result = "already_paid" if before == "paid" else "credited"
                else:
                    result = after if after in ("failed", "expired") else "pending"
            else:
                result = "unknown_payment"
        ok = result in ("credited", "already_paid", "failed", "expired", "pending", "success")
        w.status = "processed" if ok else "ignored"
        w.error = None if ok else result
        w.processed_at = utcnow()
        db.commit()
        # Tax invoices (and refund documents) issued in this transaction are emailed only now that it has committed.
        payments.send_issued_invoices(db)
        return result


@celery_app.task(name="app.tasks.payments.reconcile_pending_payments")
def reconcile_pending_payments() -> dict:
    """Every few minutes: ask Razorpay or Cashfree about pending payments, so a top-up is credited (and its invoice
    emailed) even when the webhook is missing or the customer closed the tab before coming back. Pending Cashfree
    refunds are checked the same way."""
    from app.core.config import settings
    from app.services.billing import payments, refunds

    if not settings.payments_live or not (payments.razorpay_ready() or payments.cashfree_ready()):
        return {}
    with SessionLocal() as db:
        counts = payments.reconcile_pending(db)
        if payments.cashfree_ready():
            counts.update(refunds.reconcile_pending(db))
        db.commit()
        payments.send_issued_invoices(db)
        return counts


@celery_app.task(name="app.tasks.payments.send_invoice_email", autoretry_for=(OperationalError,),
                 retry_backoff=True, max_retries=5)
def send_invoice_email(invoice_id: str) -> bool:
    """Email a tax invoice PDF to the organization's billing email (after the payment committed)."""
    from app.services.billing import invoices

    with SessionLocal() as db:
        sent = invoices.send_invoice(db, invoice_id)
        db.commit()
        return sent


@celery_app.task(name="app.tasks.payments.send_refund_email", autoretry_for=(OperationalError,),
                 retry_backoff=True, max_retries=5)
def send_refund_email(refund_id: str) -> bool:
    """Email a refund's credit note or refund receipt (after the refund's transaction committed)."""
    from app.services.billing import refunds

    with SessionLocal() as db:
        sent = refunds.send_refund_document(db, refund_id)
        db.commit()
        return sent
