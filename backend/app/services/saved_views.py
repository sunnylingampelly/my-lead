"""Saved views for the Leads and Deals lists: a name plus the list's query string (its filters), kept per person and
optionally shared with everyone in the application.

* Anyone who can see the list can save their own views. Sharing needs write access to the CRM.
* The owner renames, re-saves, shares or deletes a view; application admins (settings.write) may also delete a
  shared view.
* The page number and one-off flags (page, new, selected items) are never stored."""
from urllib.parse import parse_qsl, urlencode

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.errors import Conflict, NotFound, ValidationFailed
from app.core.permissions import Perm
from app.models.saved_views import SavedView
from app.models.user import User

PAGES = {"leads": Perm.CRM_READ, "deals": Perm.CRM_READ}
TRANSIENT = {"page", "new", "deal", "task", "contact"}
MAX_PER_PERSON = 30


def _page(ctx, page: str) -> str:
    if page not in PAGES:
        raise ValidationFailed("Unknown list", code="INVALID_PAGE")
    ctx.require(PAGES[page])
    return page


def clean_query(query: str) -> str:
    pairs = [(k, v) for k, v in parse_qsl((query or "").lstrip("?"), keep_blank_values=False)
             if k not in TRANSIENT and len(k) <= 40]
    out = urlencode(pairs[:30])
    if len(out) > 1000:
        raise ValidationFailed("That view has too many filters to save", code="QUERY_TOO_LONG")
    return out


def _name(name: str) -> str:
    name = " ".join((name or "").split())[:80]
    if not name:
        raise ValidationFailed("Give the view a name", code="NAME_REQUIRED", details={"field": "name"})
    return name


def out(db: Session, ctx, v: SavedView) -> dict:
    mine = ctx.user is not None and v.user_id == ctx.user.id
    owner = None if mine else db.get(User, v.user_id)
    return {"id": v.id, "page": v.page, "name": v.name, "query": v.query, "shared": v.shared, "mine": mine,
            "owner": (owner.full_name or owner.email) if owner else None,
            "can_delete": mine or (v.shared and ctx.has(Perm.SETTINGS_WRITE))}


def list_views(db: Session, ctx, page: str) -> list[dict]:
    _page(ctx, page)
    q = (select(SavedView).where(SavedView.application_id == ctx.application_id, SavedView.page == page,
                                 or_(SavedView.user_id == ctx.user.id, SavedView.shared.is_(True)))
         .order_by(func.lower(SavedView.name)))
    return [out(db, ctx, v) for v in db.scalars(q)]


def create(db: Session, ctx, *, page: str, name: str, query: str, shared: bool = False) -> SavedView:
    _page(ctx, page)
    if shared:
        ctx.require(Perm.CRM_WRITE)
    name = _name(name)
    mine = select(SavedView).where(SavedView.application_id == ctx.application_id, SavedView.page == page,
                                   SavedView.user_id == ctx.user.id)
    if db.scalar(mine.where(func.lower(SavedView.name) == name.lower())) is not None:
        raise Conflict("You already have a view with that name", code="NAME_TAKEN", details={"field": "name"})
    if (db.scalar(select(func.count()).select_from(mine.subquery())) or 0) >= MAX_PER_PERSON:
        raise ValidationFailed(f"You can keep up to {MAX_PER_PERSON} views here. Delete one first.",
                               code="TOO_MANY_VIEWS")
    v = SavedView(organization_id=ctx.organization_id, application_id=ctx.application_id, user_id=ctx.user.id,
                  page=page, name=name, query=clean_query(query), shared=bool(shared))
    db.add(v)
    db.flush()
    return v


def _get(db: Session, ctx, view_id: str) -> SavedView:
    v = db.get(SavedView, view_id)
    if v is None or v.application_id != ctx.application_id or not (
            v.user_id == ctx.user.id or v.shared):
        raise NotFound("View not found")
    _page(ctx, v.page)
    return v


def update(db: Session, ctx, view_id: str, *, name: str | None = None, query: str | None = None,
           shared: bool | None = None) -> SavedView:
    v = _get(db, ctx, view_id)
    if v.user_id != ctx.user.id:
        raise NotFound("View not found")  # others' shared views are read-only
    if name is not None:
        new = _name(name)
        clash = db.scalar(select(SavedView.id).where(
            SavedView.application_id == ctx.application_id, SavedView.page == v.page,
            SavedView.user_id == ctx.user.id, func.lower(SavedView.name) == new.lower(), SavedView.id != v.id))
        if clash:
            raise Conflict("You already have a view with that name", code="NAME_TAKEN", details={"field": "name"})
        v.name = new
    if query is not None:
        v.query = clean_query(query)
    if shared is not None:
        if shared:
            ctx.require(Perm.CRM_WRITE)
        v.shared = shared
    return v


def delete(db: Session, ctx, view_id: str) -> None:
    v = _get(db, ctx, view_id)
    if v.user_id != ctx.user.id and not (v.shared and ctx.has(Perm.SETTINGS_WRITE)):
        raise NotFound("View not found")
    db.delete(v)
