"""/ingest: find, identify, convert and hash every report for a month.

Reads   inbox/<YYYY-MM>/<team>/*.docx|*.pptx
Writes  work/<YYYY-MM>/normalized/<team>/<stem>.md      anchored text for the model
        work/<YYYY-MM>/exports/servicenow.json, jira.json  from inbox/<YYYY-MM>/_exports/*.csv
        work/<YYYY-MM>/normalized/<team>/<stem>.json    header, period, tables
        work/<YYYY-MM>/manifest.json                    files, rejects, issues

Issue severity: "block" must be settled by the lead in /verify before drafting;
"warn" is shown but does not stop the run.
"""

from __future__ import annotations

import calendar
import json
import re
import shutil
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from . import exports
from .config import Config, check_month, iter_projects
from .docx_extract import UnsupportedFile, norm_heading
from .pptx_extract import extract_report

EXPECTED_PER_MONTH = {"weekly": 4, "biweekly": 2}
EXPORTS_DIR = "_exports"  # ServiceNow / Jira CSV exports, next to the team folders
FILENAME_DATE_SLACK = timedelta(days=3)

_MONTHS = {name.lower(): i for i, name in enumerate(calendar.month_name) if name}
_MONTHS.update({name.lower(): i for i, name in enumerate(calendar.month_abbr) if name})
_MONTH_WORD = "|".join(sorted(_MONTHS, key=len, reverse=True))
_NAME_DATE_RE = re.compile(rf"(?i)\b({_MONTH_WORD})\.?\s+(\d{{1,2}})(?:,?\s+(\d{{4}}))?\b")
_NUM_DATE_RE = re.compile(r"(?<!\d)(\d{2})(\d{2})(\d{4})(?!\d)")  # MMDDYYYY


def month_bounds(month: str) -> tuple[date, date]:
    y, m = (int(x) for x in check_month(month).split("-"))
    return date(y, m, 1), date(y, m, calendar.monthrange(y, m)[1])


def filename_dates(stem: str, year_hint: int) -> list[date]:
    out: list[date] = []
    for mm, dd, yyyy in _NUM_DATE_RE.findall(stem):
        try:
            out.append(date(int(yyyy), int(mm), int(dd)))
        except ValueError:
            pass
    for word, day, year in _NAME_DATE_RE.findall(stem):
        try:
            out.append(date(int(year) if year else year_hint, _MONTHS[word.lower()], int(day)))
        except ValueError:
            pass
    return out


def identify_project(header_project: str, filename: str, teams: dict) -> tuple[str, dict] | None:
    """Match the header's Project: value, then the filename, against teams.yaml aliases."""
    wanted = norm_heading(header_project)
    for slug, _team, proj in iter_projects(teams):
        names = [proj["name"], *proj.get("aliases", [])]
        if wanted and wanted in {norm_heading(n) for n in names}:
            return slug, proj
    for slug, _team, proj in iter_projects(teams):
        for alias in [proj["name"], *proj.get("aliases", [])]:
            if re.search(rf"(?i)(?<![A-Za-z]){re.escape(alias)}(?![A-Za-z])", filename):
                return slug, proj
    return None


def _safe_stem(stem: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", stem).strip("_") or "report"


def ingest(cfg: Config, month: str) -> dict:
    first, last = month_bounds(month)
    inbox = cfg.month_dir("inbox", month)
    work = cfg.month_dir("work", month)
    normalized = work / "normalized"
    if normalized.exists():
        shutil.rmtree(normalized)  # derived output: rebuilt on every ingest
    normalized.mkdir(parents=True)

    files: list[dict] = []
    rejected: list[dict] = []
    issues: list[dict] = []

    def issue(code: str, severity: str, detail: str, **extra) -> None:
        issues.append({"code": code, "severity": severity, "detail": detail, **extra})

    if not inbox.is_dir():
        issue("inbox_missing", "block", f"no folder {inbox}")
        team_dirs: list[Path] = []
    else:
        team_dirs = sorted(p for p in inbox.iterdir() if p.is_dir() and p.name != EXPORTS_DIR)
        for stray in sorted(p for p in inbox.iterdir() if p.is_file()):
            issue("file_outside_team_folder", "warn", f"{stray.name} is not in a team folder", file=stray.name)

    for team_dir in team_dirs:
        team = team_dir.name
        if team not in cfg.teams:
            issue("unknown_team_folder", "warn", f"folder {team!r} is not a team in teams.yaml", team=team)
        for f in sorted(p for p in team_dir.iterdir() if p.is_file() and not p.name.startswith(("~$", "."))):
            rel = f"{team}/{f.name}"
            try:
                ex = extract_report(f, cfg.section_map, normalized / team / f"{_safe_stem(f.stem)}_slides")
            except UnsupportedFile as e:
                rejected.append({"file": rel, "team": team, "reason": str(e)})
                issue("rejected_file", "warn", f"{rel}: {e}", file=rel)
                continue

            match = identify_project(ex.header.get("project", ""), f.name, cfg.teams)
            project = match[1]["name"] if match else None
            if not match:
                issue("unknown_project", "block", f"{rel}: project {ex.header.get('project')!r} is not in teams.yaml", file=rel)
            elif match[0] != team:
                issue("team_mismatch", "warn", f"{rel}: {project} belongs to team {match[0]!r}", file=rel)

            in_month = bool(ex.period and ex.period[0] <= last and ex.period[1] >= first)
            if not ex.period:
                issue("period_unreadable", "block", f"{rel}: no reporting period found", file=rel)
            elif not in_month:
                issue(
                    "period_outside_month",
                    "warn",
                    f"{rel}: covers {ex.period[0]} to {ex.period[1]}, outside {month}; left out of the month",
                    file=rel,
                )

            if ex.period:
                anchors = [ex.period[1]] + ([ex.distributed] if ex.distributed else [])
                named = filename_dates(f.stem, ex.period[1].year)
                if named and not any(abs(n - a) <= FILENAME_DATE_SLACK for n in named for a in anchors):
                    issue(
                        "filename_date_mismatch",
                        "warn",
                        f"{rel}: filename says {', '.join(map(str, named))} but the report covers "
                        f"{ex.period[0]} to {ex.period[1]} (distributed {ex.distributed})",
                        file=rel,
                    )

            out_dir = normalized / team
            out_dir.mkdir(exist_ok=True)
            stem = _safe_stem(f.stem)
            (out_dir / f"{stem}.md").write_text(ex.markdown, encoding="utf-8")
            (out_dir / f"{stem}.json").write_text(json.dumps(ex.sidecar(), indent=2), encoding="utf-8")
            for w in ex.warnings:
                issue("parse_warning", "warn", f"{rel}: {w}", file=rel)

            stat = f.stat()
            files.append(
                {
                    "file": rel,
                    "team": team,
                    "project": project,
                    "sha256": ex.sha256,
                    "content_sha256": ex.content_sha256,
                    "size": stat.st_size,
                    "modified": datetime.fromtimestamp(stat.st_mtime, timezone.utc).isoformat(),
                    "period": ex.sidecar()["period"],
                    "distributed": ex.sidecar()["distributed"],
                    "in_month": in_month,
                    "normalized": str((out_dir / f"{stem}.md").relative_to(work)),
                    "sections_found": ex.sections_found,
                    "tables": len(ex.tables),
                }
            )

    # Same text in two files (e.g. a report saved under a new date).
    by_content: dict[str, list[dict]] = {}
    for rec in files:
        by_content.setdefault(rec["content_sha256"], []).append(rec)
    misnamed = {i["file"] for i in issues if i["code"] == "filename_date_mismatch"}
    for group in by_content.values():
        if len(group) > 1:
            group.sort(key=lambda r: (r["file"] in misnamed, r["file"]))  # keep the correctly named one
            names = [r["file"] for r in group]
            for rec in group[1:]:
                rec["duplicate_of"] = group[0]["file"]
            issue("duplicate_content", "block", f"same text in {', '.join(names)}", files=names)

    # Fewer reports than the project's cadence expects.
    for slug, _team, proj in iter_projects(cfg.teams):
        expected = EXPECTED_PER_MONTH.get(str(proj.get("cadence", "")).lower())
        if not expected:
            continue
        got = [r for r in files if r["project"] == proj["name"] and r["in_month"] and "duplicate_of" not in r]
        if len(got) < expected:
            issue(
                "missing_reports",
                "warn",
                f"{proj['name']}: {len(got)} report(s) for {month}, {proj['cadence']} cadence expects {expected}",
                project=proj["name"],
                team=slug,
            )

    ex_info = exports.normalize(cfg, month, inbox / EXPORTS_DIR, work / "exports", first, last)
    for name in ex_info["unmatched"]:
        issue("unknown_export", "warn", f"_exports/{name} matches no export in config/exports.yaml", file=name)

    manifest = {
        "month": month,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "files": files,
        "rejected": rejected,
        "exports": ex_info,
        "issues": issues,
    }
    work.mkdir(parents=True, exist_ok=True)
    (work / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


def summary(manifest: dict) -> dict:
    per_team: dict[str, int] = {}
    for rec in manifest["files"]:
        per_team[rec["team"]] = per_team.get(rec["team"], 0) + 1
    return {
        "month": manifest["month"],
        "ingested": len(manifest["files"]),
        "in_month": sum(1 for r in manifest["files"] if r["in_month"] and "duplicate_of" not in r),
        "per_team": per_team,
        "rejected": manifest["rejected"],
        "exports": {k: v for k, v in manifest.get("exports", {}).items() if k in ("servicenow", "jira")},
        "blocking_issues": [i for i in manifest["issues"] if i["severity"] == "block"],
        "warnings": [i for i in manifest["issues"] if i["severity"] == "warn"],
    }
