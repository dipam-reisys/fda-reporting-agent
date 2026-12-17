"""ServiceNow and Jira exports: ingest normalizes them, merge counts from them, verify cross-checks."""

from __future__ import annotations

import json

import yaml

from fda_status.checks import run_checks
from fda_status.exports import parse_dt
from fda_status.ingest import ingest
from fda_status.merge import consolidate

from .test_merge import DEC2, MONTH, NOV18, cfg, make_extract, month  # noqa: F401  (fixtures)

SNOW = """Number,Opened,Resolved,State,Assignment group,Configuration item,Short description
INC6038097,2026-11-16 13:39:00,2026-11-20 09:00:00,Resolved,REI Tier 3,eNSpect,DRMS - Exhibits Missing
INC6100000,2026-11-24 10:00:00,2026-11-25 10:00:00,Closed,REI Tier 3,eNSpect,eNSpect - account unlock
INC6100001,2026-11-26 10:00:00,,In Progress,REI Tier 3,eNSpect,eNSpect - access error
INC6100002,2026-11-02 08:00:00,2026-11-03 08:00:00,Closed,Service Desk,eNSpect,password reset
INC6100003,2026-10-02 08:00:00,2026-11-04 08:00:00,Closed,REI Tier 3,ALIS Production,lab sample
"""

JIRA = """Issue key,Summary,Status,Fix Version/s,Resolved
ENSP-16761,Notification Service migration,In Progress,27.0.0,
ENSP-16801,Firm Registration ETL,Done,26.1.0,11/19/2026 4:00 PM
"""


def _drop_exports(cfg, groups=None):
    ex = cfg.month_dir("inbox", MONTH) / "_exports"
    ex.mkdir(parents=True)
    (ex / "servicenow_incidents_nov.csv").write_text(SNOW)
    (ex / "jira_enspect.csv").write_text(JIRA)
    (ex / "notes.csv").write_text("a,b\n1,2\n")
    if groups is not None:
        path = cfg.root / "config" / "exports.yaml"
        raw = yaml.safe_load(path.read_text())
        raw.setdefault("servicenow", {})["tier3_groups"] = groups
        path.write_text(yaml.safe_dump(raw))


def test_parse_dt_reads_servicenow_and_jira_formats():
    assert str(parse_dt("2026-11-16 13:39:00")) == "2026-11-16"
    assert str(parse_dt("11-16-2026 13:39")) == "2026-11-16"
    assert str(parse_dt("11/19/2026 4:00 PM")) == "2026-11-19" and str(parse_dt("19/Nov/26 4:00 PM")) == "2026-11-19"
    assert parse_dt("") is None and parse_dt("soon") is None


def test_exports_feed_counts_and_cross_checks(month):  # noqa: F811
    _drop_exports(month, groups=["REI Tier 3"])
    manifest = ingest(month, MONTH)
    assert manifest["exports"]["unmatched"] == ["notes.csv"]
    assert any(i["code"] == "unknown_export" for i in manifest["issues"])
    assert not any(i["code"] == "unknown_team_folder" for i in manifest["issues"])

    # re-extract after the re-ingest; one DME item that Jira does not have
    make_extract(month, NOV18, milestones_due="2027-01-14", patching=True)
    path = make_extract(month, DEC2, milestones_due="2027-01-28", patching=True)
    data = json.loads(path.read_text())
    data["dme_activities"] = [{"item": "ENSP-16748", "text": "Produce Commodities ETL fix.", "cite": data["accomplishments"][0]["cite"]}]
    path.write_text(json.dumps(data))

    out = consolidate(month, MONTH)
    # Tier 3 group only: INC6038097 and INC6100000 resolved in November; INC6100003 (ALIS) too.
    assert out["program_counts"]["tier3_resolved"] == 3
    assert out["program_counts"]["tier3_open_at_month_end"] == 1  # INC6100001
    program = json.loads((month.month_dir("work", MONTH) / "consolidated" / "_program.json").read_text())
    assert "ServiceNow export" in program["counts_source"]
    rec = json.loads((month.month_dir("work", MONTH) / "consolidated" / "eNSpect.json").read_text())
    assert rec["servicenow"]["tier3_resolved"] == 2 and rec["jira"]["resolved_this_month"] == 1
    assert out["projects_without_reports"] == []  # ALIS has tickets but no ledger or reports: no record

    codes = {(i["code"], i["detail"].split(":")[1].split("(")[0].strip() if i["code"].startswith("ticket") else "") for i in run_checks(month, MONTH, "verify")["open"]}
    assert ("ticket_not_in_servicenow", "INC6030001") in codes  # in the Nov 18 report, not in ServiceNow
    assert ("ticket_not_in_jira", "ENSP-16748") in codes
    assert any(c == "count_differs_from_servicenow" for c, _ in codes)  # 1 resolved in tables, 2 in ServiceNow


def test_without_exports_the_count_source_says_so(month):  # noqa: F811
    consolidate(month, MONTH)
    program = json.loads((month.month_dir("work", MONTH) / "consolidated" / "_program.json").read_text())
    assert "no ServiceNow export" in program["counts_source"] and "tier3_resolved" not in program["counts"]
