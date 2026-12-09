"""google_sheets: an application's Google Sheets connection and its feeds (events appended as spreadsheet rows).

Revision ID: 0055
Revises: 0054
Create Date: 2026-12-10 10:00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import app.models.base

revision: str = '0055'
down_revision: str | None = '0054'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

DT = app.models.base.UTCDateTime


def upgrade() -> None:
    op.create_table(
        'sheets_connections',
        sa.Column('application_id', sa.String(length=36), nullable=False),
        sa.Column('organization_id', sa.String(length=36), nullable=False),
        sa.Column('connected_by_id', sa.String(length=36), nullable=True),
        sa.Column('status', sa.String(length=12), nullable=False),
        sa.Column('account_email', sa.String(length=320), nullable=True),
        sa.Column('refresh_token_encrypted', sa.Text(), nullable=True),
        sa.Column('access_token_encrypted', sa.Text(), nullable=True),
        sa.Column('access_token_expires_at', DT(), nullable=True),
        sa.Column('last_error', sa.String(length=255), nullable=True),
        sa.Column('created_at', DT(), nullable=False),
        sa.Column('updated_at', DT(), nullable=False),
        sa.ForeignKeyConstraint(['application_id'], ['applications.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['connected_by_id'], ['users.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('application_id'),
    )
    op.create_table(
        'sheet_feeds',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('organization_id', sa.String(length=36), nullable=False),
        sa.Column('application_id', sa.String(length=36), nullable=False),
        sa.Column('name', sa.String(length=120), nullable=False),
        sa.Column('event', sa.String(length=40), nullable=False),
        sa.Column('form_id', sa.String(length=36), nullable=True),
        sa.Column('spreadsheet_id', sa.String(length=100), nullable=False),
        sa.Column('spreadsheet_url', sa.String(length=300), nullable=False),
        sa.Column('sheet_name', sa.String(length=100), nullable=False),
        sa.Column('columns', sa.JSON(), nullable=False),
        sa.Column('enabled', sa.Boolean(), nullable=False),
        sa.Column('rows_sent', sa.Integer(), nullable=False),
        sa.Column('last_row_at', DT(), nullable=True),
        sa.Column('last_error', sa.String(length=255), nullable=True),
        sa.Column('last_error_at', DT(), nullable=True),
        sa.Column('created_by_id', sa.String(length=36), nullable=True),
        sa.Column('created_at', DT(), nullable=False),
        sa.Column('updated_at', DT(), nullable=False),
        sa.ForeignKeyConstraint(['application_id'], ['applications.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['form_id'], ['lead_forms.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['created_by_id'], ['users.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_sheet_feeds_app_event', 'sheet_feeds', ['application_id', 'event', 'enabled'])


def downgrade() -> None:
    op.drop_table('sheet_feeds')
    op.drop_table('sheets_connections')
