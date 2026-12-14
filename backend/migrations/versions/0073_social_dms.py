"""social_dms: Messenger and Instagram DMs in the inbox (connected Pages, conversations, messages).

Revision ID: 0073
Revises: 0072
Create Date: 2026-12-14 12:00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import app.models.base

revision: str = '0073'
down_revision: str | None = '0072'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

DT = app.models.base.UTCDateTime


def _tenant() -> list:
    return [sa.Column('organization_id', sa.String(36), sa.ForeignKey('organizations.id', ondelete='CASCADE'),
                      nullable=False),
            sa.Column('application_id', sa.String(36), sa.ForeignKey('applications.id', ondelete='CASCADE'),
                      nullable=False)]


def upgrade() -> None:
    op.create_table(
        'social_accounts', sa.Column('id', sa.String(36), primary_key=True), *_tenant(),
        sa.Column('page_id', sa.String(64), nullable=True), sa.Column('page_name', sa.String(200), nullable=True),
        sa.Column('page_token_encrypted', sa.Text(), nullable=True),
        sa.Column('ig_user_id', sa.String(64), nullable=True), sa.Column('ig_username', sa.String(100), nullable=True),
        sa.Column('messenger_enabled', sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column('instagram_enabled', sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column('simulated', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column('status', sa.String(20), nullable=False, server_default='pending'),
        sa.Column('last_error', sa.String(500), nullable=True),
        sa.Column('pending_pages_encrypted', sa.Text(), nullable=True),
        sa.Column('pending_expires_at', DT(), nullable=True),
        sa.Column('connected_by_id', sa.String(36), sa.ForeignKey('users.id', ondelete='SET NULL'), nullable=True),
        sa.Column('last_message_at', DT(), nullable=True),
        sa.Column('created_at', DT(), nullable=False), sa.Column('updated_at', DT(), nullable=False))
    op.create_index('ix_social_accounts_page', 'social_accounts', ['page_id'])
    op.create_index('ix_social_accounts_ig', 'social_accounts', ['ig_user_id'])
    op.create_index('ix_social_accounts_app', 'social_accounts', ['application_id', 'status'])

    op.create_table(
        'social_conversations', sa.Column('id', sa.String(36), primary_key=True), *_tenant(),
        sa.Column('account_id', sa.String(36), sa.ForeignKey('social_accounts.id', ondelete='CASCADE'),
                  nullable=False),
        sa.Column('channel', sa.String(12), nullable=False),
        sa.Column('external_user_id', sa.String(64), nullable=False),
        sa.Column('contact_id', sa.String(36), sa.ForeignKey('contacts.id', ondelete='SET NULL'), nullable=True),
        sa.Column('name', sa.String(200), nullable=True), sa.Column('username', sa.String(100), nullable=True),
        sa.Column('status', sa.String(10), nullable=False, server_default='open'),
        sa.Column('assignee_id', sa.String(36), sa.ForeignKey('users.id', ondelete='SET NULL'), nullable=True),
        sa.Column('last_inbound_at', DT(), nullable=True), sa.Column('last_message_at', DT(), nullable=True),
        sa.Column('preview', sa.String(200), nullable=True),
        sa.Column('unread', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('closed_at', DT(), nullable=True),
        sa.Column('created_at', DT(), nullable=False), sa.Column('updated_at', DT(), nullable=False),
        sa.UniqueConstraint('account_id', 'channel', 'external_user_id',
                            name='uq_social_conversations_account_channel_user'))
    op.create_index('ix_social_conversations_app_last', 'social_conversations',
                    ['application_id', 'status', 'last_message_at'])
    op.create_index('ix_social_conversations_contact_id', 'social_conversations', ['contact_id'])
    op.create_index('ix_social_conversations_assignee_id', 'social_conversations', ['assignee_id'])

    op.create_table(
        'social_messages', sa.Column('id', sa.String(36), primary_key=True), *_tenant(),
        sa.Column('conversation_id', sa.String(36), sa.ForeignKey('social_conversations.id', ondelete='CASCADE'),
                  nullable=True),
        sa.Column('direction', sa.String(3), nullable=False),
        sa.Column('body', sa.Text(), nullable=True),
        sa.Column('attachments', sa.JSON(), nullable=True),
        sa.Column('external_id', sa.String(200), nullable=True),
        sa.Column('status', sa.String(12), nullable=False, server_default='sent'),
        sa.Column('error_message', sa.String(500), nullable=True),
        sa.Column('tag', sa.String(20), nullable=True),
        sa.Column('author_id', sa.String(36), sa.ForeignKey('users.id', ondelete='SET NULL'), nullable=True),
        sa.Column('created_at', DT(), nullable=False),
        sa.UniqueConstraint('application_id', 'external_id', name='uq_social_messages_app_external'))
    op.create_index('ix_social_messages_conversation', 'social_messages', ['conversation_id', 'created_at'])


def downgrade() -> None:
    op.drop_table('social_messages')
    op.drop_table('social_conversations')
    op.drop_table('social_accounts')
