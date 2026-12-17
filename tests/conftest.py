"""Synthetic reports shaped like the SCAIL weekly / bi-weekly samples.

No real report content is committed: fixtures are built here with python-docx,
reproducing the layout quirks found in the samples (header table, unstyled
section headings, body text in Heading 1, colour fills, data tables).
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from docx import Document
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls

REPO = Path(__file__).resolve().parent.parent


def build_report(
    path: Path,
    project: str = "eNSpect",
    period: str = "11/18/2026 – 12/1/2026",
    distributed: str = "12/2/2026",
    accomplishment: str = "eNSpect 26.1.0 deployed to Production.",
    incident: str = "INC6038097",
    incident_status: str = "Resolved",
    milestone_due: str | None = None,
    patching: list[tuple[str, str, str, str]] | None = None,
    unnumbered_risk: str | None = None,
) -> Path:
    """milestone_due / patching / unnumbered_risk add the parts merge needs; off by default."""
    doc = Document()
    head = doc.add_table(rows=3, cols=4)
    head.cell(0, 0).text, head.cell(0, 1).text = "Project:", project
    head.cell(1, 0).text, head.cell(1, 1).text = "Reporting Period:", period
    head.cell(2, 0).text, head.cell(2, 1).text = "REI Project Manager:", "Test PM"
    head.cell(2, 2).text, head.cell(2, 3).text = "Distributed On:", distributed

    doc.add_paragraph("The purpose of this system is described here.")
    doc.add_heading("Significant Accomplishments", level=1)
    doc.add_paragraph(accomplishment, style="List Bullet")
    doc.add_paragraph("DME Activities")  # a real heading with no heading style
    doc.add_heading("Recent Activities", level=2)
    doc.add_paragraph("ENSP-16761: Notification Service migration is in progress.")
    doc.add_heading("O & M Activities", level=1)
    doc.add_paragraph("Production issue resolution.")
    doc.add_heading("Notable Recent Issues", level=2)
    doc.add_heading("No notable new issues in the last two weeks.", level=1)  # body text in Heading 1

    doc.add_heading("O&M Support", level=1)
    tickets = doc.add_table(rows=3, cols=3)
    for c, v in enumerate(["Incident Ticket", "Date Opened", "Status/Cause"]):
        tickets.cell(0, c).text = v
    for c, v in enumerate([incident, "11-16-2026 13:39", incident_status]):
        tickets.cell(1, c).text = v
    # row 2 left blank: dropped by the parser
    tickets.cell(1, 2)._tc.get_or_add_tcPr().append(parse_xml(f'<w:shd {nsdecls("w")} w:val="clear" w:fill="00B050"/>'))

    if patching:
        doc.add_paragraph("Patching Support")
        t = doc.add_table(rows=1 + len(patching), cols=4)
        for c, v in enumerate(["Scheduled Date/Time", "Maintenance Description", "Impacted Environment", "Status"]):
            t.cell(0, c).text = v
        for r, row in enumerate(patching, start=1):
            for c, v in enumerate(row):
                t.cell(r, c).text = v
    if milestone_due:
        doc.add_paragraph("DME Milestones & Releases")
        t = doc.add_table(rows=2, cols=3)
        for c, v in enumerate(["DME and O&M Milestones & Releases", "Status", "Due Date"]):
            t.cell(0, c).text = v
        for c, v in enumerate(["Release 27.0.0 Deployment to Production", "Planned", milestone_due]):
            t.cell(1, c).text = v

    doc.add_heading("Top Risks and Issues", level=1)
    doc.add_heading("Risk #45", level=1)
    doc.add_paragraph("Description: data migration failures may interrupt offline inspections.")
    doc.add_paragraph("Trigger Date: 8/15/2027")
    if unnumbered_risk:
        doc.add_paragraph(unnumbered_risk)
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(path))
    return path


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A throwaway repo root with the real config and schema."""
    shutil.copytree(REPO / "config", tmp_path / "config")
    return tmp_path


@pytest.fixture
def section_map():
    import yaml

    return yaml.safe_load((REPO / "config" / "section-map.yaml").read_text(encoding="utf-8"))
