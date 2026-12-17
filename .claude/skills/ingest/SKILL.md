---
name: ingest
description: Find, convert, hash and identify every weekly and bi-weekly status report for a month, and flag duplicates, misnamed files, missing reports and rejected files. Use at the start of a monthly run or when the lead adds reports.
argument-hint: YYYY-MM
---

1. Run `python -m fda_status ingest $ARGUMENTS`.
2. Read the JSON it prints. Report to the lead, briefly:
   - reports ingested per team, and how many fall in the month
   - **blocking issues**, each with the files involved and what would fix it
     (for `duplicate_content`: which file looks misnamed, and that the real
     report for that date may be missing)
   - warnings, grouped: rejected files and why, reports outside the month,
     filename/period mismatches, missing reports per cadence
   - exports: whether a ServiceNow and a Jira export were found in
     `inbox/<month>/_exports/` (the `exports` key). Without a ServiceNow
     export the Program Update has no Tier 3 count: say so.
3. Ask whether to proceed or wait for corrected files.

Do not open anything under `inbox/`. Details are in
`work/$ARGUMENTS/manifest.json` and `work/$ARGUMENTS/normalized/`.
