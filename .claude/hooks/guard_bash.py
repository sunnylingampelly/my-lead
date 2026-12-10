"""PreToolUse hook for Bash and PowerShell: blocks commands that could hurt production data or the repo.

Claude Code sends the tool call as JSON on stdin. Exit code 2 blocks the call, and the message on stderr goes back
to Claude so it can choose a safer command. Exit code 0 lets the call run."""
import json
import re
import sys

RULES = [
    (r"(3306/live\b|\buse\s+live\b|\bdatabase\s+live\b|-D\s*live\b|\bdrop\s+database\b)",
     "Touches the `live` database or drops a database. Use signalcraft_dev (or the test DB) only."),
    (r"git\s+push\b[^\n]*(--force\b|-f\b|--force-with-lease\b)",
     "Force-push rewrites shared history. Push normally, or ask the user first."),
    (r"git\s+(reset\s+--hard|clean\s+-[a-z]*f|checkout\s+--\s+\.)",
     "Throws away uncommitted work. Look at what would be lost first and ask the user."),
    (r"\brm\s+-[a-z]*r[a-z]*f?\s+(/|~|\.|\*|backend\b|frontend\b)(\s|$)",
     "Recursive delete of a top-level folder."),
    (r"git\s+add\b[^\n;&|]*(\.env\b|\.env\.|credentials|secret|\.pem\b|\.key\b)",
     "Stages a file that may hold secrets. Never commit .env or credential files."),
    (r"git\s+add\b[^\n;&|]*\b(reports|research_notes)/",
     "reports/ and research_notes/ stay local: don't commit them."),
    (r"python(3)?(\.exe)?\s+-\s*($|[;&|])",
     "`python -` opens an interactive REPL and hangs. Write a script file and run it."),
]


def main() -> int:
    try:
        data = json.load(sys.stdin)
    except ValueError:
        return 0
    cmd = str((data.get("tool_input") or {}).get("command") or "")
    for pattern, why in RULES:
        if re.search(pattern, cmd, re.IGNORECASE | re.MULTILINE):
            print(f"Blocked by .claude/hooks/guard_bash.py: {why}", file=sys.stderr)
            return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
