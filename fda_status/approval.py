"""/approve, /publish and lead overrides.

- approve: hashes a team section or the final report and records who approved it.
- publish: copies the approved report to the SharePoint publish folder and writes
  the month's fact ledger to history/. Refuses unless the file on disk still
  matches the hash that was approved. Only a person runs it (the skills set
  disable-model-invocation, and headless runs never call it).
- override: records a lead's correction ("the log is correct; 2 hours") so the
  draft and the ledger carry it with the lead's note.
"""

from __future__ import annotations

import hashlib
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path

from .config import Config, check_month


class Refused(Exception):
    """The action is not allowed in the current state; the message says why."""


def report_path(cfg: Config, month: str) -> Path:
    return cfg.month_dir("out", month) / f"FDA_Monthly_Status_{check_month(month)}.docx"


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _load(path: Path) -> list:
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else []


def _append(path: Path, entry: dict) -> None:
    items = _load(path)
    items.append(entry)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(items, indent=2), encoding="utf-8")


def approve(cfg: Config, month: str, target: str, by: str) -> dict:
    if not by.strip():
        raise Refused("an approver name is required (--by)")
    if target == "report":
        path = report_path(cfg, month)
    else:
        if target not in cfg.teams:
            raise Refused(f"{target!r} is neither 'report' nor a team in teams.yaml")
        path = cfg.month_dir("work", month) / "sections" / f"{target}.md"
    if not path.is_file():
        raise Refused(f"nothing to approve: {path} does not exist")
    entry = {"target": target, "path": str(path), "sha256": _sha(path), "by": by, "at": _now()}
    _append(cfg.month_dir("work", month) / "approvals.json", entry)
    return entry


def override(cfg: Config, month: str, item: str, value: str, note: str, by: str) -> dict:
    if not (item and value and by):
        raise Refused("item, value and --by are required")
    entry = {"item": item, "value": value, "note": note, "by": by, "at": _now()}
    _append(cfg.month_dir("work", month) / "overrides.json", entry)
    return entry


def publish(cfg: Config, month: str, by: str, replace: bool = False) -> dict:
    report = report_path(cfg, month)
    if not report.is_file():
        raise Refused(f"no report to publish: {report} does not exist")
    work = cfg.month_dir("work", month)
    approvals = [a for a in _load(work / "approvals.json") if a["target"] == "report"]
    if not approvals:
        raise Refused("the report has not been approved: run /approve first")
    latest = approvals[-1]
    current = _sha(report)
    if current != latest["sha256"]:
        raise Refused("the report changed after it was approved: approve it again before publishing")

    dest_dir = cfg.month_dir("publish", month)
    dest = dest_dir / report.name
    ledger_path = cfg.month_dir("history", month) / "ledger.json"
    if (dest.exists() or ledger_path.exists()) and not replace:
        raise Refused(f"{month} is already published: pass --replace to publish a corrected version")

    manifest_path = work / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.is_file() else {}
    consolidated_dir = work / "consolidated"
    consolidated = {
        p.stem: json.loads(p.read_text(encoding="utf-8")) for p in sorted(consolidated_dir.glob("*.json"))
    }
    ledger = {
        "month": month,
        "published_at": _now(),
        "published_by": by,
        "approved_by": latest["by"],
        "report": {"file": report.name, "sha256": current},
        "inputs": [{"file": f["file"], "sha256": f["sha256"]} for f in manifest.get("files", [])],
        "overrides": _load(work / "overrides.json"),
        "projects": consolidated,
    }

    dest_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(report, dest)
    ledger_path.parent.mkdir(parents=True, exist_ok=True)
    ledger_path.write_text(json.dumps(ledger, indent=2), encoding="utf-8")
    result = {"published": str(dest), "ledger": str(ledger_path), "sha256": current}

    from .graph import upload_published  # Phase 3: SharePoint through Graph, when switched on

    try:
        uploaded = upload_published(cfg, month, dest, ledger_path)
        if uploaded:
            result["sharepoint"] = uploaded
    except Refused as e:
        result["sharepoint_error"] = f"published locally, but the SharePoint upload failed: {e}"
    return result
