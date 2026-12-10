---
name: release
description: Ship Lead Orbit - run the pre-push checks, commit on feature/platform-v2, merge to main through a temporary worktree, push, and hand the user the production deploy commands. Use only when the user explicitly says "push" or "release".
disable-model-invocation: true
---

# Releasing

Run this only after the user says "push". Committing and pushing are the user's decision.

## 1. Checks (stop at the first failure and report it)
1. Backend lint: `cd backend && ./.venv/Scripts/ruff.exe check app tests`
2. Backend tests for the changed modules (the `test-runner` agent).
3. Frontend: `cd frontend && npx tsc -b`, then `npm run build` (the deploy runs `tsc -b`).
4. Line endings: every changed file keeps the CRLF/LF it has at HEAD.
5. `git status --short`: nothing from `reports/`, `research_notes/` or `.env*` is staged.

## 2. Commit on the feature branch
```
git add backend frontend docs integrations .claude CLAUDE.md
git commit -m "<what users get, in plain words>

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
git push -q origin feature/platform-v2
```

## 3. Merge to main through a temporary worktree (the working copy stays on the feature branch)
```
WT="<scratchpad>/main-wt"
git worktree add -q "$WT" main && cd "$WT" && git pull -q --ff-only origin main \
  && git merge -q --no-ff feature/platform-v2 -m "Merge feature/platform-v2: <summary>" \
  && git push -q origin main && cd - && git worktree remove "$WT"
```

## 4. Give the user the deploy commands (they run them on the server)
```
cd /var/www/my-lead
sudo git checkout -- frontend/nginx.conf
sudo git pull origin main
sudo docker compose -f docker-compose.prod.yml --env-file .env.production up -d --build
```
If git reports "dubious ownership": `sudo git config --global --add safe.directory /var/www/my-lead`.
Mention any new migrations (they run when the container starts) and any new `.env.production` settings.
