"""Quotations and UPI payment requests on deals (team side). Reading needs crm.read; writing crm.write; the
seller details, numbering and UPI ID (quote settings) need crm.manage."""
from typing import Literal

from fastapi import APIRouter, Response, status

from app.api.deps import DB, AppCtx
from app.schemas.quotes import PaymentRequestIn, QuoteIn, QuoteSettingsIn
from app.services.crm import quote_pages
from app.services.crm import quotes as svc

router = APIRouter(prefix="/apps/{app_id}/crm", tags=["CRM quotes and payments"])


@router.get("/quote-settings")
def get_settings(ctx: AppCtx, db: DB):
    from app.core.permissions import Perm

    ctx.require(Perm.QUOTES_READ)
    out = svc.settings_out(svc.get_settings(db, ctx))
    db.commit()
    return out


@router.patch("/quote-settings")
def update_settings(body: QuoteSettingsIn, ctx: AppCtx, db: DB):
    out = svc.update_settings(db, ctx, body.model_dump(exclude_unset=True))
    db.commit()
    return out


@router.get("/deals/{deal_id}/quotes")
def deal_quotes(deal_id: str, ctx: AppCtx, db: DB):
    out = svc.list_for_deal(db, ctx, deal_id)
    db.commit()
    return out


@router.post("/deals/{deal_id}/quotes", status_code=status.HTTP_201_CREATED)
def create_quote(deal_id: str, body: QuoteIn, ctx: AppCtx, db: DB):
    out = svc.create_quote(db, ctx, deal_id, body.model_dump(exclude_unset=True, mode="json"))
    db.commit()
    return out


@router.get("/quotes/{quote_id}")
def get_quote(quote_id: str, ctx: AppCtx, db: DB):
    return svc.get_quote(db, ctx, quote_id)


@router.patch("/quotes/{quote_id}")
def update_quote(quote_id: str, body: QuoteIn, ctx: AppCtx, db: DB):
    data = body.model_dump(exclude_unset=True)
    if "items" in data:
        data["items"] = [i.model_dump() for i in body.items or []]
    out = svc.update_quote(db, ctx, quote_id, data)
    db.commit()
    return out


@router.delete("/quotes/{quote_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_quote(quote_id: str, ctx: AppCtx, db: DB):
    svc.delete_quote(db, ctx, quote_id)
    db.commit()


@router.post("/quotes/{quote_id}/duplicate", status_code=status.HTTP_201_CREATED)
def duplicate_quote(quote_id: str, ctx: AppCtx, db: DB):
    out = svc.duplicate_quote(db, ctx, quote_id)
    db.commit()
    return out


@router.post("/quotes/{quote_id}/send")
def send_quote(quote_id: str, ctx: AppCtx, db: DB):
    """Opens the public link. Returns the quote and a ready email (subject and body with the link)."""
    out = svc.mark_sent(db, ctx, quote_id)
    db.commit()
    return {"quote": out, "email": svc.email_text(db, ctx, quote_id)}


@router.get("/quotes/{quote_id}/pdf", responses={200: {"content": {"application/pdf": {}}}})
def quote_pdf(quote_id: str, ctx: AppCtx, db: DB):
    from app.core.permissions import Perm

    ctx.require(Perm.QUOTES_READ)
    q = svc._quote(db, ctx, quote_id)
    return Response(quote_pages.render_pdf(q), media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{quote_pages.pdf_filename(q)}"',
                             "Cache-Control": "no-store"})


@router.post("/deals/{deal_id}/payment-requests", status_code=status.HTTP_201_CREATED)
def create_payment_request(deal_id: str, body: PaymentRequestIn, ctx: AppCtx, db: DB):
    out = svc.create_payment_request(db, ctx, deal_id, body.amount, body.note)
    db.commit()
    return out


@router.post("/payment-requests/{request_id}/{action}")
def payment_request_action(request_id: str, action: Literal["confirm", "reject", "cancel"], ctx: AppCtx, db: DB):
    out = svc.set_payment_status(db, ctx, request_id, action)
    db.commit()
    return out
