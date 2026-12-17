import copy

from fda_status.validate import validate_extract

MD = """<report-data file="r.docx" sha256="x">
[T1] report header: project: eNSpect
## Significant Accomplishments {section=accomplishments}
[P1] - eNSpect 26.1.0 deployed to Production.
[T2] table, 6 data rows; header: Incident Ticket | Date Opened
[P2] **Risk #45**
</report-data>
"""

GOOD = {
    "team": "sirce",
    "project": "eNSpect",
    "period": {"start": "2026-11-18", "end": "2026-12-01", "cadence": "biweekly"},
    "source": {"file": "r.docx", "sha256": "a" * 64, "normalized": "normalized/sirce/r.md"},
    "rag": None,
    "accomplishments": [{"text": "eNSpect 26.1.0 deployed to Production.", "cite": "[P1]"}],
    "dme_activities": [],
    "om_activities": [],
    "planned_next": [],
    "milestones": [],
    "risks_issues": [
        {"id": "Risk #45", "type": "risk", "description": "Data migration failures.", "status": "open",
         "trigger_date": "2027-08-15", "cite": "[P2]"}
    ],
    "key_decisions": [],
    "incidents": {"table": "[T2]", "rows": 6},
}


def test_good_extract_passes():
    assert validate_extract(GOOD, MD) == []


def test_item_without_cite_fails():
    bad = copy.deepcopy(GOOD)
    del bad["accomplishments"][0]["cite"]
    assert any("'cite' is a required property" in e for e in validate_extract(bad, MD))


def test_cite_to_missing_anchor_fails():
    bad = copy.deepcopy(GOOD)
    bad["accomplishments"][0]["cite"] = "[P9]"
    assert validate_extract(bad, MD) == ["$.accomplishments[0].cite: [P9] is not an anchor in the normalized report"]


def test_row_cite_past_the_table_fails():
    bad = copy.deepcopy(GOOD)
    bad["om_activities"] = [{"text": "Resolved INC1.", "cite": "[T2.r7]"}]
    assert validate_extract(bad, MD) == ["$.om_activities[0].cite: [T2.r7] is past the last data row of T2"]


def test_invented_rag_value_is_rejected_by_schema():
    bad = copy.deepcopy(GOOD)
    bad["rag"] = {"overall": "yellow", "cite": "[P1]"}
    assert validate_extract(bad, MD)


def test_missing_normalized_report_is_reported():
    assert validate_extract(GOOD, None) == ["normalized report not found: citations not checked"]
