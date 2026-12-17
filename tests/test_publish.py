import json

import pytest

from fda_status.__main__ import main
from fda_status.approval import Refused, approve, publish, report_path
from fda_status.config import load_config


@pytest.fixture
def cfg(repo):
    return load_config(repo)


def _draft(cfg, content=b"draft v1"):
    p = report_path(cfg, "2026-11")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(content)
    return p


def test_publish_refuses_without_approval(cfg):
    _draft(cfg)
    with pytest.raises(Refused, match="not been approved"):
        publish(cfg, "2026-11", by="Coordinator")


def test_publish_refuses_when_report_changed_after_approval(cfg):
    p = _draft(cfg)
    approve(cfg, "2026-11", "report", by="Lead A")
    p.write_bytes(b"edited after approval")
    with pytest.raises(Refused, match="changed after it was approved"):
        publish(cfg, "2026-11", by="Coordinator")


def test_publish_copies_report_and_writes_ledger(cfg):
    _draft(cfg)
    approve(cfg, "2026-11", "report", by="Lead A")
    out = publish(cfg, "2026-11", by="Coordinator")
    assert (cfg.publish / "2026-11" / "FDA_Monthly_Status_2026-11.docx").read_bytes() == b"draft v1"
    ledger = json.loads((cfg.history / "2026-11" / "ledger.json").read_text())
    assert ledger["approved_by"] == "Lead A" and ledger["published_by"] == "Coordinator"
    assert ledger["report"]["sha256"] == out["sha256"]
    with pytest.raises(Refused, match="already published"):
        publish(cfg, "2026-11", by="Coordinator")


def test_approve_unknown_team_is_refused(cfg):
    with pytest.raises(Refused, match="neither 'report' nor a team"):
        approve(cfg, "2026-11", "no-such-team", by="Lead A")


def test_cli_reports_unbuilt_steps_with_exit_code_2(repo, capsys, monkeypatch):
    import fda_status.__main__ as cli

    def not_built(*_a, **_k):
        raise NotImplementedError("a later phase")

    monkeypatch.setattr(cli, "consolidate", not_built)
    assert main(["--root", str(repo), "merge", "2026-11"]) == 2
    assert "not_built_yet" in capsys.readouterr().out


def test_cli_writes_audit_log(repo, cfg):
    _draft(cfg)
    assert main(["--root", str(repo), "approve", "2026-11", "report", "--by", "Lead A"]) == 0
    entry = json.loads((repo / "audit.log").read_text().splitlines()[-1])
    assert entry["command"] == "approve" and entry["by"] == "Lead A" and len(entry["sha256"]) == 64
