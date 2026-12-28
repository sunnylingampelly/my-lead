"""Domains bought inside Lead Orbit: search, buy, renew, settings and DNS records (services/domains)."""
from typing import Literal

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, Field

from app.api.deps import DB, AppCtx
from app.core.rate_limit import rate_limit
from app.services.domains import dns, service

router = APIRouter(prefix="/apps/{app_id}/domains", tags=["Domains"])


class ContactIn(BaseModel):
    first_name: str = Field(min_length=1, max_length=60)
    last_name: str = Field(min_length=1, max_length=60)
    organization: str | None = Field(None, max_length=120)
    email: str = Field(min_length=3, max_length=255)
    phone: str = Field(min_length=6, max_length=30)
    address1: str = Field(min_length=1, max_length=120)
    address2: str | None = Field(None, max_length=120)
    city: str = Field(min_length=1, max_length=60)
    state: str = Field(min_length=1, max_length=60)
    postal_code: str = Field(min_length=2, max_length=16)
    country: str = Field(min_length=2, max_length=2)


class BuyIn(BaseModel):
    domain: str = Field(min_length=3, max_length=253)
    years: int = Field(1, ge=1, le=5)
    auto_renew: bool = True
    contact: ContactIn | None = None


class RenewIn(BaseModel):
    years: int = Field(1, ge=1, le=5)


class SettingsIn(BaseModel):
    auto_renew: bool | None = None
    locked: bool | None = None


class NameserversIn(BaseModel):
    nameservers: list[str] = Field(default_factory=list, max_length=6)


class RecordIn(BaseModel):
    name: str = Field("@", max_length=253)
    type: str = Field(max_length=10)
    value: str = Field(min_length=1, max_length=2048)
    priority: int | None = Field(None, ge=0, le=65535)
    ttl: int | None = Field(None, ge=60, le=86400)


class PresetIn(BaseModel):
    preset: Literal["email", "redirect", "website"]
    value: str | None = Field(None, max_length=500)


@router.get("/status")
def domains_status(ctx: AppCtx, db: DB):
    """Whether domains can be bought, the wallet, and the saved owner details."""
    return service.status(db, ctx)


@router.get("/search", dependencies=[Depends(rate_limit("domains_search", 30))])
def domains_search(ctx: AppCtx, db: DB, q: str = Query(min_length=1, max_length=120)):
    return service.search(db, ctx, q)


@router.put("/contact")
def domains_contact(body: ContactIn, ctx: AppCtx, db: DB):
    c = service.save_contact(db, ctx, body.model_dump())
    db.commit()
    return service.contact_out(c)


@router.get("")
def domains_list(ctx: AppCtx, db: DB):
    return {"items": [service.out(db, d) for d in service.list_domains(db, ctx)]}


@router.post("", status_code=status.HTTP_201_CREATED, dependencies=[Depends(rate_limit("domains_buy", 10))])
def domains_buy(body: BuyIn, ctx: AppCtx, db: DB):
    d = service.buy(db, ctx, domain=body.domain, years=body.years, auto_renew=body.auto_renew,
                    contact=body.contact.model_dump() if body.contact else None)
    return service.out(db, d, detail=True)


@router.get("/{domain_id}")
def domains_get(domain_id: str, ctx: AppCtx, db: DB):
    from app.core.permissions import Perm

    ctx.require(Perm.SETTINGS_READ)
    return service.out(db, service.get(db, ctx, domain_id), detail=True)


@router.patch("/{domain_id}")
def domains_settings(domain_id: str, body: SettingsIn, ctx: AppCtx, db: DB):
    d = service.get(db, ctx, domain_id)
    if body.auto_renew is not None:
        d = service.set_auto_renew(db, ctx, domain_id, body.auto_renew)
    if body.locked is not None:
        d = service.set_lock(db, ctx, domain_id, body.locked)
    db.commit()
    return service.out(db, d, detail=True)


@router.post("/{domain_id}/renew", dependencies=[Depends(rate_limit("domains_renew", 10))])
def domains_renew(domain_id: str, body: RenewIn, ctx: AppCtx, db: DB):
    d = service.renew_now(db, ctx, domain_id, body.years)
    return service.out(db, d, detail=True)


@router.put("/{domain_id}/nameservers", dependencies=[Depends(rate_limit("domains_dns", 30))])
def domains_nameservers(domain_id: str, body: NameserversIn, ctx: AppCtx, db: DB):
    d = service.set_nameservers(db, ctx, domain_id, body.nameservers)
    db.commit()
    return service.out(db, d, detail=True)


@router.get("/{domain_id}/dns", dependencies=[Depends(rate_limit("domains_dns_read", 60))])
def domains_dns(domain_id: str, ctx: AppCtx, db: DB):
    return dns.list_records(db, ctx, domain_id)


@router.post("/{domain_id}/dns", status_code=status.HTTP_201_CREATED,
             dependencies=[Depends(rate_limit("domains_dns", 30))])
def domains_dns_add(domain_id: str, body: RecordIn, ctx: AppCtx, db: DB):
    records = dns.add_record(db, ctx, domain_id, body.model_dump())
    db.commit()
    return {"records": records}


@router.put("/{domain_id}/dns/{record_id}", dependencies=[Depends(rate_limit("domains_dns", 30))])
def domains_dns_update(domain_id: str, record_id: str, body: RecordIn, ctx: AppCtx, db: DB):
    records = dns.update_record(db, ctx, domain_id, record_id, body.model_dump())
    db.commit()
    return {"records": records}


@router.delete("/{domain_id}/dns/{record_id}", dependencies=[Depends(rate_limit("domains_dns", 30))])
def domains_dns_delete(domain_id: str, record_id: str, ctx: AppCtx, db: DB):
    records = dns.delete_record(db, ctx, domain_id, record_id)
    db.commit()
    return {"records": records}


@router.post("/{domain_id}/dns/preset", dependencies=[Depends(rate_limit("domains_dns", 30))])
def domains_dns_preset(domain_id: str, body: PresetIn, ctx: AppCtx, db: DB):
    res = dns.apply_preset(db, ctx, domain_id, body.preset, body.value)
    db.commit()
    return res
