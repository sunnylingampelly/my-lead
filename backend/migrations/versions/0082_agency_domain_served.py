"""agency_domain_served: when the web server last confirmed it serves an agency's domain (the Apache sync script),
so the agency sees "Live" only once its address actually opens.

Revision ID: 0082
Revises: 0081
Create Date: 2026-12-20 10:00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import app.models.base

revision: str = '0082'
down_revision: str | None = '0081'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('agency_domains', sa.Column('served_at', app.models.base.UTCDateTime(), nullable=True))


def downgrade() -> None:
    op.drop_column('agency_domains', 'served_at')
