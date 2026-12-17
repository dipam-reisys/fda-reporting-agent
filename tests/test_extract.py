from datetime import date

import pytest

from fda_status.docx_extract import UnsupportedFile, extract_docx, parse_period

from .conftest import build_report


def test_header_period_and_distribution_date(tmp_path, section_map):
    ex = extract_docx(build_report(tmp_path / "r.docx"), section_map)
    assert ex.header["project"] == "eNSpect"
    assert ex.period == (date(2026, 11, 18), date(2026, 12, 1))
    assert ex.distributed == date(2026, 12, 2)
    assert ex.warnings == []


def test_two_digit_years():
    assert parse_period("12/22/25 – 01/05/26") == (date(2025, 12, 22), date(2026, 1, 5))


def test_sections_found_by_text_not_style(tmp_path, section_map):
    ex = extract_docx(build_report(tmp_path / "r.docx"), section_map)
    # "DME Activities" has no heading style; "O & M" spacing differs; both still match
    assert ex.sections_found == ["accomplishments", "dme", "om", "notable_issues", "incidents", "risks"]
    assert "## DME Activities {section=dme}" in ex.markdown
    assert "### Recent Activities {sub=recent}" in ex.markdown


def test_heading_styled_body_text_is_not_a_section(tmp_path, section_map):
    ex = extract_docx(build_report(tmp_path / "r.docx"), section_map)
    assert "**No notable new issues in the last two weeks.**" in ex.markdown
    assert "**Risk #45**" in ex.markdown


def test_every_paragraph_has_an_anchor_and_bullets_survive(tmp_path, section_map):
    ex = extract_docx(build_report(tmp_path / "r.docx"), section_map)
    body = [l for l in ex.markdown.splitlines() if l and not l.startswith(("<", "#"))]
    assert all(l.startswith("[P") or l.startswith("[T") for l in body)
    assert "- eNSpect 26.1.0 deployed to Production." in ex.markdown


def test_tables_go_to_sidecar_not_markdown(tmp_path, section_map):
    ex = extract_docx(build_report(tmp_path / "r.docx"), section_map)
    data = [t for t in ex.tables if t["kind"] == "data"]
    assert len(data) == 1
    tickets = data[0]
    assert tickets["section"] == "incidents"
    assert tickets["rows"][1][0] == "INC6038097"
    assert len(tickets["rows"]) == 2  # blank row dropped
    assert tickets["fills"][1][2] == "00B050"  # colour kept for RAG-by-colour reports
    assert "INC6038097" not in ex.markdown
    assert f"[{tickets['anchor']}] table, 1 data rows; header: Incident Ticket" in ex.markdown


def test_text_is_wrapped_as_data(tmp_path, section_map):
    ex = extract_docx(build_report(tmp_path / "r.docx"), section_map)
    assert ex.markdown.startswith('<report-data file="r.docx"')
    assert ex.markdown.rstrip().endswith("</report-data>")


def test_same_text_gives_same_content_hash(tmp_path, section_map):
    a = extract_docx(build_report(tmp_path / "a.docx"), section_map)
    b = extract_docx(build_report(tmp_path / "b.docx"), section_map)
    c = extract_docx(build_report(tmp_path / "c.docx", accomplishment="Something else."), section_map)
    assert a.content_sha256 == b.content_sha256 != c.content_sha256


@pytest.mark.parametrize("name", ["r.docm", "r.doc", "r.pptm", "r.txt"])
def test_unsupported_types_are_refused(tmp_path, section_map, name):
    p = tmp_path / name
    p.write_bytes(b"not really")
    with pytest.raises(UnsupportedFile):
        extract_docx(p, section_map)


def test_damaged_or_encrypted_docx_is_refused(tmp_path, section_map):
    p = tmp_path / "locked.docx"
    p.write_bytes(b"\xd0\xcf\x11\xe0 OLE container, as an encrypted DOCX is")
    with pytest.raises(UnsupportedFile, match="password-protected or damaged"):
        extract_docx(p, section_map)
