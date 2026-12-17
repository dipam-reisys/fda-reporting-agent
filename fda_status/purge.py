"""purge: delete a month's working files once its report is published and old enough.

The security section: work/ (normalized report text, extracts, consolidated
records, drafts) may hold CUI, so it is purged after a configurable retention
period once the report is approved and published.

- Only work/<YYYY-MM>/ is deleted. inbox/ (the synced library), history/ (the
  ledger the next month needs), publish/ and out/ are never touched.
- Only months with a ledger written by /publish (history/<month>/ledger.json
  with published_at) and published more than retention.work_days ago
  (config/sources.yaml, default 90) are purged. A seeded ledger has no
  published_at, so its month is never purged here.
- --dry-run lists what would go. Every purge is in audit.log.
Claude may not run this (project settings); a lead or the scheduled job does.
"""

from __future__ import annotations

import json
import shutil
from datetime import datetime, timedelta, timezone

import yaml

from .config import MONTH_RE, Config

DEFAULT_DAYS = 90


def retention_days(cfg: Config) -> int:
    raw = yaml.safe_load((cfg.root / "config" / "sources.yaml").read_text(encoding="utf-8")) or {}
    return int((raw.get("retention") or {}).get("work_days", DEFAULT_DAYS))


def purge(cfg: Config, days: int | None = None, dry_run: bool = False, now: datetime | None = None) -> dict:
    days = retention_days(cfg) if days is None else days
    now = now or datetime.now(timezone.utc)
    purged, kept = [], []
    if not cfg.work.is_dir():
        return {"retention_days": days, "purged": [], "kept": [], "dry_run": dry_run}
    for month_dir in sorted(p for p in cfg.work.iterdir() if p.is_dir() and MONTH_RE.match(p.name)):
        month = month_dir.name
        ledger_path = cfg.month_dir("history", month) / "ledger.json"
        ledger = json.loads(ledger_path.read_text(encoding="utf-8")) if ledger_path.is_file() else {}
        published = ledger.get("published_at")
        if not published:
            kept.append({"month": month, "reason": "not published"})
            continue
        when = datetime.fromisoformat(published)
        due = when + timedelta(days=days)
        if now < due:
            kept.append({"month": month, "reason": f"published {when.date()}, kept until {due.date()}"})
            continue
        if not dry_run:
            shutil.rmtree(month_dir)
        purged.append({"month": month, "published": str(when.date()), "path": str(month_dir)})
    return {"retention_days": days, "dry_run": dry_run, "purged": purged, "kept": kept}
