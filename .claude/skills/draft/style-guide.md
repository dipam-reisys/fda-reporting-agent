# Monthly report style guide (draft)

Taken from the October 2026 SCAIL monthly report. Confirm with the program
office before Phase 2.

## Structure

- Chapter order and project order follow `config/teams.yaml`.
- Every project has these subsections, in this order, even when empty
  ("N/A"): Major Accomplishments; DME Activities; O&M Activities; Upcoming
  Activities; Risks / Issues / Key Decisions; Discussion Items / Open Issues.
- DME activity is grouped by release ("eNSpect 26.1.0"), then by ticket or
  epic ("ENSP-16748: ...").
- Upcoming Activities ends with the milestone table: Milestone | Status | Due Date.
- Risks keep their number and the four fields: Description, Mitigation Plan,
  Trigger Date, and an Update line in the monthly. A risk proposed for closure
  reads "Update: Recommended status: Close" and then "Status: Closed".

## Wording

- Completed work in the past tense: "deployed to production on 10/15/26".
  Work in progress in the present progressive: "Development is in progress".
- Dates as M/D/YY in prose (10/15/26); keep the date as written in tables.
- Keep release numbers, ticket IDs and incident numbers exactly as written.
- Name the system first: "eNSpect: eNSpect 26.0.0 was successfully deployed..."
  in the executive summary.
- One to two sentences per bullet. No adjectives the source does not support
  ("strong results", "decisively") unless quoting a lead.
- No red/amber/green status unless a report states it.

## Acronyms (define on first use in the executive summary)

AMS Assignment Management Service · ATO Authority to Operate · CR Change
Request · CUI Controlled Unclassified Information · DME Development,
Modernization and Enhancement · EIR Establishment Inspection Report · ETL
extract, transform, load · MRA Mutual Recognition Agreement · O&M Operations
and Maintenance · OY option year · PAC Program Assignment Code · SOW Statement
of Work · UAT User Acceptance Testing

Add to this list rather than to individual prompts; /qa flags any
acronym used but not listed here.
