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

# The permission picker: one group per module (in sidebar order). Each permission has a short label, the full
# description as a tooltip, and `covers`: the screens it opens, for the "what this role can open" summary.
GROUPS: list[tuple[str, tuple[tuple[Perm, str, list[str]], ...]]] = [
    ("Contacts", ((Perm.AUDIENCE_READ, "View", ["Contacts", "Lists", "Segments"]),
                  (Perm.AUDIENCE_WRITE, "Create, import and edit", ["Imports"]),
                  (Perm.AUDIENCE_EXPORT, "Export", ["Contact exports"]))),
    ("Sales pipeline", ((Perm.CRM_READ, "View", ["Deals", "Leads", "Companies", "Tasks", "Sales reports"]),
                        (Perm.CRM_WRITE, "Create and edit", ["Saved views"]),
                        (Perm.CRM_MANAGE, "Manage pipeline settings",
                         ["Pipeline settings", "Assignment rules", "Lead scoring", "Quote settings"]))),
    ("Quotes and payments", ((Perm.QUOTES_READ, "View", ["Quotes & payment links"]),
                             (Perm.QUOTES_WRITE, "Create, send and confirm payments", []))),
    ("Prospect finder", ((Perm.PROSPECTS_READ, "View", ["Prospect finder"]),
                         (Perm.PROSPECTS_WRITE, "Find prospects and add them", []))),
    ("Cold outreach", ((Perm.OUTREACH_READ, "View", ["Cold outreach"]),
                       (Perm.OUTREACH_WRITE, "Create and edit sequences", []),
                       (Perm.OUTREACH_LAUNCH, "Start, pause and stop", []))),
    ("Lead forms", ((Perm.FORMS_READ, "View", ["Lead forms"]),
                    (Perm.FORMS_WRITE, "Create, publish and manage submissions", []))),
    ("Lead sources", ((Perm.LEAD_SOURCES_READ, "View", ["Lead sources", "Facebook & Instagram lead ads"]),
                      (Perm.LEAD_SOURCES_WRITE, "Connect and manage", []))),
    ("Bookings and meetings", ((Perm.BOOKINGS_READ, "View", ["Booking pages", "Bookings", "Lead Orbit Meet"]),
                               (Perm.BOOKINGS_WRITE, "Create pages and manage bookings", []))),
    ("Email campaigns", ((Perm.CAMPAIGNS_READ, "View", ["Email campaigns", "Email templates"]),
                         (Perm.CAMPAIGNS_WRITE, "Create and edit", []),
                         (Perm.CAMPAIGNS_LAUNCH, "Send and schedule", []))),
    ("WhatsApp", ((Perm.WHATSAPP_READ, "View", ["WhatsApp inbox", "WhatsApp templates", "WhatsApp broadcasts"]),
                  (Perm.WHATSAPP_REPLY, "Reply and send 1:1 messages", []),
                  (Perm.WHATSAPP_WRITE, "Create templates and broadcasts", []),
                  (Perm.WHATSAPP_LAUNCH, "Send broadcasts", []))),
    ("AI calls", ((Perm.VOICE_READ, "View", ["AI call agents", "AI call campaigns", "AI receptionist"]),
                  (Perm.VOICE_WRITE, "Create and edit", []),
                  (Perm.VOICE_LAUNCH, "Start and schedule campaigns", []))),
    ("Website chat and email inbox", ((Perm.CHAT_READ, "View", ["Website chat", "Email inbox", "Chat analytics"]),
                                      (Perm.CHAT_REPLY, "Reply to customers", []),
                                      (Perm.CHAT_WRITE, "Build chatbots", ["Chatbots", "Chat widget"]))),
    ("Messenger and Instagram", ((Perm.SOCIAL_READ, "View", ["Messenger & Instagram"]),
                                 (Perm.SOCIAL_REPLY, "Reply to customers", []))),
    ("Automation", ((Perm.AUTOMATION_READ, "View", ["Workflows", "WhatsApp journeys"]),
                    (Perm.AUTOMATION_WRITE, "Create, edit and turn on", []))),
    ("AI Team", ((Perm.AI_USE, "Use the AI Assistant", ["AI Assistant"]),
                 (Perm.AI_MANAGE, "Manage AI agents", ["AI agents", "Slack"]))),
    ("Reports and settings", ((Perm.ANALYTICS_READ, "View analytics", ["Analytics"]),
                              (Perm.SETTINGS_READ, "View settings", ["Application settings"]),
                              (Perm.SETTINGS_WRITE, "Edit settings and connect channels",
                               ["WhatsApp setup", "Messenger & Instagram setup", "Mailboxes", "Google Sheets",
                                "Zapier & Make", "API keys & webhooks"]),
                              (Perm.AUDIT_READ, "View the audit log", ["Audit log"]),
                              (Perm.BILLING_READ, "View wallet and usage", ["Wallet & usage"]),
                              (Perm.MEMBERS_READ, "See the team", ["Team list"]))),
]

# Doing something includes seeing it (and a few permissions need another to be usable: quotes live on deals).
IMPLIES: dict[Perm, tuple[Perm, ...]] = {
    Perm.AUDIENCE_WRITE: (Perm.AUDIENCE_READ,), Perm.AUDIENCE_EXPORT: (Perm.AUDIENCE_READ,),
    Perm.CRM_WRITE: (Perm.CRM_READ,), Perm.CRM_MANAGE: (Perm.CRM_READ,),
    Perm.QUOTES_READ: (Perm.CRM_READ,), Perm.QUOTES_WRITE: (Perm.QUOTES_READ,),
    Perm.PROSPECTS_WRITE: (Perm.PROSPECTS_READ,),
    Perm.OUTREACH_WRITE: (Perm.OUTREACH_READ,), Perm.OUTREACH_LAUNCH: (Perm.OUTREACH_WRITE,),
    Perm.FORMS_WRITE: (Perm.FORMS_READ,), Perm.LEAD_SOURCES_WRITE: (Perm.LEAD_SOURCES_READ,),
    Perm.BOOKINGS_WRITE: (Perm.BOOKINGS_READ,),
    Perm.CAMPAIGNS_WRITE: (Perm.CAMPAIGNS_READ,), Perm.CAMPAIGNS_LAUNCH: (Perm.CAMPAIGNS_READ,),
    Perm.WHATSAPP_REPLY: (Perm.WHATSAPP_READ,), Perm.WHATSAPP_WRITE: (Perm.WHATSAPP_READ,),
    Perm.WHATSAPP_LAUNCH: (Perm.WHATSAPP_READ,),
    Perm.VOICE_WRITE: (Perm.VOICE_READ,), Perm.VOICE_LAUNCH: (Perm.VOICE_READ,),
    Perm.CHAT_WRITE: (Perm.CHAT_READ,), Perm.CHAT_REPLY: (Perm.CHAT_READ,),
    Perm.SOCIAL_REPLY: (Perm.SOCIAL_READ,),
    Perm.AUTOMATION_WRITE: (Perm.AUTOMATION_READ,), Perm.SETTINGS_WRITE: (Perm.SETTINGS_READ,),
}


def with_implied(perms) -> set[Perm]:
    out, todo = set(perms), list(perms)
    while todo:
        for q in IMPLIES.get(todo.pop(), ()):
            if q not in out:
                out.add(q)
                todo.append(q)
    return out


def catalog() -> list[dict]:
    return [{"group": g, "permissions": [
        {"key": p.value, "label": label, "description": PERMISSION_DESCRIPTIONS[p], "covers": covers,
         "implies": sorted(q.value for q in with_implied({p}) - {p})}
        for p, label, covers in perms if p in GRANTABLE_PERMS]} for g, perms in GROUPS]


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
    out = with_implied(out)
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
