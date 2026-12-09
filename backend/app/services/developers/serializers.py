"""The public shape of CRM records: what the REST API returns and what webhook events carry. Kept separate from
the app's internal responses so the app can change without breaking integrations."""
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Contact, CrmNote, CrmTask, Deal, LostReason, Pipeline, PipelineStage


def _iso(v):
    return v.isoformat() if v is not None else None


def contact(c: Contact) -> dict:
    return {
        "id": c.id, "first_name": c.first_name, "last_name": c.last_name, "full_name": c.full_name or None,
        "email": c.email, "phone": c.phone, "company": c.company, "company_id": c.company_id, "city": c.city,
        "state": c.state, "country": c.country, "postal_code": c.postal_code, "timezone": c.timezone,
        "source": c.source, "status": c.status, "lifecycle_stage": c.lifecycle_stage, "owner_id": c.owner_id,
        "lead_score": c.lead_score or 0, "email_consent": bool(c.email_consent),
        "email_unsubscribed": c.email_unsubscribed_at is not None,
        "tags": sorted((t.name for t in c.tags), key=str.lower), "attributes": c.attributes or {},
        "created_at": _iso(c.created_at), "updated_at": _iso(c.updated_at),
    }


def booking(db: Session, b) -> dict:
    """A booking (appointment) from a booking page: who booked, when, with whom, and what happened to it."""
    from app.models import User
    from app.models.booking import BookingPage

    page = db.get(BookingPage, b.page_id)
    host = db.get(User, b.host_id) if b.host_id else None
    return {
        "id": b.id, "status": b.status, "start_at": _iso(b.start_at), "end_at": _iso(b.end_at),
        "booking_page": {"id": page.id, "name": page.name} if page else None,
        "host": {"id": host.id, "name": host.full_name or None, "email": host.email} if host else None,
        "name": b.name, "email": b.email, "phone": b.phone,
        "answers": dict(b.answers or {}), "visitor_timezone": b.visitor_timezone,
        "contact_id": b.contact_id, "cancel_reason": b.cancel_reason, "cancelled_by": b.cancelled_by,
        "cancelled_at": _iso(b.cancelled_at), "rescheduled_from_id": b.rescheduled_from_id,
        "rescheduled_to_id": b.rescheduled_to_id, "created_at": _iso(b.created_at),
    }


def deals(db: Session, rows: list[Deal]) -> list[dict]:
    if not rows:
        return []
    stages = {s.id: s for s in db.scalars(select(PipelineStage).where(
        PipelineStage.id.in_({d.stage_id for d in rows})))}
    reasons = {r.id: r.name for r in db.scalars(select(LostReason).where(
        LostReason.id.in_({d.lost_reason_id for d in rows if d.lost_reason_id})))} if any(
        d.lost_reason_id for d in rows) else {}
    out = []
    for d in rows:
        st = stages.get(d.stage_id)
        out.append({
            "id": d.id, "title": d.title, "pipeline_id": d.pipeline_id, "stage_id": d.stage_id,
            "stage_name": st.name if st else None, "status": d.status,
            "amount": str(Decimal(str(d.amount or 0)).quantize(Decimal("0.01"))), "currency": d.currency,
            "probability": d.probability if d.probability is not None else (st.probability if st else None),
            "expected_close_date": _iso(d.expected_close_date), "contact_id": d.contact_id,
            "company_id": d.company_id, "owner_id": d.owner_id, "source": d.source,
            "lost_reason": reasons.get(d.lost_reason_id), "lost_note": d.lost_note, "closed_at": _iso(d.closed_at),
            "attributes": d.attributes or {}, "created_at": _iso(d.created_at), "updated_at": _iso(d.updated_at),
        })
    return out


def deal(db: Session, d: Deal) -> dict:
    return deals(db, [d])[0]


def pipeline(db: Session, p: Pipeline) -> dict:
    stages = db.scalars(select(PipelineStage).where(PipelineStage.pipeline_id == p.id).order_by(PipelineStage.position))
    return {"id": p.id, "name": p.name, "currency": p.currency, "is_default": p.is_default, "archived": p.archived,
            "stages": [{"id": s.id, "name": s.name, "position": s.position, "kind": s.kind,
                        "probability": s.probability} for s in stages]}


def task(t: CrmTask) -> dict:
    return {"id": t.id, "title": t.title, "type": t.type, "priority": t.priority, "status": t.status,
            "due_at": _iso(t.due_at), "notes": t.notes, "assignee_id": t.assignee_id, "contact_id": t.contact_id,
            "deal_id": t.deal_id, "company_id": t.company_id, "created_at": _iso(t.created_at)}


def note(n: CrmNote) -> dict:
    return {"id": n.id, "body": n.body, "pinned": n.pinned, "contact_id": n.contact_id, "deal_id": n.deal_id,
            "created_at": _iso(n.created_at)}


def quote(q) -> dict:
    return {"id": q.id, "number": q.number, "title": q.title, "status": q.status, "currency": q.currency,
            "subtotal": float(q.subtotal or 0), "discount_total": float(q.discount_total or 0),
            "tax_total": float(q.tax_total or 0), "total": float(q.total or 0), "items": list(q.items or []),
            "valid_until": _iso(q.valid_until), "accepted_by": q.accepted_by, "accepted_at": _iso(q.accepted_at),
            "deal_id": q.deal_id, "contact_id": q.contact_id, "created_at": _iso(q.created_at)}


def payment(p) -> dict:
    return {"id": p.id, "amount": float(p.amount), "currency": p.currency, "note": p.note, "status": p.status,
            "reference": p.reference, "payer_name": p.payer_name, "deal_id": p.deal_id, "booking_id": p.booking_id,
            "quote_id": p.quote_id, "contact_id": p.contact_id, "paid_at": _iso(p.paid_at),
            "created_at": _iso(p.created_at)}
