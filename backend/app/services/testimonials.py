"""Testimonials: real customers rate Lead Orbit from the app; approved ones show on the website.

* A signed-in member of a customer organization writes one testimonial (stars, their words, name, role, company)
  and chooses whether it may be published with their name. They can change it later; a change sends an
  approved one back for review.
* A super admin approves or hides each one in Admin > Testimonials and can feature it first. They never edit the
  customer's words, so what the site shows is what the customer wrote.
* The website (GET /public/testimonials) shows only approved testimonials that have the customer's consent, with
  their name, role and company. No average rating is shown, since the list is chosen.
"""
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import Forbidden, NotFound
from app.models import Organization, OrganizationMember, Testimonial, User
from app.utils.time import utcnow

PUBLIC_LIMIT = 24


def _org_for(db: Session, user: User) -> Organization | None:
    return db.scalar(select(Organization).join(OrganizationMember, OrganizationMember.organization_id == Organization.id)
                     .where(OrganizationMember.user_id == user.id, Organization.deleted_at.is_(None))
                     .order_by(OrganizationMember.created_at).limit(1))


def _clean(v: str | None, n: int) -> str | None:
    v = " ".join((v or "").split())
    return v[:n] or None


def out(t: Testimonial) -> dict:
    return {"id": t.id, "stars": t.stars, "text": t.text, "name": t.name, "role": t.role, "company": t.company,
            "consent": t.consent, "status": t.status, "featured": t.featured,
            "created_at": t.created_at.isoformat(), "updated_at": t.updated_at.isoformat(),
            "approved_at": t.approved_at.isoformat() if t.approved_at else None}


def mine(db: Session, user: User) -> dict:
    t = db.scalar(select(Testimonial).where(Testimonial.user_id == user.id))
    org = _org_for(db, user)
    return {"testimonial": out(t) if t else None,
            "defaults": {"name": user.full_name, "company": org.name if org else None},
            "can_write": org is not None}


def save(db: Session, user: User, *, stars: int, text: str, name: str, role: str | None, company: str | None,
         consent: bool) -> Testimonial:
    org = _org_for(db, user)
    if org is None:
        raise Forbidden("Only Lead Orbit customers can write a testimonial", code="NOT_A_CUSTOMER")
    t = db.scalar(select(Testimonial).where(Testimonial.user_id == user.id))
    if t is None:
        t = Testimonial(user_id=user.id)
        db.add(t)
    words = " ".join(text.split())
    changed = t.id is None or (t.stars, t.text, t.name, t.role, t.company, t.consent) != (
        stars, words, _clean(name, 80), _clean(role, 80), _clean(company, 120), consent)
    t.organization_id = org.id
    t.stars, t.text, t.consent = stars, words, consent
    t.name = _clean(name, 80) or user.full_name[:80]
    t.role, t.company = _clean(role, 80), _clean(company, 120)
    if changed:
        # What the website shows must be what was approved: any change goes back for review.
        t.status, t.approved_at, t.approved_by_user_id, t.featured = "pending", None, None, False
    db.flush()
    return t


def delete_mine(db: Session, user: User) -> None:
    t = db.scalar(select(Testimonial).where(Testimonial.user_id == user.id))
    if t is not None:
        db.delete(t)
        db.flush()


# ------------------------------------------------------------------ admin


def admin_list(db: Session, status: str | None) -> dict:
    q = select(Testimonial).order_by(Testimonial.created_at.desc()).limit(500)
    if status:
        q = q.where(Testimonial.status == status)
    rows = list(db.scalars(q))
    emails = {u.id: u.email for u in db.scalars(select(User).where(User.id.in_([r.user_id for r in rows if r.user_id])))} \
        if rows else {}
    orgs = {o.id: o.name for o in db.scalars(select(Organization).where(
        Organization.id.in_([r.organization_id for r in rows if r.organization_id])))} if rows else {}
    counts = {s: 0 for s in ("pending", "approved", "hidden")}
    for s, in db.execute(select(Testimonial.status)):
        counts[s] = counts.get(s, 0) + 1
    return {"items": [{**out(r), "email": emails.get(r.user_id), "organization": orgs.get(r.organization_id)}
                      for r in rows], "counts": counts}


def moderate(db: Session, tid: str, actor: User, *, status: str | None, featured: bool | None) -> Testimonial:
    t = db.get(Testimonial, tid)
    if t is None:
        raise NotFound("Testimonial not found")
    if status == "approved" and not t.consent:
        raise Forbidden("This customer didn't agree to publishing it: it stays private feedback",
                        code="NO_CONSENT")
    if status:
        t.status = status
        if status == "approved":
            t.approved_at, t.approved_by_user_id = utcnow(), actor.id
        else:
            t.approved_at, t.approved_by_user_id, t.featured = None, None, False
    if featured is not None:
        t.featured = featured and t.status == "approved"
    db.flush()
    return t


# ------------------------------------------------------------------ website


def public(db: Session) -> list[dict]:
    rows = db.scalars(select(Testimonial).where(Testimonial.status == "approved", Testimonial.consent.is_(True))
                      .order_by(Testimonial.featured.desc(), Testimonial.approved_at.desc()).limit(PUBLIC_LIMIT))
    return [{"text": t.text, "name": t.name, "role": " · ".join(x for x in (t.role, t.company) if x) or None,
             "stars": t.stars} for t in rows]
