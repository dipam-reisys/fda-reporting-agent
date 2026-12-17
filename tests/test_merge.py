"""merge, checks (verify + qa), render and seed on synthetic reports and a synthetic monthly report."""

from __future__ import annotations

import json
import re
import zipfile
from pathlib import Path

import pytest
from docx import Document

from fda_status.__main__ import main
from fda_status.approval import override
from fda_status.checks import run_checks
from fda_status.config import load_config
from fda_status.ingest import ingest
from fda_status.merge import consolidate
from fda_status.render import render
from fda_status.seed import build_ledger, seed_ledger
from fda_status.validate import validate_file

from .conftest import build_report

MONTH = "2026-11"
NOV18 = "Bi-Weekly Status Report eNSpect November 18"
DEC2 = "Bi-Weekly Status Report eNSpect December 2"


@pytest.fixture
def cfg(repo):
    return load_config(repo)


def _anchor(md: str, needle: str) -> str:
    for line in md.splitlines():
        if needle in line:
            return re.match(r"^\[(P\d+|T\d+)\]", line).group(0)
    raise AssertionError(f"{needle!r} not in the normalized report")


def _table(sidecar: dict, section: str) -> str:
    return next(f"[{t['anchor']}]" for t in sidecar["tables"] if t["section"] == section)


def make_extract(cfg, stem: str, *, milestones_due: str | None = None, risks=None, incident_rows: int | None = None, patching: bool = False) -> Path:
    work = cfg.month_dir("work", MONTH)
    safe = stem.replace(" ", "_")
    md = (work / "normalized" / "sirce" / f"{safe}.md").read_text()
    side = json.loads((work / "normalized" / "sirce" / f"{safe}.json").read_text())
    p_acc = _anchor(md, "deployed to Production")
    p_risk = _anchor(md, "Description: data migration")
    data = {
        "team": "sirce",
        "project": "eNSpect",
        "period": {**side["period"], "cadence": "biweekly"},
        "source": {"file": f"{stem}.docx", "sha256": side["sha256"], "normalized": f"normalized/sirce/{safe}.md"},
        "rag": None,
        "accomplishments": [{"text": "eNSpect 26.1.0 deployed to Production.", "cite": p_acc}],
        "dme_activities": [],
        "om_activities": [],
        "planned_next": [{"text": f"Next steps from {stem}.", "cite": p_acc}],
        "milestones": [],
        "risks_issues": risks
        if risks is not None
        else [{"id": "Risk #45", "type": "risk", "description": f"Migration risk ({stem}).", "status": "open", "cite": p_risk}],
        "key_decisions": [],
        "incidents": {"table": _table(side, "incidents"), "rows": 1 if incident_rows is None else incident_rows},
    }
    if milestones_due:
        data["milestones"] = [{"name": "Release 27.0.0 Deployment to Production", "status": "Planned", "due": milestones_due, "cite": f"{_table(side, 'milestones')[:-1]}.r1]"}]
    if patching:
        data["patching"] = {"table": _table(side, "patching"), "rows": 2}
    out = work / "extracted" / "sirce" / f"{safe}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data))
    return out


@pytest.fixture
def month(cfg):
    """Two in-month eNSpect reports: the incident changes, the milestone slips once."""
    sirce = cfg.month_dir("inbox", MONTH) / "sirce"
    build_report(
        sirce / f"{NOV18}.docx",
        period="11/4/2026 – 11/17/2026",
        distributed="11/18/2026",
        incident="INC6030001",
        incident_status="Pending Customer",
        milestone_due="1/14/2027",
        patching=[("11/10/2026", "APP SERVER - DEV", "Development", "Pass"), ("11/12/2026", "APP SERVER", "Production", "Pass")],
    )
    build_report(
        sirce / f"{DEC2}.docx",
        incident="INC6038097",
        milestone_due="1/28/2027",
        patching=[("11/24/2026", "ORACLE DB", "Pre-production", "Pending"), ("11/12/2026", "APP SERVER", "Production", "Pass")],
    )
    ingest(cfg, MONTH)
    a = make_extract(cfg, NOV18, milestones_due="2027-01-14", patching=True)
    b = make_extract(cfg, DEC2, milestones_due="2027-01-28", patching=True)
    work = cfg.month_dir("work", MONTH)
    assert validate_file(a, work) == [] and validate_file(b, work) == []
    return cfg


def _rec(cfg, name="eNSpect"):
    return json.loads((cfg.month_dir("work", MONTH) / "consolidated" / f"{name}.json").read_text())


def _ledger(cfg, projects: dict):
    path = cfg.month_dir("history", "2026-10") / "ledger.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"month": "2026-10", "projects": projects}))


# ---------------------------------------------------------------- merge


def test_merge_keys_risks_by_number_and_latest_report_wins(month):
    out = consolidate(month, MONTH)
    rec = _rec(month)
    (risk,) = rec["risks_issues"]
    assert risk["id"] == "Risk #45" and risk["description"] == f"Migration risk ({DEC2})."
    assert [s["file"] for s in risk["sources"]] == [f"sirce/{NOV18}.docx", f"sirce/{DEC2}.docx"]
    assert out["projects"]["eNSpect"]["reports"] == 2


def test_merge_unions_table_rows_by_ticket_and_counts_by_script(month):
    consolidate(month, MONTH)
    rec = _rec(month)
    assert sorted(r["key"] for r in rec["incidents"]["rows"]) == ["INC6030001", "INC6038097"]
    patch_keys = [r["key"] for r in rec["patching"]["rows"]]
    assert len(patch_keys) == 3  # the 11/12 production window is in both reports: one row
    assert rec["counts"] == {
        "incidents": 2,
        "incidents_resolved": 1,
        "incidents_open": 1,
        "patching_events": 3,
        "patching_production": 1,
        "patching_lower": 2,
        "incidents_carried_open": 0,
    }
    inc = next(r for r in rec["incidents"]["rows"] if r["key"] == "INC6038097")
    assert re.match(r"\[T\d+\.r1\]", inc["sources"][0]["cite"])


def test_merge_keeps_due_history_and_planned_next_from_last_report(month):
    consolidate(month, MONTH)
    rec = _rec(month)
    (m,) = rec["milestones"]
    assert m["due"] == "2027-01-28" and [d["due"] for d in m["due_history"]] == ["2027-01-14", "2027-01-28"]
    assert [p["text"] for p in rec["planned_next"]] == [f"Next steps from {DEC2}."]
    assert [a["text"] for a in rec["accomplishments"]] == ["eNSpect 26.1.0 deployed to Production."]
    assert len(rec["accomplishments"][0]["sources"]) == 2


def test_merge_carries_last_months_open_items(month):
    _ledger(
        month,
        {
            "eNSpect": {
                "project": "eNSpect",
                "milestones": [{"name": "Release 27.0.0 Deployment to Production", "status": "Planned", "due": "2027-01-07"}],
                "risks_issues": [
                    {"id": "Risk #44", "status": "open", "sources": [{"file": "Oct monthly.docx", "cite": "[P9]"}]},
                    {"id": "Risk #43", "status": "closed"},
                ],
                "incidents": {"header": ["Incident Ticket", "Date Opened", "Status/Cause"], "rows": [{"key": "INC6034469", "cells": ["INC6034469", "10-2-2026", "Pending Customer"], "status": "Pending Customer"}]},
                "counts": {"incidents": 30, "patching_events": 3},
            },
            "_program": {"change_request_log": {"header": ["ID", "Title"], "rows": [{"key": "1", "cells": ["1", "Bulk printing"], "status": "Completed"}]}},
        },
    )
    out = consolidate(month, MONTH)
    rec = _rec(month)
    ids = {r["id"]: r for r in rec["risks_issues"]}
    assert ids["Risk #44"]["carried"] and not ids["Risk #44"]["seen_this_month"]
    assert "Risk #43" not in ids  # closed last month: not carried
    assert any(r["key"] == "INC6034469" and r["carried"] for r in rec["incidents"]["rows"])
    assert rec["counts"]["incidents_carried_open"] == 1 and rec["counts"]["incidents"] == 2  # carried row not counted as this month's
    assert rec["milestones"][0]["last_month_due"] == "2027-01-07"
    program = json.loads((month.month_dir("work", MONTH) / "consolidated" / "_program.json").read_text())
    assert program["change_request_log"]["rows"][0]["cells"] == ["1", "Bulk printing"] and program["baseline"] == "2026-10"
    assert out["baseline"] == "2026-10"

    verify = run_checks(month, MONTH, "verify")
    codes = {i["code"] for i in verify["open"]}
    assert {"risk_vanished", "milestone_moved", "milestone_date_changed", "count_far_from_last_month"} <= codes
    vanished = next(i for i in verify["open"] if i["code"] == "risk_vanished")
    assert vanished["severity"] == "block" and "Oct monthly.docx [P9]" in vanished["detail"]

    override(month, MONTH, vanished["id"], "closed in October", "Closed at the Nov 3 review", "Lead A")
    assert all(i["code"] != "risk_vanished" for i in run_checks(month, MONTH, "verify")["open"])


def test_unnumbered_risks_wait_for_a_recorded_judgement(month):
    work = month.month_dir("work", MONTH)
    for stem, text in ((NOV18, "Staff turnover may slow DME."), (DEC2, "Losing staff could delay DME work.")):
        md = (work / "normalized" / "sirce" / f"{stem.replace(' ', '_')}.md").read_text()
        make_extract(month, stem, risks=[{"id": "unnumbered", "type": "risk", "description": text, "status": "open", "cite": _anchor(md, "Description:")}])
    out = consolidate(month, MONTH)
    (pair,) = out["needs_judgement"]
    assert any(i["code"] == "risk_match_needed" for i in run_checks(month, MONTH, "verify")["open"])

    (work / "risk_matches.json").write_text(json.dumps([{"a": pair["a"], "b": pair["b"], "same": True, "reason": "both describe staff loss slowing DME"}]))
    out = consolidate(month, MONTH)
    assert out["needs_judgement"] == []
    (risk,) = _rec(month)["risks_issues"]
    assert risk["description"] == "Losing staff could delay DME work." and risk["matched_by_judgement"][0]["reason"].startswith("both")
    assert all(i["code"] != "risk_match_needed" for i in run_checks(month, MONTH, "verify")["open"])


def test_count_mismatch_blocks_and_field_overrides_apply(month):
    make_extract(month, DEC2, milestones_due="2027-01-28", incident_rows=5, patching=True)
    override(month, MONTH, "eNSpect.milestones[Release 27.0.0 Deployment to Production].due", "2027-02-04", "moved on the Dec 1 call", "Lead A")
    out = consolidate(month, MONTH)
    assert out["overrides_unmatched"] == []
    (m,) = _rec(month)["milestones"]
    assert m["due"] == "2027-02-04" and m["overrides"][0]["note"] == "moved on the Dec 1 call"
    blocks = [i for i in run_checks(month, MONTH, "verify")["open"] if i["code"] == "count_mismatch"]
    assert blocks and "extract says 5 rows" in blocks[0]["detail"]


def test_verify_blocks_until_consolidated(month):
    v = run_checks(month, MONTH, "verify")
    assert v["blocking_open"] >= 1 and any(i["code"] == "not_consolidated" for i in v["open"])


def test_cli_merge_refuses_before_ingest(repo, capsys):
    assert main(["--root", str(repo), "merge", MONTH]) == 1
    assert "run /ingest" in capsys.readouterr().out


# ---------------------------------------------------------------- draft, qa, render


def _write_sections(cfg, sirce_md: str):
    sec = cfg.month_dir("work", MONTH) / "sections"
    sec.mkdir(parents=True, exist_ok=True)
    cite = f"<!-- cite: consolidated/_program.json counts -->"
    (sec / "_program.md").write_text(f"# Program Update\n\n### Executive Summary of Major Accomplishments\n\n- Resolved 1 incident ticket in November. {cite}\n\n### Change Request Log\n")
    (sec / "sirce.md").write_text(sirce_md)
    return sec


def _sirce_md(cfg) -> str:
    work = cfg.month_dir("work", MONTH)
    md = (work / "normalized" / "sirce" / f"{DEC2.replace(' ', '_')}.md").read_text()
    p = _anchor(md, "deployed to Production")
    return (
        "# SIRCE Delivery Team\n\n## eNSpect\n\n### Major Accomplishments\n\n"
        f"- eNSpect 26.1.0 deployed to Production. <!-- cite: sirce/{DEC2}.docx {p} -->\n"
        "\n### O&M Activities\n\n- Production issue resolution continued.\n"
        "\n### Upcoming Activities\n\n"
        f"- Release 27.0.0 is planned; the ZQX review is pending. <!-- cite: sirce/{DEC2}.docx [P999] -->\n"
        "\n### Risks / Issues / Key Decisions\n\n"
        f"- Risk #45: migration risk remains open. <!-- cite: sirce/{DEC2}.docx {p} -->\n"
    )


def test_qa_flags_uncited_lines_bad_citations_acronyms_and_missing_teams(month):
    consolidate(month, MONTH)
    _write_sections(month, _sirce_md(month))
    qa = run_checks(month, MONTH, "qa")
    by_code = {}
    for i in qa["open"]:
        by_code.setdefault(i["code"], []).append(i)
    assert "Production issue resolution" in by_code["uncited_line"][0]["detail"]
    assert "[P999]" in by_code["citation_not_found"][0]["detail"]
    assert any(i["acronym"] == "ZQX" for i in by_code["undefined_acronym"])
    assert {i["team"] for i in by_code["missing_team_section"]} == set(month.teams) - {"sirce"}
    assert "not_rendered" in by_code
    assert qa["blocking_open"] > 0


def test_qa_checks_dates_and_ids_against_the_cited_source(month):
    consolidate(month, MONTH)
    work = month.month_dir("work", MONTH)
    md = (work / "normalized" / "sirce" / f"{DEC2.replace(' ', '_')}.md").read_text()
    p = _anchor(md, "deployed to Production")
    _write_sections(month, f"## eNSpect\n\n- eNSpect 26.2.0 deployed to Production on 11/20/26. <!-- cite: sirce/{DEC2}.docx {p} -->\n")
    codes = [(i["code"], i["detail"]) for i in run_checks(month, MONTH, "qa")["open"]]
    assert any(c == "id_not_in_source" and "26.2.0" in d for c, d in codes)
    assert any(c == "date_not_in_source" and "11/20/26" in d for c, d in codes)


def test_render_fills_template_with_tables_and_cites_as_comments(month):
    _ledger(month, {"_program": {"change_request_log": {"header": ["ID", "Title"], "rows": [{"key": "1", "cells": ["1", "Bulk printing"], "status": "Completed"}]}}})
    consolidate(month, MONTH)
    _write_sections(month, _sirce_md(month))
    out = render(month, MONTH)
    assert out["template"] == "stand-in" and "labs" in out["sections_missing"]
    clean, review = Path(out["report"]), Path(out["review_copy"])
    doc = Document(str(clean))
    text = "\n".join(p.text for p in doc.paragraphs)
    assert "November 2026" in text and "{{" not in text and "cite:" not in text
    headings = [p.text for p in doc.paragraphs if p.style.name.startswith("Heading")]
    assert headings[:3] == ["Program Update", "Executive Summary of Major Accomplishments", "Change Request Log"]
    assert "eNSpect" in headings
    first_cells = [t.rows[0].cells[0].text for t in doc.tables]
    assert first_cells[0] == "ID"  # the Change Request Log, carried from the ledger
    assert "Incident Ticket" in first_cells and "Milestone" in first_cells
    with zipfile.ZipFile(clean) as z:
        assert "word/comments.xml" not in z.namelist()
    with zipfile.ZipFile(review) as z:
        comments = z.read("word/comments.xml").decode()
    assert f"sirce/{DEC2}.docx" in comments and out["citation_comments"] > 0


def test_render_refuses_without_sections(cfg, capsys):
    assert main(["--root", str(cfg.root), "render", MONTH]) == 1
    assert "run /draft" in capsys.readouterr().out


# ---------------------------------------------------------------- seed


def build_monthly(path: Path) -> Path:
    doc = Document()
    doc.add_heading("Program Update", level=1)
    doc.add_paragraph("Resolved 460 Tier 3 tickets in October")
    doc.add_heading("Change Request Log", level=3)
    t = doc.add_table(rows=2, cols=5)
    for c, v in enumerate(["ID", "Project", "Title", "Approval Status", "Implementation Status"]):
        t.cell(0, c).text = v
    for c, v in enumerate(["1", "CMARS", "Bulk printing", "Approved", "Completed"]):
        t.cell(1, c).text = v
    doc.add_heading("Operations and Maintenance Support", level=1)
    doc.add_paragraph("Resolved 460 out of 497 Tier 3 tickets in October, please see the following table:")
    doc.add_heading("SIRCE Delivery Team", level=1)
    doc.add_heading("7.1eNSpect", level=2)
    doc.add_heading("Upcoming Activities", level=3)
    t = doc.add_table(rows=3, cols=3)
    for c, v in enumerate(["DME and O&M Milestones & Releases", "Status", "Due Date"]):
        t.cell(0, c).text = v
    for c, v in enumerate(["Release 26.1.0 Deployment to Production", "Planned", "11/19/26"]):
        t.cell(1, c).text = v
    for c, v in enumerate(["Release 27.0.0 Deployment to Production", "Planned", "01/28/27"]):
        t.cell(2, c).text = v
    doc.add_heading("Risks / Issues / Key Decisions", level=3)
    for line in [
        "Risk #43",
        "Description: The technical lead is leaving.",
        "Mitigation Plan: Use existing experts.",
        "Trigger Date: 10/15/26",
        "Update: Recommended status: Close",
        "Coverage is in place.",
        "Status: Closed",
        "Risk #44: Lead architect resignation",
        "Description: Loss of architectural leadership.",
        "Trigger Date: 10/15/26",
        "Update: Knowledge transfer sessions continue.",
    ]:
        doc.add_paragraph(line, style="List Paragraph")
    doc.add_heading("Labs Delivery Team", level=1)
    doc.add_heading("8.1ALIS", level=2)
    doc.add_heading("Risks / Issues / Key Decisions", level=3)
    doc.add_paragraph("Risk #60: Cross-team dependencies")
    doc.add_paragraph("Trigger Date: 5/28/27")
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(path))
    return path


def test_seed_parses_the_monthly_report_into_a_ledger(cfg, tmp_path):
    src = build_monthly(tmp_path / "src" / "October monthly.docx")
    ledger, summary = build_ledger(cfg, "2026-10", src)
    e = ledger["projects"]["eNSpect"]
    assert [(r["id"], r["status"]) for r in e["risks_issues"]] == [("Risk #43", "closed"), ("Risk #44", "open")]
    r43 = e["risks_issues"][0]
    assert r43["trigger_date"] == "2026-10-15" and "Coverage is in place." in r43["update"]
    assert [m["due"] for m in e["milestones"]] == ["2026-11-19", "2027-01-28"]
    assert ledger["projects"]["ALIS"]["risks_issues"][0]["title"] == "Cross-team dependencies"
    program = ledger["projects"]["_program"]
    assert program["counts"]["tier3_resolved"] == 460
    assert program["change_request_log"]["rows"][0]["cells"][:3] == ["1", "CMARS", "Bulk printing"]
    assert summary["headings_not_matched"] == []

    out = seed_ledger(cfg, "2026-10", src)
    assert Path(out["ledger"]).is_file()
    with pytest.raises(Exception, match="already exists"):
        seed_ledger(cfg, "2026-10", src)


def test_seeded_ledger_is_next_months_baseline(month, tmp_path):
    seed_ledger(month, "2026-10", build_monthly(tmp_path / "src" / "October monthly.docx"))
    consolidate(month, MONTH)
    rec = _rec(month)
    ids = {r["id"]: r for r in rec["risks_issues"]}
    assert ids["Risk #44"]["carried"]
    (m,) = [m for m in rec["milestones"] if m["name"].startswith("Release 27")]
    assert m["last_month_due"] == "2027-01-28"
    alis = _rec(month, "ALIS")
    assert alis["no_reports_this_month"] and alis["risks_issues"][0]["id"] == "Risk #60"


# ---------------------------------------------------------------- evaluate


def test_evaluate_scores_the_month_against_the_human_report(month, tmp_path, capsys):
    consolidate(month, MONTH)
    human = build_monthly(tmp_path / "src" / "November monthly.docx")
    rc = main(["--root", str(month.root), "evaluate", MONTH, "--against", str(human), "--threshold", "0.9"])
    result = json.loads(capsys.readouterr().out)
    assert rc == 1 and not result["passed"]
    assert result["projects_scored"] == ["eNSpect"] and "ALIS" in result["projects_not_scored"]
    # Release 27.0.0 is in both, due 1/28/27 in both; 26.1.0 is only in the human report.
    assert result["per_project"]["eNSpect"]["milestone_recall"] == 0.5
    assert result["scores"]["milestone_due_match"] == 1.0
    assert set(result["missed"]["risks"]) == {"eNSpect: Risk #43", "eNSpect: Risk #44"}
    assert result["missed"]["change_requests"] == ["1"]
    assert result["scores"]["rag_accuracy"] is None and "not applicable" in result["rag_note"]
    assert "rag_accuracy" not in result["below_threshold"]
    assert (month.month_dir("out", MONTH) / f"evaluation_{MONTH}.json").is_file()
    main(["--root", str(month.root), "evaluate", MONTH, "--against", str(human), "--summary"])
    summary = json.loads(capsys.readouterr().out)
    assert "missed" not in summary and summary["projects_scored"] == 1 and "scores" in summary


def test_acronym_check_skips_ticket_prefixes_and_dotnet():
    from fda_status.checks import ACRONYM_RE

    assert ACRONYM_RE.findall("ENSP-16761 on .NET 10 uses BIMO data") == ["BIMO"]


def test_qa_blocks_a_count_that_no_longer_matches_the_merge(month):
    consolidate(month, MONTH)
    sec = month.month_dir("work", MONTH) / "sections"
    sec.mkdir(parents=True, exist_ok=True)
    (sec / "_program.md").write_text(
        "# Program Update\n\n### Executive Summary of Major Accomplishments\n\n"
        "- 1 of 2 incident tickets were resolved. <!-- cite: consolidated/_program.json counts -->\n"
        "- 1 of 14 incident tickets were resolved. <!-- cite: consolidated/_program.json counts -->\n"
        "- No Tier 3 input was received for November 2026. <!-- cite: consolidated/_program.json counts -->\n"
    )
    stale = [i for i in run_checks(month, MONTH, "qa")["open"] if i["code"] == "count_not_in_consolidated"]
    assert len(stale) == 1 and "14 is not one of the counts" in stale[0]["detail"]
