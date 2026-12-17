"""application_goals: what an application wants Lead Orbit to do (get leads, follow up, email, AI calls, bookings,
chat), chosen at setup. The sidebar and the getting-started checklist focus on these; NULL shows everything.

Revision ID: 0076
Revises: 0075
Create Date: 2026-12-16 20:00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '0076'
down_revision: str | None = '0075'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('applications', sa.Column('goals', sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column('applications', 'goals')
