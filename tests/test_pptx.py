"""PPTX ingest on a synthetic deck (no real report content)."""

from __future__ import annotations

import io
import json
from pathlib import Path

from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE
from pptx.util import Inches

from fda_status.config import load_config
from fda_status.ingest import ingest
from fda_status.pptx_extract import extract_pptx
from fda_status.validate import validate_file

PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000001000000010806000000"
    "1f15c4890000000d49444154789c6360000002000154a24f5f0000000049454e44ae426082"
)


def build_deck(path: Path, project: str = "eNSpect", period: str = "11/18/2026 – 12/1/2026") -> Path:
    prs = Presentation()
    s = prs.slides.add_slide(prs.slide_layouts[1])
    s.shapes.title.text = "Bi-Weekly Status Report"
    tf = s.placeholders[1].text_frame
    tf.text = f"Project: {project}"
    tf.add_paragraph().text = f"Reporting Period: {period}"
    tf.add_paragraph().text = "Distributed On: 12/2/2026"

    s = prs.slides.add_slide(prs.slide_layouts[1])
    s.shapes.title.text = "Significant Accomplishments"
    tf = s.placeholders[1].text_frame
    tf.text = "eNSpect 26.1.0 deployed to Production."
    sub = tf.add_paragraph()
    sub.text = "Pre-prod deployment on 11/5/2026."
    sub.level = 1
    s.notes_slide.notes_text_frame.text = "Deployment went smoothly; no rollback needed."

    s = prs.slides.add_slide(prs.slide_layouts[5])
    s.shapes.title.text = "O&M Support"
    rows = [["Incident Ticket", "Date Opened", "Status"], ["INC6038097", "11-16-2026", "Resolved"], ["INC6052382", "11-28-2026", ""]]
    table = s.shapes.add_table(3, 3, Inches(0.5), Inches(1.5), Inches(8), Inches(1.5)).table
    for r, row in enumerate(rows):
        for c, v in enumerate(row):
            table.cell(r, c).text = v
    table.cell(2, 2).fill.solid()
    table.cell(2, 2).fill.fore_color.rgb = RGBColor(0xFF, 0x00, 0x00)  # status only as a colour

    s = prs.slides.add_slide(prs.slide_layouts[5])
    s.shapes.title.text = "Top Risks and Issues"
    box = s.shapes.add_textbox(Inches(0.5), Inches(1.5), Inches(8), Inches(1)).text_frame
    box.text = "Risk #45: data migration failures may interrupt offline inspections."
    data = CategoryChartData()
    data.categories = ["Sprint 124", "Sprint 125"]
    data.add_series("Story points", (34, 41))
    s.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(0.5), Inches(3), Inches(6), Inches(3), data)

    s = prs.slides.add_slide(prs.slide_layouts[6])
    s.shapes.add_picture(io.BytesIO(PNG), Inches(1), Inches(1))

    path.parent.mkdir(parents=True, exist_ok=True)
    prs.save(str(path))
    return path


def test_pptx_slides_paragraphs_tables_notes_and_charts(tmp_path, section_map):
    ex = extract_pptx(build_deck(tmp_path / "deck.pptx"), section_map)
    md = ex.markdown
    assert ex.header["project"] == "eNSpect" and str(ex.period[0]) == "2026-11-18" and str(ex.distributed) == "2026-12-02"
    assert ex.sections_found == ["accomplishments", "incidents", "risks"]
    assert "[S2] slide 2: Significant Accomplishments" in md
    assert "] - eNSpect 26.1.0 deployed to Production." in md
    assert "]   - Pre-prod deployment on 11/5/2026." in md  # sub-bullet kept under its parent
    assert "(notes) Deployment went smoothly" in md
    inc = next(t for t in ex.tables if t["section"] == "incidents")
    assert inc["rows"][1][0] == "INC6038097" and inc["fills"][2][2] == "FF0000"
    assert "INC6038097" not in md  # table rows never reach the model
    chart = next(t for t in ex.tables if t["chart"])
    assert chart["rows"] == [["Series", "Sprint 124", "Sprint 125"], ["Story points", "34", "41"]]
    assert any("slide 5 has only pictures" in w for w in ex.warnings)


def test_pptx_goes_through_ingest_and_slide_cites_validate(repo):
    cfg = load_config(repo)
    build_deck(cfg.month_dir("inbox", "2026-11") / "sirce" / "eNSpect status December 2.pptx")
    manifest = ingest(cfg, "2026-11")
    (rec,) = manifest["files"]
    assert rec["project"] == "eNSpect" and rec["in_month"] and rec["normalized"].endswith(".md")
    assert not [i for i in manifest["issues"] if i["code"] == "rejected_file"]

    work = cfg.month_dir("work", "2026-11")
    side = json.loads((work / Path(rec["normalized"]).with_suffix(".json")).read_text())
    inc = next(t["anchor"] for t in side["tables"] if t["section"] == "incidents")
    extract = {
        "team": "sirce",
        "project": "eNSpect",
        "period": {**side["period"], "cadence": "biweekly"},
        "source": {"file": "eNSpect status December 2.pptx", "sha256": side["sha256"], "normalized": rec["normalized"]},
        "rag": None,
        "accomplishments": [{"text": "eNSpect 26.1.0 deployed to Production.", "cite": "[S2]"}],
        "dme_activities": [],
        "om_activities": [],
        "planned_next": [],
        "milestones": [],
        "risks_issues": [],
        "key_decisions": [],
        "incidents": {"table": f"[{inc}]", "rows": 2},
    }
    out = work / "extracted" / "sirce" / "deck.json"
    out.parent.mkdir(parents=True)
    out.write_text(json.dumps(extract))
    assert validate_file(out, work) == []
    extract["accomplishments"][0]["cite"] = "[S9]"
    out.write_text(json.dumps(extract))
    assert any("[S9] is not an anchor" in e for e in validate_file(out, work))


def test_picture_only_slides_are_rendered_when_libreoffice_is_there(tmp_path, section_map, monkeypatch):
    import subprocess

    import fda_status.pptx_extract as px

    calls = []

    def fake_run(cmd, **kw):
        calls.append(cmd[0])
        if cmd[0] == "soffice":
            out = Path(cmd[cmd.index("--outdir") + 1])
            (out / (Path(cmd[-1]).stem + ".pdf")).write_bytes(b"%PDF")
        else:
            Path(cmd[-1] + ".png").write_bytes(PNG)
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(px, "renderer", lambda: ("soffice", "pdftoppm"))
    monkeypatch.setattr(px.subprocess, "run", fake_run)
    deck = build_deck(tmp_path / "deck.pptx")
    ex = px.extract_pptx(deck, section_map, tmp_path / "deck_slides")
    assert calls == ["soffice", "pdftoppm"]
    assert ex.images == [{"slide": 5, "anchor": "S5", "image": "deck_slides/slide-5.png"}]
    assert "[S5] slide 5 (picture only; read the image: deck_slides/slide-5.png)" in ex.markdown
    assert (tmp_path / "deck_slides" / "slide-5.png").is_file()
    assert not any("only pictures" in w for w in ex.warnings)


def test_picture_only_slides_stay_a_warning_without_the_tools(tmp_path, section_map, monkeypatch):
    import fda_status.pptx_extract as px

    monkeypatch.setattr(px, "renderer", lambda: None)
    ex = px.extract_pptx(build_deck(tmp_path / "deck.pptx"), section_map, tmp_path / "deck_slides")
    assert ex.images == [] and any("install LibreOffice" in w for w in ex.warnings)
