---
name: qa
description: Check the draft monthly report - citations, dates and numbers against the extracts, missing teams, undefined acronyms, risks that disappeared - and write the review checklist. Use after /draft.
argument-hint: YYYY-MM
---

1. Run `python -m fda_status checks $ARGUMENTS --stage qa`.
2. Read the draft sections in `work/$ARGUMENTS/sections/`. Add your own
   findings: a line with no citation, a number or date that differs from its
   cited source, an acronym missing from
   `.claude/skills/draft/style-guide.md`, a team in
   `config/teams.yaml` with no section, and items in
   `confidence.low_items` of any extract.
3. Write `out/$ARGUMENTS/review_$ARGUMENTS.md`: one checklist line per finding,
   `- [ ] <finding> (<file> <anchor>)`, grouped by team, blocking first. Then a
   section listing every lead override from `work/$ARGUMENTS/overrides.json`.
4. Show the lead the counts and the blocking items.
