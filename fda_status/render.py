"""render: fill the monthly Word template from the drafted sections.

Template contract (templates/monthly.docx, the program office's own file):
- docxtpl (Jinja) tags anywhere, including headers and footers:
  {{ report_month }} ("November 2026"), {{ month }} ("2026-11"),
  {{ report_date }} (the render date, "December 17, 2026").
- One paragraph that holds only {{ body }}: the generated chapters go there,
  in the template's own Heading 1-3, List Bullet and Normal styles, so
  headers, fonts, numbering and logos stay as the program office set them.
`python -m fda_status make-template --from <monthly report>.docx` builds it
from a human-made monthly report (fda_status/template.py). Without it, a plain
stand-in is generated and the result says template: "stand-in".

Body, from work/<month>/sections/ (written by /draft and /team-section):
- _program.md first (chapters 1-3), then each team's <slug>.md in teams.yaml
  chapter order. "# " is Heading 1, "## " Heading 2 (a project), "### "
  Heading 3 (a subsection), "- " a bullet, other lines Normal; **bold** kept.
- Citations are HTML comments on the line: <!-- cite: <file> [P12]; <file> [T3.r2] -->.
- Tables are never typed by the model: after a project's Upcoming Activities
  the milestone table (open milestones only, no sprint rows), and after its O&M Activities the incident and patching
  tables, come from work/<month>/consolidated/; after "Change Request Log" in
  _program.md, the cumulative log.

Output (out/<month>/):
- FDA_Monthly_Status_<month>.docx         clean copy: what /approve locks and /publish posts
- FDA_Monthly_Status_<month>_review.docx  same text, each citation as a Word comment
"""

from __future__ import annotations

import calendar
import io
import json
import re
from datetime import date
from pathlib import Path

from docx import Document
from docxtpl import DocxTemplate

from .approval import Refused, report_path
from .config import Config, check_month
from .merge import PROGRAM_KEY
from .tables import is_done, norm_key

BODY_MARK = "⟦BODY⟧"
CITE_RE = re.compile(r"<!--\s*cite:\s*(.*?)\s*-->")
COMMENT_RE = re.compile(r"<!--.*?-->")
BOLD_RE = re.compile(r"\*\*(.+?)\*\*")
NUMBERING_RE = re.compile(r"^\d+(\.\d+)*\s*")
AUTHOR = "fda-status-agent"

MILESTONE_HEADER = ["Milestone", "Status", "Due Date"]
TABLE_STYLES = ("REI Table", "REI Table1", "Table Grid")  # the October report's own table style first


def template_path(cfg: Config) -> Path:
    return cfg.root / "templates" / "monthly.docx"


def make_stand_in_template(path: Path) -> Path:
    doc = Document()
    doc.add_paragraph("FDA SCAIL Monthly Status Report", style="Title")
    doc.add_paragraph("{{ report_month }}", style="Subtitle")
    doc.add_paragraph(
        "STAND-IN TEMPLATE: put the official monthly report template, with the tags listed in "
        "fda_status/render.py, at templates/monthly.docx before this report goes out."
    )
    doc.sections[0].header.paragraphs[0].text = "FDA SCAIL Monthly Status Report: {{ report_month }}"
    doc.add_paragraph("{{ body }}")
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(path))
    return path


# ---------------------------------------------------------------- body


class Body:
    """Inserts blocks before the {{ body }} paragraph of an open document."""

    def __init__(self, doc, with_comments: bool):
        self.doc = doc
        self.with_comments = with_comments
        self.mark = next((p for p in doc.paragraphs if p.text.strip() == BODY_MARK), None)
        if self.mark is None:
            raise Refused("the template has no paragraph holding only {{ body }}")
        self.comments = 0
        self.tables = 0

    def _style(self, name: str):
        try:
            return self.doc.styles[name]
        except KeyError:
            return None

    def paragraph(self, text: str, style: str = "Normal", cites: list[str] | None = None):
        p = self.mark.insert_paragraph_before("", style=self._style(style))
        if self._style(style) is None and style.startswith("Heading"):
            text = f"**{text}**"
        if self._style(style) is None and style == "List Bullet":
            text = "• " + text
        pos = 0
        for m in BOLD_RE.finditer(text):
            if m.start() > pos:
                p.add_run(text[pos : m.start()])
            p.add_run(m.group(1)).bold = True
            pos = m.end()
        if pos < len(text) or not p.runs:
            p.add_run(text[pos:])
        self._comment(p, cites)
        return p

    def _comment(self, p, cites: list[str] | None) -> None:
        if self.with_comments and cites and p.runs:
            self.doc.add_comment(p.runs, text="; ".join(cites), author=AUTHOR, initials="FSA")
            self.comments += 1

    def table(self, header: list[str], rows: list[dict]) -> None:
        if not rows:
            return
        t = self.doc.add_table(rows=1, cols=len(header))
        style = next((self._style(n) for n in TABLE_STYLES if self._style(n) is not None), None)
        if style is not None:
            t.style = style
        for i, h in enumerate(header):
            cell = t.rows[0].cells[i]
            cell.text = ""
            cell.paragraphs[0].add_run(h).bold = True
        for r in rows:
            cells = t.add_row().cells
            for i in range(len(header)):
                cells[i].text = r["cells"][i] if i < len(r["cells"]) else ""
            cites = [f"{s['file']} {s['cite']}" for s in r.get("sources", [])]
            self._comment(cells[0].paragraphs[0], cites)
        self.mark._p.addprevious(t._tbl)
        self.tables += 1

    def finish(self) -> None:
        self.mark._p.getparent().remove(self.mark._p)


def report_milestones(rec: dict) -> list[dict]:
    """The milestones the monthly report shows: open ones, without sprint rows
    (the November 2026 report lists only upcoming release milestones)."""
    return [m for m in rec.get("milestones", []) if not is_done(m.get("status", "")) and not re.match(r"(?i)sprint\b", m["name"])]


def _milestone_rows(rec: dict) -> list[dict]:
    rows = []
    for m in report_milestones(rec):
        due = m.get("due_text") or m.get("due") or ""
        if m.get("due") and re.match(r"\d{4}-\d{2}-\d{2}$", m["due"]):
            y, mo, d = m["due"].split("-")
            due = f"{int(mo)}/{int(d)}/{y[2:]}"
        rows.append({"cells": [m["name"], m.get("status", ""), due], "sources": m.get("sources", [])})
    return rows


def _emit_tables(body: Body, sub: str | None, rec: dict | None, program: dict | None) -> None:
    key = norm_key(sub or "")
    if rec is not None and "upcoming" in key:
        body.table(MILESTONE_HEADER, _milestone_rows(rec))
    elif rec is not None and key.startswith("o m activities"):
        for which in ("incidents", "patching"):
            t = rec.get(which) or {}
            body.table(t.get("header") or [], t.get("rows") or [])
    elif program is not None and "change request log" in key:
        log = program.get("change_request_log") or {}
        body.table(log.get("header") or [], log.get("rows") or [])


def _render_markdown(body: Body, text: str, records: dict[str, dict], program: dict | None) -> None:
    rec: dict | None = None
    sub: str | None = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        cites = [c.strip() for m in CITE_RE.finditer(line) for c in m.group(1).split(";") if c.strip()]
        line = COMMENT_RE.sub("", line).strip()
        if not line:
            continue
        m = re.match(r"^(#{1,3})\s+(.*)$", line)
        if m:
            _emit_tables(body, sub, rec, program)
            level, title = len(m.group(1)), m.group(2).strip()
            if level <= 2:
                rec = records.get(norm_key(NUMBERING_RE.sub("", title))) if level == 2 else None
                sub = None
            else:
                sub = title
            body.paragraph(title, f"Heading {level}", cites)
        elif re.match(r"^[-*]\s+", line):
            body.paragraph(re.sub(r"^[-*]\s+", "", line), "List Bullet", cites)
        elif line.startswith("|"):
            continue  # tables come from the consolidated records, never from the draft text
        else:
            body.paragraph(line, "Normal", cites)
    _emit_tables(body, sub, rec, program)


def _build(cfg: Config, month: str, template: Path, with_comments: bool) -> tuple[object, Body, list[str]]:
    y, m = (int(x) for x in month.split("-"))
    today = date.today()
    tpl = DocxTemplate(str(template))
    tpl.render(
        {
            "report_month": f"{calendar.month_name[m]} {y}",
            "month": month,
            "report_date": f"{calendar.month_name[today.month]} {today.day}, {today.year}",
            "body": BODY_MARK,
        }
    )
    buf = io.BytesIO()
    tpl.save(buf)
    buf.seek(0)
    doc = Document(buf)

    work = cfg.month_dir("work", month)
    sections = work / "sections"
    cons = work / "consolidated"
    records = {}
    for p in sorted(cons.glob("*.json")) if cons.is_dir() else []:
        if p.stem != PROGRAM_KEY:
            r = json.loads(p.read_text(encoding="utf-8"))
            records[norm_key(r["project"])] = r
    program_path = cons / f"{PROGRAM_KEY}.json"
    program = json.loads(program_path.read_text(encoding="utf-8")) if program_path.is_file() else None

    body = Body(doc, with_comments)
    missing = []
    prog_md = sections / "_program.md"
    if prog_md.is_file():
        _render_markdown(body, prog_md.read_text(encoding="utf-8"), records, program)
    else:
        missing.append("_program")
    for slug, team in sorted(cfg.teams.items(), key=lambda kv: kv[1].get("chapter", 99)):
        path = sections / f"{slug}.md"
        if path.is_file():
            text = path.read_text(encoding="utf-8")
            if not re.match(r"^\s*#\s", text):
                body.paragraph(team["name"], "Heading 1")
            _render_markdown(body, text, records, program)
        else:
            missing.append(slug)
            body.paragraph(team["name"], "Heading 1")
            body.paragraph("Section not drafted.", "Normal")
    body.finish()
    return doc, body, missing


def render(cfg: Config, month: str) -> dict:
    check_month(month)
    sections = cfg.month_dir("work", month) / "sections"
    if not sections.is_dir() or not any(sections.glob("*.md")):
        raise Refused(f"no drafted sections in {sections}: run /draft {month} first")

    template = template_path(cfg)
    kind = "official"
    if not template.is_file():
        template = make_stand_in_template(cfg.month_dir("work", month) / "stand-in-template.docx")
        kind = "stand-in"

    clean_doc, body, missing = _build(cfg, month, template, with_comments=False)
    review_doc, review_body, _ = _build(cfg, month, template, with_comments=True)

    out = report_path(cfg, month)
    out.parent.mkdir(parents=True, exist_ok=True)
    clean_doc.save(str(out))
    review = out.with_name(out.stem + "_review.docx")
    review_doc.save(str(review))
    return {
        "report": str(out),
        "review_copy": str(review),
        "template": kind,
        "tables_inserted": body.tables,
        "citation_comments": review_body.comments,
        "sections_missing": missing,
    }
