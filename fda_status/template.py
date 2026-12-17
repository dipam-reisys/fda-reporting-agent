"""make-template: build templates/monthly.docx from a human-made monthly report.

Keeps everything the program office set up: the title page and its logo, the
table of contents, page headers and footers, styles and numbering. Removes the
chapters (from the first Heading 1 to the end) and puts one {{ body }}
paragraph in their place, then swaps the month for tags:

- "Reporting Period: October 2026"  -> "Reporting Period: {{ report_month }}"
- "Submitted: November 10, 2026"    -> "Submitted: {{ report_date }}"
- the month in headers and footers  -> {{ report_month }}

Word is told to refresh fields on open, so the table of contents is rebuilt
from the generated headings. A paragraph whose text is replaced keeps the
formatting of its first run.
"""

from __future__ import annotations

import re
import shutil
from pathlib import Path

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

from .approval import Refused
from .config import Config

MONTH_RE = re.compile(r"\b(January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{4}\b")
SUBMITTED_RE = re.compile(r"(Submitted:\s*)(\w+ \d{1,2}, \d{4})")


def _style_level(p) -> int | None:
    ps = p.find(f"{qn('w:pPr')}/{qn('w:pStyle')}")
    m = re.match(r"(?i)heading\s*(\d)$", ps.get(qn("w:val"))) if ps is not None else None
    return int(m.group(1)) if m else None


def _sub(text: str) -> str:
    return MONTH_RE.sub("{{ report_month }}", SUBMITTED_RE.sub(r"\1{{ report_date }}", text))


def _retag(paragraphs) -> int:
    """Swap dates for tags run by run; merge text runs (never pictures) only when a date spans runs."""
    changed = 0
    for p in paragraphs:
        if _sub(p.text) == p.text:
            continue
        for r in p.runs:
            if r.text and _sub(r.text) != r.text:
                r.text = _sub(r.text)
        if _sub(p.text) != p.text:
            text_runs = [r for r in p.runs if r.text and r._r.find(qn("w:drawing")) is None]
            if text_runs:
                text_runs[0].text = _sub("".join(r.text for r in text_runs))
                for r in text_runs[1:]:
                    r._r.getparent().remove(r._r)
        changed += 1
    return changed


def make_template(cfg: Config, source: Path | str, replace: bool = False) -> dict:
    source = Path(source)
    if not source.is_file():
        raise Refused(f"no such file: {source}")
    dest = cfg.root / "templates" / "monthly.docx"
    if dest.exists() and not replace:
        raise Refused(f"{dest} already exists: pass --replace to build it again")

    doc = Document(str(source))
    body = doc.element.body
    children = list(body.iterchildren())
    first = next((i for i, el in enumerate(children) if el.tag == qn("w:p") and _style_level(el) == 1), None)
    if first is None:
        raise Refused("no Heading 1 found: is this a monthly report?")
    removed = 0
    for el in children[first:]:
        if el.tag == qn("w:sectPr"):
            continue  # the document's last section settings stay
        body.remove(el)
        removed += 1

    marker = OxmlElement("w:p")
    run = OxmlElement("w:r")
    t = OxmlElement("w:t")
    t.text = "{{ body }}"
    run.append(t)
    marker.append(run)
    sect = body.find(qn("w:sectPr"))
    if sect is not None:
        sect.addprevious(marker)
    else:
        body.append(marker)

    retagged = _retag(doc.paragraphs)
    for section in doc.sections:
        for part in (section.header, section.first_page_header, section.even_page_header, section.footer, section.first_page_footer, section.even_page_footer):
            if part is not None and not part.is_linked_to_previous:
                retagged += _retag(part.paragraphs)
                for table in part.tables:
                    for row in table.rows:
                        for cell in row.cells:
                            retagged += _retag(cell.paragraphs)

    settings = doc.settings.element
    if settings.find(qn("w:updateFields")) is None:
        upd = OxmlElement("w:updateFields")
        upd.set(qn("w:val"), "true")
        settings.append(upd)

    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(".tmp.docx")
    doc.save(str(tmp))
    shutil.move(str(tmp), str(dest))
    return {"template": str(dest), "from": source.name, "elements_removed": removed, "paragraphs_retagged": retagged}
