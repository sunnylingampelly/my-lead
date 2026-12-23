"""Tenant context resolution.

Every organization- or application-scoped request resolves a context here from the
authenticated user and the id in the URL. Ids from the client are never trusted on their own:
membership is always verified against the database, and records the user cannot access are
reported as 404 so their existence is not leaked.
"""
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import host_org
from app.core.errors import Forbidden, NotFound
from app.core.permissions import (
    MFA_GATED_PERMS,
    ORG_WIDE_ROLES,
    OWN_RECORDS_ROLES,
    ROLE_RANK,
    Perm,
    Role,
    permissions_for,
)
from app.models import Application, ApplicationMember, Organization, OrganizationMember, User

# An agency's paused client starts nothing that sends (services/agency/lifecycle.py); an archived one is read only.
LAUNCH_PERMS = frozenset({Perm.CAMPAIGNS_LAUNCH, Perm.WHATSAPP_LAUNCH, Perm.VOICE_LAUNCH, Perm.OUTREACH_LAUNCH})
ARCHIVED_KEEP = frozenset(p for p in Perm if p.value.endswith(".read")) | {Perm.AUDIENCE_EXPORT}
HOLD_MESSAGES = {
    "paused": ("This client is paused, so nothing can be sent or launched. An owner or admin can resume it on the "
               "Clients page.", "CLIENT_PAUSED"),
    "archived": ("This client is archived and read only. An owner or admin can restore it on the Clients page.",
                 "CLIENT_ARCHIVED"),
}


def held_permissions(perms: frozenset[Perm], hold: str | None) -> frozenset[Perm]:
    """What is left of `perms` in a paused or archived client workspace."""
    if hold == "archived":
        return perms & ARCHIVED_KEEP
    if hold == "paused":
        return perms - LAUNCH_PERMS
    return perms


@dataclass(frozen=True)
class OrgContext:
    user: User
    organization: Organization
    membership: OrganizationMember | None
    role: Role
    permissions: frozenset[Perm]
    # True when platform staff are viewing through a read-only support session.
    support: bool = False
    # The organization requires 2FA for owners/admins and this owner/admin has not set it up: org admin
    # permissions (MFA_GATED_PERMS) are withheld until they do.
    mfa_setup_required: bool = False

    @property
    def organization_id(self) -> str:
        return self.organization.id

    @property
    def is_org_wide(self) -> bool:
        return self.role in ORG_WIDE_ROLES

    def has(self, perm: Perm) -> bool:
        return perm in self.permissions

    def require(self, perm: Perm) -> None:
        if perm not in self.permissions:
            hold = getattr(self, "hold", None)
            if hold and held_permissions(frozenset({perm}), hold) != {perm}:
                message, code = HOLD_MESSAGES[hold]
                raise Forbidden(message, code=code, details={"required": perm.value})
            if self.mfa_setup_required and perm in MFA_GATED_PERMS:
                raise Forbidden("Your organization requires two-factor authentication for owners and admins. "
                                "Turn it on in Account → Security to continue.", code="MFA_SETUP_REQUIRED",
                                details={"required": perm.value})
            raise Forbidden("You do not have permission to perform this action", code="PERMISSION_DENIED",
                            details={"required": perm.value})


def mfa_gate(org: Organization, role: Role, user: User) -> bool:
    """True when this member must set up 2FA before using org admin permissions."""
    return bool(org.require_mfa_admins) and role in (Role.OWNER, Role.ADMIN) and not user.mfa_enabled


def effective_permissions(org: Organization, role: Role, user: User,
                          custom: frozenset[Perm] | None = None) -> frozenset[Perm]:
    perms = custom if custom is not None else permissions_for(role)
    return perms - MFA_GATED_PERMS if mfa_gate(org, role, user) else perms


def member_permissions(db: Session, membership: OrganizationMember, eff_role: Role) -> frozenset[Perm]:
    """What a member can do in an application where their effective role is `eff_role` (custom role aware)."""
    custom = custom_permissions(db, membership)
    return custom if custom is not None else permissions_for(eff_role)


def custom_permissions(db: Session, membership: OrganizationMember | None) -> frozenset[Perm] | None:
    """The member's custom role permissions (Pro), or None for a built-in role. A custom role of an organization
    that left Pro falls back to its base role (viewer, or sales rep for an own-records role)."""
    from app.core.permissions import CUSTOM_ROLE_BASE, GRANTABLE_PERMS
    from app.models.organization import CustomRole
    from app.services.billing import plans

    if membership is None or not membership.custom_role_id:
        return None
    cr = db.get(CustomRole, membership.custom_role_id)
    if cr is None or cr.organization_id != membership.organization_id or \
            not plans.has_feature(db, membership.organization_id, "custom_roles"):
        return None
    chosen = set()
    for p in cr.permissions or []:
        try:
            chosen.add(Perm(p))
        except ValueError:
            continue
    return frozenset((chosen & GRANTABLE_PERMS) | CUSTOM_ROLE_BASE)


@dataclass(frozen=True)
class AppContext(OrgContext):
    application: Application = None  # type: ignore[assignment]
    # "paused" or "archived" for an agency's client on hold (services/agency/lifecycle.py), else None.
    hold: str | None = None

    @property
    def application_id(self) -> str:
        return self.application.id


def _check_org_active(org: Organization) -> None:
    if org.status == "suspended":
        raise Forbidden("This organization is suspended. Contact support.", code="ORG_SUSPENDED")


def resolve_org_context(db: Session, user: User, organization_id: str) -> OrgContext:
    host_org.require_same(organization_id)  # an agency's own address serves only that agency
    row = db.execute(
        select(Organization, OrganizationMember)
        .join(OrganizationMember, OrganizationMember.organization_id == Organization.id)
        .where(
            Organization.id == organization_id,
            Organization.deleted_at.is_(None),
            OrganizationMember.user_id == user.id,
        )
    ).first()
    if row is None:
        support = _support_context(db, user, organization_id)
        if support is not None:
            return support
        raise NotFound("Organization not found")
    org, membership = row
    _check_org_active(org)
    role = Role(membership.role_key)
    return OrgContext(user=user, organization=org, membership=membership, role=role,
                      permissions=effective_permissions(org, role, user, custom_permissions(db, membership)),
                      mfa_setup_required=mfa_gate(org, role, user))


def effective_app_role(org_role: Role, app_member: ApplicationMember | None) -> Role | None:
    """Org-wide roles always apply. Others need an app membership; an app-level role may only
    narrow, never widen, the organization role."""
    if org_role in ORG_WIDE_ROLES:
        return org_role
    if app_member is None:
        return None
    if org_role in OWN_RECORDS_ROLES:
        return org_role  # an app-level role never lifts "own records only" (a lower rank would see every record)
    if app_member.role_key:
        app_role = Role(app_member.role_key)
        return app_role if ROLE_RANK[app_role] <= ROLE_RANK[org_role] else org_role
    return org_role


def resolve_app_context(db: Session, user: User, application_id: str) -> AppContext:
    row = db.execute(
        select(Application, Organization, OrganizationMember)
        .join(Organization, Organization.id == Application.organization_id)
        .join(OrganizationMember, OrganizationMember.organization_id == Organization.id)
        .where(
            Application.id == application_id,
            Application.deleted_at.is_(None),
            Organization.deleted_at.is_(None),
            OrganizationMember.user_id == user.id,
        )
    ).first()
    if row is None:
        app = db.scalar(select(Application).where(Application.id == application_id, Application.deleted_at.is_(None)))
        host_org.require_same(app.organization_id if app is not None else None)
        support = _support_context(db, user, app.organization_id) if app is not None else None
        if support is not None:
            return AppContext(user=support.user, organization=support.organization, membership=None, role=support.role,
                              permissions=support.permissions, support=True, application=app)
        raise NotFound("Application not found")
    app, org, membership = row
    host_org.require_same(org.id)
    _check_org_active(org)
    org_role = Role(membership.role_key)
    app_member = None
    if org_role not in ORG_WIDE_ROLES:
        app_member = db.scalar(
            select(ApplicationMember).where(
                ApplicationMember.application_id == app.id, ApplicationMember.user_id == user.id
            )
        )
    role = effective_app_role(org_role, app_member)
    if role is None:
        raise NotFound("Application not found")
    custom = custom_permissions(db, membership)
    if custom is not None:
        role = org_role  # a custom role applies in every application the member can open (no per-app override)
    hold = app.client_status if app.client_status in HOLD_MESSAGES else None
    return AppContext(user=user, organization=org, membership=membership, role=role,
                      permissions=held_permissions(effective_permissions(org, role, user, custom), hold),
                      application=app, mfa_setup_required=mfa_gate(org, role, user), hold=hold)


def active_support_grant(db: Session, user: User, organization_id: str):
    from app.models.support import SupportGrant
    from app.utils.time import utcnow

    if user.platform_role not in ("super_admin", "support"):
        return None
    return db.scalar(select(SupportGrant).where(
        SupportGrant.user_id == user.id, SupportGrant.organization_id == organization_id,
        SupportGrant.ended_at.is_(None), SupportGrant.expires_at > utcnow()).order_by(SupportGrant.expires_at.desc()))


def _support_context(db: Session, user: User, organization_id: str) -> OrgContext | None:
    """Platform staff with an open support session get read-only access; everyone else gets 404."""
    if active_support_grant(db, user, organization_id) is None:
        return None
    org = db.scalar(select(Organization).where(Organization.id == organization_id, Organization.deleted_at.is_(None)))
    if org is None:
        return None
    return OrgContext(user=user, organization=org, membership=None, role=Role.PLATFORM_SUPPORT,
                      permissions=permissions_for(Role.PLATFORM_SUPPORT), support=True)
