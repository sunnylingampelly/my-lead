"""The Lead Orbit blog.

Super admins write posts in Markdown (rendered safely in the browser: raw HTML is never rendered), upload a
cover and inline images, and publish. Published posts appear on /blog; featured ones also appear in the home
page slider. Platform content, not tenant data.
"""
import math
import re
import unicodedata
import uuid

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.errors import Conflict, NotFound, ValidationFailed
from app.integrations.storage import get_storage
from app.models import User
from app.models.blog import BlogPost
from app.services import audit_service
from app.utils.time import utcnow

IMAGE_PREFIX = "platform/blog/"
IMAGE_URL = "/api/v1/public/blog/images/"
IMAGE_MAX_BYTES = 5 * 1024 * 1024
IMAGE_TYPES = {  # extension -> (content type, magic-byte check); the file name is never trusted
    "jpg": ("image/jpeg", lambda b: b.startswith(b"\xff\xd8\xff")),
    "png": ("image/png", lambda b: b.startswith(b"\x89PNG\r\n\x1a\n")),
    "webp": ("image/webp", lambda b: b[:4] == b"RIFF" and b[8:12] == b"WEBP"),
    "gif": ("image/gif", lambda b: b[:6] in (b"GIF87a", b"GIF89a")),
}
IMAGE_NAME = re.compile(r"^[0-9a-f]{32}\.(jpg|png|webp|gif)$")
WORDS_PER_MINUTE = 220
SLIDER_MAX = 8


# ------------------------------------------------------------------ helpers


def slugify(text: str) -> str:
    s = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    s = re.sub(r"[^a-zA-Z0-9]+", "-", s).strip("-").lower()
    return s[:150].strip("-") or "post"


def _unique_slug(db: Session, wanted: str, own_id: str | None = None) -> str:
    base, slug, n = wanted, wanted, 2
    while True:
        other = db.scalar(select(BlogPost.id).where(BlogPost.slug == slug))
        if other is None or other == own_id:
            return slug
        slug = f"{base[:145]}-{n}"
        n += 1


def reading_minutes(markdown: str) -> int:
    words = len(re.findall(r"\w+", re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", markdown or "")))
    return max(1, math.ceil(words / WORDS_PER_MINUTE))


def _excerpt(p: BlogPost) -> str:
    if p.excerpt:
        return p.excerpt
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", p.content or "")
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"^\s*(#{1,6}\s+)(.*)$", r"\2.", text, flags=re.M)  # a heading ends a sentence
    text = re.sub(r"[*_`~]+", "", text)
    text = re.sub(r"^\s*([>|]|[-+]\s|\d+[.)]\s)", " ", text, flags=re.M)
    text = re.sub(r"\|", " ", text)
    text = re.sub(r"\.\.+", ".", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:200].rsplit(" ", 1)[0] + "…" if len(text) > 200 else text


def cover_url(p: BlogPost) -> str | None:
    return IMAGE_URL + p.cover_key[len(IMAGE_PREFIX):] if p.cover_key else None


def card(p: BlogPost) -> dict:
    """What a list, card or slide needs."""
    return {"id": p.id, "slug": p.slug, "title": p.title, "excerpt": _excerpt(p), "cover_url": cover_url(p),
            "cover_alt": p.cover_alt or p.title, "category": p.category, "tags": p.tags or [],
            "author_name": p.author_name, "author_role": p.author_role, "featured": p.featured,
            "published_at": p.published_at.isoformat() if p.published_at else None,
            "reading_minutes": p.reading_minutes}


def full(p: BlogPost) -> dict:
    return {**card(p), "content": p.content, "seo_title": p.seo_title, "seo_description": p.seo_description,
            "updated_at": p.updated_at.isoformat() if p.updated_at else None}


def admin_out(p: BlogPost) -> dict:
    return {**full(p), "excerpt_raw": p.excerpt, "status": p.status, "views": p.views,
            "created_at": p.created_at.isoformat() if p.created_at else None}


def _clean_tags(tags) -> list[str]:
    out: list[str] = []
    for t in tags or []:
        t = re.sub(r"\s+", " ", str(t)).strip()[:40]
        if t and t.lower() not in {x.lower() for x in out}:
            out.append(t)
    return out[:10]


def _blank(v):
    v = (v or "").strip() if isinstance(v, str) else v
    return v or None


# ------------------------------------------------------------------ admin


def admin_list(db: Session, status: str | None = None, q: str | None = None) -> list[dict]:
    stmt = select(BlogPost)
    if status in ("draft", "published"):
        stmt = stmt.where(BlogPost.status == status)
    if q:
        stmt = stmt.where(func.lower(BlogPost.title).like(f"%{q.strip().lower()}%"))
    rows = db.scalars(stmt.order_by(BlogPost.updated_at.desc()).limit(500))
    return [{**card(p), "status": p.status, "views": p.views,
             "updated_at": p.updated_at.isoformat() if p.updated_at else None} for p in rows]


def admin_get(db: Session, post_id: str) -> BlogPost:
    p = db.get(BlogPost, post_id)
    if p is None:
        raise NotFound("Post not found")
    return p


FIELDS = ("title", "excerpt", "content", "cover_alt", "category", "author_name", "author_role", "seo_title",
          "seo_description")


def save(db: Session, user: User, data: dict, post_id: str | None = None) -> BlogPost:
    """Create (post_id None) or update a post. `data` holds only the fields being set."""
    p = admin_get(db, post_id) if post_id else BlogPost(created_by_id=user.id, content="", tags=[], status="draft")
    if post_id is None:
        if not (data.get("title") or "").strip():
            raise ValidationFailed("Give the post a title", details={"field": "title"})
        db.add(p)
    for f in FIELDS:
        if f in data:
            v = data[f] if f == "content" else _blank(data[f])
            if f == "title" and not v:
                raise ValidationFailed("Give the post a title", details={"field": "title"})
            setattr(p, f, v if f != "content" else (v or ""))
    if "tags" in data:
        p.tags = _clean_tags(data["tags"])
    if "featured" in data:
        p.featured = bool(data["featured"])
    if "cover_url" in data:
        p.cover_key = _key_from_url(data["cover_url"])
    if post_id is None and not p.author_name:
        p.author_name = user.full_name or "Lead Orbit team"
    if "slug" in data or post_id is None:
        wanted = slugify(data.get("slug") or p.title)
        if post_id and data.get("slug") and db.scalar(select(BlogPost.id).where(BlogPost.slug == wanted,
                                                                                 BlogPost.id != p.id)):
            raise Conflict("Another post already uses this link", code="SLUG_TAKEN")
        p.slug = _unique_slug(db, wanted, p.id)
    if "status" in data:
        status = data["status"]
        if status not in ("draft", "published"):
            raise ValidationFailed("Choose draft or published")
        if status == "published" and not (p.content or "").strip():
            raise ValidationFailed("Write the post before publishing it", details={"field": "content"})
        if status == "published" and p.published_at is None:
            p.published_at = utcnow()
        p.status = status
    if data.get("published_at") and p.status == "published":
        p.published_at = data["published_at"]
    p.reading_minutes = reading_minutes(p.content)
    db.flush()
    audit_service.record(db, "blog.post_created" if post_id is None else "blog.post_updated",
                         actor_user_id=user.id, target_type="blog_post", target_id=p.id,
                         summary=p.title[:200], meta={"status": p.status, "fields": sorted(data)[:20]})
    return p


def delete(db: Session, user: User, post_id: str) -> None:
    p = admin_get(db, post_id)
    audit_service.record(db, "blog.post_deleted", actor_user_id=user.id, target_type="blog_post", target_id=p.id,
                         summary=p.title[:200])
    db.delete(p)


def _key_from_url(url: str | None) -> str | None:
    if not url:
        return None
    name = url.rsplit("/", 1)[-1]
    if not url.startswith(IMAGE_URL) or not IMAGE_NAME.match(name):
        raise ValidationFailed("Upload the cover image here", details={"field": "cover_url"})
    return IMAGE_PREFIX + name


def upload_image(db: Session, user: User, data: bytes) -> dict:
    if len(data) > IMAGE_MAX_BYTES:
        raise ValidationFailed("Images can be up to 5 MB", code="FILE_TOO_LARGE")
    ext = next((e for e, (_, ok) in IMAGE_TYPES.items() if ok(data)), None)
    if ext is None:
        raise ValidationFailed("Upload a JPG, PNG, WebP or GIF image", code="UNSUPPORTED_FILE")
    name = f"{uuid.uuid4().hex}.{ext}"
    get_storage().put(IMAGE_PREFIX + name, data, IMAGE_TYPES[ext][0])
    audit_service.record(db, "blog.image_uploaded", actor_user_id=user.id, target_type="blog_image",
                         target_id=name, meta={"bytes": len(data)})
    return {"url": IMAGE_URL + name}


def read_image(name: str) -> tuple[bytes, str]:
    if not IMAGE_NAME.match(name or ""):
        raise NotFound("Image not found")
    try:
        data = get_storage().get(IMAGE_PREFIX + name)
    except Exception as exc:  # noqa: BLE001 - missing file on disk or in S3
        raise NotFound("Image not found") from exc
    return data, IMAGE_TYPES[name.rsplit(".", 1)[1]][0]


# ------------------------------------------------------------------ public


def _live():
    return (BlogPost.status == "published", BlogPost.published_at <= utcnow())


def public_list(db: Session, page: int = 1, page_size: int = 9, category: str | None = None,
                q: str | None = None, tag: str | None = None) -> dict:
    page, page_size = max(1, page), min(max(1, page_size), 30)
    stmt = select(BlogPost).where(*_live())
    if category:
        stmt = stmt.where(BlogPost.category == category)
    if q:
        like = f"%{q.strip().lower()[:80]}%"
        stmt = stmt.where(or_(func.lower(BlogPost.title).like(like), func.lower(BlogPost.excerpt).like(like),
                              func.lower(BlogPost.content).like(like)))
    rows = list(db.scalars(stmt.order_by(BlogPost.published_at.desc())))
    if tag:
        rows = [p for p in rows if tag.lower() in [t.lower() for t in (p.tags or [])]]
    total = len(rows)
    items = rows[(page - 1) * page_size: page * page_size]
    cats = [c for c, in db.execute(select(BlogPost.category).where(*_live(), BlogPost.category.is_not(None))
                                   .group_by(BlogPost.category).order_by(func.count().desc())).all()]
    return {"items": [card(p) for p in items], "total": total, "page": page, "page_size": page_size,
            "pages": max(1, math.ceil(total / page_size)), "categories": cats}


def featured(db: Session) -> list[dict]:
    """The home page slider: featured posts, newest first; the latest posts when none is featured."""
    rows = list(db.scalars(select(BlogPost).where(*_live(), BlogPost.featured.is_(True))
                           .order_by(BlogPost.published_at.desc()).limit(SLIDER_MAX)))
    if not rows:
        rows = list(db.scalars(select(BlogPost).where(*_live()).order_by(BlogPost.published_at.desc()).limit(5)))
    return [card(p) for p in rows]


def public_get(db: Session, slug: str) -> dict:
    p = db.scalar(select(BlogPost).where(BlogPost.slug == slug, *_live()))
    if p is None:
        raise NotFound("This post does not exist or is no longer published")
    p.views = (p.views or 0) + 1
    related_q = select(BlogPost).where(*_live(), BlogPost.id != p.id)
    same = list(db.scalars(related_q.where(BlogPost.category == p.category).order_by(BlogPost.published_at.desc())
                           .limit(3))) if p.category else []
    if len(same) < 3:
        seen = {x.id for x in same}
        same += [x for x in db.scalars(related_q.order_by(BlogPost.published_at.desc()).limit(6))
                 if x.id not in seen][: 3 - len(same)]
    return {**full(p), "related": [card(x) for x in same]}
