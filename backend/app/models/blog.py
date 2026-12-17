"""The Lead Orbit blog: posts written by platform super admins, shown on /blog and (when featured) in the
home page slider. Not tenant data: no organization or application."""
from datetime import datetime

from sqlalchemy import JSON, Boolean, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UTCDateTime, uuid_pk


class BlogPost(TimestampMixin, Base):
    __tablename__ = "blog_posts"
    __table_args__ = (Index("ix_blog_posts_status_published", "status", "published_at"),)

    id: Mapped[str] = uuid_pk()
    slug: Mapped[str] = mapped_column(String(160), nullable=False, unique=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    excerpt: Mapped[str | None] = mapped_column(String(400), nullable=True)
    content: Mapped[str] = mapped_column(Text, nullable=False, default="")  # Markdown
    cover_key: Mapped[str | None] = mapped_column(String(255), nullable=True)  # storage key of the cover image
    cover_alt: Mapped[str | None] = mapped_column(String(200), nullable=True)
    category: Mapped[str | None] = mapped_column(String(60), nullable=True)
    tags: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    author_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    author_role: Mapped[str | None] = mapped_column(String(120), nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="draft")  # draft | published
    featured: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)  # shown in the home slider
    published_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    reading_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    seo_title: Mapped[str | None] = mapped_column(String(200), nullable=True)
    seo_description: Mapped[str | None] = mapped_column(String(300), nullable=True)
    views: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_by_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
