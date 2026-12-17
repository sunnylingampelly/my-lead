"""The Lead Orbit blog: super admins write and publish (/admin/blog), everyone reads (/public/blog)."""
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, File, Query, Response, UploadFile
from pydantic import BaseModel, Field

from app.api.deps import DB
from app.api.v1.admin import Super
from app.services import blog

router = APIRouter(prefix="/admin/blog", tags=["Blog (admin)"])
public = APIRouter(prefix="/public/blog", tags=["Public"])


class PostIn(BaseModel):
    title: str | None = Field(None, max_length=200)
    slug: str | None = Field(None, max_length=160)
    excerpt: str | None = Field(None, max_length=400)
    content: str | None = Field(None, max_length=60000)
    cover_url: str | None = Field(None, max_length=255)
    cover_alt: str | None = Field(None, max_length=200)
    category: str | None = Field(None, max_length=60)
    tags: list[str] | None = Field(None, max_length=10)
    author_name: str | None = Field(None, max_length=120)
    author_role: str | None = Field(None, max_length=120)
    status: Literal["draft", "published"] | None = None
    featured: bool | None = None
    published_at: datetime | None = None
    seo_title: str | None = Field(None, max_length=200)
    seo_description: str | None = Field(None, max_length=300)


@router.get("/posts")
def admin_posts(user: Super, db: DB, status: str | None = None, q: str | None = Query(None, max_length=80)):
    return blog.admin_list(db, status, q)


@router.post("/posts", status_code=201)
def create_post(body: PostIn, user: Super, db: DB):
    p = blog.save(db, user, body.model_dump(exclude_unset=True))
    db.commit()
    return blog.admin_out(p)


@router.get("/posts/{post_id}")
def get_post(post_id: str, user: Super, db: DB):
    return blog.admin_out(blog.admin_get(db, post_id))


@router.patch("/posts/{post_id}")
def update_post(post_id: str, body: PostIn, user: Super, db: DB):
    p = blog.save(db, user, body.model_dump(exclude_unset=True), post_id)
    db.commit()
    return blog.admin_out(p)


@router.delete("/posts/{post_id}", status_code=204)
def delete_post(post_id: str, user: Super, db: DB):
    blog.delete(db, user, post_id)
    db.commit()
    return Response(status_code=204)


@router.post("/images", status_code=201)
async def upload_image(user: Super, db: DB, file: UploadFile = File(...)):
    data = await file.read(blog.IMAGE_MAX_BYTES + 1)
    out = blog.upload_image(db, user, data)
    db.commit()
    return out


@public.get("/posts")
def public_posts(db: DB, page: int = Query(1, ge=1, le=1000), page_size: int = Query(9, ge=1, le=30),
                 category: str | None = Query(None, max_length=60), q: str | None = Query(None, max_length=80),
                 tag: str | None = Query(None, max_length=40)):
    return blog.public_list(db, page, page_size, category, q, tag)


@public.get("/featured")
def public_featured(db: DB):
    return blog.featured(db)


@public.get("/posts/{slug}")
def public_post(slug: str, db: DB):
    out = blog.public_get(db, slug[:160])
    db.commit()  # the view count
    return out


@public.get("/images/{name}")
def public_image(name: str):
    data, content_type = blog.read_image(name)
    return Response(content=data, media_type=content_type,
                    headers={"Cache-Control": "public, max-age=31536000, immutable",
                             "X-Content-Type-Options": "nosniff"})
