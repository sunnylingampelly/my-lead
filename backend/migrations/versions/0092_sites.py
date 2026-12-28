"""sites: websites built in Lead Orbit with the Puck editor (pages as Puck JSON, a published copy rendered by the
server), served at <name>.leadorbit.si and on a connected domain.

Revision ID: 0092
Revises: 0091
Create Date: 2026-12-28 18:00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import app.models.base

revision: str = '0092'
down_revision: str | None = '0091'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        'sites',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('organization_id', sa.String(length=36), nullable=False),
        sa.Column('application_id', sa.String(length=36), nullable=False),
        sa.Column('name', sa.String(length=120), nullable=False),
        sa.Column('subdomain', sa.String(length=63), nullable=False),
        sa.Column('status', sa.String(length=20), nullable=False),
        sa.Column('template', sa.String(length=40), nullable=True),
        sa.Column('theme', sa.JSON(), nullable=False),
        sa.Column('settings', sa.JSON(), nullable=False),
        sa.Column('custom_domain', sa.String(length=253), nullable=True),
        sa.Column('domain_id', sa.String(length=36), nullable=True),
        sa.Column('domain_status', sa.String(length=20), nullable=True),
        sa.Column('domain_token', sa.String(length=40), nullable=True),
        sa.Column('domain_checked_at', app.models.base.UTCDateTime(), nullable=True),
        sa.Column('domain_served_at', app.models.base.UTCDateTime(), nullable=True),
        sa.Column('published_at', app.models.base.UTCDateTime(), nullable=True),
        sa.Column('created_by_id', sa.String(length=36), nullable=True),
        sa.Column('created_at', app.models.base.UTCDateTime(), nullable=False),
        sa.Column('updated_at', app.models.base.UTCDateTime(), nullable=False),
        sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['application_id'], ['applications.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['domain_id'], ['domains.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['created_by_id'], ['users.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('subdomain', name='uq_sites_subdomain'),
        sa.UniqueConstraint('custom_domain', name='uq_sites_custom_domain'),
    )
    op.create_index('ix_sites_app', 'sites', ['application_id'])
    op.create_table(
        'site_pages',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('organization_id', sa.String(length=36), nullable=False),
        sa.Column('application_id', sa.String(length=36), nullable=False),
        sa.Column('site_id', sa.String(length=36), nullable=False),
        sa.Column('title', sa.String(length=120), nullable=False),
        sa.Column('slug', sa.String(length=80), nullable=False),
        sa.Column('position', sa.Integer(), nullable=False),
        sa.Column('show_in_nav', sa.Boolean(), nullable=False),
        sa.Column('seo_title', sa.String(length=120), nullable=True),
        sa.Column('seo_description', sa.String(length=300), nullable=True),
        sa.Column('data', sa.JSON(), nullable=False),
        sa.Column('published_data', sa.JSON(), nullable=True),
        sa.Column('published_title', sa.String(length=120), nullable=True),
        sa.Column('created_at', app.models.base.UTCDateTime(), nullable=False),
        sa.Column('updated_at', app.models.base.UTCDateTime(), nullable=False),
        sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['application_id'], ['applications.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['site_id'], ['sites.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('site_id', 'slug', name='uq_site_pages_site_slug'),
    )
    op.create_index('ix_site_pages_site', 'site_pages', ['site_id', 'position'])


def downgrade() -> None:
    # Dropping a table drops its indexes (MariaDB refuses to drop an index a foreign key still needs).
    op.drop_table('site_pages')
    op.drop_table('sites')
