"""Shared rules for the incident, patching, milestone and change-request tables.

Used by merge (weekly sidecar tables) and seed (last human-made monthly report),
so a row is keyed, classified and counted the same way in both.
"""

from __future__ import annotations

import re
from datetime import date

INCIDENT_RE = re.compile(r"\b(INC|RITM|PRB|CHG|TASK)\d{5,}\b", re.I)
DONE_WORDS = ("resolved", "closed", "complete", "cancel", "pass", "done", "deployed")


def clean(text: str) -> str:
    """Collapse the non-breaking and narrow spaces Word leaves in cells."""
    return re.sub(r"[\s  ​]+", " ", text or "").strip()


def norm_key(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", clean(text).lower()).strip()


def column(header: list[str], *words: str) -> int | None:
    """Index of the first header cell containing any of the words."""
    for i, h in enumerate(header):
        h = norm_key(h)
        if any(w in h for w in words):
            return i
    return None


def is_band_row(row: list[str]) -> bool:
    """A row whose cells all repeat one value (a merged 'Release 26.1.0' band)."""
    cells = [clean(c) for c in row if clean(c)]
    return len(row) > 1 and len(set(cells)) == 1


def is_done(status: str) -> bool:
    s = clean(status).lower()
    return any(w in s for w in DONE_WORDS)


def table_kind(header: list[str], section: str | None = None) -> str | None:
    """incidents | patching | milestones | change_requests, from a table's header row."""
    h = norm_key(" ".join(header))
    if section in ("incidents", "patching", "milestones"):
        return section
    if "incident" in h:
        return "incidents"
    if "patch" in h or "maintenance" in h or ("environment" in h and "event" in h):
        return "patching"
    if ("approval status" in h or "implementation status" in h) and "title" in h:
        return "change_requests"
    if "milestone" in h or ("release" in h and "status" in h):
        return "milestones"
    return None


def row_key(kind: str, header: list[str], row: list[str]) -> str:
    """Stable key for merging one row across reports and months."""
    if kind == "incidents":
        for cell in row:
            m = INCIDENT_RE.search(cell)
            if m:
                return m.group(0).upper()
        return norm_key(row[0])
    if kind == "patching":
        desc = column(header, "description", "event name", "patch type")
        parts = [row[0]] + ([row[desc]] if desc is not None and desc < len(row) else [])
        return norm_key(" ".join(parts))
    if kind == "change_requests":
        return norm_key(row[0])
    return norm_key(row[0])


def status_of(kind: str, header: list[str], row: list[str]) -> str:
    i = column(header, "status", "state")
    if i is None or i >= len(row):
        i = len(row) - 1
    return clean(row[i]) if row else ""


def environment_of(header: list[str], row: list[str]) -> str:
    i = column(header, "environment", "env")
    return clean(row[i]) if i is not None and i < len(row) else ""


def is_production(env: str) -> bool:
    """Production, not pre-production, non-production or test."""
    e = re.sub(r"(pre|non)[\s-]?prod(uction)?", " ", clean(env).lower())
    return bool(re.search(r"\bprod(uction)?\b", e))


_ROW_DATE_RE = re.compile(r"(\d{1,2})[/-](\d{1,2})[/-](\d{2,4})")


def row_date(kind: str, header: list[str], row: list[str]) -> date | None:
    """When a row happened: the incident's Date Opened, the patching window's start date."""
    i = column(header, "date opened", "opened") if kind == "incidents" else 0
    if i is None or i >= len(row):
        return None
    m = _ROW_DATE_RE.search(row[i])
    if not m:
        return None
    mo, d, y = (int(g) for g in m.groups())
    try:
        return date(y + 2000 if y < 100 else y, mo, d)
    except ValueError:
        return None
