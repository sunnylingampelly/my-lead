"""Custom roles (Pro): an organization defines roles from the application permissions it wants to give
(GRANTABLE_PERMS), optionally limited to the member's own records like sales reps, and gives them to members.

A member with a custom role keeps a built-in base role in `role_key` (viewer, or sales_rep for an own-records role):
it decides application access (they need application memberships like any non-admin) and record visibility, while
the custom role's permissions replace the base role's (services/tenancy.py). Only owners and admins manage custom
roles. Deleting one puts its members back on their base role. When the organization leaves Pro, members fall back
to their base role until it returns."""
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core.errors import Conflict, Forbidden, NotFound, ValidationFailed
from app.core.permissions import (
    CUSTOM_ROLE_BASE,
    GRANTABLE_PERMS,
    PERMISSION_DESCRIPTIONS,
    Perm,
    Role,
)
from app.models import OrganizationMember
from app.models.organization import CustomRole
from app.services import audit_service
from app.services.billing import plans

MAX_ROLES = 30
FEATURE = "custom_roles"

# How the permission picker groups them (in sidebar order), with the modules each permission opens. Keep this in
# step with the modules: a new module that checks an existing permission is listed under it here.
_GET_LEADS = ["Lead forms", "Lead sources", "Facebook & Instagram lead ads", "Booking pages", "Lead Orbit Meet"]
_SALES = ["Deals", "Leads", "Companies", "Tasks", "Saved views", "Quotes & payment links", "Sales reports",
          "Prospect finder", "Cold outreach"]
_SENDING = ["Email campaigns", "WhatsApp templates & broadcasts", "AI calls", "AI receptionist"]
_INBOX = ["Website chat", "WhatsApp inbox", "Messenger & Instagram"]
GROUPS: list[tuple[str, tuple[tuple[Perm, list[str]], ...]]] = [
    ("Contacts", ((Perm.AUDIENCE_READ, ["Contacts", "Lists", "Segments"]),
                  (Perm.AUDIENCE_WRITE, ["Contacts", "Lists", "Segments", "Imports"]),
                  (Perm.AUDIENCE_EXPORT, ["Contact exports"]))),
    ("Sales pipeline", ((Perm.CRM_READ, _SALES), (Perm.CRM_WRITE, _SALES),
                        (Perm.CRM_MANAGE, ["Pipeline settings", "Assignment rules", "Lead scoring", "Quote settings"]))),
    ("Get leads and appointments", ((Perm.FORMS_READ, _GET_LEADS), (Perm.FORMS_WRITE, _GET_LEADS))),
    ("Campaigns and calls", ((Perm.CAMPAIGNS_READ, _SENDING), (Perm.CAMPAIGNS_WRITE, _SENDING),
                             (Perm.CAMPAIGNS_LAUNCH, ["Email campaigns", "WhatsApp broadcasts", "AI call campaigns"]))),
    ("Inbox and chat", ((Perm.CHAT_READ, [*_INBOX, "Chatbots"]), (Perm.CHAT_REPLY, _INBOX),
                        (Perm.CHAT_WRITE, ["Chatbots", "Chat widget"]))),
    ("Automation", ((Perm.AUTOMATION_READ, ["Workflows", "WhatsApp journeys"]),
                    (Perm.AUTOMATION_WRITE, ["Workflows", "WhatsApp journeys"]))),
    ("AI Team", ((Perm.AI_USE, ["AI Assistant"]), (Perm.AI_MANAGE, ["AI agents", "Slack"]))),
    ("Reports and settings", ((Perm.ANALYTICS_READ, ["Analytics"]), (Perm.SETTINGS_READ, ["Application settings"]),
                              (Perm.SETTINGS_WRITE, ["Application settings", "WhatsApp setup",
                                                     "Messenger & Instagram setup", "Mailboxes",
                                                     "Google Sheets", "Zapier & Make", "API keys & webhooks"]),
                              (Perm.AUDIT_READ, ["Audit log"]), (Perm.BILLING_READ, ["Wallet & usage"]),
                              (Perm.MEMBERS_READ, ["Team list"]))),
]


# Short picker labels: the group says the area and `covers` lists the modules (the full wording stays in
# PERMISSION_DESCRIPTIONS, shown as the tooltip).
SHORT_LABELS = {
    Perm.AUDIENCE_READ: "View", Perm.AUDIENCE_WRITE: "Create, import and edit", Perm.AUDIENCE_EXPORT: "Export",
    Perm.CRM_READ: "View", Perm.CRM_WRITE: "Create and edit, send quotes, run outreach",
    Perm.CRM_MANAGE: "Manage pipeline settings",
    Perm.FORMS_READ: "View", Perm.FORMS_WRITE: "Create, publish and connect",
    Perm.CAMPAIGNS_READ: "View", Perm.CAMPAIGNS_WRITE: "Create and edit", Perm.CAMPAIGNS_LAUNCH: "Send and schedule",
    Perm.CHAT_READ: "View conversations", Perm.CHAT_REPLY: "Reply to customers", Perm.CHAT_WRITE: "Build chatbots",
    Perm.AUTOMATION_READ: "View", Perm.AUTOMATION_WRITE: "Create, edit and turn on",
    Perm.AI_USE: "Use the AI Assistant", Perm.AI_MANAGE: "Manage AI agents",
    Perm.ANALYTICS_READ: "View analytics", Perm.SETTINGS_READ: "View settings",
    Perm.SETTINGS_WRITE: "Edit settings and connect channels", Perm.AUDIT_READ: "View the audit log",
    Perm.BILLING_READ: "View wallet and usage", Perm.MEMBERS_READ: "See the team",
}


def catalog() -> list[dict]:
    return [{"group": g, "permissions": [
        {"key": p.value, "label": SHORT_LABELS.get(p, PERMISSION_DESCRIPTIONS[p]),
         "description": PERMISSION_DESCRIPTIONS[p], "covers": covers}
        for p, covers in perms if p in GRANTABLE_PERMS]} for g, perms in GROUPS]


def _manage(ctx) -> None:
    ctx.require(Perm.MEMBERS_UPDATE)
    if ctx.role not in (Role.OWNER, Role.ADMIN):
        raise Forbidden("Only owners and admins manage roles", code="PERMISSION_DENIED")


def _clean(perms: list[str]) -> list[str]:
    out = set()
    for p in perms or []:
        try:
            perm = Perm(p)
        except ValueError as exc:
            raise ValidationFailed(f"Unknown permission: {p}", code="INVALID_PERMISSION") from exc
        if perm not in GRANTABLE_PERMS and perm not in CUSTOM_ROLE_BASE:
            raise ValidationFailed(f"A custom role can't include “{PERMISSION_DESCRIPTIONS[perm]}”",
                                   code="INVALID_PERMISSION")
        out.add(perm)
    # Writing implies reading what you write.
    for write, read in ((Perm.AUDIENCE_WRITE, Perm.AUDIENCE_READ), (Perm.CRM_WRITE, Perm.CRM_READ),
                        (Perm.CRM_MANAGE, Perm.CRM_READ), (Perm.CAMPAIGNS_WRITE, Perm.CAMPAIGNS_READ),
                        (Perm.CAMPAIGNS_LAUNCH, Perm.CAMPAIGNS_READ), (Perm.FORMS_WRITE, Perm.FORMS_READ),
                        (Perm.CHAT_WRITE, Perm.CHAT_READ), (Perm.CHAT_REPLY, Perm.CHAT_READ),
                        (Perm.AUTOMATION_WRITE, Perm.AUTOMATION_READ), (Perm.SETTINGS_WRITE, Perm.SETTINGS_READ),
                        (Perm.AUDIENCE_EXPORT, Perm.AUDIENCE_READ)):
        if write in out:
            out.add(read)
    out -= CUSTOM_ROLE_BASE
    if not out:
        raise ValidationFailed("Choose at least one permission", code="PERMISSIONS_REQUIRED")
    return sorted(p.value for p in out)


def _counts(db: Session, organization_id: str) -> dict[str, int]:
    return dict(db.execute(select(OrganizationMember.custom_role_id, func.count()).where(
        OrganizationMember.organization_id == organization_id, OrganizationMember.custom_role_id.is_not(None))
        .group_by(OrganizationMember.custom_role_id)).all())


def out(r: CustomRole, members: int = 0) -> dict:
    return {"id": r.id, "name": r.name, "description": r.description, "permissions": list(r.permissions or []),
            "own_records": r.own_records, "members": members, "created_at": r.created_at, "updated_at": r.updated_at}


def list_roles(db: Session, ctx) -> list[dict]:
    ctx.require(Perm.MEMBERS_READ)
    counts = _counts(db, ctx.organization_id)
    rows = db.scalars(select(CustomRole).where(CustomRole.organization_id == ctx.organization_id)
                      .order_by(CustomRole.name))
    return [out(r, counts.get(r.id, 0)) for r in rows]


def get(db: Session, ctx, role_id: str) -> CustomRole:
    r = db.get(CustomRole, role_id) if role_id else None
    if r is None or r.organization_id != ctx.organization_id:
        raise NotFound("Role not found")
    return r


def _name_free(db: Session, ctx, name: str, exclude: str | None = None) -> str:
    name = (name or "").strip()[:60]
    if not name:
        raise ValidationFailed("Give the role a name", code="NAME_REQUIRED", details={"field": "name"})
    q = select(CustomRole.id).where(CustomRole.organization_id == ctx.organization_id,
                                    func.lower(CustomRole.name) == name.lower())
    if exclude:
        q = q.where(CustomRole.id != exclude)
    from app.core.permissions import ROLE_LABELS

    if db.scalar(q) or name.lower() in {v.lower() for v in ROLE_LABELS.values()}:
        raise Conflict("A role with that name already exists", code="NAME_TAKEN")
    return name


def create(db: Session, ctx, *, name: str, description: str | None, permissions: list[str],
           own_records: bool) -> CustomRole:
    _manage(ctx)
    plans.require_feature(db, ctx.organization_id, FEATURE)
    n = db.scalar(select(func.count(CustomRole.id)).where(CustomRole.organization_id == ctx.organization_id)) or 0
    if n >= MAX_ROLES:
        raise ValidationFailed(f"An organization can have up to {MAX_ROLES} custom roles", code="TOO_MANY_ROLES")
    r = CustomRole(organization_id=ctx.organization_id, name=_name_free(db, ctx, name),
                   description=(description or "").strip()[:300] or None, permissions=_clean(permissions),
                   own_records=bool(own_records), created_by_id=ctx.user.id)
    db.add(r)
    db.flush()
    audit_service.record(db, "custom_role.created", actor_user_id=ctx.user.id, organization_id=ctx.organization_id,
                         target_type="custom_role", target_id=r.id, summary=f"Created role {r.name}",
                         meta={"permissions": r.permissions, "own_records": r.own_records})
    return r


def update_role(db: Session, ctx, role_id: str, data: dict) -> CustomRole:
    _manage(ctx)
    plans.require_feature(db, ctx.organization_id, FEATURE)
    r = get(db, ctx, role_id)
    if data.get("name") is not None:
        r.name = _name_free(db, ctx, data["name"], exclude=r.id)
    if "description" in data:
        r.description = (data["description"] or "").strip()[:300] or None
    if data.get("permissions") is not None:
        r.permissions = _clean(data["permissions"])
    if data.get("own_records") is not None and data["own_records"] != r.own_records:
        r.own_records = bool(data["own_records"])
        db.execute(update(OrganizationMember).where(OrganizationMember.custom_role_id == r.id)
                   .values(role_key=base_role(r).value))
    audit_service.record(db, "custom_role.updated", actor_user_id=ctx.user.id, organization_id=ctx.organization_id,
                         target_type="custom_role", target_id=r.id, summary=f"Updated role {r.name}",
                         meta={"permissions": r.permissions, "own_records": r.own_records})
    return r


def delete(db: Session, ctx, role_id: str) -> int:
    """Members with the role go back to its base role (viewer or sales rep). Returns how many."""
    _manage(ctx)
    r = get(db, ctx, role_id)
    moved = db.execute(update(OrganizationMember).where(OrganizationMember.custom_role_id == r.id)
                       .values(custom_role_id=None)).rowcount
    audit_service.record(db, "custom_role.deleted", actor_user_id=ctx.user.id, organization_id=ctx.organization_id,
                         target_type="custom_role", target_id=r.id, summary=f"Deleted role {r.name}",
                         meta={"members_moved": moved})
    db.delete(r)
    return moved


def base_role(r: CustomRole) -> Role:
    return Role.SALES_REP if r.own_records else Role.VIEWER
