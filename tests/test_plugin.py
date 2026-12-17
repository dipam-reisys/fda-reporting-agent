"""The packaged plugin must match the project's skills and subagent."""

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_plugin_is_built_from_the_current_skills():
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "build_plugin.py"), "--check"], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr


def test_marketplace_lists_the_plugin_at_the_package_version():
    market = json.loads((ROOT / ".claude-plugin" / "marketplace.json").read_text())
    plugin = json.loads((ROOT / "plugin" / ".claude-plugin" / "plugin.json").read_text())
    (entry,) = market["plugins"]
    assert entry["name"] == plugin["name"] == "fda-status" and entry["source"] == "./plugin"
    assert entry["version"] == plugin["version"] and f'version = "{plugin["version"]}"' in (ROOT / "pyproject.toml").read_text()
    assert (ROOT / "plugin" / "skills" / "publish" / "SKILL.md").read_text() == (ROOT / ".claude" / "skills" / "publish" / "SKILL.md").read_text()
