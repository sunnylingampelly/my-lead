---
name: write-migration
description: Write an Alembic migration for a Lead Orbit model change (new table, column or index) that is safe to deploy on a live MariaDB database. Use whenever a SQLAlchemy model in backend/app/models changes.
---

# Writing a migration

Migrations live in `backend/migrations/versions/` and are numbered: `0061_task_overdue_alert.py` has
`revision = '0061'` and `down_revision = '0060'`. Find the current head with
`ls backend/migrations/versions | sort | tail -1`, then write the next number by hand. Don't use autogenerate;
it picks up noise.

## Template
```python
"""<short_name>: <one line on why>.

Revision ID: 0062
Revises: 0061
Create Date: <YYYY-MM-DD HH:MM:SS>
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import app.models.base

revision: str = '0062'
down_revision: str | None = '0061'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('crm_quote_settings', sa.Column('auto_deal_rules', sa.Boolean(), nullable=False,
                                                  server_default=sa.true()))


def downgrade() -> None:
    op.drop_column('crm_quote_settings', 'auto_deal_rules')
```

## Rules for a live database
- A new column is `nullable=True`, or has a `server_default`, so existing rows stay valid with no lock-heavy
  backfill.
- Timestamps use `app.models.base.UTCDateTime()`, and JSON uses the model's JSON type, to match the models.
- Ids are `sa.String(36)` UUIDs. Foreign keys say `ondelete=` (CASCADE for owned rows, SET NULL for links).
- Name indexes `ix_<table>_<cols>` and unique constraints `uq_<table>_<cols>`.
- Never edit a migration that is already committed: a hook blocks it. Add a new one.
- `downgrade()` must undo `upgrade()` exactly.

## Check
```
cd backend && ./.venv/Scripts/python.exe -m alembic upgrade head      # dev DB signalcraft_dev
./.venv/Scripts/python.exe -m alembic downgrade -1 && ./.venv/Scripts/python.exe -m alembic upgrade head
```
The test suite builds its database by running these migrations (`tests/conftest.py`), so a broken migration
fails every test. Run the tests for the module you changed. Production runs `alembic upgrade head` in its
migrate container (`docker-compose.prod.yml`) on every deploy.
