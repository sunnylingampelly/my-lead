"""knowledge_embeddings: meaning-search vectors for chatbot knowledge chunks, and voice agents that use a
chatbot's training as their knowledge

Revision ID: 0029
Revises: 0028
Create Date: 2026-12-04 12:00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '0029'
down_revision: str | None = '0028'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('chat_knowledge_chunks', sa.Column('embedding', sa.LargeBinary(), nullable=True))
    op.add_column('chat_knowledge_chunks', sa.Column('embedding_model', sa.String(length=80), nullable=True))
    op.add_column('voice_agents', sa.Column('knowledge_bot_id', sa.String(length=36), nullable=True))
    op.create_foreign_key('fk_voice_agents_knowledge_bot', 'voice_agents', 'chat_bots', ['knowledge_bot_id'], ['id'],
                          ondelete='SET NULL')


def downgrade() -> None:
    op.drop_constraint('fk_voice_agents_knowledge_bot', 'voice_agents', type_='foreignkey')
    op.drop_column('voice_agents', 'knowledge_bot_id')
    op.drop_column('chat_knowledge_chunks', 'embedding_model')
    op.drop_column('chat_knowledge_chunks', 'embedding')
