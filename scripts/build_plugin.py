#!/usr/bin/env python3
"""Package the project's skills and subagent as the `fda-status` Claude Code plugin.

    python scripts/build_plugin.py          # write plugin/ from .claude/
    python scripts/build_plugin.py --check  # exit 1 if plugin/ is out of date (CI)

Layout (the standard Claude Code plugin format; check it against the current
plugin docs before the first release):

    .claude-plugin/marketplace.json   this repo as the "fda-internal" marketplace
    plugin/.claude-plugin/plugin.json the plugin manifest, version from pyproject.toml
    plugin/skills/<name>/...          copied from .claude/skills/
    plugin/agents/<name>.md           copied from .claude/agents/

.claude/ stays the source; never edit plugin/ by hand. The skills run
`python -m fda_status` and read config/, so a lead still works in a clone of
this repo with the package installed; the plugin delivers prompt updates.
"""

from __future__ import annotations

import filecmp
import json
import re
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NAME = "fda-status"
MARKETPLACE = "fda-internal"
DESCRIPTION = "Drafts the SCAIL monthly status report from weekly and bi-weekly reports, with citations and lead approval."
OWNER = {"name": "SCAIL monthly status report team"}


def version() -> str:
    m = re.search(r'^version\s*=\s*"([^"]+)"', (ROOT / "pyproject.toml").read_text(encoding="utf-8"), re.M)
    return m.group(1) if m else "0.0.0"


def build(dest: Path) -> None:
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(ROOT / ".claude" / "skills", dest / "skills")
    shutil.copytree(ROOT / ".claude" / "agents", dest / "agents")
    (dest / ".claude-plugin").mkdir(parents=True)
    manifest = {"name": NAME, "version": version(), "description": DESCRIPTION, "author": OWNER}
    (dest / ".claude-plugin" / "plugin.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")


def marketplace() -> str:
    data = {
        "name": MARKETPLACE,
        "owner": OWNER,
        "plugins": [{"name": NAME, "source": "./plugin", "description": DESCRIPTION, "version": version()}],
    }
    return json.dumps(data, indent=2) + "\n"


def same_tree(a: Path, b: Path) -> bool:
    cmp = filecmp.dircmp(a, b)
    if cmp.left_only or cmp.right_only or cmp.diff_files or cmp.funny_files:
        return False
    _, mismatch, errors = filecmp.cmpfiles(a, b, cmp.common_files, shallow=False)
    return not mismatch and not errors and all(same_tree(a / d, b / d) for d in cmp.common_dirs)


def main(argv: list[str]) -> int:
    market = ROOT / ".claude-plugin" / "marketplace.json"
    if "--check" in argv:
        with tempfile.TemporaryDirectory() as tmp:
            fresh = Path(tmp) / "plugin"
            build(fresh)
            ok = (ROOT / "plugin").is_dir() and same_tree(fresh, ROOT / "plugin")
        ok = ok and market.is_file() and market.read_text(encoding="utf-8") == marketplace()
        print("plugin/ is up to date" if ok else "plugin/ is out of date: run python scripts/build_plugin.py")
        return 0 if ok else 1
    build(ROOT / "plugin")
    market.parent.mkdir(exist_ok=True)
    market.write_text(marketplace(), encoding="utf-8")
    print(f"built plugin/ ({NAME} {version()}) and .claude-plugin/marketplace.json")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
