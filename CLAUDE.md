# Lead Orbit: notes for Claude Code

Lead Orbit (internal code name `signalcraft`) is a multi-tenant sales and lead-generation SaaS, India first, at
leadorbit.si. It covers lead forms, CRM pipelines, quotes with UPI payment links, email marketing, cold outreach,
website chat, AI voice calls, bookings with built-in video meetings (Lead Orbit Meet), automation, an AI Team
(assistant and agents), and wallet billing (Starter/Pro, INR). Deeper reference: `docs/TECHNICAL_OVERVIEW.md`.

## Layout
- `backend/`: FastAPI, SQLAlchemy 2, MariaDB, Alembic, Celery and Redis. Code is `app/api/v1` (routes, thin) →
  `app/services/<module>` (logic) → `app/models`.
- `frontend/`: React 18, Vite, TypeScript, Tailwind and TanStack Query. `src/modules/<module>`, `src/api/<module>.ts`.
- `integrations/`: Zapier and Make apps. `docs/`: technical overview.

## Commands
- Run locally: `/dev` (API on 127.0.0.1:8010 without reload, so restart it after backend changes; Vite on :5173).
- Tests: `/test [files]`. The env for test runs is in `.claude/agents/test-runner.md`. Never run two pytest processes at once.
- Before a push: `/check`. Review: `/review`. Release: the `release` skill, only when the user says "push".

## Rules
- **Commit or push only when the user says "push".** Commit messages end with the Co-Authored-By line.
- **Databases:** dev is `signalcraft_dev` and tests use `signalcraft_test_outreach`. Never touch a database named `live`.
- **Secrets:** never read, print or commit `.env*`. Tests never send real email or payments, and never call real AI.
- **AI:** OpenRouter is the only AI provider (`OPENROUTER_API_KEY`, models chosen by OpenRouter id). Every AI
  call is metered from the wallet at about 3x cost. AI proposes changes and a person confirms them.
- **Product:** customer-facing text says "Lead Orbit". No SMS in the UI. WhatsApp (Meta Cloud API) is live
  and promoted on the marketing site (`WHATSAPP_ENABLED`, on by default, is its kill switch). No new npm dependencies
  without the user's OK.
- **Files:** keep each file's CRLF/LF as it is at HEAD. `reports/` and `research_notes/` stay local.
- **Frontend:** `npx tsc -b` must pass (the deploy runs it).
- **Migrations:** numbered (`0061_...`). Never edit a committed one; see the `write-migration` skill.
- **Events:** to let other modules react to something, use the `add-crm-event` skill.
- **Claude connector:** `/mcp` (`services/connector/`) has no tool that sends messages, deletes or spends wallet
  money. Keep it that way: new tools go through the app's own services and respect the connection's scopes.

## Claude Code setup in this repo (`.claude/`)
- Agents: `backend-reviewer`, `security-auditor`, `frontend-checker`, `test-runner`, `ai-feature-architect`.
- Skills: `add-crm-event`, `write-migration`, `release`.
- Commands: `/dev`, `/test`, `/check`, `/review`, `/explain`, `/new-migration`.
- Hooks (`settings.json`):
  - SessionStart prints the repo state.
  - Before shell commands: blocks the live DB, force-push, staging secrets and destructive git.
  - Before edits: blocks `.env`, lock files and committed migrations.
  - After edits: runs ruff and the line-ending check.
