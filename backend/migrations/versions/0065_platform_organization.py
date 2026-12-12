"""platform_organization: marks Lead Orbit's own internal workspace (it owns the leadorbit.si website assistant).

Revision ID: 0065
Revises: 0064
Create Date: 2026-12-12 22:00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '0065'
down_revision: str | None = '0064'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('organizations', sa.Column('is_platform', sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    op.drop_column('organizations', 'is_platform')
