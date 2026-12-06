"""quick wins: a monthly AI spend cap per chatbot, and custom field definitions for deals

Revision ID: 0034
Revises: 0033
Create Date: 2026-12-06 10:00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import app.models.base

revision: str = '0034'
down_revision: str | None = '0033'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _ts(name: str, nullable: bool = False) -> sa.Column:
    return sa.Column(name, app.models.base.UTCDateTime(), nullable=nullable)


def upgrade() -> None:
    op.add_column('chat_bots', sa.Column('monthly_spend_cap', sa.Numeric(precision=14, scale=2), nullable=True))
    op.add_column('chat_bots', _ts('spend_cap_notified_at', True))

    op.create_table(
        'crm_deal_fields',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('key', sa.String(length=60), nullable=False),
        sa.Column('label', sa.String(length=100), nullable=False),
        sa.Column('data_type', sa.String(length=20), nullable=False),
        sa.Column('options', sa.JSON(), nullable=False),
        sa.Column('description', sa.String(length=255), nullable=True),
        sa.Column('position', sa.Integer(), nullable=False),
        sa.Column('organization_id', sa.String(length=36), nullable=False),
        sa.Column('application_id', sa.String(length=36), nullable=False),
        _ts('created_at'),
        _ts('updated_at'),
        sa.ForeignKeyConstraint(['application_id'], ['applications.id'],
                                name=op.f('fk_crm_deal_fields_application_id_applications'), ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'],
                                name=op.f('fk_crm_deal_fields_organization_id_organizations'), ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_crm_deal_fields')),
        sa.UniqueConstraint('application_id', 'key', name='uq_crm_deal_fields_app_key'),
    )


def downgrade() -> None:
    op.drop_table('crm_deal_fields')
    op.drop_column('chat_bots', 'spend_cap_notified_at')
    op.drop_column('chat_bots', 'monthly_spend_cap')
