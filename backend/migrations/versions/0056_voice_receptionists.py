"""voice_receptionists: inbound AI receptionists on dedicated US numbers (monthly fee, one included on Pro).

Revision ID: 0056
Revises: 0055
Create Date: 2026-12-10 14:00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import app.models.base

revision: str = '0056'
down_revision: str | None = '0055'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

DT = app.models.base.UTCDateTime


def upgrade() -> None:
    op.create_table(
        'voice_receptionists',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('organization_id', sa.String(length=36), nullable=False),
        sa.Column('application_id', sa.String(length=36), nullable=False),
        sa.Column('name', sa.String(length=120), nullable=False),
        sa.Column('phone_number_id', sa.String(length=36), nullable=False),
        sa.Column('number', sa.String(length=20), nullable=False),
        sa.Column('agent_id', sa.String(length=36), nullable=True),
        sa.Column('booking_page_id', sa.String(length=36), nullable=True),
        sa.Column('campaign_id', sa.String(length=36), nullable=True),
        sa.Column('status', sa.String(length=12), nullable=False),
        sa.Column('included', sa.Boolean(), nullable=False),
        sa.Column('monthly_price', sa.Numeric(precision=12, scale=4), nullable=True),
        sa.Column('currency', sa.String(length=3), nullable=True),
        sa.Column('paid_until', DT(), nullable=True),
        sa.Column('renewal_failed_at', DT(), nullable=True),
        sa.Column('created_by_id', sa.String(length=36), nullable=True),
        sa.Column('created_at', DT(), nullable=False),
        sa.Column('updated_at', DT(), nullable=False),
        sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['application_id'], ['applications.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['phone_number_id'], ['phone_numbers.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['agent_id'], ['voice_agents.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['booking_page_id'], ['booking_pages.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['campaign_id'], ['voice_campaigns.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['created_by_id'], ['users.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('phone_number_id', name='uq_voice_receptionists_number'),
    )
    op.create_index('ix_voice_receptionists_renewal', 'voice_receptionists', ['status', 'paid_until'])


def downgrade() -> None:
    op.drop_table('voice_receptionists')
