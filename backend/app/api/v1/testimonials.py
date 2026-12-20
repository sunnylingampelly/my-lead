"""Testimonials (services/testimonials.py): customers write theirs (/testimonials/mine), super admins approve
them (/admin/testimonials), the website reads the approved ones (/public/testimonials)."""
from typing import Literal

from fastapi import APIRouter, Query, Response
from pydantic import BaseModel, Field

from app.api.deps import DB, CurrentUser
from app.api.v1.admin import Admin, Super
from app.core.rate_limit import hit_key
from app.services import audit_service
from app.services import testimonials as svc

router = APIRouter(prefix="/testimonials", tags=["Testimonials"])
admin_router = APIRouter(prefix="/admin/testimonials", tags=["Platform admin"])
public_router = APIRouter(prefix="/public", tags=["Public"])


class TestimonialIn(BaseModel):
    stars: int = Field(ge=1, le=5)
    text: str = Field(min_length=20, max_length=500)
    name: str = Field(min_length=2, max_length=80)
    role: str | None = Field(None, max_length=80)
    company: str | None = Field(None, max_length=120)
    consent: bool = False


class Moderate(BaseModel):
    status: Literal["pending", "approved", "hidden"] | None = None
    featured: bool | None = None


@router.get("/mine")
def mine(user: CurrentUser, db: DB):
    return svc.mine(db, user)


@router.put("/mine")
def save_mine(body: TestimonialIn, user: CurrentUser, db: DB):
    hit_key(f"testimonial:{user.id}", 10, 3600)
    t = svc.save(db, user, **body.model_dump())
    audit_service.record(db, "testimonial.saved", actor_user_id=user.id, organization_id=t.organization_id,
                         target_type="testimonial", target_id=t.id, meta={"stars": t.stars, "consent": t.consent})
    db.commit()
    return svc.mine(db, user)


@router.delete("/mine")
def delete_mine(user: CurrentUser, db: DB):
    svc.delete_mine(db, user)
    db.commit()
    return {"deleted": True}


@admin_router.get("")
def admin_list(_: Admin, db: DB, status: Literal["pending", "approved", "hidden"] | None = Query(None)):
    return svc.admin_list(db, status)


@admin_router.patch("/{tid}")
def admin_moderate(tid: str, body: Moderate, me: Super, db: DB):
    t = svc.moderate(db, tid, me, status=body.status, featured=body.featured)
    audit_service.record(db, "platform.testimonial_moderated", actor_user_id=me.id, target_type="testimonial",
                         target_id=t.id, meta={"status": t.status, "featured": t.featured})
    db.commit()
    return svc.out(t)


@public_router.get("/testimonials")
def public_testimonials(response: Response, db: DB):
    response.headers["Cache-Control"] = "public, max-age=300"
    return {"items": svc.public(db)}
