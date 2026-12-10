---
description: Review the current changes with three specialist agents in parallel (backend, security, frontend) and merge their findings
argument-hint: "[optional focus, e.g. 'payments' or a file path]"
---

Review the uncommitted changes in this repository. Focus: $ARGUMENTS

1. Run `git status --short` and `git diff --stat HEAD` to see what changed (ignore `reports/` and `research_notes/`).
2. In a single message, start these agents in parallel, each with the list of changed files and the focus above:
   - `backend-reviewer`, if anything under `backend/` changed
   - `security-auditor`, always
   - `frontend-checker`, if anything under `frontend/` changed
3. When they finish, merge their findings into one list:
   - Remove duplicates (keep the most specific).
   - Before reporting a finding, check it yourself by reading the code at the cited line. Drop any finding you
     can't confirm, and say how many you dropped.
   - Rank by severity: bugs and security first, then risks, then nits.
4. Reply with a short table (severity, file:line, problem, fix) and say which findings you would fix now.
   Don't edit anything until the user says so.
