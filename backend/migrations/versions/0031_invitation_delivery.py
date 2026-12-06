"""invitation_delivery: whether the invitation email went out, and whether the link was copied by hand

Revision ID: 0031
Revises: 0030
Create Date: 2026-12-05 12:00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '0031'
down_revision: str | None = '0030'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('invitations', sa.Column('email_status', sa.String(length=20), nullable=True))
    op.add_column('invitations', sa.Column('email_error', sa.String(length=120), nullable=True))
    op.add_column('invitations', sa.Column('email_sent_at', sa.DateTime(), nullable=True))
    op.add_column('invitations', sa.Column('link_shared_at', sa.DateTime(), nullable=True))


def downgrade() -> None:
    op.drop_column('invitations', 'link_shared_at')
    op.drop_column('invitations', 'email_sent_at')
    op.drop_column('invitations', 'email_error')
    op.drop_column('invitations', 'email_status')
