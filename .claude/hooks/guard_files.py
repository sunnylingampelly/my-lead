# ruff: noqa: S603, S607  (runs fixed local tools - git, ruff - with argument lists and no shell)
"""PreToolUse hook for Edit and Write: keeps secrets and generated files out of Claude's edits.

Blocks writing .env files (real keys live there), lock files (no new npm dependencies without the user) and
already-applied Alembic migrations (a deployed migration must never change; add a new one)."""
import json
import re
import subprocess
import sys
from pathlib import Path

SECRET = re.compile(r"(^|[\\/])\.env(\.[\w-]+)?$|credentials\.json$|\.pem$|id_rsa", re.I)
LOCKS = re.compile(r"(^|[\\/])(package-lock\.json|pnpm-lock\.yaml|yarn\.lock)$", re.I)
MIGRATION = re.compile(r"backend[\\/]migrations[\\/]versions[\\/][^\\/]+\.py$", re.I)


def committed(path: str) -> bool:
    """True when this migration is already in git (so it may be deployed)."""
    try:
        out = subprocess.run(["git", "ls-files", "--error-unmatch", path], capture_output=True, timeout=5)
        return out.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def main() -> int:
    try:
        data = json.load(sys.stdin)
    except ValueError:
        return 0
    path = str((data.get("tool_input") or {}).get("file_path") or "")
    name = Path(path).name
    if SECRET.search(path) and not name.endswith(".example"):
        print("Blocked: this file holds secrets. Ask the user to change it themselves.", file=sys.stderr)
        return 2
    if LOCKS.search(path):
        print("Blocked: lock files change only through npm install, and new dependencies need the user's OK.",
              file=sys.stderr)
        return 2
    if MIGRATION.search(path) and committed(path):
        print("Blocked: this migration is committed and may already be deployed. Write a new migration instead.",
              file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
