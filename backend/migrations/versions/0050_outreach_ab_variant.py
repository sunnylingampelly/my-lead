"""outreach_ab_variant: which subject variant ("A"/"B") an outreach email used when its step's subject is A/B
tested, so results can compare reply rates per variant.

Revision ID: 0050
Revises: 0049
Create Date: 2026-12-09 10:00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '0050'
down_revision: str | None = '0049'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('outreach_messages', sa.Column('variant', sa.String(1), nullable=True))


def downgrade() -> None:
    op.drop_column('outreach_messages', 'variant')
