"""Repo configuration: paths (sources.yaml), teams (teams.yaml), section map."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
MONTH_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
PATH_KINDS = ("inbox", "work", "out", "history", "publish")


def check_month(month: str) -> str:
    if not MONTH_RE.match(month or ""):
        raise ValueError(f"month must look like 2026-11, got {month!r}")
    return month


@dataclass(frozen=True)
class Config:
    root: Path
    inbox: Path
    work: Path
    out: Path
    history: Path
    publish: Path
    teams: dict
    section_map: dict

    def month_dir(self, kind: str, month: str) -> Path:
        if kind not in PATH_KINDS:
            raise ValueError(kind)
        return getattr(self, kind) / check_month(month)


def _resolve(root: Path, value: str) -> Path:
    p = Path(value).expanduser()
    return p if p.is_absolute() else root / p


def _yaml(path: Path):
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def load_config(root: Path | str | None = None) -> Config:
    root = Path(root) if root else REPO_ROOT
    cfg = root / "config"
    paths = _yaml(cfg / "sources.yaml").get("paths", {})
    return Config(
        root=root,
        teams=_yaml(cfg / "teams.yaml")["teams"],
        section_map=_yaml(cfg / "section-map.yaml"),
        **{k: _resolve(root, paths.get(k, k)) for k in PATH_KINDS},
    )


def iter_projects(teams: dict) -> Iterator[tuple[str, dict, dict]]:
    """Yield (team slug, team, project) for every project in teams.yaml."""
    for slug, team in teams.items():
        for project in team.get("projects", []):
            yield slug, team, project
