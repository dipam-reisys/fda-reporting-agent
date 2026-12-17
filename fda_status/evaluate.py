"""evaluate: compare the agent's month with the human-made monthly report for it.

The deployment gate ("Gate 2: past-month draft matches the manual report"):
run the agent on a past month's weekly reports, then

    python -m fda_status evaluate 2026-10 --against "<October monthly>.docx" --threshold 0.9

The human report is parsed with the same rules as `seed`; the agent's side is
work/<month>/consolidated/. Scores, per project that has reports this month
(a project with no weekly reports cannot be scored) and overall:

- milestone recall: milestones in the human report that the agent also has
  (by name), and how many of those have the same due date
- risk recall: numbered risks in the human report that the agent also has
- incident recall: ticket numbers in the human report's incident tables
- change requests: rows of the human Change Request Log the agent carries
- citation coverage: share of drafted lines with a citation (from the qa checks)
- RAG accuracy: where the human report states a project's RAG status, the
  share the agent got right. The SCAIL reports carry none, so this is
  reported as not applicable (null, with rag_note) and never blocks the gate.

Writes out/<month>/evaluation_<month>.json. Exit 1 when any score is below
--threshold, so a CI job can stop a change that makes the drafts worse.
"""

from __future__ import annotations

import json
from pathlib import Path

from .config import Config
from .merge import PROGRAM_KEY, _rid_key
from .seed import build_ledger
from .tables import norm_key

SCORED = ("milestone_recall", "risk_recall", "incident_recall", "change_request_recall", "citation_coverage", "rag_accuracy")


def _ratio(hit: int, total: int) -> float | None:
    return round(hit / total, 3) if total else None


def _same_name(a: str, b: str) -> bool:
    a, b = norm_key(a), norm_key(b)
    return a == b or (len(a) > 8 and a in b) or (len(b) > 8 and b in a)


def _citation_coverage(work: Path) -> tuple[int, int]:
    from .checks import ANY_COMMENT_RE, CITE_COMMENT_RE, UNCITED_OK_RE

    lines = cited = 0
    for path in sorted((work / "sections").glob("*.md")):
        for raw in path.read_text(encoding="utf-8").splitlines():
            prose = ANY_COMMENT_RE.sub("", raw.strip()).strip(" -*")
            if not prose or UNCITED_OK_RE.match(prose):
                continue
            lines += 1
            cited += bool(CITE_COMMENT_RE.search(raw))
    return cited, lines


def evaluate(cfg: Config, month: str, against: Path | str, threshold: float = 0.9) -> dict:
    human, _ = build_ledger(cfg, month, against)
    work = cfg.month_dir("work", month)
    cons = work / "consolidated"
    agent = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in sorted(cons.glob("*.json"))} if cons.is_dir() else {}

    per_project = {}
    totals = {k: [0, 0] for k in ("milestones", "milestone_dates", "risks", "incidents", "rag")}
    missed: dict[str, list] = {"milestones": [], "risks": [], "incidents": [], "change_requests": []}
    for key, h in human["projects"].items():
        if key == PROGRAM_KEY:
            continue
        a = agent.get(key)
        if not a or not a.get("reports"):
            continue
        a_ms = a.get("milestones", [])
        m_hit = d_hit = 0
        for m in h["milestones"]:
            match = next((x for x in a_ms if _same_name(x["name"], m["name"])), None)
            if match:
                m_hit += 1
                d_hit += bool(m.get("due") and match.get("due") == m["due"])
            else:
                missed["milestones"].append(f"{h['project']}: {m['name']}")
        a_risks = {_rid_key(r["id"]) for r in a.get("risks_issues", []) if r.get("id") != "unnumbered"}
        h_risks = [r for r in h["risks_issues"]]
        r_hit = sum(1 for r in h_risks if _rid_key(r["id"]) in a_risks)
        missed["risks"] += [f"{h['project']}: {r['id']}" for r in h_risks if _rid_key(r["id"]) not in a_risks]
        a_inc = {r["key"] for r in a.get("incidents", {}).get("rows", [])}
        h_inc = [r["key"] for r in h["incidents"]["rows"]]
        i_hit = sum(1 for k in h_inc if k in a_inc)
        missed["incidents"] += [f"{h['project']}: {k}" for k in h_inc if k not in a_inc]

        h_rag = (h.get("rag") or {}).get("overall") if isinstance(h.get("rag"), dict) else h.get("rag")
        a_rag = (a.get("rag") or {}).get("last")
        rag_hit, rag_total = (int(a_rag == h_rag), 1) if h_rag else (0, 0)
        for name, hit, total in (("milestones", m_hit, len(h["milestones"])), ("milestone_dates", d_hit, m_hit), ("risks", r_hit, len(h_risks)), ("incidents", i_hit, len(h_inc)), ("rag", rag_hit, rag_total)):
            totals[name][0] += hit
            totals[name][1] += total
        per_project[h["project"]] = {
            "milestone_recall": _ratio(m_hit, len(h["milestones"])),
            "milestone_due_match": _ratio(d_hit, m_hit),
            "risk_recall": _ratio(r_hit, len(h_risks)),
            "incident_recall": _ratio(i_hit, len(h_inc)),
            "rag_accuracy": _ratio(rag_hit, rag_total),
        }

    h_crs = human["projects"][PROGRAM_KEY]["change_request_log"]["rows"]
    a_crs = {r["key"] for r in agent.get(PROGRAM_KEY, {}).get("change_request_log", {}).get("rows", [])}
    cr_hit = sum(1 for r in h_crs if r["key"] in a_crs)
    missed["change_requests"] = [r["cells"][0] for r in h_crs if r["key"] not in a_crs]
    cited, lines = _citation_coverage(work)

    scores = {
        "milestone_recall": _ratio(*totals["milestones"]),
        "milestone_due_match": _ratio(*totals["milestone_dates"]),
        "risk_recall": _ratio(*totals["risks"]),
        "incident_recall": _ratio(*totals["incidents"]),
        "change_request_recall": _ratio(cr_hit, len(h_crs)),
        "citation_coverage": _ratio(cited, lines),
        "rag_accuracy": _ratio(*totals["rag"]),
    }
    below = [k for k in SCORED if scores[k] is not None and scores[k] < threshold]
    result = {
        "month": month,
        "against": Path(against).name,
        "threshold": threshold,
        "projects_scored": sorted(per_project),
        "projects_not_scored": sorted(h["project"] for k, h in human["projects"].items() if k != PROGRAM_KEY and h["project"] not in per_project),
        "scores": scores,
        "per_project": per_project,
        "below_threshold": below,
        "rag_note": None if totals["rag"][1] else "not applicable: the human report states no RAG status (the SCAIL reports carry none)",
        "passed": not below and bool(per_project),
        "missed": missed,
    }
    out = cfg.month_dir("out", month)
    out.mkdir(parents=True, exist_ok=True)
    (out / f"evaluation_{month}.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    return result
