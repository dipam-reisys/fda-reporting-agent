"""seed: turn the last human-made monthly report into the first run-history ledger.

The first agent run needs a baseline: open risks with their last update,
milestone forecasts, the cumulative Change Request Log and incidents still
open. They come from the last monthly report a person wrote (October 2026),
parsed here into the same shape /consolidate writes and /publish saves:

    history/<YYYY-MM>/ledger.json  {"month", "seeded_from", "projects": {<project key>: record, "_program": {...}}}

The monthly report layout (from the October 2026 report):
- Heading 1 = chapter: Program Update, Operations and Maintenance Support,
  Process and Engineering, then one per delivery team (teams.yaml).
- Heading 2 = project ("7.1eNSpect": the list number is stripped).
- Heading 3/4 = subsection (Upcoming Activities, Risks / Issues / Key Decisions).
- Risks are paragraphs: "Risk #45: title", then "Description:", "Mitigation
  Plan:", "Trigger Date:", "Update:" (continued by unlabelled lines), "Status:".
- Tables are classified by their header row (tables.table_kind).

Anchors: [P<n>] counts non-empty paragraphs and [T<n>] tables of the monthly
report, so a lead can find each seeded fact in it.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path

from docx import Document
from docx.oxml.ns import qn

from .approval import Refused
from .config import Config
from .docx_extract import _table_rows, _text, norm_heading, parse_us_date
from .ingest import identify_project
from .merge import PROGRAM_KEY, _counts, project_key
from .tables import clean, is_band_row, norm_key, row_key, status_of, table_kind

RISK_START_RE = re.compile(r"^(?P<type>risk|issue)\s*#?\s*(?P<num>\d+)\b\s*:?\s*(?P<title>.*)$", re.I)
FIELD_RE = re.compile(r"^(?P<key>description|mitigation(?: plan)?|trigger date|update|status|impact|contingency)\s*:\s*(?P<value>.*)$", re.I)
TIER3_RE = re.compile(r"Resolved\s+(\d[\d,]*)\s+(?:out of\s+(\d[\d,]*)\s+)?Tier\s*3", re.I)
NUMBERING_RE = re.compile(r"^\d+(\.\d+)*\s*")


def _style(el) -> str:
    ps = el.find(f"{qn('w:pPr')}/{qn('w:pStyle')}")
    return ps.get(qn("w:val")) if ps is not None else ""


def _heading_level(style: str) -> int | None:
    m = re.match(r"(?i)heading\s*(\d)$", style)
    return int(m.group(1)) if m else None


def _iso(text: str) -> str | None:
    d = parse_us_date(text)
    return d.isoformat() if d else None


def _risk_status(update: str, status: str, title: str = "") -> str:
    m = re.search(r"status:\s*(\w+)", title or "", re.I)  # "Risk #45 (Status: OPEN)"
    s = (status or (m.group(1) if m else "")).lower()
    if "closed" in s or s.strip() == "close":
        return "closed"
    if "recommended status: close" in (update or "").lower():
        return "recommended_close"
    return "open"


def build_ledger(cfg: Config, month: str, source: Path | str) -> tuple[dict, dict]:
    """Parse the monthly report; return (ledger, summary). Writes nothing."""
    source = Path(source)
    if not source.is_file():
        raise Refused(f"no such file: {source}")
    doc = Document(str(source))
    team_by_name = {norm_heading(t["name"]): slug for slug, t in cfg.teams.items()}
    projects: dict[str, dict] = {}
    program = {"change_request_log": {"header": [], "rows": []}, "counts": {}, "patching_summary": None}
    unmatched_projects: list[str] = []

    state = {"p": 0, "t": 0, "chapter": None, "team": None, "project": None, "sub": None}
    risk: dict | None = None
    last_field: str | None = None

    def rec() -> dict | None:
        return projects.get(state["project"]) if state["project"] else None

    def close_risk() -> None:
        nonlocal risk, last_field
        if risk is not None and rec() is not None:
            risk["status"] = _risk_status(risk.get("update", ""), risk.pop("_status", ""), risk.get("title", ""))
            rec()["risks_issues"].append(risk)
        risk, last_field = None, None

    for el in doc.element.body.iterchildren():
        if el.tag == qn("w:p"):
            text = clean(_text(el))
            if not text:
                continue
            level = _heading_level(_style(el))
            if level:
                close_risk()
                name = NUMBERING_RE.sub("", text)
                if level == 1:
                    state.update(chapter=name, team=team_by_name.get(norm_heading(name)), project=None, sub=None)
                elif level == 2 and state["team"]:
                    match = identify_project(name, name, {state["team"]: cfg.teams[state["team"]]})
                    if match is None:
                        unmatched_projects.append(name)
                        state.update(project=None, sub=None)
                        continue
                    proj = match[1]
                    key = project_key(proj["name"])
                    projects.setdefault(
                        key,
                        {
                            "month": month,
                            "team": state["team"],
                            "chapter": cfg.teams[state["team"]].get("chapter"),
                            "project": proj["name"],
                            "reports": [],
                            "seeded_from": source.name,
                            "milestones": [],
                            "risks_issues": [],
                            "incidents": {"header": [], "rows": []},
                            "patching": {"header": [], "rows": []},
                            "text": {},  # subsection -> its lines and table rows, for compare
                        },
                    )
                    state.update(project=key, sub=None)
                else:
                    state["sub"] = name
                continue

            state["p"] += 1
            cite = f"[P{state['p']}]"
            if state["team"] is None and "tier3_resolved" not in program["counts"]:
                m = TIER3_RE.search(text)
                if m:
                    program["counts"]["tier3_resolved"] = int(m.group(1).replace(",", ""))
                    if m.group(2):
                        program["counts"]["tier3_total"] = int(m.group(2).replace(",", ""))
                    program["counts"]["tier3_cite"] = cite
            if rec() is not None and state["sub"]:
                rec()["text"].setdefault(state["sub"], []).append(text)
            if not (rec() is not None and state["sub"] and "risk" in state["sub"].lower()):
                continue
            start = RISK_START_RE.match(text)
            if start:
                close_risk()
                risk = {
                    "id": f"{start['type'].title()} #{int(start['num'])}",
                    "type": start["type"].lower(),
                    "title": clean(start["title"]).rstrip(":"),
                    "description": "",
                    "sources": [{"file": source.name, "cite": cite}],
                }
                continue
            if risk is None:
                continue
            field = FIELD_RE.match(text)
            if field:
                key = field["key"].lower()
                key = {"mitigation plan": "mitigation", "trigger date": "trigger_date", "status": "_status"}.get(key, key)
                value = clean(field["value"])
                if key == "trigger_date":
                    risk["trigger_date"] = _iso(value) or value
                else:
                    risk[key] = value
                last_field = key
            elif last_field in ("update", "description", "mitigation"):
                risk[last_field] = (risk.get(last_field, "") + " " + text).strip()

        elif el.tag == qn("w:tbl"):
            state["t"] += 1
            anchor = f"T{state['t']}"
            rows, _fills = _table_rows(el)
            if rec() is not None and state["sub"]:
                rec()["text"].setdefault(state["sub"], []).extend(" | ".join(clean(c) for c in r) for r in rows[1:])
            if len(rows) < 2:
                continue
            header = [clean(c) for c in rows[0]]
            kind = table_kind(header)
            if kind == "change_requests":
                program["change_request_log"]["header"] = header
                for i, row in enumerate(rows[1:], start=1):
                    cells = [clean(c) for c in row]
                    program["change_request_log"]["rows"].append(
                        {"key": row_key(kind, header, cells), "cells": cells, "status": cells[4] if len(cells) > 4 else status_of(kind, header, cells), "sources": [{"file": source.name, "cite": f"[{anchor}.r{i}]"}]}
                    )
                continue
            if state["chapter"] and "operations and maintenance" in state["chapter"].lower() and rec() is None:
                program["patching_summary"] = {"header": header, "rows": [[clean(c) for c in r] for r in rows[1:]], "cite": f"[{anchor}]"}
                continue
            r = rec()
            if r is None or kind not in ("milestones", "incidents", "patching"):
                continue
            for i, row in enumerate(rows[1:], start=1):
                if is_band_row(row):
                    continue
                cells = [clean(c) for c in row]
                src = [{"file": source.name, "cite": f"[{anchor}.r{i}]"}]
                if kind == "milestones":
                    due_i = next((j for j, h in enumerate(header) if "due" in h.lower() or "date" in h.lower() or "finish" in h.lower()), len(cells) - 1)
                    status_i = next((j for j, h in enumerate(header) if "status" in h.lower()), 1)
                    due_text = cells[due_i] if due_i < len(cells) else ""
                    r["milestones"].append(
                        {"name": cells[0], "status": cells[status_i] if status_i < len(cells) else "", "due": _iso(due_text), "due_text": due_text, "sources": src}
                    )
                else:
                    table = r[kind]
                    table["header"] = table["header"] or header
                    table["rows"].append({"key": row_key(kind, header, cells), "cells": cells, "status": status_of(kind, header, cells), "sources": src})
    close_risk()

    for r in projects.values():
        r["counts"] = _counts(r)
        r["milestones"] = list({norm_key(m["name"]): m for m in r["milestones"]}.values())
    program["month"] = month
    projects[PROGRAM_KEY] = program

    ledger = {
        "month": month,
        "seeded_from": {"file": source.name, "sha256": hashlib.sha256(source.read_bytes()).hexdigest()},
        "seeded_at": datetime.now(timezone.utc).isoformat(),
        "published_by": None,
        "approved_by": None,
        "inputs": [],
        "overrides": [],
        "projects": projects,
    }
    summary = {
        "projects": {
            r["project"]: {
                "risks": len(r["risks_issues"]),
                "risks_open": sum(1 for x in r["risks_issues"] if x["status"] != "closed"),
                "milestones": len(r["milestones"]),
                "incidents": r["counts"]["incidents"],
                "patching_events": r["counts"]["patching_events"],
            }
            for k, r in projects.items()
            if k != PROGRAM_KEY
        },
        "change_requests": len(program["change_request_log"]["rows"]),
        "program_counts": program["counts"],
        "headings_not_matched": unmatched_projects,
    }
    return ledger, summary


def seed_ledger(cfg: Config, month: str, source: Path | str, replace: bool = False, dry_run: bool = False) -> dict:
    """Write history/<month>/ledger.json from the monthly report (or only summarize, with dry_run)."""
    ledger_path = cfg.month_dir("history", month) / "ledger.json"
    if ledger_path.exists() and not (replace or dry_run):
        raise Refused(f"{ledger_path} already exists: pass --replace to seed it again")
    ledger, summary = build_ledger(cfg, month, source)
    if not dry_run:
        ledger_path.parent.mkdir(parents=True, exist_ok=True)
        ledger_path.write_text(json.dumps(ledger, indent=2), encoding="utf-8")
    return {"ledger": None if dry_run else str(ledger_path), "dry_run": dry_run, **summary}
