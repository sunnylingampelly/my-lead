"""Quotations and UPI payment requests from deals (see app.models.quotes).

A quote is drafted on a deal, then "sent": it gets its seller details frozen and a public link
(BACKEND_PUBLIC_URL/api/v1/public/quotes/<token>) the team emails from Lead Orbit or shares on WhatsApp. The buyer views it,
downloads the PDF, accepts (typing their name) or declines. Accepting with a UPI ID set up creates a payment
request for the total. Payment requests can also be made on their own ("advance of ₹10,000").

Money never passes through Lead Orbit: buyers pay the business's UPI ID and enter the transaction reference (UTR),
and the team confirms it against their bank account.
"""
import re
import secrets
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import exists, func, or_, select
from sqlalchemy.orm import Session

from app.core.errors import Conflict, NotFound, ValidationFailed
from app.core.permissions import Perm
from app.models import Company, Contact, Deal, User
from app.models.quotes import PaymentRequest, Quote, QuoteSettings
from app.services.agency import brand as brand_links
from app.services.crm.common import audit, get_in_app, record_event, system_activity
from app.services.crm.companies import normalize_gstin
from app.utils.time import utcnow

REF_RE = re.compile(r"^[A-Za-z0-9]{6,40}$")
CENT = Decimal("0.01")
IST = timedelta(hours=5, minutes=30)


def _d(x) -> Decimal:
    return Decimal(str(x or 0))


def money(x) -> Decimal:
    return _d(x).quantize(CENT, rounding=ROUND_HALF_UP)


def today_ist() -> date:
    return (utcnow() + IST).date()


# ------------------------------------------------------------------ settings

def get_settings(db: Session, ctx) -> QuoteSettings:
    s = db.get(QuoteSettings, ctx.application_id)
    if s is None:
        s = QuoteSettings(application_id=ctx.application_id, organization_id=ctx.organization_id, prefix="Q-",
                          next_number=1, validity_days=15, default_tax_pct=0)
        db.add(s)
        db.flush()
    return s


def settings_out(s: QuoteSettings) -> dict:
    return {"business_name": s.business_name, "address": s.address, "gstin": s.gstin, "email": s.email,
            "phone": s.phone, "prefix": s.prefix, "next_number": s.next_number, "validity_days": s.validity_days,
            "default_tax_pct": float(s.default_tax_pct or 0), "terms": s.terms, "upi_id": s.upi_id,
            "payee_name": s.payee_name, "auto_deal_rules": bool(s.auto_deal_rules)}


def update_settings(db: Session, ctx, data: dict) -> dict:
    ctx.require(Perm.CRM_MANAGE)
    s = get_settings(db, ctx)
    for k, v in data.items():
        if k == "auto_deal_rules" and v is None:
            continue
        if isinstance(v, str):
            v = v.strip() or None
        if k == "gstin" and v:
            v = normalize_gstin(v)
        if k == "upi_id" and v:
            from app.services.forms.files import VPA_RE

            if not VPA_RE.match(v):
                raise ValidationFailed("Enter a UPI ID like yourbusiness@okhdfcbank", code="INVALID_UPI_ID")
        if k == "prefix":
            v = v or "Q-"
        setattr(s, k, v)
    s.updated_at = utcnow()
    audit(db, ctx, "crm.quote_settings_updated", "application", ctx.application_id, "Updated quote settings",
          {"fields": sorted(data)})
    return settings_out(s)


def _seller(db: Session, ctx, s: QuoteSettings) -> dict:
    from app.models import Application, Organization

    app = db.get(Application, ctx.application_id)
    org = db.get(Organization, ctx.organization_id)
    name = s.business_name or (app.settings.business_name if app and app.settings and app.settings.business_name
                               else None) or (org.name if org else "")
    return {"name": name, "address": s.address, "gstin": s.gstin, "email": s.email, "phone": s.phone}


# ------------------------------------------------------------------ totals

def compute(items: list[dict]) -> tuple[list[dict], dict]:
    """Line amounts and totals. Each line: quantity x unit price, less its discount %, plus its tax %."""
    out, sub, disc, tax = [], Decimal(0), Decimal(0), Decimal(0)
    by_rate: dict[str, Decimal] = {}
    for it in items:
        qty, price = _d(it.get("quantity") or 1), _d(it.get("unit_price"))
        gross = money(qty * price)
        d = money(gross * _d(it.get("discount_pct")) / 100)
        taxable = gross - d
        rate = _d(it.get("tax_pct"))
        t = money(taxable * rate / 100)
        sub += gross
        disc += d
        tax += t
        if rate:
            key = f"{rate.normalize():f}"
            by_rate[key] = by_rate.get(key, Decimal(0)) + t
        out.append({**it, "quantity": float(qty), "unit_price": float(price), "amount": float(taxable + t),
                    "taxable": float(taxable), "tax": float(t)})
    totals = {"subtotal": sub, "discount_total": disc, "tax_total": tax, "total": sub - disc + tax,
              "tax_by_rate": {k: float(v) for k, v in by_rate.items()}}
    return out, totals


def tax_lines(q: Quote) -> list[tuple[str, float]]:
    """GST lines: CGST + SGST when seller and buyer GSTINs are in the same state, IGST when they differ,
    else plain "GST" (or "Tax" when the seller has no GSTIN)."""
    _, totals = compute(q.items or [])
    seller_gst = (q.seller or {}).get("gstin") or ""
    buyer_gst = (q.buyer or {}).get("gstin") or ""
    lines: list[tuple[str, float]] = []
    for rate, amount in sorted(totals["tax_by_rate"].items(), key=lambda kv: float(kv[0])):
        if not seller_gst:
            lines.append((f"Tax @ {rate}%", amount))
        elif buyer_gst and buyer_gst[:2] == seller_gst[:2]:
            half = float(money(_d(amount) / 2))
            r = f"{(_d(rate) / 2).normalize():f}"
            lines += [(f"CGST @ {r}%", half), (f"SGST @ {r}%", float(money(_d(amount) - _d(half))))]
        elif buyer_gst:
            lines.append((f"IGST @ {rate}%", amount))
        else:
            lines.append((f"GST @ {rate}%", amount))
    return lines


# ------------------------------------------------------------------ quotes

def effective_status(q: Quote) -> str:
    if q.status == "sent" and q.valid_until and q.valid_until < today_ist():
        return "expired"
    return q.status


def public_url(q: Quote) -> str:
    return f"{brand_links.backend_base(q.organization_id)}/api/v1/public/quotes/{q.token}"


def quote_out(db: Session, q: Quote) -> dict:
    items, _ = compute(q.items or [])
    pr = db.scalar(select(PaymentRequest).where(PaymentRequest.quote_id == q.id,
                                                PaymentRequest.status != "cancelled")
                   .order_by(PaymentRequest.created_at.desc()).limit(1))
    return {"id": q.id, "deal_id": q.deal_id, "contact_id": q.contact_id, "number": q.number, "revision": q.revision,
            "title": q.title, "status": effective_status(q), "currency": q.currency, "items": items,
            "subtotal": float(q.subtotal), "discount_total": float(q.discount_total), "tax_total": float(q.tax_total),
            "tax_lines": [{"label": lbl, "amount": a} for lbl, a in tax_lines(q)], "total": float(q.total),
            "buyer": q.buyer or {}, "seller": q.seller or {}, "notes": q.notes, "terms": q.terms,
            "valid_until": q.valid_until, "public_url": public_url(q), "sent_at": q.sent_at, "viewed_at": q.viewed_at,
            "accepted_at": q.accepted_at, "accepted_by": q.accepted_by, "declined_at": q.declined_at,
            "decline_reason": q.decline_reason, "payment_request_id": pr.id if pr else None,
            "created_at": q.created_at, "updated_at": q.updated_at}


def _buyer_from_deal(db: Session, d: Deal) -> dict:
    c = db.get(Contact, d.contact_id) if d.contact_id else None
    co = db.get(Company, d.company_id) if d.company_id else None
    place = [co.address, co.city, co.state, co.postal_code] if co else [c.city, c.state] if c else []
    return {"name": (c.full_name if c else None) or "", "company": co.name if co else (c.company if c else None),
            "email": c.email if c else None, "phone": c.phone if c else None,
            "gstin": co.gstin if co and co.gstin else None, "address": ", ".join(x for x in place if x) or None}


def _clean_items(items: list[dict]) -> list[dict]:
    if not items:
        raise ValidationFailed("Add at least one item", code="NO_ITEMS")
    out = []
    for it in items[:100]:
        name = (it.get("name") or "").strip()
        if not name:
            raise ValidationFailed("Every item needs a name", code="ITEM_NAME_REQUIRED")
        out.append({"name": name[:200], "description": (it.get("description") or "").strip()[:1000] or None,
                    "quantity": float(it.get("quantity") or 1), "unit_price": float(it.get("unit_price") or 0),
                    "discount_pct": float(it.get("discount_pct") or 0), "tax_pct": float(it.get("tax_pct") or 0),
                    "unit": (it.get("unit") or "").strip()[:20] or None, "hsn": (it.get("hsn") or "").strip()[:10]
                    or None})
    return out


def _apply(q: Quote, data: dict) -> None:
    if "items" in data:
        q.items = _clean_items(data["items"])
    for k in ("title", "notes", "terms", "valid_until", "currency"):
        if k in data:
            v = data[k]
            setattr(q, k, (v.strip() or None) if isinstance(v, str) and k != "title" else v)
    if "buyer" in data and data["buyer"] is not None:
        b = {k: (str(v).strip()[:300] or None) if v is not None else None for k, v in data["buyer"].items()}
        if b.get("gstin"):
            b["gstin"] = normalize_gstin(b["gstin"])
        q.buyer = b
    if not (q.title or "").strip():
        raise ValidationFailed("Give the quote a title", code="TITLE_REQUIRED")
    _, t = compute(q.items or [])
    q.subtotal, q.discount_total, q.tax_total, q.total = t["subtotal"], t["discount_total"], t["tax_total"], t["total"]


def _next_number(db: Session, ctx) -> str:
    get_settings(db, ctx)
    s = db.scalar(select(QuoteSettings).where(QuoteSettings.application_id == ctx.application_id)
                  .with_for_update())
    n = s.next_number
    s.next_number = n + 1
    return f"{s.prefix}{today_ist():%Y}-{n:04d}"


def list_for_deal(db: Session, ctx, deal_id: str) -> dict:
    ctx.require(Perm.QUOTES_READ)
    d = get_in_app(db, ctx, Deal, deal_id, "Deal")
    quotes = list(db.scalars(select(Quote).where(Quote.deal_id == d.id).order_by(Quote.created_at.desc())))
    pays = list(db.scalars(select(PaymentRequest).where(PaymentRequest.deal_id == d.id)
                           .order_by(PaymentRequest.created_at.desc())))
    s = get_settings(db, ctx)
    return {"quotes": [quote_out(db, q) for q in quotes], "payment_requests": [payment_out(db, p) for p in pays],
            "settings": settings_out(s)}


def quote_summary(db: Session, q: Quote) -> dict:
    """A quote in a list: what it is, where it stands, and whether it was paid."""
    pr = db.scalar(select(PaymentRequest).where(PaymentRequest.quote_id == q.id, PaymentRequest.status != "cancelled")
                   .order_by(PaymentRequest.created_at.desc()).limit(1))
    buyer = q.buyer or {}
    return {"id": q.id, "number": q.number, "revision": q.revision, "title": q.title, "status": effective_status(q),
            "currency": q.currency, "total": float(q.total), "deal_id": q.deal_id, "contact_id": q.contact_id,
            "buyer": {"name": buyer.get("name"), "company": buyer.get("company")}, "valid_until": q.valid_until,
            "sent_at": q.sent_at, "viewed_at": q.viewed_at, "accepted_at": q.accepted_at,
            "declined_at": q.declined_at,
            "payment": {"status": pr.status, "amount": float(pr.amount), "paid_at": pr.paid_at} if pr else None,
            "created_at": q.created_at}


def list_quotes(db: Session, ctx, params, *, status: str | None = None, payment: str | None = None,
                deal_id: str | None = None, contact_id: str | None = None, search: str | None = None):
    """Quotes across the application, newest first, limited to the deals this person can see (sales reps: their
    own). status: draft, sent, expired, accepted or declined. payment: paid, or unpaid (accepted but not paid)."""
    from app.schemas.common import Page
    from app.services.visibility import visible_ids

    ctx.require(Perm.QUOTES_READ)
    q = select(Quote).where(Quote.application_id == ctx.application_id)
    ids = visible_ids(ctx, Deal)
    if ids is not None:
        q = q.where(Quote.deal_id.in_(ids))
    today = today_ist()
    if status == "expired":
        q = q.where(Quote.status == "sent", Quote.valid_until < today)
    elif status == "sent":
        q = q.where(Quote.status == "sent", or_(Quote.valid_until.is_(None), Quote.valid_until >= today))
    elif status:
        q = q.where(Quote.status == status)
    paid = exists().where(PaymentRequest.quote_id == Quote.id, PaymentRequest.status == "paid")
    if payment == "paid":
        q = q.where(paid)
    elif payment == "unpaid":
        q = q.where(Quote.status == "accepted", ~paid)
    if deal_id:
        q = q.where(Quote.deal_id == deal_id)
    if contact_id:
        q = q.where(Quote.contact_id == contact_id)
    if search:
        like = f"%{search.strip()}%"
        q = q.where(or_(Quote.number.ilike(like), Quote.title.ilike(like)))
    total = db.scalar(select(func.count()).select_from(q.subquery())) or 0
    rows = list(db.scalars(q.order_by(Quote.created_at.desc(), Quote.id).offset(params.offset)
                           .limit(params.page_size)))
    return Page(items=[quote_summary(db, x) for x in rows], total=total, page=params.page,
                page_size=params.page_size)


def payments_for_quote(db: Session, ctx, quote_id: str) -> list[dict]:
    ctx.require(Perm.QUOTES_READ)
    q = _quote(db, ctx, quote_id)
    rows = db.scalars(select(PaymentRequest).where(PaymentRequest.quote_id == q.id)
                      .order_by(PaymentRequest.created_at.desc()))
    return [payment_out(db, p) for p in rows]


def _quote(db: Session, ctx, quote_id: str, write: bool = False) -> Quote:
    q = db.get(Quote, quote_id)
    if q is None or q.application_id != ctx.application_id:
        raise NotFound("Quote not found")
    get_in_app(db, ctx, Deal, q.deal_id, "Quote", write=write)
    return q


def get_quote(db: Session, ctx, quote_id: str) -> dict:
    ctx.require(Perm.QUOTES_READ)
    return quote_out(db, _quote(db, ctx, quote_id))


def create_quote(db: Session, ctx, deal_id: str, data: dict) -> dict:
    ctx.require(Perm.QUOTES_WRITE)
    d = get_in_app(db, ctx, Deal, deal_id, "Deal", write=True)
    from app.services.billing import plans

    plans.check_limit(db, ctx.organization_id, "quotes_per_month",
                      plans.count_usage(db, ctx.organization_id, "quotes_per_month"))
    s = get_settings(db, ctx)
    q = Quote(organization_id=ctx.organization_id, application_id=ctx.application_id, deal_id=d.id,
              contact_id=d.contact_id, number=_next_number(db, ctx), revision=1, status="draft",
              currency=d.currency or "INR", items=[], buyer=_buyer_from_deal(db, d), seller=_seller(db, ctx, s),
              title=data.get("title") or d.title, terms=s.terms,
              valid_until=today_ist() + timedelta(days=max(1, s.validity_days or 15)),
              token=secrets.token_urlsafe(32), created_by_id=ctx.user.id, created_at=utcnow(), updated_at=utcnow())
    _apply(q, {k: v for k, v in data.items() if v is not None})
    db.add(q)
    db.flush()
    audit(db, ctx, "crm.quote_created", "quote", q.id, f"Created quote {q.number}", {"deal_id": d.id})
    return quote_out(db, q)


def update_quote(db: Session, ctx, quote_id: str, data: dict) -> dict:
    ctx.require(Perm.QUOTES_WRITE)
    q = _quote(db, ctx, quote_id, write=True)
    if q.status in ("accepted", "declined"):
        raise Conflict("This quote has been answered. Duplicate it to make changes.", code="QUOTE_ANSWERED")
    if q.status == "sent":
        q.status = "draft"  # changed after sending: a new revision to send again
        q.revision += 1
    _apply(q, data)
    q.updated_at = utcnow()
    return quote_out(db, q)


def duplicate_quote(db: Session, ctx, quote_id: str) -> dict:
    src = _quote(db, ctx, quote_id)
    return create_quote(db, ctx, src.deal_id, {"title": src.title, "items": src.items, "notes": src.notes,
                                               "terms": src.terms, "buyer": src.buyer})


def delete_quote(db: Session, ctx, quote_id: str) -> None:
    ctx.require(Perm.QUOTES_WRITE)
    q = _quote(db, ctx, quote_id, write=True)
    if q.status != "draft" or q.sent_at:
        raise Conflict("Only quotes that were never sent can be deleted", code="QUOTE_SENT")
    db.delete(q)
    audit(db, ctx, "crm.quote_deleted", "quote", q.id, f"Deleted quote {q.number}")


def mark_sent(db: Session, ctx, quote_id: str) -> dict:
    """Freeze the seller details and open the public link. The team then emails it (one-off email) or shares it."""
    ctx.require(Perm.QUOTES_WRITE)
    q = _quote(db, ctx, quote_id, write=True)
    if q.status in ("accepted", "declined"):
        raise Conflict("This quote has already been answered", code="QUOTE_ANSWERED")
    if not q.items:
        raise ValidationFailed("Add at least one item", code="NO_ITEMS")
    q.seller = _seller(db, ctx, get_settings(db, ctx))
    if q.valid_until and q.valid_until < today_ist():
        q.valid_until = today_ist() + timedelta(days=max(1, get_settings(db, ctx).validity_days or 15))
    first = q.status != "sent"
    q.status, q.sent_at, q.updated_at = "sent", utcnow(), utcnow()
    if first:
        system_activity(db, ctx.organization_id, ctx.application_id, f"Quote {q.number} sent ({_fmt(q.total, q.currency)})",
                        actor_id=ctx.user.id, contact_id=q.contact_id, deal_id=q.deal_id,
                        meta={"quote_id": q.id})
        audit(db, ctx, "crm.quote_sent", "quote", q.id, f"Sent quote {q.number}")
        record_event(db, ctx.organization_id, ctx.application_id, "quote_sent", contact_id=q.contact_id,
                     deal_id=q.deal_id, data={"quote_id": q.id, "total": float(q.total)})
    return quote_out(db, q)


def _fmt(amount, currency: str) -> str:
    from app.services.billing.invoices import fmt_amount

    return fmt_amount(amount, currency).replace("INR ", "₹")


def email_text(db: Session, ctx, quote_id: str) -> dict:
    q = _quote(db, ctx, quote_id)
    seller = (q.seller or {}).get("name") or ""
    name = ((q.buyer or {}).get("name") or "").split(" ")[0] or "there"
    valid = f" It is valid until {q.valid_until:%d %b %Y}." if q.valid_until else ""
    return {"subject": f"Quotation {q.number}: {q.title}"[:200],
            "body": f"Hi {name},\n\nThank you for your interest. Please find our quotation for {q.title} "
                    f"({_fmt(q.total, q.currency)}) here:\n\n{public_url(q)}\n\nYou can view and download it, and "
                    f"accept it online.{valid}\n\nBest regards,\n{ctx.user.full_name if ctx.user else seller}"}


# ------------------------------------------------------------------ public (buyer)

def by_token(db: Session, token: str) -> Quote | None:
    if not token or len(token) > 64:
        return None
    q = db.scalar(select(Quote).where(Quote.token == token))
    return q if q is not None and q.sent_at is not None else None


def mark_viewed(db: Session, q: Quote) -> None:
    if q.viewed_at is None:
        q.viewed_at = utcnow()
        _notify_owner(db, q, f"Quote {q.number} opened", f"{(q.buyer or {}).get('name') or 'The buyer'} opened it.",
                      "info", type_="quote_viewed")


def _notify_owner(db: Session, q: Quote, title: str, body: str, level: str = "success",
                  type_: str = "quote_accepted") -> None:
    from app.services.notification_service import notify

    d = db.get(Deal, q.deal_id)
    uid = (d.owner_id if d else None) or q.created_by_id
    notify(db, uid, type_=type_, title=title[:160], body=body, link=f"/apps/{q.application_id}/crm/deals/"
           f"{q.deal_id}", level=level, organization_id=q.organization_id, application_id=q.application_id)


def accept(db: Session, q: Quote, name: str) -> PaymentRequest | None:
    name = (name or "").strip()[:120]
    if not name:
        raise ValidationFailed("Type your name to accept", code="NAME_REQUIRED")
    if effective_status(q) != "sent":
        raise Conflict("This quote can no longer be accepted", code="QUOTE_CLOSED")
    q.status, q.accepted_at, q.accepted_by, q.updated_at = "accepted", utcnow(), name, utcnow()
    system_activity(db, q.organization_id, q.application_id, f"Quote {q.number} accepted by {name}",
                    contact_id=q.contact_id, deal_id=q.deal_id, meta={"quote_id": q.id})
    record_event(db, q.organization_id, q.application_id, "quote_accepted", contact_id=q.contact_id,
                 deal_id=q.deal_id, data={"quote_id": q.id, "total": float(q.total)})
    _notify_owner(db, q, f"Quote {q.number} accepted", f"{name} accepted {_fmt(q.total, q.currency)}.")
    s = db.get(QuoteSettings, q.application_id)
    if s is None or s.auto_deal_rules:
        _advance_on_accept(db, q)
    if s is not None and s.upi_id and q.currency == "INR" and _d(q.total) > 0:
        pr = PaymentRequest(organization_id=q.organization_id, application_id=q.application_id, deal_id=q.deal_id,
                            quote_id=q.id, contact_id=q.contact_id, amount=q.total, currency="INR",
                            note=f"Quote {q.number}"[:200], upi_id=s.upi_id,
                            payee_name=s.payee_name or (q.seller or {}).get("name"), status="pending",
                            token=secrets.token_urlsafe(32), created_by_id=q.created_by_id, created_at=utcnow(),
                            updated_at=utcnow())
        db.add(pr)
        db.flush()
        return pr
    return None


def _system(db: Session, organization_id: str, application_id: str):
    from app.services.crm.common import system_ctx

    return system_ctx(db, organization_id, application_id)


def _advance_on_accept(db: Session, q: Quote) -> None:
    """Default rule: an accepted quote moves its open deal forward to the last open stage (the one before Won) and
    sets the deal's amount to the quote's total. Never moves a deal backwards or reopens a closed one."""
    from app.models import PipelineStage
    from app.services.crm import deals as deals_svc

    d = db.get(Deal, q.deal_id)
    if d is None or d.status != "open":
        return
    if q.currency == (d.currency or q.currency):
        d.amount = q.total
    stages = list(db.scalars(select(PipelineStage).where(PipelineStage.pipeline_id == d.pipeline_id,
                                                         PipelineStage.kind == "open")
                             .order_by(PipelineStage.position)))
    cur = db.get(PipelineStage, d.stage_id)
    if stages and cur is not None and stages[-1].position > cur.position:
        deals_svc.move_deal(db, _system(db, q.organization_id, q.application_id), d.id, stages[-1].id)


def _won_when_paid(db: Session, p: PaymentRequest) -> None:
    """Default rule: once confirmed payments on a deal cover its amount (or its accepted quote), the deal is won."""
    from app.services.crm import deals as deals_svc

    d = db.get(Deal, p.deal_id)
    if d is None or d.status != "open":
        return
    paid = sum((_d(x.amount) for x in db.scalars(select(PaymentRequest).where(
        PaymentRequest.deal_id == d.id, PaymentRequest.status == "paid"))), Decimal(0))
    accepted = db.scalar(select(Quote.total).where(Quote.deal_id == d.id, Quote.status == "accepted")
                         .order_by(Quote.accepted_at.desc()).limit(1))
    target = _d(accepted) if accepted else (_d(d.amount) if d.amount else None)
    if target and paid >= target:
        deals_svc.close_deal(db, _system(db, p.organization_id, p.application_id), d.id, "won", None, None)


def decline(db: Session, q: Quote, reason: str | None) -> None:
    if effective_status(q) != "sent":
        raise Conflict("This quote can no longer be declined", code="QUOTE_CLOSED")
    q.status, q.declined_at, q.updated_at = "declined", utcnow(), utcnow()
    q.decline_reason = (reason or "").strip()[:500] or None
    system_activity(db, q.organization_id, q.application_id, f"Quote {q.number} declined",
                    contact_id=q.contact_id, deal_id=q.deal_id, meta={"quote_id": q.id, "reason": q.decline_reason})
    record_event(db, q.organization_id, q.application_id, "quote_declined", contact_id=q.contact_id,
                 deal_id=q.deal_id, data={"quote_id": q.id})
    _notify_owner(db, q, f"Quote {q.number} declined", q.decline_reason or "No reason given.", "warning",
                  type_="quote_declined")


# ------------------------------------------------------------------ payment requests

def payment_url(p: PaymentRequest) -> str:
    return f"{brand_links.backend_base(p.organization_id)}/api/v1/public/pay-requests/{p.token}"


def upi_link(p: PaymentRequest) -> str:
    from app.services.forms.files import upi_link as link

    return link({"upi_id": p.upi_id, "payee_name": p.payee_name or "", "amount": float(p.amount),
                 "payment_note": (p.note or "")[:50]})


def payment_out(db: Session, p: PaymentRequest) -> dict:
    by = db.scalar(select(User.full_name).where(User.id == p.confirmed_by_id)) if p.confirmed_by_id else None
    return {"id": p.id, "deal_id": p.deal_id, "booking_id": p.booking_id, "quote_id": p.quote_id,
            "amount": float(p.amount),
            "currency": p.currency, "note": p.note, "upi_id": p.upi_id, "status": p.status,
            "reference": p.reference, "payer_name": p.payer_name, "claimed_at": p.claimed_at, "paid_at": p.paid_at,
            "confirmed_by_name": by, "url": payment_url(p), "created_at": p.created_at}


def create_payment_request(db: Session, ctx, deal_id: str, amount: float, note: str | None) -> dict:
    ctx.require(Perm.QUOTES_WRITE)
    d = get_in_app(db, ctx, Deal, deal_id, "Deal", write=True)
    s = get_settings(db, ctx)
    if not s.upi_id:
        raise ValidationFailed("Add your UPI ID in CRM settings > Quotes and payments first", code="NO_UPI_ID")
    amt = money(amount)
    if amt <= 0 or amt > Decimal("10000000"):
        raise ValidationFailed("Enter an amount between ₹1 and ₹1,00,00,000", code="INVALID_AMOUNT")
    p = PaymentRequest(organization_id=ctx.organization_id, application_id=ctx.application_id, deal_id=d.id,
                       contact_id=d.contact_id, amount=amt, currency="INR", note=(note or "").strip()[:200] or None,
                       upi_id=s.upi_id, payee_name=s.payee_name or _seller(db, ctx, s)["name"], status="pending",
                       token=secrets.token_urlsafe(32), created_by_id=ctx.user.id, created_at=utcnow(),
                       updated_at=utcnow())
    db.add(p)
    db.flush()
    system_activity(db, ctx.organization_id, ctx.application_id, f"Payment link created: {_fmt(amt, 'INR')}",
                    actor_id=ctx.user.id, contact_id=d.contact_id, deal_id=d.id, meta={"payment_request_id": p.id})
    audit(db, ctx, "crm.payment_request_created", "payment_request", p.id, f"Payment link for {_fmt(amt, 'INR')}")
    return payment_out(db, p)


def _payment(db: Session, ctx, pid: str) -> PaymentRequest:
    p = db.get(PaymentRequest, pid)
    if p is None or p.application_id != ctx.application_id:
        raise NotFound("Payment request not found")
    if p.deal_id:
        get_in_app(db, ctx, Deal, p.deal_id, "Payment request", write=True)
    return p


def booking_payment(db: Session, page, b) -> PaymentRequest | None:
    """The UPI payment request for a paid booking page (None when the page is free or no UPI ID is set up)."""
    amt = money(page.price or 0)
    s = db.get(QuoteSettings, page.application_id)
    if amt <= 0 or s is None or not s.upi_id:
        return None
    payee = s.payee_name or s.business_name
    if not payee:
        from app.models import Organization

        org = db.get(Organization, page.organization_id)
        payee = org.name if org else None
    p = PaymentRequest(organization_id=b.organization_id, application_id=b.application_id, booking_id=b.id,
                       contact_id=b.contact_id, amount=amt, currency="INR", note=page.name[:200], upi_id=s.upi_id,
                       payee_name=(payee or "")[:100] or None, status="pending", token=secrets.token_urlsafe(32),
                       created_at=utcnow(), updated_at=utcnow())
    db.add(p)
    db.flush()
    return p


def for_booking(db: Session, booking_id: str) -> PaymentRequest | None:
    return db.scalar(select(PaymentRequest).where(PaymentRequest.booking_id == booking_id)
                     .order_by(PaymentRequest.created_at.desc()).limit(1))


def set_payment_status(db: Session, ctx, pid: str, action: str) -> dict:
    """confirm (we received it) | reject (reference not found: back to pending) | cancel."""
    ctx.require(Perm.QUOTES_WRITE)
    p = _payment(db, ctx, pid)
    if action == "confirm":
        if p.status == "paid":
            return payment_out(db, p)
        if p.status == "cancelled":
            raise Conflict("This payment link was cancelled", code="CANCELLED")
        p.status, p.paid_at, p.confirmed_by_id = "paid", utcnow(), ctx.user.id
        system_activity(db, ctx.organization_id, ctx.application_id,
                        f"Payment received: {_fmt(p.amount, p.currency)}" + (f" (UTR {p.reference})" if p.reference
                                                                             else ""),
                        actor_id=ctx.user.id, contact_id=p.contact_id, deal_id=p.deal_id,
                        meta={"payment_request_id": p.id})
        record_event(db, ctx.organization_id, ctx.application_id, "payment_received", contact_id=p.contact_id,
                     deal_id=p.deal_id, data={"payment_request_id": p.id, "amount": float(p.amount)})
        s = db.get(QuoteSettings, p.application_id)
        if p.deal_id and (s is None or s.auto_deal_rules):
            db.flush()
            _won_when_paid(db, p)
    elif action == "reject":
        if p.status != "claimed":
            raise Conflict("Nothing to reject: no reference was entered", code="NOT_CLAIMED")
        p.status, p.reference, p.claimed_at = "pending", None, None
    elif action == "cancel":
        if p.status == "paid":
            raise Conflict("A paid request can't be cancelled", code="PAID")
        p.status = "cancelled"
    else:
        raise ValidationFailed("Unknown action", code="INVALID_ACTION")
    p.updated_at = utcnow()
    audit(db, ctx, f"crm.payment_request_{action}", "payment_request", p.id, f"Payment request: {action}")
    return payment_out(db, p)


def payment_by_token(db: Session, token: str) -> PaymentRequest | None:
    if not token or len(token) > 64:
        return None
    return db.scalar(select(PaymentRequest).where(PaymentRequest.token == token))


def claim(db: Session, p: PaymentRequest, reference: str, name: str | None) -> None:
    ref = re.sub(r"\s", "", reference or "")
    if not REF_RE.match(ref):
        raise ValidationFailed("Enter the UPI transaction reference (UTR): 12 digits in your UPI app",
                               code="INVALID_REFERENCE")
    if p.status not in ("pending", "claimed"):
        raise Conflict("This payment link is closed", code="CLOSED")
    first = p.status == "pending"
    p.status, p.reference, p.claimed_at, p.updated_at = "claimed", ref, utcnow(), utcnow()
    p.payer_name = (name or "").strip()[:120] or p.payer_name
    if first:
        from app.services.notification_service import notify

        if p.booking_id:
            from app.models.booking import Booking

            bk = db.get(Booking, p.booking_id)
            owner, where = (bk.host_id if bk else None), "the booking"
            link = f"/apps/{p.application_id}/bookings?booking={p.booking_id}"
        else:
            d = db.get(Deal, p.deal_id)
            owner, where = (d.owner_id if d else None), "the deal"
            link = f"/apps/{p.application_id}/crm/deals/{p.deal_id}"
        if owner or p.created_by_id:
            notify(db, owner or p.created_by_id, type_="payment_reported",
                   title=f"Payment reported: {_fmt(p.amount, p.currency)}",
                   body=f"UTR {ref}. Check it in your bank account, then confirm it on {where}.",
                   link=link, level="success",
                   organization_id=p.organization_id, application_id=p.application_id)

