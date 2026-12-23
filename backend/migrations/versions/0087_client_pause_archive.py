"""client_pause_archive: agencies pause a client (its campaigns, sequences and workflows stop; forms and chat still
collect leads) or archive it (read only, not billed as a client, deleted 90 days later unless restored).

Revision ID: 0087
Revises: 0086
Create Date: 2026-12-23 14:00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import app.models.base

revision: str = '0087'
down_revision: str | None = '0086'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('applications', sa.Column('paused_at', app.models.base.UTCDateTime(), nullable=True))
    op.add_column('applications', sa.Column('paused_items', sa.JSON(), nullable=True))
    op.add_column('applications', sa.Column('archived_at', app.models.base.UTCDateTime(), nullable=True))


def downgrade() -> None:
    op.drop_column('applications', 'archived_at')
    op.drop_column('applications', 'paused_items')
    op.drop_column('applications', 'paused_at')
