"""free prospects: open-data discovery (OSM, Wikidata, GeoNames, local Overture places), provenance for every value,
crawl status, free email checks, lead-score breakdown. Paid providers (DataForSEO, Reoon, ZeroBounce) are gone;
older rows that name them still display.

Revision ID: 0046
Revises: 0045
Create Date: 2026-12-06 20:00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import app.models.base

revision: str = '0046'
down_revision: str | None = '0045'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

DT = app.models.base.UTCDateTime
JT = app.models.base.JSONText


def upgrade() -> None:
    # Companies: a website may not be known yet (found later, or "Not Found").
    op.alter_column('prospect_companies', 'domain', existing_type=sa.String(length=253), nullable=True)
    for col in (
        sa.Column('dedupe_key', sa.String(length=255), nullable=True),
        sa.Column('phone_valid', sa.Boolean(), nullable=True),
        sa.Column('phone_type', sa.String(length=20), nullable=True),
        sa.Column('industry', sa.String(length=120), nullable=True),
        sa.Column('employees', sa.Integer(), nullable=True),
        sa.Column('latitude', sa.Float(), nullable=True),
        sa.Column('longitude', sa.Float(), nullable=True),
        sa.Column('logo_url', sa.String(length=500), nullable=True),
        sa.Column('sources', JT(), nullable=True),
        sa.Column('field_sources', JT(), nullable=True),
        sa.Column('crawl_pages', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('crawl_log', JT(), nullable=True),
        sa.Column('score_breakdown', JT(), nullable=True),
    ):
        op.add_column('prospect_companies', col)
    op.create_index('ix_prospect_companies_dedupe', 'prospect_companies', ['application_id', 'dedupe_key'])

    op.alter_column('prospect_people', 'email_status', existing_type=sa.String(length=12), type_=sa.String(length=16),
                    existing_nullable=False)
    op.add_column('prospect_people', sa.Column('email_source_url', sa.String(length=500), nullable=True))
    op.add_column('prospect_people', sa.Column('email_checks', JT(), nullable=True))
    op.add_column('prospect_people', sa.Column('method', sa.String(length=20), nullable=True))
    op.add_column('prospect_people', sa.Column('linkedin_url', sa.String(length=500), nullable=True))

    op.add_column('prospect_runs', sa.Column('stats', JT(), nullable=True))
    op.add_column('prospect_email_domains', sa.Column('has_a', sa.Boolean(), nullable=True))

    op.create_table(
        'prospect_facts',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('company_id', sa.String(length=36), nullable=False),
        sa.Column('kind', sa.String(length=16), nullable=False),
        sa.Column('value', sa.String(length=500), nullable=False),
        sa.Column('label', sa.String(length=160), nullable=True),
        sa.Column('status', sa.String(length=16), nullable=True),
        sa.Column('detail', JT(), nullable=True),
        sa.Column('source', sa.String(length=20), nullable=False),
        sa.Column('source_url', sa.String(length=500), nullable=True),
        sa.Column('method', sa.String(length=24), nullable=True),
        sa.Column('found_at', DT(), nullable=False),
        sa.Column('organization_id', sa.String(length=36), nullable=False),
        sa.Column('application_id', sa.String(length=36), nullable=False),
        sa.ForeignKeyConstraint(['company_id'], ['prospect_companies.id'],
                                name=op.f('fk_prospect_facts_company_id_prospect_companies'), ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'],
                                name=op.f('fk_prospect_facts_organization_id_organizations'), ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['application_id'], ['applications.id'],
                                name=op.f('fk_prospect_facts_application_id_applications'), ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_prospect_facts')),
    )
    op.create_index('ix_prospect_facts_company', 'prospect_facts', ['company_id', 'kind'])

    op.create_table(
        'prospect_places',
        sa.Column('id', sa.String(length=64), nullable=False),
        sa.Column('name', sa.String(length=200), nullable=False),
        sa.Column('category', sa.String(length=120), nullable=True),
        sa.Column('categories', sa.String(length=500), nullable=True),
        sa.Column('website', sa.String(length=500), nullable=True),
        sa.Column('phone', sa.String(length=40), nullable=True),
        sa.Column('email', sa.String(length=254), nullable=True),
        sa.Column('socials', JT(), nullable=True),
        sa.Column('address', sa.String(length=500), nullable=True),
        sa.Column('city', sa.String(length=100), nullable=True),
        sa.Column('region', sa.String(length=100), nullable=True),
        sa.Column('country', sa.String(length=2), nullable=True),
        sa.Column('latitude', sa.Float(), nullable=False),
        sa.Column('longitude', sa.Float(), nullable=False),
        sa.Column('confidence', sa.Float(), nullable=True),
        sa.Column('release', sa.String(length=40), nullable=True),
        sa.Column('imported_at', DT(), nullable=False),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_prospect_places')),
    )
    op.create_index('ix_prospect_places_geo', 'prospect_places', ['country', 'latitude', 'longitude'])

    # Searches that asked for the removed paid source now use every free source.
    op.execute("UPDATE prospect_searches SET source = 'auto' WHERE source = 'dataforseo'")


def downgrade() -> None:
    op.drop_index('ix_prospect_places_geo', table_name='prospect_places')
    op.drop_table('prospect_places')
    op.drop_table('prospect_facts')
    op.drop_column('prospect_email_domains', 'has_a')
    op.drop_column('prospect_runs', 'stats')
    for col in ('linkedin_url', 'method', 'email_checks', 'email_source_url'):
        op.drop_column('prospect_people', col)
    op.alter_column('prospect_people', 'email_status', existing_type=sa.String(length=16), type_=sa.String(length=12),
                    existing_nullable=False)
    op.drop_index('ix_prospect_companies_dedupe', table_name='prospect_companies')
    for col in ('score_breakdown', 'crawl_log', 'crawl_pages', 'field_sources', 'sources', 'logo_url', 'longitude',
                'latitude', 'employees', 'industry', 'phone_type', 'phone_valid', 'dedupe_key'):
        op.drop_column('prospect_companies', col)
    op.execute("DELETE FROM prospect_companies WHERE domain IS NULL")
    op.alter_column('prospect_companies', 'domain', existing_type=sa.String(length=253), nullable=False)
