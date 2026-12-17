"""ServiceNow and Jira exports as structured inputs (config/exports.yaml).

The weekly reports' incident tables show what each team chose to list; the
Program Update counts (Tier 3 tickets resolved, tickets open) should come from
ServiceNow itself. A lead drops the month's CSV exports in
inbox/<YYYY-MM>/_exports/; ingest calls normalize() so only ingest reads the
inbox, and writes work/<YYYY-MM>/exports/servicenow.json and jira.json.

servicenow.json: every ticket (number, project, opened, resolved, state, group)
                 and counts: tier3_resolved, tier3_opened, tier3_open_at_month_end,
                 and the same per project.
jira.json:       every issue (key, project, status, fix_version, resolved) and,
                 per project, issues resolved this month and per fix version.
"""

from __future__ import annotations

import csv
import fnmatch
import hashlib
import io
import json
import re
from datetime import date, datetime
from pathlib import Path

import yaml

from .config import Config, iter_projects
from .tables import clean, norm_key

DT_FORMATS = ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d", "%m-%d-%Y %H:%M:%S", "%m-%d-%Y %H:%M", "%m/%d/%Y %H:%M:%S", "%m/%d/%Y %H:%M", "%m/%d/%Y", "%m/%d/%Y %I:%M %p", "%m/%d/%y %I:%M %p", "%d/%b/%y %I:%M %p")


def parse_dt(text: str) -> date | None:
    text = clean(text)
    if not text:
        return None
    for fmt in DT_FORMATS:
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def load_settings(cfg: Config) -> dict:
    path = cfg.root / "config" / "exports.yaml"
    return yaml.safe_load(path.read_text(encoding="utf-8")) if path.is_file() else {}


def _rows(path: Path) -> list[dict]:
    text = path.read_bytes().decode("utf-8-sig", errors="replace")
    return [{clean(k): clean(v or "") for k, v in row.items() if k} for row in csv.DictReader(io.StringIO(text))]


def _project_matcher(cfg: Config, extra: dict):
    names = {}
    for _slug, _team, proj in iter_projects(cfg.teams):
        for n in [proj["name"], *proj.get("aliases", [])]:
            names[norm_key(n)] = proj["name"]
    extra = {norm_key(k): v for k, v in (extra or {}).items()}

    def match(value: str) -> str | None:
        key = norm_key(value)
        if key in extra:
            return extra[key]
        if key in names:
            return names[key]
        for alias, proj in names.items():
            if alias and re.search(rf"(?<![a-z0-9]){re.escape(alias)}(?![a-z0-9])", key):
                return proj
        return None

    return match


def _in(d: date | None, first: date, last: date) -> bool:
    return d is not None and first <= d <= last


def servicenow(cfg: Config, files: list[Path], first: date, last: date, settings: dict) -> dict:
    col = settings.get("columns", {})
    groups = {norm_key(g) for g in settings.get("tier3_groups") or []}
    match = _project_matcher(cfg, settings.get("applications"))
    tickets: dict[str, dict] = {}
    for f in files:
        for row in _rows(f):
            num = row.get(col.get("number", "Number"), "")
            if not num:
                continue
            app = row.get(col.get("application", "Configuration item"), "")
            summary = row.get(col.get("summary", "Short description"), "")
            tickets[num] = {
                "number": num,
                "project": match(app) or match(summary.split(" - ")[0]) if (app or summary) else None,
                "opened": (parse_dt(row.get(col.get("opened", "Opened"), "")) or None),
                "resolved": (parse_dt(row.get(col.get("resolved", "Resolved"), "")) or None),
                "state": row.get(col.get("state", "State"), ""),
                "group": row.get(col.get("group", "Assignment group"), ""),
                "tier3": not groups or norm_key(row.get(col.get("group", "Assignment group"), "")) in groups,
                "file": f.name,
            }

    def counts(ts) -> dict:
        ts = [t for t in ts if t["tier3"]]
        return {
            "tier3_resolved": sum(1 for t in ts if _in(t["resolved"], first, last)),
            "tier3_opened": sum(1 for t in ts if _in(t["opened"], first, last)),
            "tier3_open_at_month_end": sum(1 for t in ts if t["opened"] and t["opened"] <= last and not (t["resolved"] and t["resolved"] <= last)),
        }

    by_project: dict[str, list] = {}
    for t in tickets.values():
        by_project.setdefault(t["project"] or "(no project)", []).append(t)
    out = [{**t, "opened": t["opened"].isoformat() if t["opened"] else None, "resolved": t["resolved"].isoformat() if t["resolved"] else None} for t in tickets.values()]
    return {
        "files": [f.name for f in files],
        "counts": counts(tickets.values()),
        "by_project": {p: {**counts(ts), "tickets": sorted(t["number"] for t in ts)} for p, ts in sorted(by_project.items())},
        "tickets": out,
    }


def jira(cfg: Config, files: list[Path], first: date, last: date, settings: dict) -> dict:
    col = settings.get("columns", {})
    done = {norm_key(s) for s in settings.get("done_statuses") or ["Done", "Closed", "Resolved"]}
    prefixes = settings.get("key_prefixes") or {}
    issues: dict[str, dict] = {}
    for f in files:
        for row in _rows(f):
            key = row.get(col.get("key", "Issue key"), "")
            if not key:
                continue
            prefix = key.split("-")[0]
            issues[key] = {
                "key": key,
                "project": prefixes.get(prefix),
                "summary": row.get(col.get("summary", "Summary"), ""),
                "status": row.get(col.get("status", "Status"), ""),
                "fix_version": row.get(col.get("fix_version", "Fix Version/s"), ""),
                "resolved": parse_dt(row.get(col.get("resolved", "Resolved"), "")),
                "file": f.name,
            }
    by_project: dict[str, dict] = {}
    for i in issues.values():
        p = by_project.setdefault(i["project"] or "(no project)", {"resolved_this_month": 0, "by_fix_version": {}, "keys": []})
        p["keys"].append(i["key"])
        if _in(i["resolved"], first, last):
            p["resolved_this_month"] += 1
        v = p["by_fix_version"].setdefault(i["fix_version"] or "(none)", {"done": 0, "open": 0})
        v["done" if norm_key(i["status"]) in done else "open"] += 1
    for p in by_project.values():
        p["keys"].sort()
    return {
        "files": [f.name for f in files],
        "by_project": by_project,
        "issues": [{**i, "resolved": i["resolved"].isoformat() if i["resolved"] else None} for i in issues.values()],
    }


def normalize(cfg: Config, month: str, exports_dir: Path, out_dir: Path, first: date, last: date) -> dict:
    """Read inbox/<month>/_exports/*.csv; write work/<month>/exports/*.json. Returns manifest entries."""
    settings = load_settings(cfg)
    files = sorted(p for p in exports_dir.iterdir() if p.is_file() and p.suffix.lower() == ".csv") if exports_dir.is_dir() else []
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("*.json"):
        old.unlink()
    result = {"files": [{"file": f"_exports/{f.name}", "sha256": hashlib.sha256(f.read_bytes()).hexdigest()} for f in files], "unmatched": []}
    used = set()
    for kind, build in (("servicenow", servicenow), ("jira", jira)):
        s = settings.get(kind) or {}
        mine = [f for f in files if fnmatch.fnmatch(f.name.lower(), (s.get("files") or f"{kind}*.csv").lower())]
        if not mine:
            continue
        used.update(mine)
        data = build(cfg, mine, first, last, s)
        (out_dir / f"{kind}.json").write_text(json.dumps(data, indent=2), encoding="utf-8")
        result[kind] = {k: v for k, v in data.items() if k in ("files", "counts")}
    result["unmatched"] = [f.name for f in files if f not in used]
    return result


def load(work_month_dir: Path, kind: str) -> dict | None:
    path = work_month_dir / "exports" / f"{kind}.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None
