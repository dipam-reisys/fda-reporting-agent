---
name: extract-status
description: Turn each normalized report of the month into a cited JSON extract, one report-extractor subagent per report, in parallel. Use after /ingest.
argument-hint: YYYY-MM
---

1. Read `work/$ARGUMENTS/manifest.json`. Take every file with
   `"in_month": true` and no `duplicate_of`.
2. For each, start a **report-extractor** subagent, all in parallel, giving it:
   the month, the normalized .md path, the sidecar .json path (same stem), and
   the output path `work/$ARGUMENTS/extracted/<team>/<stem>.json`.
   Give each subagent only its own report, so one team's content never reaches
   another's extract.
3. Collect the one-line replies. Re-run a FAILED report once. Report any that
   still fail, with their errors.

Do not read the reports yourself: the main session holds only the extracts.
