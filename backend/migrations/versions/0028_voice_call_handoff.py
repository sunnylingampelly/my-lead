"""voice_call_handoff: how an AI conversation ended when it needs a follow-up command (Telnyx transfer)

Revision ID: 0028
Revises: 0027
Create Date: 2026-12-01 12:00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '0028'
down_revision: str | None = '0027'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('voice_calls', sa.Column('handoff', sa.String(length=20), nullable=True))


def downgrade() -> None:
    op.drop_column('voice_calls', 'handoff')
