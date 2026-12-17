---
name: team-section
description: Draft one delivery team's chapter of the monthly report for its lead to review and approve. Use when a team lead wants only their own section.
argument-hint: <team slug> YYYY-MM
---

Arguments: $ARGUMENTS (team slug from `config/teams.yaml`, then the month).

1. If `work/<month>/consolidated/` has no records for this team's projects,
   run the /ingest, extract-status, /consolidate and /verify
   skills first (ingest covers the whole month), then work only on this
   team's projects.
2. Write `work/<month>/sections/<team>.md`: one heading per project in
   `teams.yaml` order, each with the monthly subsections (Major
   Accomplishments, DME Activities, O&M Activities, Upcoming Activities,
   Risks / Issues / Key Decisions, Discussion Items / Open Issues). Follow
   `.claude/skills/draft/style-guide.md`.
   Start the file with `# <team name>`, then `## <project>` and
   `### <subsection>` headings.
   Put the citation after each line as an HTML comment naming the report file
   and anchor, exactly as the consolidated record's `sources` give them:
   `<!-- cite: sirce/Bi-Weekly Status Report eNSpect December 2.docx [P12] -->`;
   several sources are separated by `;`. A count from the script cites
   `consolidated/<project>.json counts`. A line with no source is not written.
   Risks: one bullet per risk, with the report's own words for every field:
   `**Risk #45** (Status: Open): <Description>. Mitigation Plan: <plan>.
   Trigger Date: 8/15/27.`, plus `Update: ...` when the report has one,
   each cited to its own line. Never shorten a description or drop the
   mitigation plan.
   Never write tables: render adds the milestone table under Upcoming
   Activities and the incident and patching tables under O&M Activities from
   the consolidated record.
   A project with `no_reports_this_month` gets "No status report was received
   for <month>." under each subsection, plus its carried open risks.
3. Show the lead what changed since last month (from the ledger) and ask for
   corrections. Record each with `python -m fda_status override`.
4. Tell the lead to run `/approve <month> <team>` when satisfied.
