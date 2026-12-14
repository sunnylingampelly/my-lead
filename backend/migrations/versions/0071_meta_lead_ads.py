"""meta_lead_ads: Facebook & Instagram lead ads sources (the connected Facebook Page per lead source).

Revision ID: 0071
Revises: 0070
Create Date: 2026-12-13 18:00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import app.models.base

revision: str = '0071'
down_revision: str | None = '0070'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

DT = app.models.base.UTCDateTime


def upgrade() -> None:
    op.create_table(
        'meta_lead_pages', sa.Column('id', sa.String(36), primary_key=True),
        sa.Column('organization_id', sa.String(36), sa.ForeignKey('organizations.id', ondelete='CASCADE'),
                  nullable=False),
        sa.Column('application_id', sa.String(36), sa.ForeignKey('applications.id', ondelete='CASCADE'),
                  nullable=False),
        sa.Column('source_id', sa.String(36), sa.ForeignKey('lead_sources.id', ondelete='CASCADE'), nullable=False),
        sa.Column('page_id', sa.String(64), nullable=True), sa.Column('page_name', sa.String(200), nullable=True),
        sa.Column('page_token_encrypted', sa.Text(), nullable=True),
        sa.Column('simulated', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column('status', sa.String(20), nullable=False, server_default='pending'),
        sa.Column('last_error', sa.String(500), nullable=True),
        sa.Column('form_ids', sa.JSON(), nullable=False),
        sa.Column('pending_pages_encrypted', sa.Text(), nullable=True),
        sa.Column('pending_expires_at', DT(), nullable=True),
        sa.Column('connected_by_id', sa.String(36), sa.ForeignKey('users.id', ondelete='SET NULL'), nullable=True),
        sa.Column('last_lead_at', DT(), nullable=True), sa.Column('polled_until', DT(), nullable=True),
        sa.Column('created_at', DT(), nullable=False), sa.Column('updated_at', DT(), nullable=False),
        sa.UniqueConstraint('source_id', name='uq_meta_lead_pages_source'))
    op.create_index('ix_meta_lead_pages_page', 'meta_lead_pages', ['page_id'])


def downgrade() -> None:
    op.drop_table('meta_lead_pages')
