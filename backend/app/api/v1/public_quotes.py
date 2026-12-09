"""Public quote and payment pages (no login): the buyer views a quote, downloads the PDF, accepts or declines it,
and pays a payment request by UPI. Rate limited per IP. Forms post back and redirect (POST, then GET)."""
from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from app.api.deps import DB
from app.core.errors import Conflict, ValidationFailed
from app.core.rate_limit import rate_limit
from app.services.crm import quote_pages
from app.services.crm import quotes as svc

router = APIRouter(prefix="/public", tags=["Quotes and payments (public)"], include_in_schema=False)
HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer", "X-Robots-Tag": "noindex",
           "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; img-src data:; "
                                      "form-action 'self'; base-uri 'none'; frame-ancestors 'none'"}
ERRORS = {"name": "Type your full name to accept.", "closed": "This quote can no longer be answered."}


def _html(body: str, code: int = 200) -> HTMLResponse:
    return HTMLResponse(body, status_code=code, headers=HEADERS)


@router.get("/quotes/{token}", dependencies=[Depends(rate_limit("quote_page", 60))])
def quote_page(token: str, db: DB, error: str | None = None):
    q = svc.by_token(db, token)
    if q is None:
        return _html(quote_pages.not_found(), 404)
    svc.mark_viewed(db, q)
    db.commit()
    pr = None
    if q.status == "accepted":
        from sqlalchemy import select

        from app.models.quotes import PaymentRequest

        pr = db.scalar(select(PaymentRequest).where(PaymentRequest.quote_id == q.id,
                                                    PaymentRequest.status != "cancelled")
                       .order_by(PaymentRequest.created_at.desc()).limit(1))
    return _html(quote_pages.quote_page(q, pr, ERRORS.get(error or "")))


@router.get("/quotes/{token}/pdf", dependencies=[Depends(rate_limit("quote_pdf", 30))])
def quote_pdf(token: str, db: DB):
    q = svc.by_token(db, token)
    if q is None:
        return _html(quote_pages.not_found(), 404)
    return Response(quote_pages.render_pdf(q), media_type="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="{quote_pages.pdf_filename(q)}"',
                             "Cache-Control": "no-store", "X-Robots-Tag": "noindex"})


@router.post("/quotes/{token}/accept", dependencies=[Depends(rate_limit("quote_answer", 10))])
def quote_accept(token: str, db: DB, name: str = Form("", max_length=120)):
    q = svc.by_token(db, token)
    if q is None:
        return _html(quote_pages.not_found(), 404)
    try:
        svc.accept(db, q, name)
        db.commit()
        err = ""
    except ValidationFailed:
        err = "?error=name"
    except Conflict:
        err = "?error=closed"
    return RedirectResponse(f"../{token}{err}", status_code=303)


@router.post("/quotes/{token}/decline", dependencies=[Depends(rate_limit("quote_answer", 10))])
def quote_decline(token: str, db: DB, reason: str = Form("", max_length=500)):
    q = svc.by_token(db, token)
    if q is None:
        return _html(quote_pages.not_found(), 404)
    try:
        svc.decline(db, q, reason)
        db.commit()
        err = ""
    except Conflict:
        err = "?error=closed"
    return RedirectResponse(f"../{token}{err}", status_code=303)


@router.get("/pay-requests/{token}", dependencies=[Depends(rate_limit("pay_page", 60))])
def pay_page(token: str, db: DB):
    p = svc.payment_by_token(db, token)
    if p is None:
        return _html(quote_pages.not_found(), 404)
    return _html(quote_pages.payment_page(p))


@router.post("/pay-requests/{token}", dependencies=[Depends(rate_limit("pay_claim", 10))])
def pay_claim(token: str, request: Request, db: DB, reference: str = Form("", max_length=60),
              name: str = Form("", max_length=120)):
    p = svc.payment_by_token(db, token)
    if p is None:
        return _html(quote_pages.not_found(), 404)
    try:
        svc.claim(db, p, reference, name)
        db.commit()
    except (ValidationFailed, Conflict) as exc:
        db.rollback()
        return _html(quote_pages.payment_page(p, error=str(exc)), 422)
    return _html(quote_pages.payment_page(p, done=True))
