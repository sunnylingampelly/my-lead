"""Agencies: the Clients dashboard, adding clients (from a template or an industry setup pack), client budgets,
the monthly statement per client, client templates and client reports (with their public share link), and white
label: the agency's brand and custom domains; moving a workspace between an agency and its client (hand over, join)."""
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, File, Query, Request, Response, UploadFile
from pydantic import BaseModel, EmailStr, Field, field_validator

from app.api.deps import DB, CurrentUser, OrgCtx, ip_of
from app.core.config import settings
from app.core.errors import Conflict, Forbidden, NotFound, ValidationFailed
from app.core.permissions import Perm, Role
from app.core.rate_limit import rate_limit
from app.schemas.application import APP_COLORS, _valid_tz
from app.schemas.organization import InvitationCreate
from app.services import invitation_service
from app.services.agency import brand, clients, domains, lifecycle, rebilling, reports, templates, transfers
from app.services.billing import plans

router = APIRouter(tags=["Agency"])
public = APIRouter(prefix="/public/reports", tags=["Public"])


class ClientCreate(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    client_company: str | None = Field(default=None, max_length=200)
    client_contact_email: EmailStr | None = None
    color: Literal[APP_COLORS] = "indigo"  # type: ignore[valid-type]
    timezone: str = "UTC"
    default_country: str | None = Field(default=None, min_length=2, max_length=2)
    budget_monthly: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    budget_mode: Literal["warn", "stop"] = "warn"
    # Invite client_contact_email as a Client login of the new workspace.
    invite: bool = False
    # Set the workspace up from a saved template, or from an industry setup pack (onboarding/packs.py).
    template_id: str | None = Field(default=None, max_length=36)
    setup_pack: str | None = Field(default=None, max_length=40)

    _tz = field_validator("timezone")(_valid_tz)

    @field_validator("name")
    @classmethod
    def _strip(cls, v: str) -> str:
        v = v.strip()
        if len(v) < 2:
            raise ValueError("Enter a name")
        return v


class ClientUpdate(BaseModel):
    kind: Literal["client", "own"] | None = None
    client_company: str | None = Field(default=None, max_length=200)
    client_contact_email: EmailStr | None = None
    budget_monthly: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    budget_mode: Literal["warn", "stop"] | None = None
    markup_pct: Decimal | None = Field(default=None, ge=0, le=1000, max_digits=6, decimal_places=2)
    retainer_amount: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)


class BillClient(BaseModel):
    month: str = Field(pattern=r"^\d{4}-\d{2}$")


@router.get("/organizations/{organization_id}/agency/clients")
def list_clients(ctx: OrgCtx, db: DB):
    out = clients.dashboard(db, ctx)
    db.commit()  # persist a newly created wallet
    return out


@router.post("/organizations/{organization_id}/agency/clients", status_code=201)
def create_client(body: ClientCreate, ctx: OrgCtx, db: DB):
    data = body.model_dump(exclude={"template_id", "setup_pack"})
    app = clients.create_client(db, ctx, data)
    setup = None
    if body.template_id:
        setup = templates.apply_template(db, ctx, body.template_id, app.id)
    elif body.setup_pack:
        setup = clients.apply_setup_pack(db, ctx, app, body.setup_pack)
    invitation = None
    if body.invite:
        if not body.client_contact_email:
            raise ValidationFailed("Enter the client's email to invite them", code="EMAIL_REQUIRED")
        # Commits the client workspace together with the invitation, then sends the email.
        try:
            invitation = invitation_service.create_invitation(db, ctx, InvitationCreate(
                email=body.client_contact_email, role=Role.CLIENT, application_ids=[app.id]))
        except Conflict as e:
            if e.code != "ALREADY_MEMBER":
                raise
            raise Conflict(f"{body.client_contact_email} already has a login in your organization. Add the client "
                           "without an invitation, then give that person access from the workspace's Members "
                           "settings.", code="ALREADY_MEMBER") from e
    else:
        db.commit()
    return {"id": app.id, "name": app.name, "invitation": invitation, "setup": setup}


@router.patch("/organizations/{organization_id}/agency/clients/{application_id}")
def update_client(application_id: str, body: ClientUpdate, ctx: OrgCtx, db: DB):
    app = clients.update_client(db, ctx, application_id, body.model_dump(exclude_unset=True))
    db.commit()
    return {"id": app.id, "kind": app.kind, "client_company": app.client_company,
            "client_contact_email": app.client_contact_email,
            "budget_monthly": float(app.budget_monthly) if app.budget_monthly is not None else None,
            "budget_mode": app.budget_mode,
            "markup_pct": float(app.markup_pct) if app.markup_pct is not None else None,
            "retainer_amount": float(app.retainer_amount) if app.retainer_amount is not None else None}


_LIFECYCLE = {"pause": lifecycle.pause, "resume": lifecycle.resume, "archive": lifecycle.archive,
              "restore": lifecycle.restore}


@router.post("/organizations/{organization_id}/agency/clients/{application_id}/lifecycle/{action}",
             dependencies=[Depends(rate_limit("client_lifecycle", 30))])
def client_lifecycle(application_id: str, action: Literal["pause", "resume", "archive", "restore"], ctx: OrgCtx,
                     db: DB):
    """Pause a client (campaigns, sequences and workflows stop; forms and chat still collect leads), resume it,
    archive it (read only, not billed, deleted after 90 days) or restore it (services/agency/lifecycle.py)."""
    plans.require_feature(db, ctx.organization_id, "agency")
    return _LIFECYCLE[action](db, ctx, application_id)


@router.post("/organizations/{organization_id}/agency/clients/{application_id}/bill", status_code=201,
             dependencies=[Depends(rate_limit("client_bill", 20))])
def bill_client(application_id: str, body: BillClient, ctx: OrgCtx, db: DB):
    """Turn the client's statement for a month into a quote (usage plus markup, and the retainer) in the agency's
    own workspace, with its UPI ID. Send it from the deal as usual."""
    return rebilling.bill_client(db, ctx, application_id, body.month)


@router.get("/organizations/{organization_id}/agency/statement")
def client_statement(ctx: OrgCtx, db: DB, month: str = Query(min_length=7, max_length=7)):
    return clients.statement(db, ctx, month)


# ------------------------------------------------------------------ client templates


class TemplateCreate(BaseModel):
    application_id: str = Field(min_length=36, max_length=36)
    name: str = Field(min_length=2, max_length=120)
    description: str | None = Field(default=None, max_length=500)


class TemplateUpdate(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    description: str | None = Field(default=None, max_length=500)


class TemplateApply(BaseModel):
    application_id: str = Field(min_length=36, max_length=36)


@router.get("/organizations/{organization_id}/agency/templates")
def list_templates(ctx: OrgCtx, db: DB):
    return {"templates": templates.list_templates(db, ctx), "setup_packs": clients.setup_packs()}


@router.post("/organizations/{organization_id}/agency/templates", status_code=201)
def save_template(body: TemplateCreate, ctx: OrgCtx, db: DB):
    out = templates.save_template(db, ctx, body.application_id, body.name, body.description)
    db.commit()
    return out


@router.patch("/organizations/{organization_id}/agency/templates/{template_id}")
def rename_template(template_id: str, body: TemplateUpdate, ctx: OrgCtx, db: DB):
    out = templates.rename_template(db, ctx, template_id, body.name, body.description)
    db.commit()
    return out


@router.delete("/organizations/{organization_id}/agency/templates/{template_id}", status_code=204)
def delete_template(template_id: str, ctx: OrgCtx, db: DB):
    templates.delete_template(db, ctx, template_id)
    db.commit()


@router.post("/organizations/{organization_id}/agency/templates/{template_id}/apply")
def apply_template(template_id: str, body: TemplateApply, ctx: OrgCtx, db: DB):
    out = templates.apply_template(db, ctx, template_id, body.application_id)
    db.commit()
    return out


# ------------------------------------------------------------------ client reports


class ReportUpdate(BaseModel):
    enabled: bool | None = None
    frequency: Literal["weekly", "monthly"] | None = None
    recipient_user_ids: list[str] | None = Field(default=None, max_length=50)
    extra_emails: list[EmailStr] | None = Field(default=None, max_length=10)
    sections: list[str] | None = Field(default=None, max_length=len(reports.SECTIONS))
    # Ad spend for the period, entered by the agency, for cost per lead. Null clears it.
    ad_spend: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)


_REPORT = "/organizations/{organization_id}/agency/clients/{application_id}/report"


@router.get(_REPORT)
def get_report(application_id: str, ctx: OrgCtx, db: DB):
    return reports.get_settings(db, ctx, application_id)


@router.put(_REPORT)
def update_report(application_id: str, body: ReportUpdate, ctx: OrgCtx, db: DB):
    out = reports.update_settings(db, ctx, application_id, body.model_dump(exclude_unset=True))
    db.commit()
    return out


@router.post(_REPORT + "/share")
def renew_report_share(application_id: str, ctx: OrgCtx, db: DB):
    out = reports.renew_share(db, ctx, application_id)
    db.commit()
    return out


@router.delete(_REPORT + "/share")
def revoke_report_share(application_id: str, ctx: OrgCtx, db: DB):
    out = reports.revoke_share(db, ctx, application_id)
    db.commit()
    return out


@router.post(_REPORT + "/send", dependencies=[Depends(rate_limit("client_report_send", 10))])
def send_report_now(application_id: str, ctx: OrgCtx, db: DB):
    out = reports.send_now(db, ctx, application_id)
    db.commit()
    return out


@public.get("/{token}", dependencies=[Depends(rate_limit("public_report", 30))])
def public_report(token: str, db: DB):
    return reports.public_report(db, token[:80])


# ------------------------------------------------------------------ white label: brand and custom domains


class BrandUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=80)
    primary_color: str | None = Field(default=None, max_length=7)
    support_email: EmailStr | None = None
    support_url: str | None = Field(default=None, max_length=500)


class DomainCreate(BaseModel):
    domain: str = Field(min_length=3, max_length=253)


_BRAND = "/organizations/{organization_id}/agency/brand"
_DOMAINS = "/organizations/{organization_id}/agency/domains"
ImageKind = Literal["logo", "logo_dark", "favicon"]


@router.get(_BRAND)
def get_brand(ctx: OrgCtx, db: DB):
    return brand.get_settings(db, ctx)


@router.put(_BRAND)
def update_brand(body: BrandUpdate, ctx: OrgCtx, db: DB):
    out = brand.update_settings(db, ctx, body.model_dump(exclude_unset=True))
    db.commit()
    return out


@router.post(_BRAND + "/images/{kind}")
async def upload_brand_image(kind: ImageKind, ctx: OrgCtx, db: DB, file: UploadFile = File(...)):
    data = await file.read(brand.IMAGE_MAX_BYTES + 1)
    out = brand.upload_image(db, ctx, kind, data)
    db.commit()
    return out


@router.delete(_BRAND + "/images/{kind}")
def remove_brand_image(kind: ImageKind, ctx: OrgCtx, db: DB):
    out = brand.remove_image(db, ctx, kind)
    db.commit()
    return out


@router.get(_DOMAINS)
def list_domains(ctx: OrgCtx, db: DB):
    return {"domains": domains.list_domains(db, ctx), "target": settings.AGENCY_DOMAIN_TARGET,
            "max": settings.AGENCY_MAX_DOMAINS}


@router.post(_DOMAINS, status_code=201)
def add_domain(body: DomainCreate, ctx: OrgCtx, db: DB):
    out = domains.add_domain(db, ctx, body.domain)
    db.commit()
    return out


@router.post(_DOMAINS + "/{domain_id}/check")
def check_domain(domain_id: str, ctx: OrgCtx, db: DB):
    out = domains.check_now(db, ctx, domain_id)
    db.commit()
    return out


@router.delete(_DOMAINS + "/{domain_id}", status_code=204)
def remove_domain(domain_id: str, ctx: OrgCtx, db: DB):
    domains.remove_domain(db, ctx, domain_id)
    db.commit()


# Public: the brand for the host the app is opened on, the brand's images, and Caddy's certificate check.
white_label = APIRouter(prefix="/public", tags=["Public"])


@white_label.get("/brand")
def public_brand(request: Request, db: DB):
    return brand.public_brand(db, request.headers.get("host"))


@white_label.get("/brand/images/{name}")
def public_brand_image(name: str):
    data, content_type = brand.read_image(name)
    return Response(content=data, media_type=content_type,
                    headers={"Cache-Control": "public, max-age=31536000, immutable",
                             "X-Content-Type-Options": "nosniff"})


@white_label.get("/domains/allowed")
def domain_allowed(db: DB, domain: str = Query(min_length=1, max_length=253)):
    """Caddy's on-demand TLS "ask" URL: 200 lets it get a certificate for `domain`, anything else refuses."""
    if not domains.allowed(db, domain):
        raise NotFound("Not a verified domain")
    return {"ok": True}


# ------------------------------------------------------------------ hand over a client, invite an agency


class TransferStart(BaseModel):
    email: EmailStr


class TransferAccept(BaseModel):
    organization_id: str | None = Field(default=None, max_length=36)
    new_organization_name: str | None = Field(default=None, max_length=120)


_HANDOVER = "/organizations/{organization_id}/agency/clients/{application_id}/handover"
_JOIN = "/organizations/{organization_id}/applications/{application_id}/agency-invite"


@router.get(_HANDOVER)
def handover_pending(application_id: str, ctx: OrgCtx, db: DB):
    ctx.require(Perm.AGENCY_READ)
    return {"transfer": transfers.pending(db, ctx, application_id)}


@router.post(_HANDOVER, status_code=201, dependencies=[Depends(rate_limit("client_transfer", 10))])
def handover_start(application_id: str, body: TransferStart, ctx: OrgCtx, db: DB):
    """Hand a client workspace over to the client: they get a link to take it into an account of their own."""
    return transfers.start_handover(db, ctx, application_id, str(body.email))


@router.delete(_HANDOVER, status_code=204)
def handover_cancel(application_id: str, ctx: OrgCtx, db: DB):
    transfers.cancel(db, ctx, application_id)


@router.get(_JOIN)
def join_pending(application_id: str, ctx: OrgCtx, db: DB):
    if ctx.role != Role.OWNER or ctx.support:
        raise Forbidden("Only the organization's owner can see this", code="OWNER_ONLY")
    return {"transfer": transfers.pending(db, ctx, application_id)}


@router.post(_JOIN, status_code=201, dependencies=[Depends(rate_limit("client_transfer", 10))])
def join_start(application_id: str, body: TransferStart, ctx: OrgCtx, db: DB):
    """The owner invites an agency (by the email of one of its owners or admins) to run this workspace."""
    return transfers.start_join(db, ctx, application_id, str(body.email))


@router.delete(_JOIN, status_code=204)
def join_cancel(application_id: str, ctx: OrgCtx, db: DB):
    transfers.cancel(db, ctx, application_id)


@router.get("/transfers/{token}", dependencies=[Depends(rate_limit("client_transfer_view", 30))])
def transfer_preview(token: str, user: CurrentUser, db: DB):
    return transfers.preview(db, user, token[:200])


@router.post("/transfers/{token}/accept", dependencies=[Depends(rate_limit("client_transfer_accept", 10))])
def transfer_accept(token: str, body: TransferAccept, request: Request, user: CurrentUser, db: DB):
    return transfers.accept(db, user, token[:200], organization_id=body.organization_id,
                            new_organization_name=body.new_organization_name, ip=ip_of(request))
