"""Billing a client (docs/AGENCY_MODEL.md 4): "Bill client" turns a client's monthly statement into a quote in the
agency's own workspace, with the agency's markup on usage and its monthly retainer. The quote is the CRM's usual one
(services/crm/quotes.py): it carries the agency's UPI ID, and the client pays the agency directly. Lead Orbit never
collects money for agencies (that would need a payment aggregator licence).
"""
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import NotFound, ValidationFailed
from app.core.permissions import Perm
from app.models import Application, Contact
from app.services import audit_service
from app.services.agency import clients
from app.services.billing import plans

CHANNELS = {"email": "Email", "voice": "AI calls", "ai": "AI replies and agents", "whatsapp": "WhatsApp",
            "sms": "SMS", "fees": "Numbers and fees", "prospects": "Prospecting", "other": "Other usage"}


def _money(x) -> Decimal:
    return Decimal(str(x)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def own_workspace(db: Session, organization_id: str) -> Application | None:
    """The agency's own workspace (not a client's): where its quotes to clients live."""
    return db.scalar(select(Application).where(Application.organization_id == organization_id,
                                               Application.kind != "client", Application.deleted_at.is_(None))
                     .order_by(Application.created_at).limit(1))


def lines(row: dict | None, markup_pct, retainer, month: str) -> list[dict]:
    """Quote items: usage per channel at cost plus markup, then the retainer."""
    factor = 1 + Decimal(str(markup_pct or 0)) / 100
    items = []
    for channel, cost in sorted(((row or {}).get("by_channel") or {}).items()):
        price = _money(Decimal(str(cost)) * factor)
        if price > 0:
            items.append({"name": f"{CHANNELS.get(channel, channel.title())} usage, {month}", "quantity": 1,
                          "unit_price": float(price)})
    if retainer and Decimal(str(retainer)) > 0:
        items.append({"name": f"Monthly retainer, {month}", "quantity": 1, "unit_price": float(_money(retainer))})
    return items


def bill_client(db: Session, ctx, application_id: str, month: str) -> dict:
    from app.schemas.audience import ContactCreate
    from app.schemas.crm import DealCreate
    from app.services import tenancy
    from app.services.audience import contacts
    from app.services.crm import deals, quotes

    ctx.require(Perm.AGENCY_MANAGE)
    plans.require_feature(db, ctx.organization_id, "agency")
    app = db.scalar(select(Application).where(Application.id == application_id,
                                              Application.organization_id == ctx.organization_id,
                                              Application.deleted_at.is_(None)))
    if app is None or app.kind != "client":
        raise NotFound("Client not found")
    if not app.client_contact_email:
        raise ValidationFailed("Add the client's contact email first: the quote is sent there",
                               code="NO_CLIENT_EMAIL")
    try:
        datetime.strptime(month, "%Y-%m")
    except ValueError as exc:
        raise ValidationFailed("Choose a month as YYYY-MM", code="INVALID_MONTH") from exc
    st = clients.statement(db, ctx, month)
    row = next((r for r in st["rows"] if r["id"] == app.id), None)
    items = lines(row, app.markup_pct, app.retainer_amount, month)
    if not items:
        raise ValidationFailed(f"Nothing to bill for {month}: no usage and no retainer", code="NOTHING_TO_BILL")
    own = own_workspace(db, ctx.organization_id)
    if own is None:
        raise ValidationFailed("Add a workspace for your agency itself first: quotes to clients are kept there",
                               code="NO_OWN_WORKSPACE")
    actx = tenancy.resolve_app_context(db, ctx.user, own.id)

    contact = db.scalar(select(Contact).where(Contact.application_id == own.id,
                                              Contact.email == app.client_contact_email).limit(1))
    if contact is None:
        contact = contacts.create_contact(db, actx, ContactCreate(email=app.client_contact_email,
                                                                  company=app.client_company or app.name))
    company = app.client_company or app.name
    total = sum(Decimal(str(i["unit_price"])) * Decimal(str(i["quantity"])) for i in items)
    currency = st["currency"]
    deal = deals.create_deal(db, actx, DealCreate(
        title=f"{company}: {month}"[:200], contact_id=contact.id, amount=_money(total),
        currency=currency if currency in ("INR", "USD") else None, source="agency_billing"))
    quote = quotes.create_quote(db, actx, deal.id, {"title": f"{company}: services for {month}"[:200],
                                                    "items": items, "currency": currency})
    audit_service.record(db, "agency.client_billed", actor_user_id=ctx.user.id, organization_id=ctx.organization_id,
                         application_id=app.id, target_type="quote", target_id=quote["id"],
                         summary=f"Made quote {quote['number']} for {app.name} ({month})",
                         meta={"month": month, "own_application_id": own.id,
                               "markup_pct": float(app.markup_pct or 0), "total": float(total)})
    db.commit()
    return {"quote": quote, "deal_id": deal.id, "application_id": own.id}
