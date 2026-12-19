from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response, status
from pydantic import BaseModel, Field

from app.api.deps import DB, CurrentUser, OrgCtx, ip_of
from app.core import host_org
from app.schemas.common import Page, PageParams
from app.schemas.organization import (
    AuditLogOut,
    InvitationCreate,
    InvitationOut,
    MemberOut,
    MemberUpdate,
    MyOrganizationOut,
    OrganizationCreate,
    OrganizationUpdate,
    RoleOut,
)
from app.services import invitation_service, organization_service

router = APIRouter(prefix="/organizations", tags=["Organizations"])

Paging = Annotated[PageParams, Depends()]


@router.get("", response_model=list[MyOrganizationOut])
def list_organizations(user: CurrentUser, db: DB):
    orgs = organization_service.list_my_organizations(db, user)
    only = host_org.current.get()  # on an agency's own address, only that agency
    return [o for o in orgs if o.id == only] if only else orgs


@router.post("", response_model=MyOrganizationOut, status_code=status.HTTP_201_CREATED)
def create_organization(body: OrganizationCreate, request: Request, user: CurrentUser, db: DB):
    org = organization_service.create_organization(db, user, body, ip=ip_of(request))
    db.commit()
    return organization_service._my_org(org, "owner", 0)


@router.get("/{organization_id}", response_model=MyOrganizationOut)
def get_organization(ctx: OrgCtx, db: DB):
    return organization_service.describe_for_member(db, ctx)


@router.patch("/{organization_id}", response_model=MyOrganizationOut)
def update_organization(body: OrganizationUpdate, ctx: OrgCtx, db: DB):
    organization_service.update_organization(db, ctx, body)
    db.commit()
    return organization_service.describe_for_member(db, ctx)


@router.get("/{organization_id}/roles", response_model=list[RoleOut])
def list_roles(ctx: OrgCtx):
    return organization_service.list_roles(ctx)


@router.get("/{organization_id}/members", response_model=Page[MemberOut])
def list_members(ctx: OrgCtx, db: DB, paging: Paging, search: str | None = Query(None, max_length=100)):
    return organization_service.list_members(db, ctx, paging, search)


@router.patch("/{organization_id}/members/{member_id}", response_model=MemberOut)
def update_member(member_id: str, body: MemberUpdate, ctx: OrgCtx, db: DB):
    out = organization_service.update_member(db, ctx, member_id, body)
    db.commit()
    return out


@router.delete("/{organization_id}/members/{member_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_member(member_id: str, ctx: OrgCtx, db: DB):
    organization_service.remove_member(db, ctx, member_id)
    db.commit()


@router.get("/{organization_id}/invitations", response_model=list[InvitationOut])
def list_invitations(ctx: OrgCtx, db: DB, include_inactive: bool = False):
    return invitation_service.list_invitations(db, ctx, include_inactive)


@router.post("/{organization_id}/invitations", response_model=InvitationOut, status_code=status.HTTP_201_CREATED)
def create_invitation(body: InvitationCreate, ctx: OrgCtx, db: DB):
    return invitation_service.create_invitation(db, ctx, body)


@router.post("/{organization_id}/invitations/{invitation_id}/link")
def invitation_link(invitation_id: str, ctx: OrgCtx, db: DB):
    return invitation_service.share_link(db, ctx, invitation_id)


@router.post("/{organization_id}/invitations/{invitation_id}/resend", response_model=InvitationOut)
def resend_invitation(invitation_id: str, ctx: OrgCtx, db: DB):
    return invitation_service.resend_invitation(db, ctx, invitation_id)


@router.delete("/{organization_id}/invitations/{invitation_id}", status_code=status.HTTP_204_NO_CONTENT)
def revoke_invitation(invitation_id: str, ctx: OrgCtx, db: DB):
    invitation_service.revoke_invitation(db, ctx, invitation_id)
    db.commit()


@router.get("/{organization_id}/audit-logs", response_model=Page[AuditLogOut])
def audit_logs(ctx: OrgCtx, db: DB, paging: Paging, application_id: str | None = Query(None, max_length=36)):
    return organization_service.list_audit_logs(db, ctx, paging, application_id)


# ------------------------------------------------------------------ custom roles (Pro)


class CustomRoleIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    description: str | None = Field(None, max_length=300)
    permissions: list[str] = Field(min_length=1, max_length=60)
    own_records: bool = False


class CustomRoleUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=60)
    description: str | None = Field(None, max_length=300)
    permissions: list[str] | None = Field(None, min_length=1, max_length=60)
    own_records: bool | None = None


@router.get("/{organization_id}/custom-roles")
def list_custom_roles(ctx: OrgCtx, db: DB):
    from app.services import custom_roles
    from app.services.billing import plans

    return {"items": custom_roles.list_roles(db, ctx), "catalog": custom_roles.catalog(),
            "available": plans.has_feature(db, ctx.organization_id, custom_roles.FEATURE)}


@router.post("/{organization_id}/custom-roles", status_code=status.HTTP_201_CREATED)
def create_custom_role(body: CustomRoleIn, ctx: OrgCtx, db: DB):
    from app.services import custom_roles

    r = custom_roles.create(db, ctx, name=body.name, description=body.description, permissions=body.permissions,
                            own_records=body.own_records)
    db.commit()
    return custom_roles.out(r)


@router.patch("/{organization_id}/custom-roles/{role_id}")
def update_custom_role(role_id: str, body: CustomRoleUpdate, ctx: OrgCtx, db: DB):
    from app.services import custom_roles

    r = custom_roles.update_role(db, ctx, role_id, body.model_dump(exclude_unset=True))
    db.commit()
    return custom_roles.out(r)


@router.delete("/{organization_id}/custom-roles/{role_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_custom_role(role_id: str, ctx: OrgCtx, db: DB):
    from app.services import custom_roles

    custom_roles.delete(db, ctx, role_id)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
