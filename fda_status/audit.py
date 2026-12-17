"""Append-only audit trail: one JSON line per command in audit.log (git-ignored)."""

from __future__ import annotations

import getpass
import json
import os
from datetime import datetime, timezone
from pathlib import Path


def record(root: Path, command: str, month: str | None, **details) -> None:
    entry = {
        "at": datetime.now(timezone.utc).isoformat(),
        "user": getpass.getuser(),
        "command": command,
        "month": month,
        "model": os.environ.get("ANTHROPIC_MODEL"),  # set by managed settings when run under Claude Code
        **details,
    }
    with (Path(root) / "audit.log").open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry) + "\n")
