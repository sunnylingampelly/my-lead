"""Which internal changes become webhook events, and what each event carries.

Events are collected from every SQLAlchemy session as it flushes, so they are seen whichever feature made the
change (the app, the public API, forms, lead sources, automation, imports through the ORM...):
* contact.created  - a new Contact row
* contact.updated  - a meaningful contact field changed (name, email, phone, company, address, status, lifecycle,
                     owner, custom fields, consent) or a tag was added; lead-score recalculation alone does not count
* deal.created / deal.stage_changed / deal.won / deal.lost / form.submitted / lead.received
                   - the CRM event log rows the CRM, forms and lead sources already write (crm_events)
* quote.accepted / payment.received
                   - crm_events too: a buyer accepted a quote; the team confirmed a UPI payment (deal or booking)
* booking.created / booking.rescheduled / booking.cancelled
                   - a new Booking row (one with rescheduled_from_id is the new time of a moved booking), or a
                     booking whose status changed to cancelled (by the visitor or the team)

They are only sent once the transaction commits (nothing is sent for a rolled-back change), and only for
applications that have an enabled webhook endpoint: everything else costs one indexed query after the commit.
Delivery itself is a background job (services/developers/webhooks.py).
"""
from sqlalchemy import event, inspect, select
from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.models import Contact, ContactTag, CrmEvent, Deal
from app.models.booking import Booking
from app.models.developers import WebhookEndpoint
from app.models.sheets import SheetFeed
from app.utils.time import utcnow

log = get_logger(__name__)

_KEY = "webhook_events"
MAX_PER_TRANSACTION = 10_000  # a bound for very large transactions (imports commit in chunks well below this)
BATCH = 200  # events per background job
CRM_KINDS = {"deal_created": "deal.created", "deal_stage_changed": "deal.stage_changed", "deal_won": "deal.won",
             "deal_lost": "deal.lost", "form_submitted": "form.submitted", "lead_received": "lead.received",
             "quote_accepted": "quote.accepted", "payment_received": "payment.received"}
CONTACT_FIELDS = ("first_name", "last_name", "email", "phone", "company", "company_id", "city", "state", "country",
                  "postal_code", "timezone", "status", "lifecycle_stage", "owner_id", "attributes", "email_consent",
                  "email_unsubscribed_at")


def _pending(session: Session) -> dict:
    return session.info.setdefault(_KEY, {})


def _add(session: Session, key: tuple, ev: dict) -> None:
    from app.services.developers.webhooks import new_event_id

    pending = _pending(session)
    if key in pending or len(pending) >= MAX_PER_TRANSACTION:
        return
    if ev["type"] == "contact.updated" and ("contact.created", ev["contact_id"]) in pending:
        return  # created in this transaction: the created event already carries the final state
    pending[key] = {"id": new_event_id(), "created_at": utcnow().isoformat(), **ev}


def _contact_changed(c: Contact) -> bool:
    state = inspect(c)
    return any(state.attrs[f].history.has_changes() for f in CONTACT_FIELDS)


def _contact_event(session: Session, kind: str, contact_id: str, application_id: str) -> None:
    _add(session, (kind, contact_id), {"type": kind, "application_id": application_id, "contact_id": contact_id})


@event.listens_for(Session, "after_flush")
def _collect(session: Session, _flush_context) -> None:
    try:
        for obj in session.new:
            if isinstance(obj, Contact):
                _contact_event(session, "contact.created", obj.id, obj.application_id)
            elif isinstance(obj, CrmEvent) and obj.kind in CRM_KINDS:
                _add(session, ("crm", obj.id), {"type": CRM_KINDS[obj.kind], "application_id": obj.application_id,
                                                "contact_id": obj.contact_id,
                                                "deal_id": obj.deal_id, "data": dict(obj.data or {})})
            elif isinstance(obj, Booking):
                kind = "booking.rescheduled" if obj.rescheduled_from_id else "booking.created"
                _add(session, (kind, obj.id), {"type": kind, "application_id": obj.application_id,
                                               "contact_id": obj.contact_id, "booking_id": obj.id})
        for obj in session.new:
            if isinstance(obj, ContactTag) and obj.contact_id:
                _contact_event(session, "contact.updated", obj.contact_id, obj.application_id)
        for obj in session.dirty:
            if isinstance(obj, Contact) and _contact_changed(obj):
                _contact_event(session, "contact.updated", obj.id, obj.application_id)
            elif isinstance(obj, Booking) and obj.status == "cancelled" and (
                    inspect(obj).attrs["status"].history.has_changes()):
                _add(session, ("booking.cancelled", obj.id), {"type": "booking.cancelled",
                                                              "application_id": obj.application_id,
                                                              "contact_id": obj.contact_id, "booking_id": obj.id})
    except Exception:  # noqa: BLE001 - webhooks must never break the change itself
        log.exception("webhook_collect_failed")


@event.listens_for(Session, "after_soft_rollback")
def _discard(session: Session, previous_transaction) -> None:
    # A rolled-back SAVEPOINT keeps the outer transaction's events (anything it undid is skipped at delivery,
    # as the record no longer exists); a real rollback drops them all.
    if not previous_transaction.nested:
        session.info.pop(_KEY, None)


@event.listens_for(Session, "after_commit")
def _enqueue(session: Session) -> None:
    if session.get_nested_transaction() is not None:  # a SAVEPOINT was released: wait for the real commit
        return
    pending = session.info.pop(_KEY, None)
    if not pending:
        return
    try:
        events = list(pending.values())
        app_ids = {e["application_id"] for e in events}
        with session.get_bind().connect() as conn:
            live = set(conn.execute(select(WebhookEndpoint.application_id).where(
                WebhookEndpoint.application_id.in_(app_ids), WebhookEndpoint.enabled.is_(True)).distinct()).scalars())
            sheet_apps = set(conn.execute(select(SheetFeed.application_id).where(
                SheetFeed.application_id.in_(app_ids), SheetFeed.enabled.is_(True)).distinct()).scalars())
        if sheet_apps:
            _enqueue_sheets(session, [e for e in events if e["application_id"] in sheet_apps])
        events = [e for e in events if e["application_id"] in live]
        if events:
            from app.tasks.webhooks import deliver_webhook_events
            from app.workers.dispatch import dispatch

            for i in range(0, len(events), BATCH):
                dispatch(deliver_webhook_events, events[i:i + BATCH])
    except Exception:  # noqa: BLE001 - never fail the caller's commit
        log.exception("webhook_enqueue_failed")


def _enqueue_sheets(session: Session, events: list[dict]) -> None:
    from app.core.database import SessionLocal
    from app.services.integrations import sheets
    from app.tasks.webhooks import append_sheet_rows
    from app.workers.dispatch import dispatch

    try:
        with SessionLocal() as db:
            by_feed = sheets.feeds_for(db, events)
        for feed_id, evs in by_feed.items():
            for i in range(0, len(evs), BATCH):
                dispatch(append_sheet_rows, feed_id, evs[i:i + BATCH])
    except Exception:  # noqa: BLE001 - never fail the caller's commit
        log.exception("sheets_enqueue_failed")


# ------------------------------------------------------------------ payloads

def build_data(db: Session, ev: dict) -> dict | None:
    """The `data` of an event, from the records as they are now. None when the record no longer exists."""
    from app.services.developers import serializers

    kind = ev["type"]
    contact = db.get(Contact, ev["contact_id"]) if ev.get("contact_id") else None
    if contact is not None and contact.application_id != ev["application_id"]:
        return None
    c = serializers.contact(contact) if contact is not None else None
    if kind.startswith("contact."):
        return {"contact": c} if c else None
    extra = ev.get("data") or {}
    if kind in ("quote.accepted", "payment.received"):
        return _money_data(db, ev, kind, c)
    if kind.startswith("deal."):
        deal = db.get(Deal, ev["deal_id"]) if ev.get("deal_id") else None
        if deal is None or deal.application_id != ev["application_id"]:
            return None
        out = {"deal": serializers.deal(db, deal), "contact": c}
        if kind == "deal.stage_changed":
            out["previous_stage_id"] = extra.get("from_stage_id")
        return out
    if kind == "form.submitted":
        from app.models.forms import LeadForm, LeadFormSubmission

        sub = db.get(LeadFormSubmission, extra.get("submission_id") or "")
        form = db.get(LeadForm, extra.get("form_id") or "")
        if sub is None or form is None or form.application_id != ev["application_id"]:
            return None
        return {"form": {"id": form.id, "name": form.name},
                "submission": {"id": sub.id, "values": sub.values or {}, "page_url": sub.page_url,
                               "utm": sub.utm or {}, "created_at": sub.created_at.isoformat()},
                "contact": c}
    if kind.startswith("booking."):
        b = db.get(Booking, ev.get("booking_id") or "")
        if b is None or b.application_id != ev["application_id"]:
            return None
        if contact is None and b.contact_id:  # linked after the booking row was first written
            linked = db.get(Contact, b.contact_id)
            visible = linked is not None and linked.application_id == b.application_id
            c = serializers.contact(linked) if visible else None
        out = {"booking": serializers.booking(db, b), "contact": c}
        if kind == "booking.rescheduled":
            out["previous_booking_id"] = b.rescheduled_from_id
        return out
    if kind == "lead.received":
        from app.models.lead_sources import LeadSource

        src = db.get(LeadSource, extra.get("lead_source_id") or "")
        if src is None or src.application_id != ev["application_id"] or c is None:
            return None
        return {"lead_source": {"id": src.id, "name": src.name, "kind": src.kind},
                "delivery_id": extra.get("delivery_id"), "contact": c}
    return None


def _money_data(db: Session, ev: dict, kind: str, c: dict | None) -> dict | None:
    from app.models.quotes import PaymentRequest, Quote
    from app.services.developers import serializers

    extra = ev.get("data") or {}
    deal = db.get(Deal, ev["deal_id"]) if ev.get("deal_id") else None
    d = serializers.deal(db, deal) if deal is not None and deal.application_id == ev["application_id"] else None
    if kind == "quote.accepted":
        q = db.get(Quote, extra.get("quote_id") or "")
        if q is None or q.application_id != ev["application_id"]:
            return None
        return {"quote": serializers.quote(q), "deal": d, "contact": c}
    p = db.get(PaymentRequest, extra.get("payment_request_id") or "")
    if p is None or p.application_id != ev["application_id"]:
        return None
    return {"payment": serializers.payment(p), "deal": d, "contact": c}


def recent(db: Session, application_id: str, kind: str, limit: int = 3) -> list[dict]:
    """The last few events of a kind as they would have been queued (for samples), newest first."""
    base = {"application_id": application_id}
    if kind == "contact.created" or kind == "contact.updated":
        col = Contact.created_at if kind == "contact.created" else Contact.updated_at
        rows = db.scalars(select(Contact).where(Contact.application_id == application_id)
                          .order_by(col.desc()).limit(limit))
        return [{**base, "id": f"evt_sample_{c.id[:8]}", "type": kind, "contact_id": c.id,
                 "created_at": c.created_at.isoformat()} for c in rows]
    if kind.startswith("booking."):
        q = select(Booking).where(Booking.application_id == application_id)
        if kind == "booking.cancelled":
            q = q.where(Booking.status == "cancelled")
        elif kind == "booking.rescheduled":
            q = q.where(Booking.rescheduled_from_id.is_not(None))
        rows = db.scalars(q.order_by(Booking.created_at.desc()).limit(limit))
        return [{**base, "id": f"evt_sample_{b.id[:8]}", "type": kind, "contact_id": b.contact_id,
                 "booking_id": b.id, "created_at": b.created_at.isoformat()} for b in rows]
    crm = {v: k for k, v in CRM_KINDS.items()}.get(kind)
    if crm is None:
        return []
    rows = db.scalars(select(CrmEvent).where(CrmEvent.application_id == application_id, CrmEvent.kind == crm)
                      .order_by(CrmEvent.created_at.desc()).limit(limit))
    return [{**base, "id": f"evt_sample_{e.id[:8]}", "type": kind, "contact_id": e.contact_id, "deal_id": e.deal_id,
             "data": dict(e.data or {}), "created_at": e.created_at.isoformat()} for e in rows]
