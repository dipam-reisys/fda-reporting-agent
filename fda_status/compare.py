"""compare: the generated month against the human-made monthly report, item by item.

    python -m fda_status compare 2026-11 --against "<the November monthly>.docx"

Only projects that have weekly or bi-weekly reports this month are compared
(the human report covers every project; the samples may not). For each such
project, every item in the human report's project section is classified:

- found:        the generated report has it (draft text, or a table render adds)
- missed:       it is in this month's input reports, but the generated report
                does not have it: a real gap in extraction, merge or drafting
- not_in_inputs: it is in none of this month's input reports (the human had
                another report, a meeting or their own knowledge): not scored

Items are
- IDs: ticket and release identifiers (ENSP-16748, INC6034469, 27.0.0) in
  each subsection's text and table rows
- lines: the subsection's sentences and bullets without an ID, matched by
  shared content words (overlap of at least 0.6 and 4 words)
- milestones (name, status, due date) and risks (number, trigger date, status)
- incident and patching table rows (found, missed, extra), and rows whose
  status differs, with whether the human status appears in the inputs
The generated side is also checked the other way: IDs and milestone rows the
generated report has that the human report does not ("extra"), for a person
to judge.

Subsections are compared by meaning, not exact heading text:
accomplishments, dme, om, upcoming (milestones included), risks, discussion.

Writes out/<month>/compare_<month>.json and a readable compare_<month>.md.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from .approval import Refused
from .config import Config, check_month
from .deck import parse_sections
from .merge import PROGRAM_KEY, _rid_key, project_key
from .render import report_milestones
from .seed import build_ledger
from .tables import clean, is_done, norm_key
from .checks import _date_variants

ID_RE = re.compile(r"\b(?:[A-Z]{2,6}-\d{3,}|INC\d{6,}|RITM\d{6,}|CHG\d{6,}|\d{1,3}\.\d{1,3}\.\d{1,3})\b")
WORD_RE = re.compile(r"[a-z][a-z0-9]+")
STOP = set(
    "the and for with from that this was were are has have had been being into onto over under than then their there these those which while will would "
    "team its also all any each per not but our out new can may via one two use used using work worked working completed complete continued continue "
    "currently ongoing progress status update updates updated report reports reported".split()
)
CANON = ("accomplishments", "dme", "om", "upcoming", "risks", "discussion")


def canon(sub: str) -> str | None:
    s = norm_key(sub)
    if "milestone" in s or "upcoming" in s or "key milestones" in s:
        return "upcoming"
    if "accomplish" in s:
        return "accomplishments"
    if s.startswith("dme") or "development modernization" in s:
        return "dme"
    if s.startswith("o m") or "o m activities" in s:
        return "om"
    if "risk" in s or "decision" in s:
        return "risks"
    if "discussion" in s or "open issue" in s:
        return "discussion"
    return None


def words(text: str) -> set[str]:
    return {w for w in WORD_RE.findall(text.lower()) if w not in STOP and len(w) > 2}


def similar(a: str, b: str) -> bool:
    wa, wb = words(a), words(b)
    if len(wa) < 4 or len(wb) < 4:
        return False
    shared = wa & wb
    return len(shared) >= 4 and len(shared) / min(len(wa), len(wb)) >= 0.6


def _ids(text: str) -> set[str]:
    return set(ID_RE.findall(text))


# ---------------------------------------------------------------- the three sides


def _inputs(work: Path, manifest: dict, project: str) -> tuple[str, list[str]]:
    """All text of this month's input reports for a project: normalized lines and table rows."""
    lines: list[str] = []
    for f in manifest["files"]:
        if f["project"] != project or not f["in_month"] or f.get("duplicate_of"):
            continue
        md = work / f["normalized"]
        lines += [ln for ln in md.read_text(encoding="utf-8").splitlines() if ln.strip()]
        side = json.loads(md.with_suffix(".json").read_text(encoding="utf-8"))
        lines += [" | ".join(r) for t in side.get("tables", []) for r in t["rows"]]
    return "\n".join(lines), lines


def _generated(work: Path, rec: dict, team: str) -> dict[str, list[str]]:
    """The generated report's text for a project, by canonical subsection, tables included as render adds them."""
    out: dict[str, list[str]] = {c: [] for c in CANON}
    path = work / "sections" / f"{team}.md"
    if path.is_file():
        parsed = parse_sections(path.read_text(encoding="utf-8"))
        mine = next((v for k, v in parsed.items() if norm_key(k) == norm_key(rec["project"])), {})
        for sub, items in mine.items():
            c = canon(sub)
            if c:
                out[c] += [t for t, _c in items]
    out["upcoming"] += [" | ".join([m["name"], m.get("status", ""), m.get("due") or m.get("due_text") or ""]) for m in report_milestones(rec)]
    for which in ("incidents", "patching"):
        out["om"] += [" | ".join(r["cells"]) for r in rec.get(which, {}).get("rows", [])]
    return out


def _human(sec: dict) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {c: [] for c in CANON}
    for sub, lines in sec.items():
        c = canon(sub)
        if c:
            out[c] += lines
    return out


# ---------------------------------------------------------------- compare one project


def _compare_project(h: dict, gen: dict[str, list[str]], inputs_text: str, input_lines: list[str]) -> dict:
    human = _human(h.get("text", {}))
    gen_all = "\n".join(t for ts in gen.values() for t in ts)
    gen_ids = _ids(gen_all)
    inputs_ids = _ids(inputs_text)
    result: dict = {"subsections": {}, "extra_ids": []}
    human_ids_all: set[str] = set()

    for c in CANON:
        ids_found, ids_missed, ids_absent = [], [], []
        lines_found, lines_missed, lines_absent = [], [], []
        h_ids = sorted({i for ln in human[c] for i in _ids(ln)})
        human_ids_all.update(h_ids)
        for i in h_ids:
            if i in gen_ids:
                ids_found.append(i + ("" if i in _ids("\n".join(gen[c])) else " (in another subsection)"))
            elif i in inputs_ids:
                ids_missed.append(i)
            else:
                ids_absent.append(i)
        for ln in human[c]:
            if _ids(ln) or len(words(ln)) < 4:
                continue  # ID lines are scored by their IDs; short labels are not content
            if any(similar(ln, g) for g in gen[c]) or any(similar(ln, g) for ts in gen.values() for g in ts):
                lines_found.append(ln)
            elif any(similar(ln, s) for s in input_lines):
                lines_missed.append(ln)
            else:
                lines_absent.append(ln)
        if any((ids_found, ids_missed, ids_absent, lines_found, lines_missed, lines_absent)):
            result["subsections"][c] = {
                "ids": {"found": ids_found, "missed": ids_missed, "not_in_inputs": ids_absent},
                "lines": {"found": lines_found, "missed": lines_missed, "not_in_inputs": lines_absent},
            }
    result["extra_ids"] = sorted(i for i in gen_ids - human_ids_all if not re.fullmatch(r"\d+\.\d+\.\d+", i))
    return result


def _in_inputs_date(iso: str | None, inputs_text: str) -> bool:
    if not iso or not re.match(r"\d{4}-\d{2}-\d{2}$", iso):
        return False
    y, m, d = iso.split("-")
    return any(v in inputs_text for v in _date_variants(f"{int(m)}/{int(d)}/{y[2:]}"))


def _compare_rows(h: dict, rec: dict, kind: str, input_lines: list[str]) -> dict:
    """Table rows (incidents, patching): found, missed, not in inputs, extra; and status differences."""
    gen = {r["key"]: r for r in rec.get(kind, {}).get("rows", [])}
    gen_by_first = {norm_key(r["cells"][0]): r for r in gen.values() if r.get("cells")}
    out = {"found": 0, "missed": [], "not_in_inputs": [], "status_differs": [], "extra": []}
    seen = set()
    for r in h.get(kind, {}).get("rows", []):
        first = norm_key(r["cells"][0]) if r.get("cells") else ""
        g = gen.get(r["key"]) or (gen_by_first.get(first) if kind == "patching" else None)
        label = r["cells"][0] if kind == "incidents" else " | ".join(r["cells"][:3])
        if g:
            out["found"] += 1
            seen.add(g["key"])
            hs, gs = clean(r.get("status", "")), clean(g.get("status", ""))
            if norm_key(hs).split()[:1] != norm_key(gs).split()[:1]:
                first_word = (norm_key(hs).split() or [""])[0]
                rows_in = [ln for ln in input_lines if first and first in norm_key(ln) or r["key"] in ln]
                out["status_differs"].append(
                    {"row": label, "human": hs, "generated": gs, "human_status_in_inputs": any(first_word and first_word in norm_key(ln) for ln in rows_in)}
                )
            continue
        in_inputs = any(r["key"] in ln for ln in input_lines) or any(first and first in norm_key(ln) for ln in input_lines)
        (out["missed"] if in_inputs else out["not_in_inputs"]).append(label)
    out["extra"] = [(r["cells"][0] if kind == "incidents" else " | ".join(r["cells"][:3])) for k, r in gen.items() if k not in seen]
    return out


def _compare_structured(h: dict, rec: dict, inputs_text: str, input_lines: list[str]) -> dict:
    a_ms = {norm_key(m["name"]): m for m in rec.get("milestones", [])}
    ms = []
    for m in h.get("milestones", []):
        g = a_ms.get(norm_key(m["name"]))
        state = "found" if g else ("missed" if norm_key(m["name"]) in norm_key(inputs_text) else "not_in_inputs")
        ms.append(
            {
                "name": m["name"],
                "result": state,
                "human": {"status": m.get("status"), "due": m.get("due")},
                "generated": {"status": g.get("status"), "due": g.get("due")} if g else None,
                "due_matches": bool(g and m.get("due") and g.get("due") == m["due"]),
                "human_due_in_inputs": _in_inputs_date(m.get("due"), inputs_text),
            }
        )
    h_names = {norm_key(m["name"]) for m in h.get("milestones", [])}
    extra_ms = [m["name"] for m in report_milestones(rec) if norm_key(m["name"]) not in h_names]
    a_risks = {_rid_key(r["id"]): r for r in rec.get("risks_issues", []) if r.get("id") != "unnumbered"}
    risks = []
    for r in h.get("risks_issues", []):
        g = a_risks.get(_rid_key(r["id"]))
        risks.append(
            {
                "id": r["id"],
                "result": "found" if g else ("missed" if _rid_key(r["id"]) in norm_key(inputs_text) else "not_in_inputs"),
                "trigger_matches": bool(g and r.get("trigger_date") and g.get("trigger_date") == r["trigger_date"]),
                "status_human": r.get("status"),
                "status_generated": g.get("status") if g else None,
            }
        )
    return {"milestones": ms, "extra_milestones": extra_ms, "risks": risks, "rows": {k: _compare_rows(h, rec, k, input_lines) for k in ("incidents", "patching")}}


# ---------------------------------------------------------------- scores and report


def _score(found: int, missed: int) -> float | None:
    return round(found / (found + missed), 3) if found + missed else None


def compare(cfg: Config, month: str, against: Path | str) -> dict:
    check_month(month)
    work = cfg.month_dir("work", month)
    manifest_path = work / "manifest.json"
    if not manifest_path.is_file() or not (work / "consolidated").is_dir():
        raise Refused(f"nothing to compare: run /ingest, extract, /consolidate and /draft for {month} first")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    human, _ = build_ledger(cfg, month, against)

    projects = {}
    totals = {"ids": [0, 0, 0], "lines": [0, 0, 0], "milestones": [0, 0, 0], "risks": [0, 0, 0], "table_rows": [0, 0, 0]}
    for key, h in human["projects"].items():
        if key == PROGRAM_KEY:
            continue
        path = work / "consolidated" / f"{project_key(h['project'])}.json"
        rec = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None
        if not rec or not rec.get("reports"):
            continue
        inputs_text, input_lines = _inputs(work, manifest, h["project"])
        content = _compare_project(h, _generated(work, rec, rec["team"]), inputs_text, input_lines)
        structured = _compare_structured(h, rec, inputs_text, input_lines)
        for sub in content["subsections"].values():
            for kind in ("ids", "lines"):
                totals[kind][0] += len(sub[kind]["found"])
                totals[kind][1] += len(sub[kind]["missed"])
                totals[kind][2] += len(sub[kind]["not_in_inputs"])
        for kind in ("milestones", "risks"):
            for item in structured[kind]:
                totals[kind][("found", "missed", "not_in_inputs").index(item["result"])] += 1
        for rows in structured["rows"].values():
            totals["table_rows"][0] += rows["found"]
            totals["table_rows"][1] += len(rows["missed"])
            totals["table_rows"][2] += len(rows["not_in_inputs"])
        projects[h["project"]] = {"reports": [r["file"] for r in rec["reports"]], **content, **structured}

    scores = {f"{k}_recall": _score(v[0], v[1]) for k, v in totals.items()}
    result = {
        "month": month,
        "against": Path(against).name,
        "projects_compared": sorted(projects),
        "projects_not_compared": sorted(h["project"] for k, h in human["projects"].items() if k != PROGRAM_KEY and h["project"] not in projects),
        "scores": scores,
        "counts": {k: {"found": v[0], "missed": v[1], "not_in_inputs": v[2]} for k, v in totals.items()},
        "projects": projects,
    }
    out = cfg.month_dir("out", month)
    out.mkdir(parents=True, exist_ok=True)
    (out / f"compare_{month}.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    (out / f"compare_{month}.md").write_text(render_markdown(result), encoding="utf-8")
    return result


def render_markdown(r: dict) -> str:
    lines = [
        f"# Generated report vs {r['against']} ({r['month']})",
        "",
        f"Compared: {', '.join(r['projects_compared']) or 'none'}. Not compared (no input reports): {len(r['projects_not_compared'])} projects.",
        "",
        "| Item | Found | Missed (in inputs) | Not in inputs | Recall |",
        "| --- | --- | --- | --- | --- |",
    ]
    for k, c in r["counts"].items():
        s = r["scores"][f"{k}_recall"]
        lines.append(f"| {k} | {c['found']} | {c['missed']} | {c['not_in_inputs']} | {'n/a' if s is None else f'{s:.0%}'} |")
    for name, p in r["projects"].items():
        lines += ["", f"## {name}", "", f"Input reports: {', '.join(p['reports'])}", ""]
        for sub, d in p["subsections"].items():
            lines.append(f"### {sub}")
            for kind in ("ids", "lines"):
                for state in ("missed", "not_in_inputs", "found"):
                    for item in d[kind][state]:
                        lines.append(f"- {state.replace('_', ' ')}: {clean(item)[:220]}")
            lines.append("")
        lines.append("### milestones")
        for m in p["milestones"]:
            g = m["generated"]
            lines.append(f"- {m['result'].replace('_', ' ')}: {m['name']}: human {m['human']['status']} {m['human']['due']}; generated {(g or {}).get('status')} {(g or {}).get('due')}")
        for e in p["extra_milestones"]:
            lines.append(f"- extra (generated only): {e}")
        for m in p["milestones"]:
            if m["result"] == "found" and not m["due_matches"]:
                where = "the human date is in the inputs" if m["human_due_in_inputs"] else "the human date is not in the inputs"
                lines.append(f"- date differs: {m['name']} ({where})")
        for kind, rows in p["rows"].items():
            lines += ["", f"### {kind} table rows", "", f"- found: {rows['found']}"]
            for label in rows["missed"]:
                lines.append(f"- missed: {label}")
            for label in rows["not_in_inputs"]:
                lines.append(f"- not in inputs: {label}")
            for d in rows["status_differs"]:
                lines.append(f"- status differs: {d['row']}: human {d['human'][:40]!r}, generated {d['generated'][:40]!r} ({'human status is in the inputs' if d['human_status_in_inputs'] else 'human status is not in the inputs'})")
            for label in rows["extra"]:
                lines.append(f"- extra (generated only): {label}")
        lines += ["", "### risks"]
        for x in p["risks"]:
            lines.append(f"- {x['result'].replace('_', ' ')}: {x['id']}, trigger date {'matches' if x['trigger_matches'] else 'differs'}; status human {x['status_human']}, generated {x['status_generated']}")
        if p["extra_ids"]:
            lines += ["", "### extra IDs (generated only)", "", ", ".join(p["extra_ids"])]
    return "\n".join(lines) + "\n"
