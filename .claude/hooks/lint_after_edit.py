# ruff: noqa: S603, S607  (runs fixed local tools - git, ruff - with argument lists and no shell)
"""PostToolUse hook for Edit and Write: lints the file Claude just changed, so mistakes are fixed straight away.

* Python (backend): ruff on that one file.
* Every text file: line endings must match the file's version in git (the repo mixes CRLF and LF files, and a
  silent change makes a whole-file diff).
Exit code 2 sends the problems back to Claude as feedback; the edit itself has already happened."""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RUFF = ROOT / "backend" / ".venv" / ("Scripts/ruff.exe" if sys.platform == "win32" else "bin/ruff")


def ruff(path: Path) -> str:
    if not RUFF.exists():
        return ""
    out = subprocess.run([str(RUFF), "check", "--quiet", str(path)], cwd=ROOT / "backend", capture_output=True,
                         text=True, timeout=30)
    return out.stdout.strip() if out.returncode else ""


def eol_changed(path: Path) -> str:
    rel = path.resolve().relative_to(ROOT).as_posix()
    head = subprocess.run(["git", "show", f"HEAD:{rel}"], cwd=ROOT, capture_output=True, timeout=10)
    if head.returncode != 0:
        return ""  # a new file: nothing to compare with
    was_crlf = b"\r\n" in head.stdout
    now = path.read_bytes()
    is_crlf = b"\r\n" in now
    lone_lf = now.replace(b"\r\n", b"").count(b"\n")
    if was_crlf and lone_lf:
        return f"{rel} was CRLF at HEAD but now has {lone_lf} LF-only lines. Keep CRLF."
    if not was_crlf and is_crlf:
        return f"{rel} was LF at HEAD but now has CRLF lines. Keep LF."
    return ""


def main() -> int:
    try:
        data = json.load(sys.stdin)
    except ValueError:
        return 0
    raw = str((data.get("tool_input") or {}).get("file_path") or "")
    if not raw:
        return 0
    path = Path(raw)
    if not path.is_file():
        return 0
    try:
        path.resolve().relative_to(ROOT)
    except ValueError:
        return 0  # outside the project
    problems = []
    if path.suffix == ".py" and "backend" in path.parts:
        problems.append(ruff(path))
    if path.suffix in {".py", ".ts", ".tsx", ".md", ".json", ".css", ".html", ".yml", ".yaml"}:
        problems.append(eol_changed(path))
    problems = [p for p in problems if p]
    if problems:
        print("\n".join(problems), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
