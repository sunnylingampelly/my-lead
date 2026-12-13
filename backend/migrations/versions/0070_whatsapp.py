"""whatsapp: WhatsApp Business accounts, templates, conversations, campaigns and messages; WhatsApp opt-in on contacts.

Revision ID: 0070
Revises: 0069
Create Date: 2026-12-13 13:00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import app.models.base

revision: str = '0070'
down_revision: str | None = '0069'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

DT = app.models.base.UTCDateTime


def _tenant():
    return [sa.Column('organization_id', sa.String(36), sa.ForeignKey('organizations.id', ondelete='CASCADE'),
                      nullable=False),
            sa.Column('application_id', sa.String(36), sa.ForeignKey('applications.id', ondelete='CASCADE'),
                      nullable=False)]


def _stamps():
    return [sa.Column('created_at', DT(), nullable=False), sa.Column('updated_at', DT(), nullable=False)]


def upgrade() -> None:
    op.add_column('contacts', sa.Column('whatsapp_consent', sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column('contacts', sa.Column('whatsapp_unsubscribed_at', DT(), nullable=True))
    op.create_table(
        'wa_accounts', sa.Column('id', sa.String(36), primary_key=True), *_tenant(),
        sa.Column('waba_id', sa.String(64), nullable=False), sa.Column('phone_number_id', sa.String(64), nullable=False),
        sa.Column('display_phone', sa.String(40), nullable=True), sa.Column('verified_name', sa.String(200), nullable=True),
        sa.Column('quality_rating', sa.String(20), nullable=True), sa.Column('messaging_limit', sa.String(40), nullable=True),
        sa.Column('status', sa.String(20), nullable=False, server_default='connected'),
        sa.Column('access_token_encrypted', sa.Text(), nullable=True), sa.Column('pin_encrypted', sa.Text(), nullable=True),
        sa.Column('simulated', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column('connected_by_id', sa.String(36), sa.ForeignKey('users.id', ondelete='SET NULL'), nullable=True),
        sa.Column('last_error', sa.String(500), nullable=True), *_stamps(),
        sa.UniqueConstraint('application_id', name='uq_wa_accounts_app'))
    op.create_index('ix_wa_accounts_phone_number', 'wa_accounts', ['phone_number_id'])
    op.create_table(
        'wa_templates', sa.Column('id', sa.String(36), primary_key=True), *_tenant(),
        sa.Column('name', sa.String(120), nullable=False), sa.Column('language', sa.String(10), nullable=False),
        sa.Column('category', sa.String(20), nullable=False), sa.Column('components', sa.JSON(), nullable=False),
        sa.Column('variable_count', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('status', sa.String(20), nullable=False, server_default='draft'),
        sa.Column('meta_template_id', sa.String(40), nullable=True),
        sa.Column('rejected_reason', sa.String(500), nullable=True), sa.Column('submitted_at', DT(), nullable=True),
        sa.Column('created_by_id', sa.String(36), sa.ForeignKey('users.id', ondelete='SET NULL'), nullable=True),
        *_stamps(), sa.UniqueConstraint('application_id', 'name', 'language', name='uq_wa_templates_app_name_lang'))
    op.create_table(
        'wa_conversations', sa.Column('id', sa.String(36), primary_key=True), *_tenant(),
        sa.Column('account_id', sa.String(36), sa.ForeignKey('wa_accounts.id', ondelete='CASCADE'), nullable=False),
        sa.Column('contact_id', sa.String(36), sa.ForeignKey('contacts.id', ondelete='SET NULL'), nullable=True),
        sa.Column('wa_id', sa.String(32), nullable=False), sa.Column('profile_name', sa.String(200), nullable=True),
        sa.Column('status', sa.String(10), nullable=False, server_default='open'),
        sa.Column('assignee_id', sa.String(36), sa.ForeignKey('users.id', ondelete='SET NULL'), nullable=True),
        sa.Column('last_inbound_at', DT(), nullable=True), sa.Column('last_message_at', DT(), nullable=True),
        sa.Column('preview', sa.String(200), nullable=True),
        sa.Column('unread', sa.Integer(), nullable=False, server_default='0'), *_stamps(),
        sa.UniqueConstraint('application_id', 'wa_id', name='uq_wa_conversations_app_waid'))
    op.create_index('ix_wa_conversations_contact_id', 'wa_conversations', ['contact_id'])
    op.create_index('ix_wa_conversations_app_last', 'wa_conversations', ['application_id', 'last_message_at'])
    op.create_table(
        'wa_campaigns', sa.Column('id', sa.String(36), primary_key=True), *_tenant(),
        sa.Column('name', sa.String(160), nullable=False),
        sa.Column('template_id', sa.String(36), sa.ForeignKey('wa_templates.id', ondelete='SET NULL'), nullable=True),
        sa.Column('variables', sa.JSON(), nullable=False), sa.Column('audience', sa.JSON(), nullable=False),
        sa.Column('status', sa.String(20), nullable=False, server_default='draft'),
        sa.Column('hidden', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column('scheduled_at', DT(), nullable=True),
        sa.Column('recipient_count', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('excluded', sa.JSON(), nullable=False), sa.Column('currency', sa.String(3), nullable=True),
        sa.Column('launched_at', DT(), nullable=True), sa.Column('completed_at', DT(), nullable=True),
        sa.Column('error', sa.String(500), nullable=True),
        sa.Column('created_by_id', sa.String(36), sa.ForeignKey('users.id', ondelete='SET NULL'), nullable=True),
        *_stamps())
    op.create_index('ix_wa_campaigns_app_status', 'wa_campaigns', ['application_id', 'status'])
    op.create_table(
        'wa_messages', sa.Column('id', sa.String(36), primary_key=True), *_tenant(),
        sa.Column('conversation_id', sa.String(36), sa.ForeignKey('wa_conversations.id', ondelete='CASCADE'),
                  nullable=True),
        sa.Column('campaign_id', sa.String(36), sa.ForeignKey('wa_campaigns.id', ondelete='CASCADE'), nullable=True),
        sa.Column('contact_id', sa.String(36), sa.ForeignKey('contacts.id', ondelete='SET NULL'), nullable=True),
        sa.Column('to_wa_id', sa.String(32), nullable=True), sa.Column('direction', sa.String(3), nullable=False),
        sa.Column('kind', sa.String(20), nullable=False, server_default='text'), sa.Column('body', sa.Text(), nullable=True),
        sa.Column('template_id', sa.String(36), sa.ForeignKey('wa_templates.id', ondelete='SET NULL'), nullable=True),
        sa.Column('template_vars', sa.JSON(), nullable=True), sa.Column('media', sa.JSON(), nullable=True),
        sa.Column('category', sa.String(20), nullable=True),
        sa.Column('provider_message_id', sa.String(120), nullable=True),
        sa.Column('status', sa.String(12), nullable=False, server_default='queued'),
        sa.Column('error_code', sa.String(40), nullable=True), sa.Column('error_message', sa.String(500), nullable=True),
        sa.Column('attempts', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('fee', sa.Numeric(12, 4), nullable=False, server_default='0'),
        sa.Column('author_id', sa.String(36), sa.ForeignKey('users.id', ondelete='SET NULL'), nullable=True),
        sa.Column('created_at', DT(), nullable=False), sa.Column('sent_at', DT(), nullable=True),
        sa.Column('delivered_at', DT(), nullable=True), sa.Column('read_at', DT(), nullable=True),
        sa.Column('failed_at', DT(), nullable=True), sa.Column('next_attempt_at', DT(), nullable=True),
        sa.Column('claimed_at', DT(), nullable=True),
        sa.UniqueConstraint('campaign_id', 'contact_id', name='uq_wa_messages_campaign_contact'))
    op.create_index('ix_wa_messages_conversation', 'wa_messages', ['conversation_id', 'created_at'])
    op.create_index('ix_wa_messages_provider_id', 'wa_messages', ['provider_message_id'])
    op.create_index('ix_wa_messages_campaign_status', 'wa_messages', ['campaign_id', 'status'])


def downgrade() -> None:
    for t in ('wa_messages', 'wa_campaigns', 'wa_conversations', 'wa_templates', 'wa_accounts'):
        op.drop_table(t)  # drops their indexes too
    op.drop_column('contacts', 'whatsapp_unsubscribed_at')
    op.drop_column('contacts', 'whatsapp_consent')
