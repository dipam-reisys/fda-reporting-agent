#!/usr/bin/env python3
"""PreToolUse hook: Claude may not run the lead-only or schedule-only commands.

The permission deny rules in .claude/settings.json match only a command that
starts with them; this hook catches `fda_status purge` and `fda_status notify`
anywhere in a Bash command (chained with &&, ;, |, in a subshell or a script
line). Exit code 2 blocks the call and tells Claude why.

    purge   deletes published months' work/ (a lead or the scheduled job runs it)
    notify  posts to Teams (only scripts/headless-run.sh runs it)
"""

import json
import re
import sys

BLOCKED = re.compile(r"\bfda_status\b[\s\"']+(?:--root\s+\S+\s+)?(purge|notify)(?![\w-])")


def main() -> int:
    try:
        event = json.load(sys.stdin)
    except (json.JSONDecodeError, ValueError):
        return 0
    if event.get("tool_name") != "Bash":
        return 0
    command = (event.get("tool_input") or {}).get("command") or ""
    m = BLOCKED.search(command)
    if m:
        print(
            f"Blocked: `fda_status {m.group(1)}` is for a lead or the scheduled script, not Claude "
            "(CLAUDE.md). Tell the lead what to run instead.",
            file=sys.stderr,
        )
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
