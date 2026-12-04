"""email_verification_code: a 6-digit code in the sign-up verification email, next to the link

Revision ID: 0030
Revises: 0029
Create Date: 2026-12-04 15:00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '0030'
down_revision: str | None = '0029'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('email_verifications', sa.Column('code_hash', sa.String(length=64), nullable=True))
    op.add_column('email_verifications', sa.Column('code_expires_at', sa.DateTime(), nullable=True))
    op.add_column('email_verifications', sa.Column('code_attempts', sa.Integer(), nullable=False, server_default='0'))


def downgrade() -> None:
    op.drop_column('email_verifications', 'code_attempts')
    op.drop_column('email_verifications', 'code_expires_at')
    op.drop_column('email_verifications', 'code_hash')
