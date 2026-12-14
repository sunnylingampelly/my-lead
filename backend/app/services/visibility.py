"""Record-level visibility: "own records only" for sales reps.

Every role sees every record of the applications it can open, except the roles in OWN_RECORDS_ROLES (sales reps).
For them this module is the single source of truth for what they can see and change:

- contacts they own, plus the primary contact of a deal they own;
- deals they own;
- tasks assigned to them;
- companies they own or created, or that are linked to a contact or deal they can see (read only, unless they own
  or created the company);
- notes and activities on records they can see (and only their own notes/activities can be changed);
- chat conversations assigned to them;
- inbox email threads assigned to them or with a contact they can see;
- bookings they host or made by a contact they can see (read only: managing bookings needs the forms permission).

Services build their queries as usual and pass them through `scoped()` (or add `ownership_scope()` to a WHERE),
and look records up through `ensure_visible()` (crm.common.get_in_app and audience.contacts.get_contact do this),
so a hidden record is a 404, exactly like a record of another tenant. Background jobs, automation and the public
API run without a user (SystemContext / API keys) and are never scoped.
"""
from sqlalchemy import false, or_, select
from sqlalchemy.orm import Session, aliased

from app.core.errors import Forbidden, NotFound
from app.core.permissions import OWN_RECORDS_ROLES


def own_records_user(ctx) -> str | None:
    """The user id whose records this context is limited to, or None when it sees every record."""
    role = getattr(ctx, "role", None)
    user = getattr(ctx, "user", None)
    if role in OWN_RECORDS_ROLES and user is not None:
        return user.id
    return None


def own_records_only(ctx) -> bool:
    return own_records_user(ctx) is not None


def require_all_records(ctx, what: str = "do this") -> None:
    """Bulk and app-wide actions (export, import, bulk edits, merges, lists, segments) are not for own-records roles."""
    if own_records_only(ctx):
        raise Forbidden(f"Sales reps can't {what}. Ask an admin.", code="PERMISSION_DENIED",
                        details={"reason": "own_records_only"})


def default_owner(ctx) -> str | None:
    """New contacts and deals created by a sales rep are theirs unless they pick someone else."""
    return own_records_user(ctx)


# ------------------------------------------------------------------ id subqueries (aliased: never correlate)

def _own_deal_ids(uid: str):
    from app.models import Deal

    d = aliased(Deal)
    return select(d.id).where(d.owner_id == uid)


def _own_deal_contact_ids(uid: str):
    from app.models import Deal

    d = aliased(Deal)
    return select(d.contact_id).where(d.owner_id == uid, d.contact_id.is_not(None))


def _visible_contact_ids(uid: str):
    from app.models import Contact, Deal

    c, d = aliased(Contact), aliased(Deal)
    return select(c.id).where(c.owner_id == uid).union(
        select(d.contact_id).where(d.owner_id == uid, d.contact_id.is_not(None)))


def _visible_company_ids(uid: str):
    from app.models import Company, Contact, Deal

    co, c, d = aliased(Company), aliased(Contact), aliased(Deal)
    return select(co.id).where(or_(co.owner_id == uid, co.created_by_id == uid)).union(
        select(c.company_id).where(c.owner_id == uid, c.company_id.is_not(None)),
        select(d.company_id).where(d.owner_id == uid, d.company_id.is_not(None)))


def _clause(model, uid: str, write: bool):
    from app.models import (
        ChatConversation,
        Company,
        Contact,
        ContactActivity,
        CrmActivity,
        CrmNote,
        CrmTask,
        Deal,
        EmailThread,
    )

    if model is Contact:
        return or_(Contact.owner_id == uid, Contact.id.in_(_own_deal_contact_ids(uid)))
    if model is Deal:
        return Deal.owner_id == uid
    if model is CrmTask:
        return CrmTask.assignee_id == uid
    if model is Company:
        if write:
            return or_(Company.owner_id == uid, Company.created_by_id == uid)
        return Company.id.in_(_visible_company_ids(uid))
    if model is CrmNote:
        if write:
            return CrmNote.author_id == uid
        return or_(CrmNote.author_id == uid, CrmNote.contact_id.in_(_visible_contact_ids(uid)),
                   CrmNote.deal_id.in_(_own_deal_ids(uid)), CrmNote.company_id.in_(_visible_company_ids(uid)))
    if model is CrmActivity:
        if write:
            return CrmActivity.actor_user_id == uid
        return or_(CrmActivity.actor_user_id == uid, CrmActivity.contact_id.in_(_visible_contact_ids(uid)),
                   CrmActivity.deal_id.in_(_own_deal_ids(uid)),
                   CrmActivity.company_id.in_(_visible_company_ids(uid)))
    if model is ContactActivity:
        return ContactActivity.contact_id.in_(_visible_contact_ids(uid))
    if model is ChatConversation:
        return ChatConversation.assignee_id == uid
    if model is EmailThread:
        return or_(EmailThread.assignee_id == uid, EmailThread.contact_id.in_(_visible_contact_ids(uid)))
    from app.models.social import SocialConversation

    if model is SocialConversation:
        return or_(SocialConversation.assignee_id == uid,
                   SocialConversation.contact_id.in_(_visible_contact_ids(uid)))
    from app.models.booking import Booking

    if model is Booking:
        return or_(Booking.host_id == uid, Booking.contact_id.in_(_visible_contact_ids(uid)))
    return None


def ownership_scope(ctx, model, *, write: bool = False):
    """An extra WHERE clause limiting `model` to what this context may see (or change, with write=True).
    None when the context sees everything or the model has no record-level visibility."""
    uid = own_records_user(ctx)
    if uid is None:
        return None
    return _clause(model, uid, write)


def scoped(stmt, ctx, model, *, write: bool = False):
    """`stmt` narrowed to the records of `model` this context may see."""
    clause = ownership_scope(ctx, model, write=write)
    return stmt if clause is None else stmt.where(clause)


def visible_ids(ctx, model):
    """A subquery of the visible ids of `model` (contacts, deals, companies), or None when unscoped. For filtering
    rows of other tables by the record they belong to, e.g. form submissions by contact."""
    uid = own_records_user(ctx)
    if uid is None:
        return None
    from app.models import Company, Contact, Deal

    if model is Contact:
        return _visible_contact_ids(uid)
    if model is Deal:
        return _own_deal_ids(uid)
    if model is Company:
        return _visible_company_ids(uid)
    raise ValueError(f"No id scope for {model}")


def is_visible(db: Session, ctx, obj, *, write: bool = False) -> bool:
    clause = ownership_scope(ctx, type(obj), write=write)
    if clause is None:
        return True
    model = type(obj)
    return db.scalar(select(model.id).where(model.id == obj.id, clause)) is not None


def ensure_visible(db: Session, ctx, obj, what: str, *, write: bool = False):
    """404 (not 403) for a record this context may not see, so its existence is not revealed. A record that can be
    seen but not changed (a linked company, a teammate's note) is 403 on write."""
    if obj is None or not is_visible(db, ctx, obj):
        raise NotFound(f"{what} not found")
    if write and not is_visible(db, ctx, obj, write=True):
        raise Forbidden(f"You can only change {what.lower()}s you own", code="PERMISSION_DENIED",
                        details={"reason": "own_records_only"})
    return obj


def none_if_scoped(ctx):
    """A WHERE clause matching nothing for own-records roles (app-wide aggregates they must not see)."""
    return false() if own_records_only(ctx) else None


# ------------------------------------------------------------------ other people (notifications)

def member_context(db: Session, organization_id: str, application_id: str, user_id: str):
    """A minimal context for another member of the application (role + user id), to ask what *they* may see,
    e.g. before notifying them about a record. None when they can't open the application."""
    from types import SimpleNamespace

    from app.core.permissions import Role
    from app.models import ApplicationMember, OrganizationMember
    from app.services.tenancy import effective_app_role

    om = db.scalar(select(OrganizationMember).where(OrganizationMember.organization_id == organization_id,
                                                    OrganizationMember.user_id == user_id))
    if om is None:
        return None
    am = db.scalar(select(ApplicationMember).where(ApplicationMember.application_id == application_id,
                                                   ApplicationMember.user_id == user_id))
    role = effective_app_role(Role(om.role_key), am)
    if role is None:
        return None
    return SimpleNamespace(role=role, user=SimpleNamespace(id=user_id), organization_id=organization_id,
                           application_id=application_id)


def member_can_see(db: Session, organization_id: str, application_id: str, user_id: str, obj) -> bool:
    """Whether another member may see this record (always True for roles that see everything)."""
    mctx = member_context(db, organization_id, application_id, user_id)
    return mctx is not None and is_visible(db, mctx, obj)
