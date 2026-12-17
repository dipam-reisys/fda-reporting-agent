"""/consolidate: merge each project's extracts for the month into one record.

Rules (technical approach, "Monthly consolidation rules"), the same every month:

- Risks and issues: match by ID ("Risk #45"). The latest report wins for text,
  mitigation, trigger date and status. Unnumbered items are listed in
  needs_judgement for the model to match by meaning; its decisions and reasons
  are read back from work/<month>/risk_matches.json. A risk open in last
  month's ledger and not reported this month is carried, marked
  seen_this_month: false, so /verify can ask the lead about it.
- Milestones: match by name; keep the latest status and dates; keep every due
  date seen (due_history) and last month's due (last_month_due).
- Incidents and patching: rows dated after the month (opened, or a window
  starting, after its last day) are kept apart in after_month, not counted.
  Otherwise the union of the table rows named by each extract's
  incidents/patching table refs, keyed by ticket number or by window +
  description; the latest report wins. Rows come from the .json sidecars, never
  from the model. Rows still open in last month's ledger and absent now are
  carried.
- Accomplishments, DME, O&M, decisions, notable issues: rolled up per project,
  exact duplicates across reports merged; each item keeps every citation.
- Planned next: from the last report of the month only.
- RAG: only when a report states it; last value plus the trend.
- Change Request Log: last month's log plus rows in
  work/<month>/change_requests.json; rows are never dropped.
- Counts (incidents resolved, patching events by environment) are computed
  here, never by the model. With a ServiceNow export (work/<month>/exports/),
  the Tier 3 counts come from it; each project also gets its ServiceNow and
  Jira figures for /verify to cross-check.
- Lead overrides whose item is a field path (Project.list[key].field) are
  applied last and recorded on the item.

Output: work/<month>/consolidated/<project key>.json, one per project, and
        work/<month>/consolidated/_program.json (Change Request Log, totals).
The ledger that /publish writes is these files, so next month reads the same
shape.
"""

from __future__ import annotations

import calendar
import json
import re
from datetime import date
from pathlib import Path

from . import exports
from .approval import Refused
from .config import Config, check_month, iter_projects
from .tables import (
    clean,
    environment_of,
    is_band_row,
    is_done,
    is_production,
    norm_key,
    row_date,
    row_key,
    status_of,
)

TEXT_LISTS = ("accomplishments", "dme_activities", "om_activities", "key_decisions", "decisions_needed", "notable_issues")
PROGRAM_KEY = "_program"


# ---------------------------------------------------------------- helpers


def project_key(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "_", name).strip("_") or "project"


def previous_month(month: str) -> str:
    y, m = (int(x) for x in check_month(month).split("-"))
    return f"{y - 1}-12" if m == 1 else f"{y}-{m - 1:02d}"


def load_ledger(cfg: Config, month: str) -> dict | None:
    path = cfg.month_dir("history", previous_month(month)) / "ledger.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


def _read(path: Path, default):
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else default


def _src(rep: dict, cite: str) -> dict:
    return {"file": rep["file"], "cite": cite}


def _risk_id(raw: str | None) -> str:
    rid = clean(raw or "")
    return "unnumbered" if not rid or norm_key(rid) in ("unnumbered", "none", "n a") else rid


def _rid_key(rid: str) -> str:
    m = re.search(r"(risk|issue)?\s*#?\s*(\d+)", rid, re.I)
    return f"{(m.group(1) or 'risk').lower()} {int(m.group(2))}" if m else norm_key(rid)


# ---------------------------------------------------------------- inputs


def _reports(cfg: Config, month: str) -> tuple[list[dict], list[dict]]:
    """In-month, non-duplicate reports that have an extract, oldest first."""
    work = cfg.month_dir("work", month)
    manifest = _read(work / "manifest.json", None)
    if manifest is None:
        raise Refused(f"no manifest: run /ingest {month} first")
    by_normalized = {f["normalized"]: f for f in manifest["files"]}
    reports, problems = [], []
    for path in sorted((work / "extracted").glob("**/*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as e:
            problems.append({"extract": str(path.relative_to(work)), "error": str(e)})
            continue
        rel = (data.get("source") or {}).get("normalized")
        rec = by_normalized.get(rel)
        if rec is None:
            problems.append({"extract": str(path.relative_to(work)), "error": f"{rel!r} is not in manifest.json"})
            continue
        if not rec["in_month"] or rec.get("duplicate_of"):
            continue
        sidecar = _read(work / Path(rel).with_suffix(".json"), {"tables": []})
        reports.append(
            {
                "file": rec["file"],
                "team": rec["team"],
                "project": rec["project"],
                "period": rec["period"],
                "extract": data,
                "extract_path": str(path.relative_to(work)),
                "tables": {t["anchor"]: t for t in sidecar.get("tables", [])},
            }
        )
    reports.sort(key=lambda r: ((r["period"] or {}).get("end") or "", r["file"]))
    return reports, problems


# ---------------------------------------------------------------- merges


def _roll_up(reports: list[dict], field: str) -> list[dict]:
    out: dict[str, dict] = {}
    for rep in reports:
        for item in rep["extract"].get(field) or []:
            key = norm_key(item.get("text", ""))
            if not key:
                continue
            if key in out:
                out[key]["sources"].append(_src(rep, item["cite"]))
                continue
            merged = {k: v for k, v in item.items() if k != "cite"}
            merged["sources"] = [_src(rep, item["cite"])]
            out[key] = merged
    return list(out.values())


def _milestones(reports: list[dict], last: dict | None) -> list[dict]:
    out: dict[str, dict] = {}
    for rep in reports:
        for m in rep["extract"].get("milestones") or []:
            key = norm_key(m["name"])
            cur = out.setdefault(key, {"name": m["name"], "sources": [], "due_history": []})
            cur.update({k: v for k, v in m.items() if k not in ("cite", "name")})
            cur["name"] = m["name"]
            cur["sources"].append(_src(rep, m["cite"]))
            if m.get("due") and (not cur["due_history"] or cur["due_history"][-1]["due"] != m["due"]):
                cur["due_history"].append({"due": m["due"], "file": rep["file"], "cite": m["cite"]})
            cur["seen_this_month"] = True
    for m in (last or {}).get("milestones", []):
        key = norm_key(m["name"])
        if key in out:
            out[key]["last_month_due"] = m.get("due")
            out[key]["last_month_status"] = m.get("status")
        elif not is_done(m.get("status", "")):
            out[key] = {**m, "seen_this_month": False, "carried": True}
    return list(out.values())


def _risks(reports: list[dict], last: dict | None, decisions: list[dict]) -> tuple[list[dict], list[dict]]:
    """Merge by number; unnumbered items merge only on a recorded decision."""
    items: list[tuple[str, dict, dict]] = []  # (key, item, report)
    for rep in reports:
        for r in rep["extract"].get("risks_issues") or []:
            rid = _risk_id(r.get("id"))
            key = _rid_key(rid) if rid != "unnumbered" else f"{rep['file']} {r['cite']}"
            items.append((key, {**r, "id": rid}, rep))

    # Union-find over unnumbered keys, from the model's recorded decisions.
    parent: dict[str, str] = {}

    def find(k: str) -> str:
        while parent.get(k, k) != k:
            k = parent[k]
        return k

    same_reason: dict[str, str] = {}
    for d in decisions:
        if d.get("same"):
            a, b = find(d["a"]), find(d["b"])
            if a != b:
                parent[b] = a
                same_reason[b] = d.get("reason", "")

    merged: dict[str, dict] = {}
    for key, r, rep in items:
        root = find(key)
        cur = merged.setdefault(root, {"sources": [], "status_history": []})
        cur.update({k: v for k, v in r.items() if k != "cite"})
        cur["sources"].append(_src(rep, r["cite"]))
        cur["status_history"].append({"file": rep["file"], "status": r.get("status")})
        cur["seen_this_month"] = True
        if key != root and key in same_reason:
            cur.setdefault("matched_by_judgement", []).append({"item": key, "reason": same_reason[key]})

    # Pairs of unnumbered items from different reports still to be judged.
    decided = {frozenset((d["a"], d["b"])) for d in decisions}
    open_keys = [(k, r, rep) for k, r, rep in items if r["id"] == "unnumbered"]
    pending = []
    for i, (ka, ra, repa) in enumerate(open_keys):
        for kb, rb, repb in open_keys[i + 1 :]:
            if repa["file"] == repb["file"] or find(ka) == find(kb) or frozenset((ka, kb)) in decided:
                continue
            pending.append({"a": ka, "b": kb, "a_text": ra.get("description", ""), "b_text": rb.get("description", "")})

    for r in (last or {}).get("risks_issues", []):
        key = _rid_key(r["id"]) if r.get("id") != "unnumbered" else None
        if key and key in merged:
            merged[key]["last_month_status"] = r.get("status")
            merged[key]["last_month_update"] = r.get("update")
        elif key and r.get("status") not in ("closed",):
            merged[key] = {**r, "seen_this_month": False, "carried": True}
    return list(merged.values()), pending


def _table(reports: list[dict], kind: str, last: dict | None, month_end: date | None = None) -> dict:
    """Rows dated after the month (an incident opened, a patching window starting, after
    its last day) go to after_month: kept for the record, not counted or rendered."""
    header: list[str] = []
    rows: dict[str, dict] = {}
    after: dict[str, dict] = {}
    count_problems = []
    for rep in reports:
        ref = rep["extract"].get(kind)
        if not ref:
            continue
        anchor = ref["table"].strip("[]").split(".")[0]
        table = rep["tables"].get(anchor)
        if table is None:
            count_problems.append({"file": rep["file"], "detail": f"{ref['table']} is not a table in the report"})
            continue
        data = table["rows"]
        header = header or [clean(c) for c in data[0]]
        data_rows = data[1:]
        if "rows" in ref and ref["rows"] != len(data_rows):
            count_problems.append(
                {
                    "file": rep["file"],
                    "detail": f"extract says {ref['rows']} rows in {ref['table']}, the table has {len(data_rows)}",
                }
            )
        for i, row in enumerate(data_rows, start=1):
            if is_band_row(row):
                continue
            cells = [clean(c) for c in row]
            key = row_key(kind, header, cells)
            when = row_date(kind, header, cells)
            if month_end and when and when > month_end:
                after[key] = {"key": key, "cells": cells, "status": status_of(kind, header, cells), "date": when.isoformat(), "sources": [_src(rep, f"[{anchor}.r{i}]")]}
                continue
            prev = rows.get(key)
            rows[key] = {
                "key": key,
                "cells": cells,
                "status": status_of(kind, header, cells),
                "sources": (prev["sources"] if prev else []) + [_src(rep, f"[{anchor}.r{i}]")],
                "seen_this_month": True,
            }
    if last and kind in last:
        old = last[kind]
        header = header or old.get("header", [])
        for r in old.get("rows", []):
            if r["key"] not in rows and not is_done(r.get("status", "")):
                rows[r["key"]] = {**r, "seen_this_month": False, "carried": True}
    return {"header": header, "rows": list(rows.values()), "after_month": list(after.values()), "count_problems": count_problems}


def _counts(rec: dict) -> dict:
    """This month's activity: rows reported this month. Rows carried open from last
    month's ledger are counted apart (incidents_carried_open), never as this month's."""
    inc = [r for r in rec["incidents"]["rows"] if not r.get("carried")]
    pat = [r for r in rec["patching"]["rows"] if not r.get("carried")]
    carried = sum(1 for r in rec["incidents"]["rows"] if r.get("carried"))
    pat_header = rec["patching"]["header"]
    prod = sum(1 for r in pat if is_production(environment_of(pat_header, r["cells"])))
    return {
        "incidents": len(inc),
        "incidents_resolved": sum(1 for r in inc if is_done(r["status"])),
        "incidents_open": sum(1 for r in inc if not is_done(r["status"])),
        "patching_events": len(pat),
        "patching_production": prod,
        "patching_lower": len(pat) - prod,
        "incidents_carried_open": carried,
    }


def _rag(reports: list[dict]) -> dict | None:
    trend = [
        {"file": r["file"], "overall": r["extract"]["rag"]["overall"], "cite": r["extract"]["rag"]["cite"]}
        for r in reports
        if r["extract"].get("rag")
    ]
    if not trend:
        return None
    return {"last": trend[-1]["overall"], "trend": [t["overall"] for t in trend], "any_red": any(t["overall"] == "red" for t in trend), "sources": trend}


# ---------------------------------------------------------------- overrides

FIELD_PATH_RE = re.compile(r"^(?P<project>[^.\[]+)\.(?P<list>[a-z_]+)(?:\[(?P<key>[^\]]+)\])?(?:\.(?P<field>[a-z_]+))?$")


def apply_overrides(records: dict[str, dict], overrides: list[dict]) -> list[dict]:
    """Apply field-path overrides (eNSpect.milestones[Release 26.1.0].due); return those that matched nothing."""
    unmatched = []
    by_name = {norm_key(r["project"]): r for r in records.values() if "project" in r}
    for o in overrides:
        m = FIELD_PATH_RE.match(o["item"])
        if not m:
            continue  # an issue id from /verify, not a field
        rec = by_name.get(norm_key(m["project"]))
        note = {"field": m["field"], "value": o["value"], "note": o.get("note", ""), "by": o["by"], "at": o.get("at")}
        target = None
        if rec is not None:
            coll = rec.get(m["list"])
            if isinstance(coll, dict) and "rows" in coll:
                coll = coll["rows"]
            if isinstance(coll, list) and m["key"]:
                want = norm_key(m["key"])
                for item in coll:
                    if want in (norm_key(item.get("name", "")), _rid_key(item.get("id", "")) if item.get("id") else "", norm_key(item.get("key", ""))):
                        target = item
                        break
        if target is None or not m["field"]:
            unmatched.append(o)
            continue
        target[m["field"]] = o["value"]
        target.setdefault("overrides", []).append(note)
    return unmatched


# ---------------------------------------------------------------- main


def consolidate(cfg: Config, month: str) -> dict:
    work = cfg.month_dir("work", month)
    reports, problems = _reports(cfg, month)
    ledger = load_ledger(cfg, month)
    last_projects = (ledger or {}).get("projects", {})
    decisions = _read(work / "risk_matches.json", [])

    out_dir = work / "consolidated"
    if out_dir.exists():
        for old in out_dir.glob("*.json"):
            old.unlink()
    out_dir.mkdir(parents=True, exist_ok=True)

    snow = exports.load(work, "servicenow")
    jira = exports.load(work, "jira")
    y, m = (int(x) for x in month.split("-"))
    month_end = date(y, m, calendar.monthrange(y, m)[1])
    records: dict[str, dict] = {}
    needs_judgement: list[dict] = []
    for slug, team, proj in iter_projects(cfg.teams):
        key = project_key(proj["name"])
        mine = [r for r in reports if r["project"] == proj["name"]]
        last = last_projects.get(key)
        if not mine and not last:
            continue
        risks, pending = _risks(mine, last, [d for d in decisions if d.get("project", proj["name"]) == proj["name"]])
        for p in pending:
            p["project"] = proj["name"]
        needs_judgement.extend(pending)
        rec = {
            "month": month,
            "team": slug,
            "chapter": team.get("chapter"),
            "project": proj["name"],
            "reports": [{"file": r["file"], "period": r["period"], "extract": r["extract_path"]} for r in mine],
            "no_reports_this_month": not mine,
            "rag": _rag(mine),
            "planned_next": [{**{k: v for k, v in i.items() if k != "cite"}, "sources": [_src(mine[-1], i["cite"])]} for i in (mine[-1]["extract"].get("planned_next") or [])] if mine else [],
            "milestones": _milestones(mine, last),
            "risks_issues": risks,
            "incidents": _table(mine, "incidents", last, month_end),
            "patching": _table(mine, "patching", last, month_end),
        }
        for field in TEXT_LISTS:
            rec[field] = _roll_up(mine, field)
        rec["counts"] = _counts(rec)
        if snow:
            rec["servicenow"] = snow["by_project"].get(proj["name"], {"tier3_resolved": 0, "tier3_opened": 0, "tier3_open_at_month_end": 0, "tickets": []})
        if jira:
            rec["jira"] = jira["by_project"].get(proj["name"], {"resolved_this_month": 0, "by_fix_version": {}, "keys": []})
        if last and "counts" in last:
            rec["last_month_counts"] = last["counts"]
        records[key] = rec

    unmatched = apply_overrides(records, _read(work / "overrides.json", []))

    last_program = last_projects.get(PROGRAM_KEY, {})
    crs: dict[str, dict] = {}
    cr_header = last_program.get("change_request_log", {}).get("header", [])
    for row in last_program.get("change_request_log", {}).get("rows", []):
        crs[row["key"]] = {**row, "carried": True}
    new_crs = _read(work / "change_requests.json", {"rows": []})
    cr_header = cr_header or new_crs.get("header", [])
    for cells in new_crs.get("rows", []):
        cells = [clean(c) for c in cells]
        crs[norm_key(cells[0])] = {"key": norm_key(cells[0]), "cells": cells, "status": cells[-1] if cells else "", "carried": False}

    totals = {k: sum(r["counts"][k] for r in records.values()) for k in ("incidents", "incidents_resolved", "incidents_open", "patching_events", "patching_production", "patching_lower", "incidents_carried_open")}
    program = {
        "month": month,
        "change_request_log": {"header": cr_header, "rows": list(crs.values())},
        "counts": {**totals, **(snow["counts"] if snow else {})},
        "counts_source": (
            f"Tier 3 counts from the ServiceNow export ({', '.join(snow['files'])}); incident and patching counts from report tables"
            if snow
            else "report tables merged by script; no ServiceNow export this month, so no Tier 3 count"
        ),
        "servicenow_files": snow["files"] if snow else [],
        "jira_files": jira["files"] if jira else [],
        "last_month_counts": last_program.get("counts"),
        "baseline": ledger.get("month") if ledger else None,
    }

    for key, rec in records.items():
        (out_dir / f"{key}.json").write_text(json.dumps(rec, indent=2), encoding="utf-8")
    (out_dir / f"{PROGRAM_KEY}.json").write_text(json.dumps(program, indent=2), encoding="utf-8")

    return {
        "month": month,
        "baseline": program["baseline"],
        "projects": {
            r["project"]: {
                "reports": len(r["reports"]),
                "risks_open": sum(1 for x in r["risks_issues"] if x.get("status") != "closed"),
                "risks_carried": sum(1 for x in r["risks_issues"] if x.get("carried")),
                "milestones_moved": [m["name"] for m in r["milestones"] if len(m.get("due_history", [])) > 1 or (m.get("last_month_due") and m.get("due") and m["due"] != m["last_month_due"])],
                "counts": r["counts"],
            }
            for r in records.values()
            if r["reports"]
        },
        "projects_without_reports": sorted(r["project"] for r in records.values() if not r["reports"]),
        "program_counts": program["counts"],
        "needs_judgement": needs_judgement,
        "extract_problems": problems,
        "overrides_unmatched": unmatched,
    }
