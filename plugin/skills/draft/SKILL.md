---
name: draft
description: Write the cross-team executive summary and any team sections not yet approved, then fill the Word template. Use after /verify shows no blocking issues.
argument-hint: YYYY-MM
---

1. Run `python -m fda_status checks $ARGUMENTS --stage verify`. If
   `blocking_open` is above 0, stop and send the lead to the /verify skill.
2. For each team in `config/teams.yaml`: use `work/$ARGUMENTS/sections/<team>.md`
   if it is approved (`work/$ARGUMENTS/approvals.json`); otherwise draft it as
   the /team-section skill describes.
3. Write `work/$ARGUMENTS/sections/_program.md` with the three program-wide
   chapters as `# Program Update`, `# Operations and Maintenance Support` and
   `# Process and Engineering`. Under Program Update, `### Executive Summary of
   Major Accomplishments`: the counts from `consolidated/_program.json`
   exactly as the script computed them (cite
   `<!-- cite: consolidated/_program.json counts -->`). When `counts` has
   `tier3_resolved`, it comes from the ServiceNow export: write "Resolved <n>
   Tier 3 tickets in <month>". When it does not, say the Tier 3 count was not
   available (no export this month); never estimate it. Then one line per
   notable release or milestone, grouped by option year as the October 2026
   report does. Then `### Change Request Log` with no table under it: render
   adds the cumulative log. Every other line cites its source as
   `<!-- cite: <file> [P12] -->`, the same format as /team-section.
4. Follow `style-guide.md` in this folder for tone, tense, dates and acronyms.
5. Run `python -m fda_status render $ARGUMENTS`. It writes the clean report
   and a review copy with citation comments to `out/$ARGUMENTS/`. If the result
   says `"template": "stand-in"`, tell the lead the official template is not in
   `templates/` yet. If it refuses, say why and leave the Markdown sections as
   the draft.
