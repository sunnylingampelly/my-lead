---
description: Start Lead Orbit locally — backend API (:8010) and frontend (:5173) together
allowed-tools: Bash, PowerShell
---

Start the Lead Orbit backend and frontend for local development, at the same time, then report the URLs.

Steps:

1. **Database.** Check MariaDB (XAMPP, `C:\xampp`) is listening on port 3306. If not, start it with
   `C:\xampp\mysql_start.bat` (run in the background) and wait until 3306 accepts connections. Use the dev
   database `signalcraft_dev` only — never touch any database named `live`.

2. **Backend (port 8010).** If something already listens on 8010 and `http://127.0.0.1:8010/api/v1/health`
   returns 200, leave it running. Otherwise start it **in the background** (no `--reload`):
   `D:\my-lead\backend\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8010 --timeout-graceful-shutdown 3`
   with working directory `D:\my-lead\backend`.

3. **Frontend (port 5173).** If something already listens on 5173 and serves the page, leave it running.
   Otherwise start it **in the background**: `npx vite --port 5173 --strictPort --host 127.0.0.1` with working
   directory `D:\my-lead\frontend`. Vite proxies `/api` and `/docs` to the backend on 8010.

Start steps 2 and 3 in the same turn (both as background commands) so they boot in parallel. Don't poll with
sleeps: wait with a short check loop until `http://127.0.0.1:8010/api/v1/health` returns 200 and
`http://127.0.0.1:5173/` returns 200 (give up after ~60 s and show the last lines of the failing server's output).

When both are up, reply briefly with:
- App: http://127.0.0.1:5173
- Super admin: http://127.0.0.1:5173/admin
- API docs: http://127.0.0.1:8010/docs
- Dev mailbox (simulated emails): http://127.0.0.1:5173/dev/mailbox

$ARGUMENTS
