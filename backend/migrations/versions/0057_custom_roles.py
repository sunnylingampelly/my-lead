"""custom_roles: organizations' own roles (chosen permissions, optional own-records visibility) and the member link.

Revision ID: 0057
Revises: 0056
Create Date: 2026-12-10 18:00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import app.models.base

revision: str = '0057'
down_revision: str | None = '0056'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

DT = app.models.base.UTCDateTime


def upgrade() -> None:
    op.create_table(
        'custom_roles',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('organization_id', sa.String(length=36), nullable=False),
        sa.Column('name', sa.String(length=60), nullable=False),
        sa.Column('description', sa.String(length=300), nullable=True),
        sa.Column('permissions', sa.JSON(), nullable=False),
        sa.Column('own_records', sa.Boolean(), nullable=False),
        sa.Column('created_by_id', sa.String(length=36), nullable=True),
        sa.Column('created_at', DT(), nullable=False),
        sa.Column('updated_at', DT(), nullable=False),
        sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['created_by_id'], ['users.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('organization_id', 'name', name='uq_custom_roles_org_name'),
    )
    op.add_column('organization_members', sa.Column('custom_role_id', sa.String(length=36), nullable=True))
    op.create_foreign_key('fk_org_members_custom_role', 'organization_members', 'custom_roles', ['custom_role_id'],
                          ['id'], ondelete='SET NULL')


def downgrade() -> None:
    op.drop_constraint('fk_org_members_custom_role', 'organization_members', type_='foreignkey')
    op.drop_column('organization_members', 'custom_role_id')
    op.drop_table('custom_roles')
