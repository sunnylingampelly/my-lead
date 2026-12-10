---
description: Full pre-push check - backend lint and tests, frontend type check and build, line endings, nothing secret staged
allowed-tools: Bash, PowerShell, Read
---

Run every check the release needs and report a pass/fail table. Don't commit or push.

Current changes:
!`git status --short`

Steps (run the independent ones in parallel; the frontend build is slow, so run it in the background):
1. `cd backend && ./.venv/Scripts/ruff.exe check app tests`
2. The backend tests for the changed modules (`test-runner` agent).
3. `cd frontend && npx tsc -b`
4. `cd frontend && npm run build`
5. Line endings: each changed file keeps the CRLF/LF it had at HEAD.
6. Nothing from `.env*`, `reports/` or `research_notes/` is staged or about to be.

End with one line: "Ready to push" or "Not ready: <what failed>".
