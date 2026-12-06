"""The public Manage my data page (no login): verify by an emailed code, then see, download, withdraw consent and
make requests. Every endpoint is rate limited per IP; starts are also limited per email or phone."""
import json

from fastapi import APIRouter, Depends, Header, Request
from fastapi.responses import Response

from app.api.deps import DB
from app.core.rate_limit import client_ip, rate_limit
from app.schemas.dpdp import PortalRequestIn, PortalStartIn, PortalVerifyIn, PortalWithdrawIn
from app.services.dpdp import portal
from app.services.notifications import enqueue_system_email

router = APIRouter(prefix="/public/privacy/{key}", tags=["Manage my data (public)"])
Session = Header(None, alias="X-Privacy-Session", max_length=100)


@router.get("", dependencies=[Depends(rate_limit("privacy_page", 60))])
def page(key: str, db: DB):
    return portal.page_info(db, key)


@router.post("/start", dependencies=[Depends(rate_limit("privacy_start", 5))])
def start(key: str, body: PortalStartIn, request: Request, db: DB):
    out = portal.start(db, key, body.identifier, client_ip(request))
    db.commit()
    if out.email:
        to, name, email = out.email
        enqueue_system_email("privacy_code", to, name, email)
    return {"verification_id": out.verification_id, "message": out.message}


@router.post("/verify", dependencies=[Depends(rate_limit("privacy_verify", 10))])
def verify(key: str, body: PortalVerifyIn, db: DB):
    out = portal.verify(db, key, body.verification_id, body.code)
    db.commit()
    return out


@router.get("/me", dependencies=[Depends(rate_limit("privacy_me", 60))])
def me(key: str, db: DB, session: str | None = Session):
    out = portal.summary(db, key, session)
    db.commit()
    return out


@router.get("/me/export", dependencies=[Depends(rate_limit("privacy_export", 10))])
def export(key: str, request: Request, db: DB, session: str | None = Session):
    filename, data = portal.export(db, key, session, client_ip(request))
    db.commit()
    return Response(json.dumps(data, ensure_ascii=False, indent=2, default=str), media_type="application/json",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"', "Cache-Control": "no-store"})


@router.post("/me/withdraw", dependencies=[Depends(rate_limit("privacy_withdraw", 20))])
def withdraw(key: str, body: PortalWithdrawIn, request: Request, db: DB, session: str | None = Session):
    out = portal.withdraw(db, key, session, body.purpose, client_ip(request), request.headers.get("user-agent"))
    db.commit()
    return out


@router.post("/me/requests", status_code=201, dependencies=[Depends(rate_limit("privacy_request", 10))])
def make_request(key: str, body: PortalRequestIn, db: DB, session: str | None = Session):
    out = portal.submit_request(db, key, session, body.kind, body.message)
    db.commit()
    return out
