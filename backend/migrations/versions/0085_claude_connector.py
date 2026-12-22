"""claude_connector: OAuth clients, authorization codes and approved connections for the Claude connector (MCP).

Revision ID: 0085
Revises: 0084
Create Date: 2026-12-22 18:00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import app.models.base

revision: str = '0085'
down_revision: str | None = '0084'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _ts(name: str, nullable: bool = False) -> sa.Column:
    return sa.Column(name, app.models.base.UTCDateTime(), nullable=nullable)


def _tenant(table: str) -> list:
    return [
        sa.Column('organization_id', sa.String(36), nullable=False),
        sa.Column('application_id', sa.String(36), nullable=False),
        sa.ForeignKeyConstraint(['application_id'], ['applications.id'],
                                name=op.f(f'fk_{table}_application_id_applications'), ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'],
                                name=op.f(f'fk_{table}_organization_id_organizations'), ondelete='CASCADE'),
    ]


def upgrade() -> None:
    op.create_table(
        'oauth_clients',
        sa.Column('id', sa.String(36), nullable=False),
        sa.Column('client_id', sa.String(64), nullable=False),
        sa.Column('client_name', sa.String(120), nullable=False),
        sa.Column('redirect_uris', sa.JSON(), nullable=False),
        _ts('last_used_at', True),
        _ts('created_at'),
        _ts('updated_at'),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_oauth_clients')),
        sa.UniqueConstraint('client_id', name='uq_oauth_clients_client_id'),
    )
    op.create_table(
        'oauth_codes',
        sa.Column('id', sa.String(36), nullable=False),
        sa.Column('code_hash', sa.String(64), nullable=False),
        sa.Column('client_id', sa.String(64), nullable=False),
        sa.Column('user_id', sa.String(36), nullable=False),
        sa.Column('redirect_uri', sa.String(2000), nullable=False),
        sa.Column('code_challenge', sa.String(128), nullable=False),
        sa.Column('scopes', sa.JSON(), nullable=False),
        _ts('expires_at'),
        _ts('used_at', True),
        _ts('created_at'),
        *_tenant('oauth_codes'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_oauth_codes_user_id_users'),
                                ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_oauth_codes')),
        sa.UniqueConstraint('code_hash', name='uq_oauth_codes_code_hash'),
    )
    op.create_table(
        'connector_grants',
        sa.Column('id', sa.String(36), nullable=False),
        sa.Column('user_id', sa.String(36), nullable=False),
        sa.Column('client_id', sa.String(64), nullable=False),
        sa.Column('client_name', sa.String(120), nullable=False),
        sa.Column('scopes', sa.JSON(), nullable=False),
        sa.Column('access_hash', sa.String(64), nullable=False),
        _ts('access_expires_at'),
        sa.Column('refresh_hash', sa.String(64), nullable=False),
        _ts('refresh_expires_at'),
        _ts('last_used_at', True),
        _ts('revoked_at', True),
        _ts('created_at'),
        _ts('updated_at'),
        *_tenant('connector_grants'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_connector_grants_user_id_users'),
                                ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_connector_grants')),
        sa.UniqueConstraint('access_hash', name='uq_connector_grants_access_hash'),
        sa.UniqueConstraint('refresh_hash', name='uq_connector_grants_refresh_hash'),
    )
    op.create_index('ix_connector_grants_app_user', 'connector_grants', ['application_id', 'user_id'], unique=False)


def downgrade() -> None:
    # Dropping the table drops its indexes (MariaDB won't drop ix_connector_grants_app_user alone: the
    # application_id foreign key needs it).
    op.drop_table('connector_grants')
    op.drop_table('oauth_codes')
    op.drop_table('oauth_clients')
