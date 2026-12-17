"""The PreToolUse hook blocks lead-only commands wherever they appear in a Bash call."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
HOOK = ROOT / ".claude" / "hooks" / "block_lead_only.py"
CLI = "fda_" + "status"  # split so this file's text never trips the hook itself


def run(command: str, tool: str = "Bash") -> int:
    event = {"tool_name": tool, "tool_input": {"command": command}}
    return subprocess.run([sys.executable, str(HOOK)], input=json.dumps(event), capture_output=True, text=True).returncode


@pytest.mark.parametrize(
    "command",
    [
        f"python -m {CLI} purge",
        f"ls && .venv/bin/python -m {CLI} purge --dry-run",
        f"cd x; python3 -m {CLI} --root /tmp/r notify 2026-11",
        f"bash -c 'python -m {CLI} notify 2026-11'",
    ],
)
def test_blocks_purge_and_notify_anywhere(command):
    assert run(command) == 2


@pytest.mark.parametrize("command", [f"python -m {CLI} merge 2026-11", f"grep -n purge {CLI}/purge.py", f"echo {CLI} purge-notes"])
def test_allows_everything_else(command):
    assert run(command) == 0


def test_other_tools_pass_through():
    assert run(f"python -m {CLI} purge", tool="Read") == 0


def test_settings_register_the_hook_for_bash():
    hooks = json.loads((ROOT / ".claude" / "settings.json").read_text())["hooks"]["PreToolUse"]
    assert hooks[0]["matcher"] == "Bash" and "block_lead_only.py" in hooks[0]["hooks"][0]["command"]
