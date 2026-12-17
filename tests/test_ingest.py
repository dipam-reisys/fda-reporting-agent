import json
from datetime import date

from fda_status.config import load_config
from fda_status.ingest import filename_dates, ingest, summary

from .conftest import build_report


def _codes(manifest, code):
    return [i for i in manifest["issues"] if i["code"] == code]


def test_filename_dates():
    assert filename_dates("Weekly Status Report _01052025_ALIS_FY26", 2026) == [date(2025, 1, 5)]
    assert filename_dates("Bi-Weekly Status Report eNSpect December 16", 2026) == [date(2026, 12, 16)]
    assert filename_dates("Status Report FY26", 2026) == []


def test_ingest_month_with_the_sample_quirks(repo):
    inbox = repo / "inbox" / "2026-11"
    sirce = inbox / "sirce"
    build_report(sirce / "Bi-Weekly Status Report eNSpect November 18.docx",
                 period="11/4/2026 – 11/17/2026", distributed="11/18/2026", accomplishment="Earlier work.")
    build_report(sirce / "Bi-Weekly Status Report eNSpect December 2.docx")
    # The December 16 file repeats the December 2 report.
    build_report(sirce / "Bi-Weekly Status Report eNSpect December 16.docx")
    # Wrong year in the filename, and a period outside November.
    build_report(inbox / "labs" / "Weekly Status Report _01052025_ALIS_FY26.docx",
                 project="Automated Laboratory Information System (ALIS)",
                 period="12/22/25 – 01/05/26", distributed="01/07/26")
    (sirce / "macro.docm").write_bytes(b"x")
    build_report(sirce / "Mystery report.docx", project="Unknown System")

    m = ingest(load_config(repo), "2026-11")

    projects = {r["file"]: r["project"] for r in m["files"]}
    assert projects["labs/Weekly Status Report _01052025_ALIS_FY26.docx"] == "ALIS"
    assert projects["sirce/Bi-Weekly Status Report eNSpect December 2.docx"] == "eNSpect"

    dup = _codes(m, "duplicate_content")
    assert len(dup) == 1 and dup[0]["severity"] == "block"
    assert sorted(dup[0]["files"]) == [
        "sirce/Bi-Weekly Status Report eNSpect December 16.docx",
        "sirce/Bi-Weekly Status Report eNSpect December 2.docx",
    ]

    mismatched = {i["file"] for i in _codes(m, "filename_date_mismatch")}
    assert mismatched == {
        "sirce/Bi-Weekly Status Report eNSpect December 16.docx",
        "labs/Weekly Status Report _01052025_ALIS_FY26.docx",
    }
    assert {i["file"] for i in _codes(m, "period_outside_month")} == {
        "labs/Weekly Status Report _01052025_ALIS_FY26.docx"
    }
    assert [r["file"] for r in m["rejected"]] == ["sirce/macro.docm"]
    assert {i["file"] for i in _codes(m, "unknown_project")} == {"sirce/Mystery report.docx"}

    # eNSpect: two distinct in-month reports meets the biweekly cadence; ALIS has none in November.
    missing = {i["project"] for i in _codes(m, "missing_reports")}
    assert missing == {"ALIS"}

    work = repo / "work" / "2026-11"
    saved = json.loads((work / "manifest.json").read_text())
    assert saved["month"] == "2026-11"
    md = (work / "normalized" / "sirce" / "Bi-Weekly_Status_Report_eNSpect_December_2.md").read_text()
    assert "[P1]" in md

    s = summary(m)
    assert s["per_team"] == {"labs": 1, "sirce": 4}
    assert s["in_month"] == 3  # Nov 18, Dec 2, Mystery; Dec 16 is a duplicate, ALIS is outside the month


def test_missing_inbox_blocks(repo):
    m = ingest(load_config(repo), "2026-11")
    assert _codes(m, "inbox_missing")[0]["severity"] == "block"
