"""testimonials: what customers say about Lead Orbit, written in the app and approved before the website shows it.

Revision ID: 0084
Revises: 0083
Create Date: 2026-12-20 16:00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import app.models.base

revision: str = '0084'
down_revision: str | None = '0083'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        'testimonials',
        sa.Column('id', sa.String(36), primary_key=True),
        sa.Column('user_id', sa.String(36), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=True),
        sa.Column('organization_id', sa.String(36), sa.ForeignKey('organizations.id', ondelete='SET NULL'),
                  nullable=True),
        sa.Column('stars', sa.Integer(), nullable=False),
        sa.Column('text', sa.Text(), nullable=False),
        sa.Column('name', sa.String(80), nullable=False),
        sa.Column('role', sa.String(80), nullable=True),
        sa.Column('company', sa.String(120), nullable=True),
        sa.Column('consent', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column('status', sa.String(16), nullable=False, server_default='pending'),
        sa.Column('featured', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column('approved_at', app.models.base.UTCDateTime(), nullable=True),
        sa.Column('approved_by_user_id', sa.String(36), sa.ForeignKey('users.id', ondelete='SET NULL'), nullable=True),
        sa.Column('created_at', app.models.base.UTCDateTime(), nullable=False),
        sa.Column('updated_at', app.models.base.UTCDateTime(), nullable=False),
        sa.UniqueConstraint('user_id', name='uq_testimonials_user_id'),
    )
    op.create_index('ix_testimonials_status', 'testimonials', ['status', 'featured', 'approved_at'])


def downgrade() -> None:
    op.drop_index('ix_testimonials_status', table_name='testimonials')
    op.drop_table('testimonials')
