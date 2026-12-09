"""Booking pages served to visitors:
    /embed/booking.js                 the loader for customers' websites (inline iframe or pop-up button)
    /embed/booking-assets/*           the page's script and stylesheet (versioned)
    /embed/book/{slug}                the hosted, shareable booking page
    /embed/booking/{public_id}        the same page for the embed iframe (stable id, survives slug changes)
    /embed/booking/manage/{token}     the visitor's cancel / reschedule page (link in their emails)
Pages may be framed by any website (CSP frame-ancestors *); X-Frame-Options is skipped for /embed/ in main.py."""
from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, Response
from sqlalchemy import select

from app.api.deps import DB
from app.core.errors import NotFound
from app.models import Application, Organization, User
from app.models.booking import BookingPage
from app.services.booking import public, render, service
from app.services.dpdp.settings import public_notice
from app.services.forms import render as form_render

router = APIRouter(prefix="/embed", tags=["Booking pages (embed)"], include_in_schema=False)
TYPES = {"booking.js": "application/javascript; charset=utf-8", "booking.css": "text/css; charset=utf-8",
         "loader.js": "application/javascript; charset=utf-8"}
HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "strict-origin-when-cross-origin"}


def _static(name: str, versioned: bool, request: Request) -> Response:
    text, h = render.asset(name)
    etag = f'"{h}"'
    cache = "public, max-age=31536000, immutable" if versioned else "public, max-age=3600, stale-while-revalidate=86400"
    headers = {"Cache-Control": cache, "ETag": etag, "Access-Control-Allow-Origin": "*"}
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers=headers)
    return Response(content=text, media_type=TYPES[name], headers=headers)


@router.get("/booking.js")
def loader(request: Request, v: str | None = None):
    return _static("loader.js", bool(v), request)


@router.get("/booking-assets/{name}")
def assets(name: str, request: Request, v: str | None = None):
    if name not in ("booking.js", "booking.css"):
        raise NotFound("Not found")
    return _static(name, bool(v), request)


def _unavailable(title: str, message: str) -> HTMLResponse:
    return HTMLResponse(form_render.message_page(title, message, False), status_code=404,
                        headers={**HEADERS, "Content-Security-Policy": form_render.csp(None)})


def _business(db, organization_id: str) -> str:
    org = db.get(Organization, organization_id)
    return org.name if org else ""


def _page(db, page: BookingPage, request: Request, hosted: bool) -> HTMLResponse:
    hosts = service.valid_hosts(db, page)
    names = [u.full_name or "" for u in db.scalars(select(User).where(User.id.in_(hosts)))] if hosts else []
    app = db.get(Application, page.application_id)
    html = render.page_html(page, business=_business(db, page.organization_id),
                            host_names=[n.split(" ")[0] for n in names if n][:5] if len(hosts) <= 5 else [],
                            branding=service.branding(db, page.organization_id), hosted=hosted,
                            render_token=public.render_token(page), default_country=app.default_country if app else None,
                            iid=(request.query_params.get("iid") or "")[:20],
                            privacy=public_notice(db, page.application_id))
    return HTMLResponse(html, headers={**HEADERS, "Content-Security-Policy": form_render.csp(None)})


@router.get("/book/{slug}", response_class=HTMLResponse)
def hosted_page(slug: str, request: Request, db: DB):
    try:
        page = public.page_by_slug(db, slug)
    except NotFound:
        return _unavailable("Booking page unavailable", "This booking page isn't taking bookings right now.")
    return _page(db, page, request, hosted=request.query_params.get("embed") != "1")


@router.get("/booking/manage/{token}", response_class=HTMLResponse)
def manage_page(token: str, db: DB):
    try:
        b = public.booking_by_token(db, token)
    except NotFound:
        return _unavailable("Link not valid", "This booking link isn't valid.")
    page = db.get(BookingPage, b.page_id)
    from app.services.crm.quotes import for_booking, payment_url

    p = for_booking(db, b.id)
    pay = {"amount": float(p.amount), "url": payment_url(p), "status": p.status} if p is not None else None
    html = render.manage_html(page, b, business=_business(db, b.organization_id),
                              branding=service.branding(db, b.organization_id), payment=pay)
    return HTMLResponse(html, headers={**HEADERS, "Content-Security-Policy": form_render.csp(None)})


@router.get("/booking/{public_id}", response_class=HTMLResponse)
def iframe_page(public_id: str, request: Request, db: DB):
    try:
        page = public.page_by_public_id(db, public_id)
    except NotFound:
        return _unavailable("Booking page unavailable", "This booking page isn't taking bookings right now.")
    return _page(db, page, request, hosted=False)
