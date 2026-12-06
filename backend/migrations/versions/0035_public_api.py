"""public API: API keys, outbound webhook endpoints and their delivery log; updated_at indexes for sync

Revision ID: 0035
Revises: 0034
Create Date: 2026-12-06 10:00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import app.models.base

revision: str = '0035'
down_revision: str | None = '0034'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _ts(name: str, nullable: bool = False) -> sa.Column:
    return sa.Column(name, app.models.base.UTCDateTime(), nullable=nullable)


def _tenant_fks(table: str) -> list:
    return [
        sa.ForeignKeyConstraint(['application_id'], ['applications.id'],
                                name=op.f(f'fk_{table}_application_id_applications'), ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'],
                                name=op.f(f'fk_{table}_organization_id_organizations'), ondelete='CASCADE'),
    ]


def upgrade() -> None:
    op.create_table(
        'api_keys',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('name', sa.String(length=120), nullable=False),
        sa.Column('key_prefix', sa.String(length=24), nullable=False),
        sa.Column('key_hash', sa.String(length=64), nullable=False),
        sa.Column('scopes', sa.JSON(), nullable=False),
        _ts('last_used_at', True),
        _ts('revoked_at', True),
        sa.Column('created_by_id', sa.String(length=36), nullable=True),
        sa.Column('organization_id', sa.String(length=36), nullable=False),
        sa.Column('application_id', sa.String(length=36), nullable=False),
        _ts('created_at'),
        _ts('updated_at'),
        *_tenant_fks('api_keys'),
        sa.ForeignKeyConstraint(['created_by_id'], ['users.id'],
                                name=op.f('fk_api_keys_created_by_id_users'), ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_api_keys')),
        sa.UniqueConstraint('key_hash', name='uq_api_keys_key_hash'),
    )
    op.create_index('ix_api_keys_app_created', 'api_keys', ['application_id', 'created_at'], unique=False)

    op.create_table(
        'webhook_endpoints',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('url', sa.String(length=2000), nullable=False),
        sa.Column('description', sa.String(length=200), nullable=True),
        sa.Column('secret_encrypted', sa.Text(), nullable=False),
        sa.Column('events', sa.JSON(), nullable=False),
        sa.Column('enabled', sa.Boolean(), nullable=False),
        sa.Column('failure_count', sa.Integer(), nullable=False),
        sa.Column('disabled_reason', sa.String(length=200), nullable=True),
        _ts('last_success_at', True),
        _ts('last_failure_at', True),
        sa.Column('created_by_id', sa.String(length=36), nullable=True),
        sa.Column('organization_id', sa.String(length=36), nullable=False),
        sa.Column('application_id', sa.String(length=36), nullable=False),
        _ts('created_at'),
        _ts('updated_at'),
        *_tenant_fks('webhook_endpoints'),
        sa.ForeignKeyConstraint(['created_by_id'], ['users.id'],
                                name=op.f('fk_webhook_endpoints_created_by_id_users'), ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_webhook_endpoints')),
    )
    op.create_index('ix_webhook_endpoints_app_enabled', 'webhook_endpoints', ['application_id', 'enabled'],
                    unique=False)

    op.create_table(
        'webhook_deliveries',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('endpoint_id', sa.String(length=36), nullable=False),
        sa.Column('event_id', sa.String(length=40), nullable=False),
        sa.Column('event_type', sa.String(length=40), nullable=False),
        sa.Column('payload', app.models.base.JSONText(), nullable=False),
        sa.Column('status', sa.String(length=12), nullable=False),
        sa.Column('attempts', sa.Integer(), nullable=False),
        _ts('next_attempt_at', True),
        _ts('last_attempt_at', True),
        sa.Column('response_status', sa.Integer(), nullable=True),
        sa.Column('response_body', sa.String(length=1000), nullable=True),
        sa.Column('error', sa.String(length=300), nullable=True),
        sa.Column('duration_ms', sa.Integer(), nullable=True),
        sa.Column('is_test', sa.Boolean(), nullable=False),
        sa.Column('organization_id', sa.String(length=36), nullable=False),
        sa.Column('application_id', sa.String(length=36), nullable=False),
        _ts('created_at'),
        *_tenant_fks('webhook_deliveries'),
        sa.ForeignKeyConstraint(['endpoint_id'], ['webhook_endpoints.id'],
                                name=op.f('fk_webhook_deliveries_endpoint_id_webhook_endpoints'), ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_webhook_deliveries')),
    )
    op.create_index('ix_webhook_deliveries_endpoint_created', 'webhook_deliveries', ['endpoint_id', 'created_at'],
                    unique=False)
    op.create_index('ix_webhook_deliveries_status_next', 'webhook_deliveries', ['status', 'next_attempt_at'],
                    unique=False)

    # "updated_since" sync queries of the public API.
    op.create_index('ix_contacts_app_updated', 'contacts', ['application_id', 'updated_at'], unique=False)
    op.create_index('ix_crm_deals_app_updated', 'crm_deals', ['application_id', 'updated_at'], unique=False)


def downgrade() -> None:
    op.drop_index('ix_crm_deals_app_updated', table_name='crm_deals')
    op.drop_index('ix_contacts_app_updated', table_name='contacts')
    # Indexes go with their tables (MariaDB refuses to drop one a foreign key still needs).
    op.drop_table('webhook_deliveries')
    op.drop_table('webhook_endpoints')
    op.drop_table('api_keys')
