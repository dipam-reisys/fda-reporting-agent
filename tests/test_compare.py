"""compare against a human-made monthly report; rows after the month; verify asks about stale items."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from docx import Document

from fda_status.checks import run_checks
from fda_status.compare import canon, compare, similar
from fda_status.merge import _table, consolidate

from .test_merge import MONTH, _sirce_md, _write_sections, cfg, month  # noqa: F401  (fixtures)


def build_human_monthly(path: Path) -> Path:
    doc = Document()
    doc.add_heading("SIRCE Delivery Team", level=1)
    doc.add_heading("7.1eNSpect", level=2)
    doc.add_heading("Major Accomplishments", level=3)
    doc.add_paragraph("eNSpect 26.1.0 deployed to Production.", style="List Bullet")
    doc.add_paragraph("New team members were onboarded within eNSpect team to support OY5 work.", style="List Bullet")
    doc.add_heading("DME Activities", level=3)
    doc.add_paragraph("ENSP-16761: Notification Service migration is in progress.", style="List Paragraph")
    doc.add_heading("O&M Activities", level=3)
    t = doc.add_table(rows=3, cols=3)
    for r, row in enumerate([["Incident Ticket", "Date Opened", "Status/Cause"], ["INC6038097", "11-16-2026 13:39", "Resolved"], ["INC6099999", "11-20-2026 10:00", "Closed"]]):
        for c, v in enumerate(row):
            t.cell(r, c).text = v
    t = doc.add_table(rows=2, cols=4)
    for r, row in enumerate([["Scheduled Date/Time", "Maintenance Description", "Impacted Environment", "Status"], ["11/24/2026", "ORACLE DB", "Pre-production", "Pass"]]):
        for c, v in enumerate(row):
            t.cell(r, c).text = v
    doc.add_heading("Risks / Issues / Key Decisions", level=3)
    for line in ["Risk #45 (Status: OPEN)", "Description: data migration failures may interrupt offline inspections.", "Trigger Date: 8/15/2027"]:
        doc.add_paragraph(line, style="List Paragraph")
    doc.add_heading("Labs Delivery Team", level=1)
    doc.add_heading("8.1ALIS", level=2)
    doc.add_heading("Major Accomplishments", level=3)
    doc.add_paragraph("ALIS work that has no weekly report this month.")
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(path))
    return path


def test_canon_and_similar():
    assert canon("DME Milestones & Releases") == "upcoming" and canon("O&M Activities:") == "om"
    assert canon("Risks / Concerns / Key Decisions") == "risks" and canon("Development, Modernization & Enhancement (DME)") == "dme"
    assert similar("Validation testing of the Produce Commodities update over the ETL is complete", "The team completed validation of the Produce Commodities update sent through the ETL")
    assert not similar("Release deployed", "Release deployed")  # too short to judge


def test_compare_classifies_found_missed_and_not_in_inputs(month, tmp_path):  # noqa: F811
    consolidate(month, MONTH)
    _write_sections(month, _sirce_md(month))
    human = build_human_monthly(tmp_path / "human" / "November monthly.docx")
    r = compare(month, MONTH, human)
    assert r["projects_compared"] == ["eNSpect"] and "ALIS" in r["projects_not_compared"]
    p = r["projects"]["eNSpect"]
    acc = p["subsections"]["accomplishments"]
    assert acc["ids"]["found"] == ["26.1.0"]  # a line with an ID is scored by its ID
    assert acc["lines"]["not_in_inputs"] == ["New team members were onboarded within eNSpect team to support OY5 work."]
    # the description is in the input report, but the draft shortened it away
    assert p["subsections"]["risks"]["lines"]["missed"] == ["Description: data migration failures may interrupt offline inspections."]
    assert p["subsections"]["dme"]["ids"]["missed"] == ["ENSP-16761"]  # in the input reports, not in the draft
    inc = p["rows"]["incidents"]
    assert inc["found"] == 1 and inc["not_in_inputs"] == ["INC6099999"]
    pat = p["rows"]["patching"]
    (diff,) = pat["status_differs"]
    assert diff["human"] == "Pass" and diff["generated"] == "Pending" and not diff["human_status_in_inputs"]
    (risk,) = p["risks"]
    assert risk["result"] == "found" and risk["status_human"] == risk["status_generated"] == "open"
    assert not risk["trigger_matches"]  # the test extract carries no trigger date
    assert r["scores"]["ids_recall"] < 1
    out = month.month_dir("out", MONTH)
    assert json.loads((out / f"compare_{MONTH}.json").read_text())["month"] == MONTH
    assert "missed: ENSP-16761" in (out / f"compare_{MONTH}.md").read_text()


def test_rows_dated_after_the_month_are_kept_apart():
    header = ["Scheduled Date/Time", "Maintenance Description", "Impacted Environment", "Status"]
    rep = {
        "file": "r.docx",
        "extract": {"patching": {"table": "[T5]", "rows": 2}},
        "tables": {"T5": {"rows": [header, ["11/30/2026 – / 12/4/2026", "DB", "Pre-production", "Pending"], ["12/8/2026 – / 12/11/2026", "APP", "Development", "Pending"]]}},
    }
    t = _table([rep], "patching", None, date(2026, 11, 30))
    assert [r["cells"][1] for r in t["rows"]] == ["DB"] and [r["cells"][1] for r in t["after_month"]] == ["APP"]


def test_verify_asks_about_patching_outcomes_still_pending(month):  # noqa: F811
    consolidate(month, MONTH)
    open_items = run_checks(month, MONTH, "verify")["open"]
    pending = [i for i in open_items if i["code"] == "patching_outcome_unknown"]
    assert len(pending) == 1 and "11/24/2026" in pending[0]["detail"] and pending[0]["severity"] == "warn"
