"""Parent or guardian consent for a contact under 18 (no login): the signed link emailed to the guardian opens a
short page to agree or decline (DPDP Act s.9; see app.services.dpdp.guardian). GET only shows the page, so link
scanners in mail clients can't answer for the parent."""
from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse

from app.api.deps import DB
from app.core.rate_limit import client_ip, rate_limit
from app.services.dpdp import guardian

router = APIRouter(prefix="/public/guardian", tags=["Parent or guardian consent (public)"])
HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer", "X-Robots-Tag": "noindex",
           "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; "
                                      "base-uri 'none'; frame-ancestors 'none'"}


@router.get("/{token}", include_in_schema=False, dependencies=[Depends(rate_limit("guardian_page", 60))])
def page(token: str, db: DB):
    code, body = guardian.page(db, token)
    return HTMLResponse(body, status_code=code, headers=HEADERS)


@router.post("/{token}", include_in_schema=False, dependencies=[Depends(rate_limit("guardian_answer", 20))])
def answer(token: str, request: Request, db: DB, answer: str = Form("", max_length=10)):
    outcome = None
    if answer in ("agree", "decline"):
        outcome = guardian.respond(db, token, answer == "agree", client_ip(request),
                                   request.headers.get("user-agent"))
        db.commit()
    code, body = guardian.page(db, token, outcome)
    return HTMLResponse(body, status_code=code, headers=HEADERS)
