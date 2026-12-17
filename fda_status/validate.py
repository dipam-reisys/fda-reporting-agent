"""validate: schema check + "no item without a citation".

An extract passes when it matches schema/status.schema.json AND every cite
points at an anchor that exists in the normalized report it came from.
The report-extractor subagent runs this and retries until it passes.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from jsonschema import Draft202012Validator

from .config import REPO_ROOT

SCHEMA_PATH = REPO_ROOT / "schema" / "status.schema.json"
CITE_RE = re.compile(r"^\[(P\d+|S\d+|T\d+)(?:\.r(\d+))?\]$")
ANCHOR_LINE_RE = re.compile(r"^\[(P\d+|S\d+|T\d+)\]", re.M)
TABLE_LINE_RE = re.compile(r"^\[(T\d+)\] (?:table|chart), (\d+) data rows", re.M)


def _schema() -> dict:
    return json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))


def _cites(node, path="$"):
    if isinstance(node, dict):
        for k, v in node.items():
            if k in ("cite", "table") and isinstance(v, str):
                yield f"{path}.{k}", v
            else:
                yield from _cites(v, f"{path}.{k}")
    elif isinstance(node, list):
        for i, v in enumerate(node):
            yield from _cites(v, f"{path}[{i}]")


def validate_extract(data: dict, normalized_md: str | None) -> list[str]:
    errors = [
        f"{'/'.join(map(str, e.absolute_path)) or '(root)'}: {e.message}"
        for e in sorted(Draft202012Validator(_schema()).iter_errors(data), key=lambda e: list(e.absolute_path))
    ]
    if normalized_md is None:
        return errors + ["normalized report not found: citations not checked"]

    anchors = set(ANCHOR_LINE_RE.findall(normalized_md))
    table_rows = {t: int(n) for t, n in TABLE_LINE_RE.findall(normalized_md)}
    for where, cite in _cites(data):
        m = CITE_RE.match(cite)
        if not m:
            continue  # the schema already reported the bad format
        anchor, row = m.group(1), m.group(2)
        if anchor not in anchors:
            errors.append(f"{where}: {cite} is not an anchor in the normalized report")
        elif row is not None and anchor in table_rows and not 1 <= int(row) <= table_rows[anchor]:
            errors.append(f"{where}: {cite} is past the last data row of {anchor}")
    return errors


def validate_file(extract_path: Path, work_month_dir: Path) -> list[str]:
    try:
        data = json.loads(Path(extract_path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        return [f"cannot read {extract_path}: {e}"]
    rel = (data.get("source") or {}).get("normalized")
    md_path = Path(work_month_dir) / rel if rel else None
    md = md_path.read_text(encoding="utf-8") if md_path and md_path.is_file() else None
    return validate_extract(data, md)
