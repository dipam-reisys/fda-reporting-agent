"""deck: a PPTX briefing built from the month's draft (Phase 3).

The briefing restates the monthly report for a meeting; it writes nothing new.
Text comes from the drafted sections (work/<month>/sections/), tables and
counts from the consolidated records, and every slide's citations go into its
speaker notes. Run it after /draft (and after corrections), so the deck and
the report say the same thing.

Slides:
1. title: the month, and whether the report is approved
2. executive summary: the Program Update bullets from _program.md
3. program counts: a table of the script's counts
4. one slide per project with reports this month: its Major Accomplishments
   bullets, its next open milestones, its open risk count
5. projects with no report this month
6. open risks across the program, 12 per slide

Uses templates/briefing.pptx when present (the program's slide master),
otherwise the python-pptx default. Output: out/<month>/FDA_Monthly_Briefing_<month>.pptx
"""

from __future__ import annotations

import calendar
import json
import re
from pathlib import Path

from pptx import Presentation
from pptx.util import Inches, Pt

from .approval import Refused, _load, _sha, report_path
from .config import Config, check_month, iter_projects
from .merge import PROGRAM_KEY, project_key
from .tables import is_done

CITE_RE = re.compile(r"<!--\s*cite:\s*(.*?)\s*-->")
COMMENT_RE = re.compile(r"<!--.*?-->")
BOLD_RE = re.compile(r"\*\*(.+?)\*\*")
MAX_BULLETS = 6
RISKS_PER_SLIDE = 12


def parse_sections(text: str) -> dict:
    """{"#": chapter title, project or chapter: {subsection: [(text, [cites])]}} from a drafted section."""
    out: dict[str, dict[str, list]] = {}
    top = sub = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        cites = [c.strip() for m in CITE_RE.finditer(line) for c in m.group(1).split(";") if c.strip()]
        line = COMMENT_RE.sub("", line).strip()
        m = re.match(r"^(#{1,3})\s+(.*)$", line)
        if m:
            level, title = len(m.group(1)), m.group(2).strip()
            if level <= 2:
                top, sub = title, None
                out.setdefault(top, {})
            else:
                sub = title
                out.setdefault(top or "", {}).setdefault(sub, [])
            continue
        if top is not None and sub is not None:
            out[top][sub].append((BOLD_RE.sub(r"\1", re.sub(r"^[-*]\s+", "", line)), cites))
    return out


def _date(iso: str | None) -> str:
    if iso and re.match(r"\d{4}-\d{2}-\d{2}$", iso):
        y, m, d = iso.split("-")
        return f"{int(m)}/{int(d)}/{y[2:]}"
    return iso or ""


class Deck:
    def __init__(self, template: Path | None):
        self.prs = Presentation(str(template)) if template and template.is_file() else Presentation()
        layouts = self.prs.slide_layouts
        self.title_layout = layouts[0]
        self.body_layout = layouts[1] if len(layouts) > 1 else layouts[0]
        self.only_title = layouts[5] if len(layouts) > 5 else self.body_layout

    def _notes(self, slide, cites: list[str]) -> None:
        if cites:
            slide.notes_slide.notes_text_frame.text = "Sources:\n" + "\n".join(dict.fromkeys(cites))

    def title(self, title: str, subtitle: str) -> None:
        s = self.prs.slides.add_slide(self.title_layout)
        s.shapes.title.text = title
        if len(s.placeholders) > 1:
            s.placeholders[1].text = subtitle

    def bullets(self, title: str, items: list[tuple[str, list[str]]], footer: str = "", limit: int = MAX_BULLETS, size: int = 16) -> None:
        s = self.prs.slides.add_slide(self.body_layout)
        s.shapes.title.text = title
        body = s.placeholders[1].text_frame
        body.clear()
        shown = items[:limit] or [("N/A", [])]
        for i, (text, _c) in enumerate(shown):
            p = body.paragraphs[0] if i == 0 else body.add_paragraph()
            p.text = text
            p.font.size = Pt(size)
        if len(items) > limit:
            p = body.add_paragraph()
            p.text = f"… {len(items) - limit} more in the monthly report"
            p.font.size = Pt(14)
        if footer:
            p = body.add_paragraph()
            p.text = footer
            p.font.size = Pt(14)
        self._notes(s, [c for _t, cs in items for c in cs])

    def table(self, title: str, header: list[str], rows: list[list[str]], cites: list[str] | None = None) -> None:
        s = self.prs.slides.add_slide(self.only_title)
        s.shapes.title.text = title
        width = self.prs.slide_width - Inches(1)
        shape = s.shapes.add_table(len(rows) + 1, len(header), Inches(0.5), Inches(1.5), width, Inches(0.4) * (len(rows) + 1))
        t = shape.table
        for c, h in enumerate(header):
            t.cell(0, c).text = h
        for r, row in enumerate(rows, start=1):
            for c, v in enumerate(row):
                t.cell(r, c).text = str(v)
                t.cell(r, c).text_frame.paragraphs[0].font.size = Pt(12)
        self._notes(s, cites or [])


def build_deck(cfg: Config, month: str) -> dict:
    check_month(month)
    work = cfg.month_dir("work", month)
    sections_dir = work / "sections"
    cons = work / "consolidated"
    if not (sections_dir / "_program.md").is_file() or not (cons / f"{PROGRAM_KEY}.json").is_file():
        raise Refused(f"no draft to brief from: run /consolidate and /draft {month} first")
    program = json.loads((cons / f"{PROGRAM_KEY}.json").read_text(encoding="utf-8"))
    prog_md = parse_sections((sections_dir / "_program.md").read_text(encoding="utf-8"))

    y, m = (int(x) for x in month.split("-"))
    label = f"{calendar.month_name[m]} {y}"
    report = report_path(cfg, month)
    approvals = [a for a in _load(work / "approvals.json") if a["target"] == "report"]
    approved = bool(approvals and report.is_file() and approvals[-1]["sha256"] == _sha(report))
    deck = Deck(cfg.root / "templates" / "briefing.pptx")
    deck.title("SCAIL Monthly Status Briefing", f"{label} · " + ("approved report" if approved else "DRAFT: not yet approved"))

    summary = next((items for chapter in prog_md.values() for sub, items in chapter.items() if "executive summary" in sub.lower()), [])
    deck.bullets("Executive summary", summary)

    c = program.get("counts", {})
    rows = [
        ["Incident tickets in the reports", c.get("incidents", 0)],
        ["  resolved / open", f"{c.get('incidents_resolved', 0)} / {c.get('incidents_open', 0)}"],
        ["Patching events (production / lower)", f"{c.get('patching_events', 0)} ({c.get('patching_production', 0)} / {c.get('patching_lower', 0)})"],
    ]
    if "tier3_resolved" in c:
        rows.insert(0, ["Tier 3 tickets resolved (ServiceNow)", c["tier3_resolved"]])
    deck.table("Program counts", ["Measure", label], rows, [f"consolidated/_program.json counts: {program.get('counts_source', '')}"])

    without, risks, slides = [], [], 0
    for slug, team, proj in iter_projects(cfg.teams):
        path = cons / f"{project_key(proj['name'])}.json"
        if not path.is_file():
            continue
        rec = json.loads(path.read_text(encoding="utf-8"))
        open_risks = [r for r in rec.get("risks_issues", []) if r.get("status") != "closed"]
        for r in open_risks:
            risks.append([rec["project"], r["id"], _date(r.get("trigger_date")), "Open" if r.get("status") == "open" else "Recommended close", "carried" if r.get("carried") else ""])
        if not rec.get("reports"):
            without.append(rec["project"])
            continue
        section = sections_dir / f"{slug}.md"
        parsed = parse_sections(section.read_text(encoding="utf-8")) if section.is_file() else {}
        mine = next((v for k, v in parsed.items() if k.strip().lower() == rec["project"].lower()), {})
        acc = next((items for sub, items in mine.items() if "accomplishment" in sub.lower()), [])
        upcoming = [m for m in rec.get("milestones", []) if not is_done(m.get("status", ""))][:3]
        footer = f"Open risks: {len(open_risks)}." + (" Next: " + "; ".join(f"{m['name']} ({m.get('status', '')}{', due ' + _date(m.get('due')) if m.get('due') else ''})" for m in upcoming) if upcoming else "")
        deck.bullets(f"{rec['project']}: major accomplishments", acc, footer)
        slides += 1
    if without:
        deck.bullets(f"Projects with no {label} report", [(", ".join(without), [f"consolidated/{project_key(n)}.json reports" for n in without])], size=14)
    for i in range(0, len(risks), RISKS_PER_SLIDE):
        part = risks[i : i + RISKS_PER_SLIDE]
        n = i // RISKS_PER_SLIDE + 1
        deck.table("Open risks" + (f" ({n})" if len(risks) > RISKS_PER_SLIDE else ""), ["Project", "Risk", "Trigger date", "Status", ""], part, ["consolidated/<project>.json risks_issues"])

    out = cfg.month_dir("out", month) / f"FDA_Monthly_Briefing_{month}.pptx"
    out.parent.mkdir(parents=True, exist_ok=True)
    deck.prs.save(str(out))
    return {"deck": str(out), "slides": len(deck.prs.slides), "project_slides": slides, "projects_without_reports": len(without), "open_risks": len(risks), "approved": approved}
