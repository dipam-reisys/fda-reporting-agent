---
name: monthly-report
description: Full monthly run for the coordinator. Ingests the month's reports, extracts, consolidates, verifies with the lead, drafts and QA-checks the SCAIL monthly status report. Use when asked to build or draft the monthly report.
argument-hint: YYYY-MM
---

Build the monthly report draft for $ARGUMENTS. Stop at the first step that
needs the lead, and wait for their answer.

1. **Ingest.** Follow the /ingest skill for $ARGUMENTS. If there are
   blocking issues, list them and ask whether to wait for corrected files or
   proceed without those files.
2. **Extract.** Follow the extract-status skill: one report-extractor subagent
   per in-month, non-duplicate report, in parallel.
3. **Consolidate.** Follow the /consolidate skill.
4. **Verify.** Follow the /verify skill. Drafting starts only when no
   blocking issue is open.
5. **Draft.** Follow the /draft skill. Team leads may already
   have approved sections with /team-section: use those as they are.
6. **QA.** Follow the /qa skill and show the checklist.
7. **Briefing.** Run `python -m fda_status deck $ARGUMENTS` for the PPTX
   briefing. It restates the draft, so run it again after corrections.

End with: what is in `out/$ARGUMENTS/`, what is still open, and that the lead
runs `/approve` and then `/publish` when satisfied. Never run those yourself.

If a script exits with code 2 ("not_built_yet"), say which step is not built
yet and stop there.
