"""Websites built in Lead Orbit (services/sites): sites, pages (Puck JSON), publishing and connected domains, plus
the public routes that serve published sites by their host name."""
import re

from fastapi import APIRouter, Depends, Query, Request, Response, status
from pydantic import BaseModel, Field

from app.api.deps import DB, AppCtx
from app.core.config import settings
from app.core.permissions import Perm
from app.core.rate_limit import rate_limit
from app.services.sites import render, service, templates

router = APIRouter(prefix="/apps/{app_id}/sites", tags=["Websites"])
public = APIRouter(prefix="/public/sites", tags=["Public"])


class SiteIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    template: str = Field("business", max_length=20)
    subdomain: str | None = Field(None, max_length=40)


class SiteUpdate(BaseModel):
    name: str | None = Field(None, max_length=120)
    subdomain: str | None = Field(None, max_length=40)
    theme: dict | None = None
    settings: dict | None = None


class PageIn(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    slug: str | None = Field(None, max_length=60)


class PageUpdate(BaseModel):
    title: str | None = Field(None, max_length=120)
    slug: str | None = Field(None, max_length=60)
    seo_title: str | None = Field(None, max_length=120)
    seo_description: str | None = Field(None, max_length=300)
    show_in_nav: bool | None = None
    data: dict | None = None


class OrderIn(BaseModel):
    page_ids: list[str] = Field(max_length=service.MAX_PAGES)


class DomainIn(BaseModel):
    domain: str | None = Field(None, max_length=253)
    domain_id: str | None = Field(None, max_length=36)


@router.get("/templates")
def sites_templates(ctx: AppCtx):
    ctx.require(Perm.SETTINGS_READ)
    return {"items": templates.catalogue(), "base_domain": settings.SITES_BASE_DOMAIN}


@router.get("/embeds")
def sites_embeds(ctx: AppCtx, db: DB):
    """Lead forms, booking pages and chatbots the editor can place on a page."""
    return service.embeds(db, ctx)


@router.get("/subdomain")
def sites_subdomain(ctx: AppCtx, db: DB, name: str = Query("", max_length=120), check: str | None = Query(None)):
    ctx.require(Perm.SETTINGS_READ)
    if check is not None:
        try:
            sub = service._clean_sub(check)
        except Exception:  # noqa: BLE001 - reported as not valid
            return {"subdomain": check, "valid": False, "available": False}
        return {"subdomain": sub, "valid": True, "available": service.subdomain_free(db, sub)}
    return {"subdomain": service.suggest_subdomain(db, name), "valid": True, "available": True}


@router.get("")
def sites_list(ctx: AppCtx, db: DB):
    return {"items": [service.site_out(db, s) for s in service.list_sites(db, ctx)],
            "base_domain": settings.SITES_BASE_DOMAIN}


@router.post("", status_code=status.HTTP_201_CREATED, dependencies=[Depends(rate_limit("sites_create", 20))])
def sites_create(body: SiteIn, ctx: AppCtx, db: DB):
    s = service.create(db, ctx, name=body.name, template=body.template, subdomain=body.subdomain)
    db.commit()
    return service.site_out(db, s, detail=True)


@router.get("/{site_id}")
def sites_get(site_id: str, ctx: AppCtx, db: DB):
    ctx.require(Perm.SETTINGS_READ)
    return service.site_out(db, service.get(db, ctx, site_id), detail=True)


@router.patch("/{site_id}")
def sites_update(site_id: str, body: SiteUpdate, ctx: AppCtx, db: DB):
    s = service.update(db, ctx, site_id, body.model_dump(exclude_none=True))
    db.commit()
    return service.site_out(db, s, detail=True)


@router.delete("/{site_id}", status_code=status.HTTP_204_NO_CONTENT)
def sites_delete(site_id: str, ctx: AppCtx, db: DB):
    service.delete(db, ctx, site_id)
    db.commit()


@router.post("/{site_id}/publish", dependencies=[Depends(rate_limit("sites_publish", 30))])
def sites_publish(site_id: str, ctx: AppCtx, db: DB):
    s = service.publish(db, ctx, site_id)
    db.commit()
    return service.site_out(db, s, detail=True)


@router.post("/{site_id}/unpublish")
def sites_unpublish(site_id: str, ctx: AppCtx, db: DB):
    s = service.unpublish(db, ctx, site_id)
    db.commit()
    return service.site_out(db, s, detail=True)


@router.post("/{site_id}/pages", status_code=status.HTTP_201_CREATED)
def sites_page_add(site_id: str, body: PageIn, ctx: AppCtx, db: DB):
    p = service.add_page(db, ctx, site_id, title=body.title, slug=body.slug)
    db.commit()
    return service.page_out(p, data=True)


@router.put("/{site_id}/pages/order")
def sites_page_order(site_id: str, body: OrderIn, ctx: AppCtx, db: DB):
    rows = service.reorder(db, ctx, site_id, body.page_ids)
    db.commit()
    return {"items": [service.page_out(p) for p in rows]}


@router.get("/{site_id}/pages/{page_id}")
def sites_page_get(site_id: str, page_id: str, ctx: AppCtx, db: DB):
    ctx.require(Perm.SETTINGS_READ)
    return service.page_out(service._page(db, service.get(db, ctx, site_id), page_id), data=True)


@router.patch("/{site_id}/pages/{page_id}", dependencies=[Depends(rate_limit("sites_save", 120))])
def sites_page_update(site_id: str, page_id: str, body: PageUpdate, ctx: AppCtx, db: DB):
    p = service.update_page(db, ctx, site_id, page_id, body.model_dump(exclude_unset=True))
    db.commit()
    return service.page_out(p, data=True)


@router.delete("/{site_id}/pages/{page_id}", status_code=status.HTTP_204_NO_CONTENT)
def sites_page_delete(site_id: str, page_id: str, ctx: AppCtx, db: DB):
    service.delete_page(db, ctx, site_id, page_id)
    db.commit()


@router.put("/{site_id}/domain", dependencies=[Depends(rate_limit("sites_domain", 20))])
def sites_domain(site_id: str, body: DomainIn, ctx: AppCtx, db: DB):
    s = service.connect_domain(db, ctx, site_id, domain=body.domain, domain_id=body.domain_id)
    db.commit()
    return service.site_out(db, s, detail=True)


@router.post("/{site_id}/domain/check", dependencies=[Depends(rate_limit("sites_domain_check", 20))])
def sites_domain_check(site_id: str, ctx: AppCtx, db: DB):
    ctx.require(Perm.SETTINGS_WRITE)
    s = service.get(db, ctx, site_id)
    service.check_domain(db, s)
    db.commit()
    return service.site_out(db, s, detail=True)


@router.delete("/{site_id}/domain")
def sites_domain_remove(site_id: str, ctx: AppCtx, db: DB):
    s = service.disconnect_domain(db, ctx, site_id)
    db.commit()
    return service.site_out(db, s, detail=True)


# ------------------------------------------------------------------ public


@public.get("/assets/site.css")
def sites_css() -> Response:
    text, _ = render.css()
    return Response(text, media_type="text/css", headers={"Cache-Control": "public, max-age=3600",
                                                          "Access-Control-Allow-Origin": "*"})


@public.get("/serve/{path:path}", dependencies=[Depends(rate_limit("sites_serve", 600))])
def sites_serve(path: str, request: Request, db: DB, site: str | None = Query(None, max_length=40)) -> Response:
    """Apache sends every request for a site's host here (ProxyPreserveHost). Outside production ?site=<subdomain>
    opens a site without wildcard DNS."""
    # Only Host (Apache keeps it): X-Forwarded-Host can be sent by anyone, and would let a site show on our own domain.
    host = (request.headers.get("host") or "").strip()
    if site and settings.ENVIRONMENT != "production":
        from sqlalchemy import select

        from app.models.sites import Site

        found = db.scalar(select(Site).where(Site.subdomain == site.lower()))
    else:
        found = service.find_by_host(db, host)
    code, body, media, headers = service.serve(db, found, path, host)
    if site and found is not None and media.startswith("text/html"):
        # Preview: keep the site's own links inside this route.
        base = "/api/v1/public/sites/serve"
        body = re.sub(r'href="/(?!/)([a-z0-9-]*)"', lambda m: f'href="{base}/{m.group(1)}?site={found.subdomain}"',
                      body)
    return Response(body, status_code=code, media_type=media, headers=headers)
