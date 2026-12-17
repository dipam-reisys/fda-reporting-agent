"""/verify and /qa checks. Every issue has a stable id; an override with that
id (python -m fda_status override --item <id>) settles it.

verify (before drafting):
- every blocking and warning issue from ingest (duplicates, unknown projects,
  unreadable periods, filename/period mismatches, missing reports, rejects)
- every extract in work/<month>/extracted/ re-validated (schema + citations)
- extracts not yet consolidated, or consolidated before the latest extract
- risks still to be matched by meaning (merge's needs_judgement)
- a table row count in an extract that does not match its table
- a milestone due date that differs between two reports this month
- a milestone due date that differs from last month's ledger
- a risk open in last month's ledger, absent this month without a Closed status
  (only for projects that reported this month)
- an incident or patching count far from last month's (half or double)
- an open milestone with no due date, and a patching window that ended within
  the month but is still Pending: the lead may know the date or the result
  (the November 2026 report had both from outside the weekly reports)
- with a ServiceNow export: a report's ticket missing from it, and resolved
  counts that differ; with a Jira export: a DME ticket ID missing from it

qa (after drafting):
- a team in teams.yaml with no section in work/<month>/sections/
- a draft line with no citation, or a citation in the wrong format
- a citation to a report or anchor that does not exist
- a date, release number or ticket ID in a line that its cited source does not
  contain; a number in a line citing a consolidated record's counts that is
  not one of those counts (a stale count after a re-merge)
- an acronym that is not in .claude/skills/draft/style-guide.md
- an open risk in the consolidated record that the team's section never names
- extract items marked low confidence
- the rendered report missing from out/<month>/
"""

from __future__ import annotations

import calendar
import hashlib
import json
import re
from datetime import date
from pathlib import Path

from . import exports
from .config import Config, iter_projects
from .merge import PROGRAM_KEY, _rid_key, load_ledger, project_key
from .tables import is_done, norm_key


def _row_dates(cell: str) -> list[date]:
    out = []
    for m in re.finditer(r"(\d{1,2})[/-](\d{1,2})[/-](\d{2,4})", cell or ""):
        mo, d, y = (int(g) for g in m.groups())
        try:
            out.append(date(y + 2000 if y < 100 else y, mo, d))
        except ValueError:
            pass
    return out
from .validate import validate_file

STYLE_GUIDE = Path(".claude/skills/draft/style-guide.md")
CITE_COMMENT_RE = re.compile(r"<!--\s*cite:\s*(?P<body>.*?)\s*-->")
ANY_COMMENT_RE = re.compile(r"<!--.*?-->")
ONE_CITE_RE = re.compile(r"^(?P<file>consolidated/\S+\.json)\s+(?P<field>\S.*)$|^(?P<rfile>.+?)\s+(?P<anchor>\[(?:P\d+|S\d+|T\d+(?:\.r\d+)?)\])$")
ANCHOR_RE = re.compile(r"^\[(P\d+|S\d+|T\d+)(?:\.r(\d+))?\]$")
DATE_TOKEN_RE = re.compile(r"\b\d{1,2}/\d{1,2}/\d{2,4}\b")
ID_TOKEN_RE = re.compile(r"\b(?:[A-Z]{2,}-\d+|INC\d{5,}|\d+\.\d+\.\d+)\b")
LABEL_NUM_RE = re.compile(r"(?i)\b(?:tier|phase|gate|chapter|option year|oy|release|sprint|risk)\s*#?\s*\d+")  # names, not counts
COUNT_RE = re.compile(r"(?<![\w./#-])\d+(?![\w./-])")
ACRONYM_RE = re.compile(r"(?<![.\w-])[A-Z][A-Z&]{1,6}s?\b(?!-\d)")  # not a ticket prefix (ENSP-16761) or .NET
UNCITED_OK_RE = re.compile(r"^(#|\|)|^(n/?a|none|no \w+( \w+)? to report)\.?$", re.I)
ALWAYS_OK = {"FDA", "SCAIL", "REI", "AWS", "UI", "API", "DB", "PDF", "ID", "IDS", "OK", "US", "FY", "OCI", "OII", "CDER", "AM", "PM", "N/A", "NA", "TBD", "QA", "DEV", "PROD", "SIRCE", "SQL", "REST", "HTML", "JSON", "XML", "URL", "SSO", "IT"}


def _read(path: Path, default):
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else default


def _issue(code: str, severity: str, detail: str, **extra) -> dict:
    return {"code": code, "severity": severity, "detail": detail, **extra}


# ---------------------------------------------------------------- verify


def _verify_consolidated(cfg: Config, month: str, work: Path) -> list[dict]:
    found: list[dict] = []
    extracts = sorted((work / "extracted").glob("**/*.json"))
    cons_dir = work / "consolidated"
    if extracts and not (cons_dir / f"{PROGRAM_KEY}.json").is_file():
        return [_issue("not_consolidated", "block", f"{len(extracts)} extract(s) but no consolidated records: run /consolidate {month}")]
    if extracts and max(p.stat().st_mtime for p in extracts) > (cons_dir / f"{PROGRAM_KEY}.json").stat().st_mtime:
        found.append(_issue("consolidation_stale", "block", f"an extract changed after the last /consolidate: run /consolidate {month} again"))

    decisions = _read(work / "risk_matches.json", [])
    decided = {frozenset((d["a"], d["b"])) for d in decisions}
    records = {p.stem: _read(p, {}) for p in sorted(cons_dir.glob("*.json")) if p.stem != PROGRAM_KEY}
    ledger = load_ledger(cfg, month)
    last_projects = (ledger or {}).get("projects", {})

    y, mo = (int(x) for x in month.split("-"))
    month_end = date(y, mo, calendar.monthrange(y, mo)[1])
    snow = exports.load(work, "servicenow")
    snow_numbers = {t["number"] for t in snow["tickets"]} if snow else set()
    jira = exports.load(work, "jira")
    jira_keys = {i["key"] for i in jira["issues"]} if jira else set()
    jira_prefixes = {k.split("-")[0] for k in jira_keys}

    for key, rec in records.items():
        name = rec["project"]
        if snow and rec.get("reports"):
            for r in rec.get("incidents", {}).get("rows", []):
                if r.get("seen_this_month") and r["key"].startswith("INC") and r["key"] not in snow_numbers:
                    src = r["sources"][-1]
                    found.append(_issue("ticket_not_in_servicenow", "warn", f"{name}: {r['key']} ({src['file']} {src['cite']}) is not in the ServiceNow export", project=name))
            sn = rec.get("servicenow") or {}
            if sn.get("tickets") and sn.get("tier3_resolved") != rec["counts"]["incidents_resolved"]:
                found.append(
                    _issue(
                        "count_differs_from_servicenow",
                        "warn",
                        f"{name}: report tables show {rec['counts']['incidents_resolved']} resolved incident(s), ServiceNow {sn['tier3_resolved']} Tier 3 resolved this month",
                        project=name,
                    )
                )
        if jira and rec.get("reports"):
            for item in rec.get("dme_activities", []):
                tid = item.get("item") or ""
                if "-" in tid and tid.split("-")[0] in jira_prefixes and tid not in jira_keys:
                    src = item["sources"][-1]
                    found.append(_issue("ticket_not_in_jira", "warn", f"{name}: {tid} ({src['file']} {src['cite']}) is not in the Jira export", project=name))
        for which in ("incidents", "patching"):
            for p in rec.get(which, {}).get("count_problems", []):
                found.append(_issue("count_mismatch", "block", f"{name}: {p['file']}: {p['detail']}", project=name))
        for m in rec.get("milestones", []):
            dues = m.get("due_history", [])
            if len(dues) > 1:
                both = "; ".join(f"{d['due']} ({d['file']} {d['cite']})" for d in dues)
                found.append(_issue("milestone_date_changed", "warn", f"{name}: '{m['name']}' due date changed within the month: {both}", project=name))
            if m.get("last_month_due") and m.get("due") and m["due"] != m["last_month_due"]:
                src = m["sources"][-1] if m.get("sources") else {}
                found.append(
                    _issue(
                        "milestone_moved",
                        "warn",
                        f"{name}: '{m['name']}' due {m['due']} ({src.get('file')} {src.get('cite')}), last month's report said {m['last_month_due']}",
                        project=name,
                    )
                )
        if rec.get("reports"):
            for m in rec.get("milestones", []):
                if m.get("seen_this_month") and not m.get("due") and not is_done(m.get("status", "")) and not re.match(r"(?i)sprint\b", m["name"]):
                    src = m["sources"][-1] if m.get("sources") else {}
                    found.append(_issue("milestone_no_date", "warn", f"{name}: '{m['name']}' is {m.get('status') or 'open'} with no due date in the reports ({src.get('file')} {src.get('cite')}): ask the lead for it", project=name))
            pat_header = rec.get("patching", {}).get("header", [])
            for r in rec.get("patching", {}).get("rows", []):
                dates = [d for d in (_row_dates(r["cells"][0]) if r.get("cells") else [])]
                if r.get("seen_this_month") and dates and dates[-1] <= month_end and not is_done(r.get("status", "")):
                    src = r["sources"][-1]
                    found.append(_issue("patching_outcome_unknown", "warn", f"{name}: patching window {r['cells'][0]} ended {dates[-1]} but the reports still say {r.get('status') or 'nothing'!r} ({src['file']} {src['cite']}): ask the lead for the result", project=name))
            for r in rec.get("risks_issues", []):
                if r.get("carried") and not r.get("seen_this_month") and r.get("status") != "closed":
                    src = (r.get("sources") or [{}])[0]
                    found.append(
                        _issue(
                            "risk_vanished",
                            "block",
                            f"{name}: {r['id']} was {r.get('status', 'open')} last month ({src.get('file')} {src.get('cite')}) and is not in this month's reports without a Closed status",
                            project=name,
                            risk=r["id"],
                        )
                    )
            last = last_projects.get(key, {}).get("counts") or {}
            for field in ("incidents", "patching_events"):
                now, before = rec["counts"].get(field, 0), last.get(field, 0)
                if before >= 4 and (now > 2 * before or now * 2 < before):
                    found.append(_issue("count_far_from_last_month", "warn", f"{name}: {field} {now} this month, {before} last month", project=name))

    for p in _merge_pending(work):
        if frozenset((p["a"], p["b"])) not in decided:
            found.append(_issue("risk_match_needed", "block", f"{p.get('project')}: are these the same risk? A: {p['a_text'][:120]!r} ({p['a']}) B: {p['b_text'][:120]!r} ({p['b']})", project=p.get("project")))
    if ledger is None and records:
        found.append(_issue("no_baseline", "warn", "no ledger for last month in history/: nothing was compared with last month (seed it from the last monthly report)"))
    return found


def _merge_pending(work: Path) -> list[dict]:
    """Unnumbered risk pairs merge still needs judged (recomputed from the extracts)."""
    pending = []
    for path in sorted((work / "consolidated").glob("*.json")):
        if path.stem == PROGRAM_KEY:
            continue
        rec = _read(path, {})
        items = [(s["file"], s["cite"], r) for r in rec.get("risks_issues", []) if r.get("id") == "unnumbered" and not r.get("carried") for s in r.get("sources", [])[:1]]
        for i, (fa, ca, ra) in enumerate(items):
            for fb, cb, rb in items[i + 1 :]:
                if fa != fb:
                    pending.append({"project": rec["project"], "a": f"{fa} {ca}", "b": f"{fb} {cb}", "a_text": ra.get("description", ""), "b_text": rb.get("description", "")})
    return pending


# ---------------------------------------------------------------- qa


def _style_acronyms(cfg: Config) -> set[str]:
    path = cfg.root / STYLE_GUIDE
    if not path.is_file():
        return set()
    text = path.read_text(encoding="utf-8")
    block = text.split("## Acronyms", 1)[-1]
    return {m.group(0) for m in re.finditer(r"\b[A-Z][A-Za-z&]{1,7}\b", block) if m.group(0).isupper() or "&" in m.group(0)}


def _project_names(cfg: Config) -> set[str]:
    names = set()
    for _slug, _team, proj in iter_projects(cfg.teams):
        for n in [proj["name"], *proj.get("aliases", [])]:
            names.update(w for w in re.findall(r"[A-Za-z&]+", n) if w.isupper())
    return names


def _anchor_text(work: Path, manifest: dict, file: str, anchor: str) -> str | None:
    """Text of one anchor's line (or table rows) in the normalized report of `file`."""
    rec = next((f for f in manifest.get("files", []) if f["file"] == file), None)
    if rec is None:
        return None
    md_path = work / rec["normalized"]
    m = ANCHOR_RE.match(anchor)
    if not m or not md_path.is_file():
        return None
    base, row = m.group(1), m.group(2)
    if base.startswith("P"):
        for line in md_path.read_text(encoding="utf-8").splitlines():
            if line.startswith(f"[{base}] "):
                return line
        return None
    if base.startswith("S"):  # a whole slide: its lines up to the next slide
        text = md_path.read_text(encoding="utf-8")
        m = re.search(rf"^\[{base}\] .*?(?=^\[S\d+\] |\Z)", text, re.M | re.S)
        return m.group(0) if m else None
    sidecar = _read(md_path.with_suffix(".json"), {"tables": []})
    table = next((t for t in sidecar["tables"] if t["anchor"] == base), None)
    if table is None:
        return None
    rows = table["rows"]
    if row is not None:
        r = int(row)
        return " | ".join(rows[r]) if 0 < r < len(rows) else None
    return "\n".join(" | ".join(r) for r in rows)


def _date_variants(token: str) -> set[str]:
    m = re.match(r"(\d{1,2})/(\d{1,2})/(\d{2,4})", token)
    mo, d, y = int(m.group(1)), int(m.group(2)), int(m.group(3)) % 100
    out = set()
    for mm in (f"{mo}", f"{mo:02d}"):
        for dd in (f"{d}", f"{d:02d}"):
            for yy in (f"{y:02d}", f"20{y:02d}"):
                out.add(f"{mm}/{dd}/{yy}")
                out.add(f"{mm}-{dd}-{yy}")
    out.add(f"20{y:02d}-{mo:02d}-{d:02d}")
    return out


def _qa(cfg: Config, month: str, work: Path, manifest: dict) -> list[dict]:
    found: list[dict] = []
    sections = work / "sections"
    known = _style_acronyms(cfg) | _project_names(cfg) | ALWAYS_OK

    for slug, team in cfg.teams.items():
        if not (sections / f"{slug}.md").is_file():
            found.append(_issue("missing_team_section", "block", f"no section for {team['name']} (sections/{slug}.md)", team=slug))
    if not (sections / "_program.md").is_file():
        found.append(_issue("missing_program_section", "block", "no Program Update section (sections/_program.md)"))

    unknown_acronyms: dict[str, str] = {}
    for path in sorted(sections.glob("*.md")) if sections.is_dir() else []:
        text = path.read_text(encoding="utf-8")
        for n, raw in enumerate(text.splitlines(), start=1):
            line = raw.strip()
            prose = ANY_COMMENT_RE.sub("", line).strip(" -*")
            where = f"sections/{path.name}:{n}"
            if not prose or UNCITED_OK_RE.match(prose):
                continue
            for a in ACRONYM_RE.findall(prose):
                a = a.rstrip("s") if a.endswith("s") and a[:-1].isupper() else a
                if a not in known:
                    unknown_acronyms.setdefault(a, where)
            cites = [c for m in CITE_COMMENT_RE.finditer(line) for c in (x.strip() for x in m.group("body").split(";")) if c]
            if not cites:
                found.append(_issue("uncited_line", "block", f"{where}: no citation: {prose[:100]!r}", file=path.name, line=n))
                continue
            sources_text = []
            for c in cites:
                cm = ONE_CITE_RE.match(c)
                if not cm:
                    found.append(_issue("bad_citation", "block", f"{where}: citation {c!r} is not '<file> [P12]' or 'consolidated/<project>.json <field>'", file=path.name, line=n))
                    continue
                if cm["file"]:
                    cfile = work / cm["file"]
                    if not cfile.is_file():
                        found.append(_issue("citation_not_found", "block", f"{where}: {cm['file']} does not exist", file=path.name, line=n))
                    elif cm["field"].split()[0] == "counts":
                        counts = _read(cfile, {}).get("counts") or {}
                        allowed = {v for v in counts.values() if isinstance(v, int)}
                        bare = LABEL_NUM_RE.sub(" ", ID_TOKEN_RE.sub(" ", DATE_TOKEN_RE.sub(" ", prose)))
                        stated = {int(x) for x in COUNT_RE.findall(bare) if not 1990 <= int(x) <= 2100}  # not a year
                        for x in sorted(stated - allowed):
                            found.append(_issue("count_not_in_consolidated", "block", f"{where}: {x} is not one of the counts in {cm['file']} ({sorted(allowed)})", file=path.name, line=n))
                    sources_text.append(None)
                    continue
                t = _anchor_text(work, manifest, cm["rfile"], cm["anchor"])
                if t is None:
                    found.append(_issue("citation_not_found", "block", f"{where}: {c} is not in this month's reports", file=path.name, line=n))
                sources_text.append(t)
            checkable = [t for t in sources_text if t is not None]
            if checkable and len(checkable) == len(sources_text):
                src = "\n".join(checkable)
                for tok in DATE_TOKEN_RE.findall(prose):
                    if not any(v in src for v in _date_variants(tok)):
                        found.append(_issue("date_not_in_source", "warn", f"{where}: {tok} is not in the cited source", file=path.name, line=n))
                for tok in ID_TOKEN_RE.findall(prose):
                    if tok not in src:
                        found.append(_issue("id_not_in_source", "warn", f"{where}: {tok} is not in the cited source", file=path.name, line=n))
    for a, where in sorted(unknown_acronyms.items()):
        found.append(_issue("undefined_acronym", "warn", f"{a} (first at {where}) is not in style-guide.md", acronym=a))

    cons = work / "consolidated"
    for path in sorted(cons.glob("*.json")) if cons.is_dir() else []:
        if path.stem == PROGRAM_KEY:
            continue
        rec = _read(path, {})
        sec = sections / f"{rec['team']}.md"
        if not sec.is_file():
            continue
        body = norm_key(sec.read_text(encoding="utf-8"))
        for r in rec.get("risks_issues", []):
            if r.get("status") != "closed" and r.get("id") != "unnumbered" and _rid_key(r["id"]) not in body:
                found.append(_issue("risk_missing_from_draft", "warn", f"{rec['project']}: open {r['id']} is not in sections/{rec['team']}.md", project=rec["project"]))

    for path in sorted((work / "extracted").glob("**/*.json")):
        low = (_read(path, {}).get("confidence") or {}).get("low_items") or []
        for item in low:
            found.append(_issue("low_confidence", "warn", f"{path.relative_to(work)}: {item}", file=str(path.relative_to(work))))

    out = cfg.month_dir("out", month)
    if not (out / f"FDA_Monthly_Status_{month}.docx").is_file():
        found.append(_issue("not_rendered", "warn", f"no rendered report in out/{month}/: run python -m fda_status render {month}"))
    return found


# ---------------------------------------------------------------- entry


def run_checks(cfg: Config, month: str, stage: str) -> dict:
    work = cfg.month_dir("work", month)
    manifest_path = work / "manifest.json"
    if not manifest_path.is_file():
        return {"stage": stage, "open": [{"code": "not_ingested", "severity": "block", "detail": f"run /ingest {month} first"}], "blocking_open": 1}
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    found = list(manifest["issues"])

    for path in sorted((work / "extracted").glob("**/*.json")):
        for err in validate_file(path, work):
            found.append(_issue("invalid_extract", "block", f"{path.relative_to(work)}: {err}"))

    found += _verify_consolidated(cfg, month, work)
    if stage == "qa":
        found += _qa(cfg, month, work, manifest)

    settled = {o["item"] for o in _read(work / "overrides.json", [])}
    for issue in found:
        # Stable across re-runs, so an override still matches after a re-ingest.
        digest = hashlib.sha1(f"{issue['code']}|{issue['detail']}".encode("utf-8")).hexdigest()[:8]
        issue.setdefault("id", f"{issue['code']}-{digest}")
        issue["settled"] = issue["id"] in settled

    open_items = [i for i in found if not i["settled"]]
    open_items.sort(key=lambda i: (i["severity"] != "block", i["code"]))
    return {
        "stage": stage,
        "open": open_items,
        "blocking_open": sum(1 for i in open_items if i["severity"] == "block"),
        "settled": [i for i in found if i["settled"]],
        "not_built_yet": [],
    }
