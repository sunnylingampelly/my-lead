"""google_sign_in: "Continue with Google" for Lead Orbit accounts. The Google account a user is linked to (its
stable `sub`, never the email), when it was linked, and whether the user has chosen a password (accounts created
with Google have none until they set one through the reset-password email).

Revision ID: 0049
Revises: 0048
Create Date: 2026-12-08 10:00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import app.models.base

revision: str = '0049'
down_revision: str | None = '0048'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('users', sa.Column('google_sub', sa.String(255), nullable=True))
    op.add_column('users', sa.Column('google_linked_at', app.models.base.UTCDateTime(), nullable=True))
    op.add_column('users', sa.Column('has_password', sa.Boolean(), nullable=False, server_default=sa.true()))
    op.create_unique_constraint('uq_users_google_sub', 'users', ['google_sub'])


def downgrade() -> None:
    op.drop_constraint('uq_users_google_sub', 'users', type_='unique')
    op.drop_column('users', 'has_password')
    op.drop_column('users', 'google_linked_at')
    op.drop_column('users', 'google_sub')
