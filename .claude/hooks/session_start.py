# ruff: noqa: S603, S607  (runs fixed local tools - git, ruff - with argument lists and no shell)
"""SessionStart hook: what Claude prints here is added to its context at the start of every session.

Gives the current branch, uncommitted changes, the newest migration and whether the local servers are up, so
the first answer starts from the real state of the repo instead of guesses."""
import subprocess
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def git(*args: str) -> str:
    try:
        return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, timeout=10).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def up(url: str) -> str:
    try:
        with urllib.request.urlopen(url, timeout=1.5) as r:  # noqa: S310 (local dev URLs only)
            return "up" if r.status == 200 else f"HTTP {r.status}"
    except OSError:
        return "down"


def main() -> None:
    changed = [ln for ln in git("status", "--short").splitlines() if ln and not ln[3:].startswith(("reports/",
                                                                                                    "research_notes/"))]
    versions = sorted((ROOT / "backend" / "migrations" / "versions").glob("[0-9]*.py"))
    print("Lead Orbit session context")
    print(f"- Branch: {git('branch', '--show-current') or '?'}; last commit: {git('log', '-1', '--format=%h %s')}")
    print(f"- Uncommitted files: {len(changed)}")
    print(f"- Newest migration: {versions[-1].name if versions else 'none'}")
    print(f"- Local API :8010 {up('http://127.0.0.1:8010/api/v1/health')}; frontend :5173 {up('http://127.0.0.1:5173/')}")
    print("- Rules: CLAUDE.md. Commit/push only when the user says 'push'.")


if __name__ == "__main__":
    main()
