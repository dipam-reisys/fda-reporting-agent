"""Retention purge: only published months past the retention period, only work/."""

from __future__ import annotations

import json
from datetime import datetime, timezone

from fda_status.__main__ import main
from fda_status.config import load_config
from fda_status.purge import purge


def _month(cfg, month, published_at=None):
    (cfg.month_dir("work", month) / "extracted").mkdir(parents=True)
    (cfg.month_dir("work", month) / "manifest.json").write_text("{}")
    if published_at is not None:
        led = cfg.month_dir("history", month) / "ledger.json"
        led.parent.mkdir(parents=True)
        led.write_text(json.dumps({"month": month, "published_at": published_at} if published_at else {"month": month, "seeded_from": {}}))


def test_purge_only_published_months_past_retention(repo):
    cfg = load_config(repo)
    _month(cfg, "2026-07", "2026-08-10T12:00:00+00:00")  # published long ago
    _month(cfg, "2026-10", "")                             # seeded ledger: no published_at
    _month(cfg, "2026-11", "2026-12-10T12:00:00+00:00")  # published, too recent
    _month(cfg, "2026-12")                                  # not published
    now = datetime(2026, 12, 17, tzinfo=timezone.utc)

    dry = purge(cfg, 90, dry_run=True, now=now)
    assert [p["month"] for p in dry["purged"]] == ["2026-07"] and cfg.month_dir("work", "2026-07").exists()

    out = purge(cfg, 90, now=now)
    assert [p["month"] for p in out["purged"]] == ["2026-07"]
    assert not cfg.month_dir("work", "2026-07").exists()
    assert (cfg.month_dir("history", "2026-07") / "ledger.json").is_file()  # the ledger stays
    kept = {k["month"]: k["reason"] for k in out["kept"]}
    assert kept["2026-10"] == "not published" and kept["2026-12"] == "not published"
    assert kept["2026-11"].startswith("published 2026-12-10, kept until 2027-03-10")


def test_purge_cli_reads_retention_from_config_and_audits(repo, capsys):
    cfg = load_config(repo)
    assert "work_days: 90" in (repo / "config" / "sources.yaml").read_text()
    _month(cfg, "2026-01", "2026-02-01T00:00:00+00:00")
    assert main(["--root", str(repo), "purge", "--dry-run"]) == 0
    assert json.loads(capsys.readouterr().out)["retention_days"] == 90
    assert json.loads((repo / "audit.log").read_text().splitlines()[-1])["command"] == "purge"
