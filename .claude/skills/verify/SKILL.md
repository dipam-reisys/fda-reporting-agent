---
name: verify
description: Before drafting, list every conflict found across the month's reports and against last month's ledger, each with both citations, and record the lead's decision on each. Use after /consolidate, or when the lead asks what needs checking.
argument-hint: YYYY-MM
---

1. Run `python -m fda_status checks $ARGUMENTS --stage verify`.
2. Show the open items, blocking ones first. For each: what conflicts, both
   sources (file and anchor), and the choices. Keep it short.
3. Ask the lead to settle each blocking item in plain language. Record each
   decision:
   `python -m fda_status override $ARGUMENTS --item <id> --value "<decision>" --note "<lead's words>" --by "<lead name>"`
   Ask for the lead's name once if you do not have it.
4. Run the checks again. Drafting may start only when `blocking_open` is 0.

A correction to a value (not a decision on an issue) uses a field path as the
item, so /consolidate applies it and the ledger keeps the lead's note:
`--item "eNSpect.milestones[Release 27.0.0 Deployment to Production].due" --value 2027-02-04`.
Run /consolidate again after recording one.

If `no_baseline` is open, last month was not compared: tell the lead to seed it
(`python -m fda_status seed <last month> --from <last monthly report>`).
