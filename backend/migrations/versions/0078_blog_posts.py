"""blog_posts: the Lead Orbit blog, written by super admins and shown on /blog and the home page slider.

Revision ID: 0078
Revises: 0077
Create Date: 2026-12-17 14:00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import app.models.base

revision: str = '0078'
down_revision: str | None = '0077'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        'blog_posts',
        sa.Column('id', sa.String(36), primary_key=True),
        sa.Column('slug', sa.String(160), nullable=False),
        sa.Column('title', sa.String(200), nullable=False),
        sa.Column('excerpt', sa.String(400), nullable=True),
        sa.Column('content', sa.Text(), nullable=False),
        sa.Column('cover_key', sa.String(255), nullable=True),
        sa.Column('cover_alt', sa.String(200), nullable=True),
        sa.Column('category', sa.String(60), nullable=True),
        sa.Column('tags', sa.JSON(), nullable=False),
        sa.Column('author_name', sa.String(120), nullable=True),
        sa.Column('author_role', sa.String(120), nullable=True),
        sa.Column('status', sa.String(20), nullable=False, server_default='draft'),
        sa.Column('featured', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column('published_at', app.models.base.UTCDateTime(), nullable=True),
        sa.Column('reading_minutes', sa.Integer(), nullable=False, server_default='1'),
        sa.Column('seo_title', sa.String(200), nullable=True),
        sa.Column('seo_description', sa.String(300), nullable=True),
        sa.Column('views', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('created_by_id', sa.String(36), sa.ForeignKey('users.id', ondelete='SET NULL'), nullable=True),
        sa.Column('created_at', app.models.base.UTCDateTime(), nullable=False),
        sa.Column('updated_at', app.models.base.UTCDateTime(), nullable=False),
        sa.UniqueConstraint('slug', name='uq_blog_posts_slug'),
    )
    op.create_index('ix_blog_posts_status_published', 'blog_posts', ['status', 'published_at'])


def downgrade() -> None:
    op.drop_index('ix_blog_posts_status_published', table_name='blog_posts')
    op.drop_table('blog_posts')
