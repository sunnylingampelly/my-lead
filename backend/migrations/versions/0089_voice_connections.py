"""voice_connections: businesses connect their own Exotel, Plivo or Twilio account and use their own numbers for AI
calls, outbound and inbound (Lead Orbit no longer provides numbers).

Revision ID: 0089
Revises: 0088
Create Date: 2026-12-23 19:00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import app.models.base

revision: str = '0089'
down_revision: str | None = '0088'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        'voice_connections',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('organization_id', sa.String(length=36), nullable=False),
        sa.Column('application_id', sa.String(length=36), nullable=False),
        sa.Column('provider', sa.String(length=20), nullable=False),
        sa.Column('label', sa.String(length=80), nullable=False),
        sa.Column('credentials', sa.Text(), nullable=False),
        sa.Column('account_ref', sa.String(length=80), nullable=False),
        sa.Column('region', sa.String(length=80), nullable=True),
        sa.Column('webhook_token', sa.String(length=64), nullable=False),
        sa.Column('status', sa.String(length=12), nullable=False),
        sa.Column('error', sa.String(length=500), nullable=True),
        sa.Column('checked_at', app.models.base.UTCDateTime(), nullable=True),
        sa.Column('provider_app_id', sa.String(length=80), nullable=True),
        sa.Column('created_by_id', sa.String(length=36), nullable=True),
        sa.Column('created_at', app.models.base.UTCDateTime(), nullable=False),
        sa.Column('updated_at', app.models.base.UTCDateTime(), nullable=False),
        sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], ondelete='CASCADE',
                                name='fk_voice_connections_organization_id_organizations'),
        sa.ForeignKeyConstraint(['application_id'], ['applications.id'], ondelete='CASCADE',
                                name='fk_voice_connections_application_id_applications'),
        sa.ForeignKeyConstraint(['created_by_id'], ['users.id'], ondelete='SET NULL',
                                name='fk_voice_connections_created_by_id_users'),
        sa.PrimaryKeyConstraint('id', name='pk_voice_connections'),
        sa.UniqueConstraint('webhook_token', name='uq_voice_connections_token'),
    )
    op.create_index('ix_voice_connections_app', 'voice_connections', ['application_id', 'status'])

    op.add_column('voice_caller_ids', sa.Column('connection_id', sa.String(length=36), nullable=True))
    op.add_column('voice_caller_ids', sa.Column('provider_ref', sa.String(length=80), nullable=True))
    op.add_column('voice_caller_ids', sa.Column('outbound', sa.Boolean(), nullable=False, server_default=sa.true()))
    op.create_foreign_key('fk_voice_caller_ids_connection_id_voice_connections', 'voice_caller_ids',
                          'voice_connections', ['connection_id'], ['id'], ondelete='CASCADE')
    op.create_index('ix_voice_caller_ids_connection', 'voice_caller_ids', ['connection_id'])

    op.add_column('voice_receptionists', sa.Column('caller_id_id', sa.String(length=36), nullable=True))
    op.create_foreign_key('fk_voice_receptionists_caller_id_id_voice_caller_ids', 'voice_receptionists',
                          'voice_caller_ids', ['caller_id_id'], ['id'], ondelete='CASCADE')
    op.create_unique_constraint('uq_voice_receptionists_caller', 'voice_receptionists', ['caller_id_id'])
    op.alter_column('voice_receptionists', 'phone_number_id', existing_type=sa.String(length=36), nullable=True)
    # Receptionists on retired platform numbers can't answer any more: show them as stopped, not "active".
    op.execute("UPDATE voice_receptionists SET status = 'lapsed' WHERE caller_id_id IS NULL AND status <> 'lapsed'")


def downgrade() -> None:
    # Receptionists on the business's own numbers have no platform number to go back to.
    op.execute("DELETE FROM voice_receptionists WHERE phone_number_id IS NULL")
    op.alter_column('voice_receptionists', 'phone_number_id', existing_type=sa.String(length=36), nullable=False)
    op.drop_constraint('fk_voice_receptionists_caller_id_id_voice_caller_ids', 'voice_receptionists',
                       type_='foreignkey')
    op.drop_constraint('uq_voice_receptionists_caller', 'voice_receptionists', type_='unique')
    op.drop_column('voice_receptionists', 'caller_id_id')
    op.drop_constraint('fk_voice_caller_ids_connection_id_voice_connections', 'voice_caller_ids', type_='foreignkey')
    op.drop_index('ix_voice_caller_ids_connection', table_name='voice_caller_ids')
    op.drop_column('voice_caller_ids', 'outbound')
    op.drop_column('voice_caller_ids', 'provider_ref')
    op.drop_column('voice_caller_ids', 'connection_id')
    op.drop_table('voice_connections')  # its indexes go with it (MariaDB won't drop one a foreign key still uses)
