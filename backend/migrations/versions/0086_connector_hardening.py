"""connector_hardening: remember a connection's previous refresh token, so a stolen one used again ends it.

Revision ID: 0086
Revises: 0085
Create Date: 2026-12-23 10:00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import app.models.base

revision: str = '0086'
down_revision: str | None = '0085'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('connector_grants', sa.Column('prev_refresh_hash', sa.String(64), nullable=True))
    op.add_column('connector_grants', sa.Column('rotated_at', app.models.base.UTCDateTime(), nullable=True))
    op.create_index('ix_connector_grants_prev_refresh_hash', 'connector_grants', ['prev_refresh_hash'])


def downgrade() -> None:
    op.drop_index('ix_connector_grants_prev_refresh_hash', table_name='connector_grants')
    op.drop_column('connector_grants', 'rotated_at')
    op.drop_column('connector_grants', 'prev_refresh_hash')
