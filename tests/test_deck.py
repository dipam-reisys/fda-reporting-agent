"""The PPTX briefing: built from the draft and consolidated records, sources in the notes."""

from __future__ import annotations

import pytest
from pptx import Presentation

from fda_status.approval import Refused, approve
from fda_status.deck import build_deck, parse_sections
from fda_status.merge import consolidate
from fda_status.render import render

from .test_merge import MONTH, _sirce_md, _write_sections, cfg, month  # noqa: F401  (fixtures)


def test_parse_sections_keeps_text_and_citations():
    md = "# Team\n\n## eNSpect\n\n### Major Accomplishments\n\n- **26.1.0** deployed. <!-- cite: a.docx [P6]; b.docx [P2] -->\n"
    assert parse_sections(md)["eNSpect"]["Major Accomplishments"] == [("26.1.0 deployed.", ["a.docx [P6]", "b.docx [P2]"])]


def test_deck_restates_the_draft_with_sources_in_notes(month):  # noqa: F811
    consolidate(month, MONTH)
    _write_sections(month, _sirce_md(month))
    out = build_deck(month, MONTH)
    prs = Presentation(out["deck"])
    titles = [s.shapes.title.text for s in prs.slides]
    assert titles[:3] == ["SCAIL Monthly Status Briefing", "Executive summary", "Program counts"]
    assert "eNSpect: major accomplishments" in titles and any(t.startswith("Open risks") for t in titles)
    assert "DRAFT" in prs.slides[0].placeholders[1].text and not out["approved"]
    ens = prs.slides[titles.index("eNSpect: major accomplishments")]
    body = next(sh.text_frame.text for sh in ens.shapes if sh.has_text_frame and sh != ens.shapes.title)
    assert "eNSpect 26.1.0 deployed to Production." in body and "Open risks: 1." in body
    assert "Bi-Weekly Status Report eNSpect December 2.docx" in ens.notes_slide.notes_text_frame.text
    assert "cite:" not in body


def test_deck_says_approved_once_the_report_is(month):  # noqa: F811
    consolidate(month, MONTH)
    _write_sections(month, _sirce_md(month))
    render(month, MONTH)
    approve(month, MONTH, "report", by="Lead A")
    assert build_deck(month, MONTH)["approved"]


def test_deck_refuses_without_a_draft(cfg):  # noqa: F811
    with pytest.raises(Refused, match="no draft"):
        build_deck(cfg, MONTH)
