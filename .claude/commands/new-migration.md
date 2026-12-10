---
description: Create the next numbered Alembic migration for a model change, following the project's write-migration skill
argument-hint: "<what changes, e.g. 'add deal_id to bookings'>"
---

Create a migration for: $ARGUMENTS

Current newest migration:
!`ls backend/migrations/versions | sort | tail -1`

Follow the `write-migration` skill: use the next number, the template, and the live-database rules. Change the
SQLAlchemy model to match. Then run `alembic upgrade head` on the dev database (signalcraft_dev), then
`downgrade -1`, then `upgrade head` again, and report the result.
