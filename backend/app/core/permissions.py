"""Role-based access control.

Roles are organization-scoped. Owners and admins implicitly access every application in their
organization. Every other role needs an explicit application membership. The mapping below is
the source of truth for enforcement and is mirrored into the roles, permissions and
role_permissions tables by migrations so the admin panel and UI can display it.
"""
from enum import StrEnum


class Role(StrEnum):
    OWNER = "owner"
    ADMIN = "admin"
    APPLICATION_MANAGER = "application_manager"
    CAMPAIGN_MANAGER = "campaign_manager"
    ANALYST = "analyst"
    VIEWER = "viewer"
    # Works only the leads, deals, tasks and chats they own or are assigned (record-level visibility).
    SALES_REP = "sales_rep"
    # Agencies (Agency plan): the business owner of a client workspace. Works their own business's leads, inbox,
    # bookings and reports; never settings, campaigns, members or billing, and never another client.
    CLIENT = "client"
    # Internal: platform staff with a time-limited, read-only support session. Never assignable to members.
    PLATFORM_SUPPORT = "platform_support"


ROLE_LABELS = {
    Role.OWNER: "Organization Owner",
    Role.ADMIN: "Organization Admin",
    Role.APPLICATION_MANAGER: "Application Manager",
    Role.CAMPAIGN_MANAGER: "Campaign Manager",
    Role.ANALYST: "Analyst",
    Role.VIEWER: "Viewer",
    Role.SALES_REP: "Sales rep",
    Role.CLIENT: "Client",
    Role.PLATFORM_SUPPORT: "Platform support (read-only)",
}

ROLE_DESCRIPTIONS = {
    Role.OWNER: "Full control including billing and deleting the organization.",
    Role.ADMIN: "Manages members, applications and settings across the organization.",
    Role.APPLICATION_MANAGER: "Creates applications and manages the applications they belong to.",
    Role.CAMPAIGN_MANAGER: "Manages contacts, forms, bookings, the inbox and automation, and runs email, WhatsApp and "
                           "AI call campaigns in assigned applications.",
    Role.ANALYST: "Read-only access to contacts, the sales pipeline, campaigns, the inbox and analytics.",
    Role.VIEWER: "Read-only access to assigned applications.",
    Role.SALES_REP: "Works only the contacts, deals, tasks, quotes and conversations (chat, WhatsApp, Messenger, "
                    "Instagram) they own or are assigned. No exports, imports, campaigns or settings.",
    Role.CLIENT: "For agencies: the business owner of a client workspace. Sees and works their own leads, contacts, "
                 "deals, inbox, bookings and reports, and can download their own form and report CSVs. No contact "
                 "exports, settings, campaigns, automation, members or billing.",
    Role.PLATFORM_SUPPORT: "Temporary read-only access for platform support staff.",
}

# Higher number means more privilege. Used to stop people granting roles above their own.
ROLE_RANK = {
    Role.PLATFORM_SUPPORT: 0,
    Role.VIEWER: 10,
    Role.CLIENT: 15,
    Role.ANALYST: 20,
    Role.SALES_REP: 25,
    Role.CAMPAIGN_MANAGER: 30,
    Role.APPLICATION_MANAGER: 40,
    Role.ADMIN: 50,
    Role.OWNER: 60,
}

ORG_WIDE_ROLES = frozenset({Role.OWNER, Role.ADMIN, Role.PLATFORM_SUPPORT})
# Roles that only see the CRM records they own or are assigned (enforced by app.services.visibility).
OWN_RECORDS_ROLES = frozenset({Role.SALES_REP})
ASSIGNABLE_ROLES = tuple(r for r in Role if r != Role.PLATFORM_SUPPORT)
# Platform-level roles, separate from organization roles.
PLATFORM_ROLES = ("super_admin", "support")


class Perm(StrEnum):
    ORG_READ = "org.read"
    ORG_UPDATE = "org.update"
    ORG_DELETE = "org.delete"
    MEMBERS_READ = "members.read"
    MEMBERS_INVITE = "members.invite"
    MEMBERS_UPDATE = "members.update"
    MEMBERS_REMOVE = "members.remove"
    APPS_CREATE = "apps.create"
    APP_READ = "app.read"
    APP_UPDATE = "app.update"
    APP_DELETE = "app.delete"
    APP_MEMBERS_MANAGE = "app.members.manage"
    AUDIENCE_READ = "audience.read"
    AUDIENCE_WRITE = "audience.write"
    AUDIENCE_EXPORT = "audience.export"
    CAMPAIGNS_READ = "campaigns.read"
    CAMPAIGNS_WRITE = "campaigns.write"
    CAMPAIGNS_LAUNCH = "campaigns.launch"
    AUTOMATION_READ = "automation.read"
    AUTOMATION_WRITE = "automation.write"
    ANALYTICS_READ = "analytics.read"
    SETTINGS_READ = "settings.read"
    SETTINGS_WRITE = "settings.write"
    BILLING_READ = "billing.read"
    BILLING_MANAGE = "billing.manage"
    AUDIT_READ = "audit.read"
    CRM_READ = "crm.read"
    CRM_WRITE = "crm.write"
    CRM_MANAGE = "crm.manage"
    CHAT_READ = "chat.read"
    CHAT_WRITE = "chat.write"
    CHAT_REPLY = "chat.reply"
    FORMS_READ = "forms.read"
    FORMS_WRITE = "forms.write"
    PRIVACY_MANAGE = "privacy.manage"
    AI_USE = "ai.use"
    AI_MANAGE = "ai.manage"
    # Per-module permissions (split from the shared ones above; see MODULE_SPLIT).
    WHATSAPP_READ = "whatsapp.read"
    WHATSAPP_REPLY = "whatsapp.reply"
    WHATSAPP_WRITE = "whatsapp.write"
    WHATSAPP_LAUNCH = "whatsapp.launch"
    SOCIAL_READ = "social.read"
    SOCIAL_REPLY = "social.reply"
    VOICE_READ = "voice.read"
    VOICE_WRITE = "voice.write"
    VOICE_LAUNCH = "voice.launch"
    BOOKINGS_READ = "bookings.read"
    BOOKINGS_WRITE = "bookings.write"
    LEAD_SOURCES_READ = "lead_sources.read"
    LEAD_SOURCES_WRITE = "lead_sources.write"
    QUOTES_READ = "quotes.read"
    QUOTES_WRITE = "quotes.write"
    PROSPECTS_READ = "prospects.read"
    PROSPECTS_WRITE = "prospects.write"
    OUTREACH_READ = "outreach.read"
    OUTREACH_WRITE = "outreach.write"
    OUTREACH_LAUNCH = "outreach.launch"
    # Agencies (Agency plan).
    AGENCY_READ = "agency.read"
    AGENCY_MANAGE = "agency.manage"


PERMISSION_DESCRIPTIONS = {
    Perm.ORG_READ: "View organization",
    Perm.ORG_UPDATE: "Edit organization details",
    Perm.ORG_DELETE: "Delete organization",
    Perm.MEMBERS_READ: "View team members",
    Perm.MEMBERS_INVITE: "Invite team members",
    Perm.MEMBERS_UPDATE: "Change member roles and application access",
    Perm.MEMBERS_REMOVE: "Remove team members",
    Perm.APPS_CREATE: "Create applications",
    Perm.APP_READ: "View application",
    Perm.APP_UPDATE: "Edit application",
    Perm.APP_DELETE: "Delete application",
    Perm.APP_MEMBERS_MANAGE: "Manage application access",
    Perm.AUDIENCE_READ: "View contacts, lists and segments",
    Perm.AUDIENCE_WRITE: "Create, import and edit contacts, lists and segments",
    Perm.AUDIENCE_EXPORT: "Export contact data",
    Perm.CAMPAIGNS_READ: "View email campaigns, templates and reports",
    Perm.CAMPAIGNS_WRITE: "Create and edit email campaigns and templates",
    Perm.CAMPAIGNS_LAUNCH: "Send, schedule, pause and cancel email campaigns",
    Perm.AUTOMATION_READ: "View workflows and WhatsApp journeys",
    Perm.AUTOMATION_WRITE: "Create, edit and turn on workflows and WhatsApp journeys",
    Perm.ANALYTICS_READ: "View analytics and reports",
    Perm.SETTINGS_READ: "View application settings",
    Perm.SETTINGS_WRITE: "Edit application settings and connect channels and integrations (WhatsApp, Facebook Pages, "
                         "mailboxes, Google Sheets, Zapier, Make, API keys)",
    Perm.BILLING_READ: "View wallet and usage",
    Perm.BILLING_MANAGE: "Purchase credits and manage billing",
    Perm.AUDIT_READ: "View audit logs",
    Perm.CRM_READ: "View deals, leads, companies, tasks, notes and sales reports",
    Perm.CRM_WRITE: "Create and edit deals, leads, companies, tasks and notes",
    Perm.CRM_MANAGE: "Manage pipelines, assignment rules, lead scoring and CRM settings",
    Perm.CHAT_READ: "View website chats, the email inbox, chatbots and chat analytics",
    Perm.CHAT_WRITE: "Create, train and publish website chatbots",
    Perm.CHAT_REPLY: "Reply to website chats and inbox emails",
    Perm.FORMS_READ: "View lead forms, their submissions and analytics",
    Perm.FORMS_WRITE: "Create, edit and publish lead forms and manage submissions",
    Perm.PRIVACY_MANAGE: "Handle data-subject requests: download all of a contact's data and erase contacts",
    Perm.AI_USE: "Use the AI Assistant (it can only do what the person's own role allows, after confirmation)",
    Perm.AI_MANAGE: "Create and manage AI agents, approve their actions and connect Slack",
    Perm.WHATSAPP_READ: "View WhatsApp conversations, templates and broadcasts",
    Perm.WHATSAPP_REPLY: "Reply in the WhatsApp inbox and send 1:1 template messages",
    Perm.WHATSAPP_WRITE: "Create WhatsApp templates and broadcasts",
    Perm.WHATSAPP_LAUNCH: "Send and schedule WhatsApp broadcasts",
    Perm.SOCIAL_READ: "View Messenger and Instagram conversations",
    Perm.SOCIAL_REPLY: "Reply to Messenger and Instagram messages",
    Perm.VOICE_READ: "View AI call agents, call campaigns, calls and AI receptionists",
    Perm.VOICE_WRITE: "Create and edit AI call agents, call campaigns and AI receptionists",
    Perm.VOICE_LAUNCH: "Start, schedule, pause and cancel AI call campaigns",
    Perm.BOOKINGS_READ: "View booking pages, bookings and Lead Orbit Meet meetings",
    Perm.BOOKINGS_WRITE: "Create booking pages and meetings and manage bookings",
    Perm.LEAD_SOURCES_READ: "View lead sources (Facebook and Instagram lead ads, IndiaMART and others)",
    Perm.LEAD_SOURCES_WRITE: "Connect and manage lead sources",
    Perm.QUOTES_READ: "View quotes and payment links",
    Perm.QUOTES_WRITE: "Create and send quotes and payment links, and confirm payments",
    Perm.PROSPECTS_READ: "View Prospect finder searches and prospects",
    Perm.PROSPECTS_WRITE: "Find prospects and add them to contacts",
    Perm.OUTREACH_READ: "View cold outreach sequences and their results",
    Perm.OUTREACH_WRITE: "Create and edit cold outreach sequences",
    Perm.OUTREACH_LAUNCH: "Start, pause and stop cold outreach sequences",
    Perm.AGENCY_READ: "View the agency's Clients dashboard (only the clients the person can open)",
    Perm.AGENCY_MANAGE: "Add clients and set client budgets",
}

# Organization-administration permissions that are withheld from owners and admins who have not set up
# two-factor authentication while their organization requires it.
MFA_GATED_PERMS = frozenset({
    Perm.ORG_UPDATE, Perm.ORG_DELETE, Perm.MEMBERS_INVITE, Perm.MEMBERS_UPDATE, Perm.MEMBERS_REMOVE,
    Perm.APP_DELETE, Perm.BILLING_MANAGE, Perm.PRIVACY_MANAGE,
})

_ALL = set(Perm)
_APP_WORK = {
    Perm.APP_READ, Perm.AUDIENCE_READ, Perm.AUDIENCE_WRITE, Perm.CAMPAIGNS_READ, Perm.CAMPAIGNS_WRITE,
    Perm.CAMPAIGNS_LAUNCH, Perm.AUTOMATION_READ, Perm.AUTOMATION_WRITE, Perm.ANALYTICS_READ, Perm.SETTINGS_READ,
    Perm.CRM_READ, Perm.CRM_WRITE,
    Perm.CHAT_READ, Perm.CHAT_WRITE, Perm.CHAT_REPLY,
    Perm.FORMS_READ, Perm.FORMS_WRITE,
    Perm.AI_USE, Perm.AI_MANAGE,
}

ROLE_PERMISSIONS: dict[Role, frozenset[Perm]] = {
    Role.OWNER: frozenset(_ALL),
    Role.ADMIN: frozenset(_ALL - {Perm.ORG_DELETE}),
    Role.APPLICATION_MANAGER: frozenset(
        _APP_WORK
        | {Perm.ORG_READ, Perm.MEMBERS_READ, Perm.APPS_CREATE, Perm.APP_UPDATE, Perm.APP_MEMBERS_MANAGE,
           Perm.SETTINGS_WRITE, Perm.BILLING_READ, Perm.AUDIT_READ, Perm.AUDIENCE_EXPORT, Perm.CRM_MANAGE,
           Perm.AGENCY_READ}
    ),
    Role.CAMPAIGN_MANAGER: frozenset(_APP_WORK | {Perm.ORG_READ, Perm.MEMBERS_READ, Perm.AUDIENCE_EXPORT}),
    Role.ANALYST: frozenset(
        {Perm.ORG_READ, Perm.MEMBERS_READ, Perm.APP_READ, Perm.AUDIENCE_READ, Perm.CAMPAIGNS_READ,
         Perm.AUTOMATION_READ, Perm.ANALYTICS_READ, Perm.SETTINGS_READ, Perm.BILLING_READ, Perm.CRM_READ,
         Perm.CHAT_READ, Perm.FORMS_READ, Perm.AI_USE}
    ),
    # Viewers can ask the assistant questions too: its tools run with the viewer's own (read-only) permissions,
    # so every write tool is unavailable to them.
    Role.VIEWER: frozenset(
        {Perm.ORG_READ, Perm.APP_READ, Perm.AUDIENCE_READ, Perm.CAMPAIGNS_READ, Perm.AUTOMATION_READ,
         Perm.ANALYTICS_READ, Perm.CRM_READ, Perm.CHAT_READ, Perm.FORMS_READ, Perm.AI_USE}
    ),
    # Sales reps (telecallers, field reps) work their own leads: contacts, deals, tasks, notes and assigned chats.
    # Record-level visibility narrows every CRM query to what they own (app.services.visibility). Deliberately
    # without export, CRM settings, campaigns, automation, forms, analytics, billing, members or settings.
    Role.SALES_REP: frozenset(
        {Perm.ORG_READ, Perm.APP_READ, Perm.AUDIENCE_READ, Perm.AUDIENCE_WRITE, Perm.CRM_READ, Perm.CRM_WRITE,
         Perm.CHAT_READ, Perm.CHAT_REPLY, Perm.AI_USE}
    ),
    # Client logins (agencies) work their own business: contacts, deals, tasks, notes, quotes, the inboxes, bookings
    # and reports. Not the AI Assistant (it is metered from the agency's wallet; an agency can grant it with a custom
    # role), and nothing that changes the setup the agency built.
    Role.CLIENT: frozenset(
        {Perm.ORG_READ, Perm.APP_READ, Perm.AUDIENCE_READ, Perm.AUDIENCE_WRITE, Perm.CRM_READ, Perm.CRM_WRITE,
         Perm.CHAT_READ, Perm.CHAT_REPLY, Perm.FORMS_READ, Perm.ANALYTICS_READ}
    ),
    Role.PLATFORM_SUPPORT: frozenset(
        {Perm.ORG_READ, Perm.MEMBERS_READ, Perm.APP_READ, Perm.AUDIENCE_READ, Perm.CAMPAIGNS_READ,
         Perm.AUTOMATION_READ, Perm.ANALYTICS_READ, Perm.SETTINGS_READ, Perm.BILLING_READ, Perm.AUDIT_READ,
         Perm.CRM_READ, Perm.CHAT_READ, Perm.FORMS_READ}),
}


# The newer modules used to share the permissions on the left; each now has its own. Whoever holds a shared
# permission (a built-in role, or a custom role saved before the split, see migration 0074) also holds the module
# permissions it used to cover, so nobody loses access.
MODULE_SPLIT: dict[Perm, tuple[Perm, ...]] = {
    Perm.CHAT_READ: (Perm.WHATSAPP_READ, Perm.SOCIAL_READ),
    Perm.CHAT_REPLY: (Perm.WHATSAPP_REPLY, Perm.SOCIAL_REPLY),
    Perm.CAMPAIGNS_READ: (Perm.WHATSAPP_READ, Perm.VOICE_READ),
    Perm.CAMPAIGNS_WRITE: (Perm.WHATSAPP_WRITE, Perm.VOICE_WRITE),
    Perm.CAMPAIGNS_LAUNCH: (Perm.WHATSAPP_LAUNCH, Perm.VOICE_LAUNCH, Perm.OUTREACH_LAUNCH),
    Perm.FORMS_READ: (Perm.BOOKINGS_READ, Perm.LEAD_SOURCES_READ),
    Perm.FORMS_WRITE: (Perm.BOOKINGS_WRITE, Perm.LEAD_SOURCES_WRITE),
    Perm.CRM_READ: (Perm.QUOTES_READ, Perm.PROSPECTS_READ, Perm.OUTREACH_READ),
    Perm.CRM_WRITE: (Perm.QUOTES_WRITE, Perm.PROSPECTS_WRITE, Perm.OUTREACH_WRITE),
}


def with_module_perms(perms) -> frozenset[Perm]:
    """Add the per-module permissions that the shared ones in `perms` used to cover."""
    perms = frozenset(perms)
    return perms | {m for p in perms for m in MODULE_SPLIT.get(p, ())}


ROLE_PERMISSIONS = {r: with_module_perms(p) for r, p in ROLE_PERMISSIONS.items()}
# Clients get quotes from CRM write, but not cold outbound (prospecting and outreach run on the agency's wallet).
ROLE_PERMISSIONS[Role.CLIENT] = ROLE_PERMISSIONS[Role.CLIENT] - {
    Perm.PROSPECTS_READ, Perm.PROSPECTS_WRITE, Perm.OUTREACH_READ, Perm.OUTREACH_WRITE}

# What a custom role may grant: the application work and settings permissions. Never organization administration
# (members, billing, deleting things) and never data-subject requests: those stay with the built-in roles.
GRANTABLE_PERMS: frozenset[Perm] = with_module_perms(
    _APP_WORK | {Perm.AUDIENCE_EXPORT, Perm.CRM_MANAGE, Perm.SETTINGS_WRITE, Perm.MEMBERS_READ, Perm.BILLING_READ,
                 Perm.AUDIT_READ})
# Every custom role can open the organization and its applications.
CUSTOM_ROLE_BASE = frozenset({Perm.ORG_READ, Perm.APP_READ})


def permissions_for(role: str | Role) -> frozenset[Perm]:
    try:
        return ROLE_PERMISSIONS[Role(role)]
    except ValueError:
        return frozenset()


def can_assign(actor_role: str | Role, target_role: str | Role) -> bool:
    """Owners may grant any role. Everyone else may only grant roles strictly below their own."""
    actor, target = Role(actor_role), Role(target_role)
    if actor == Role.OWNER:
        return True
    return ROLE_RANK[target] < ROLE_RANK[actor]
