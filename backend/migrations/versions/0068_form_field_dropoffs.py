"""form_field_dropoffs: per form, day and field, how many people left the form there without submitting.

Revision ID: 0068
Revises: 0067
Create Date: 2026-12-13 11:00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '0068'
down_revision: str | None = '0067'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        'lead_form_field_dropoffs',
        sa.Column('form_id', sa.String(36), sa.ForeignKey('lead_forms.id', ondelete='CASCADE'), primary_key=True),
        sa.Column('day', sa.Date(), primary_key=True),
        sa.Column('field_id', sa.String(64), primary_key=True),
        sa.Column('application_id', sa.String(36), sa.ForeignKey('applications.id', ondelete='CASCADE'),
                  nullable=False),
        sa.Column('count', sa.Integer(), nullable=False, server_default='0'),
    )


def downgrade() -> None:
    op.drop_table('lead_form_field_dropoffs')
